"""Snapshot-pinned mention feed, with tenant and bucket-bound signed cursors."""

import base64
import hashlib
import hmac
import json
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import Connection, text

from pantau.auth import connection
from pantau.csv_validation import safe_url
from pantau.errors import ApiError
from pantau.snapshots import get_snapshot, local_midnight

router = APIRouter(prefix="/v1")


def sign_cursor(data, secret):
    raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    signature = hmac.new(("snapshot-feed-v1:" + secret).encode(), body.encode(), hashlib.sha256).hexdigest()
    return body + "." + signature


def read_cursor(token, secret, workspace, snapshot, bucket):
    try:
        if len(token) > 2048:
            raise ValueError
        body, signature = token.split(".")
        expected = hmac.new(
            ("snapshot-feed-v1:" + secret).encode(), body.encode(), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        parsed = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if (
            parsed["workspace"] != str(workspace)
            or parsed["snapshot"] != str(snapshot)
            or parsed["bucket"] != bucket
        ):
            raise ValueError
        timestamp = datetime.fromisoformat(parsed["published_at"])
        if timestamp.tzinfo is None:
            raise ValueError
        return timestamp, UUID(parsed["mention_id"])
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise ApiError(
            422, "INVALID_CURSOR", "Cursor tidak valid untuk snapshot atau pilihan tanggal ini."
        ) from None


@router.get("/snapshots/{snapshot_id}/mentions")
def snapshot_mentions(
    snapshot_id: UUID,
    request: Request,
    bucket_start: date | None = None,
    cursor: str | None = Query(default=None, max_length=2048),
    limit: int = Query(default=50, ge=1, le=100),
    conn: Connection = Depends(connection, scope="function"),
):
    snapshot = get_snapshot(conn, request, snapshot_id)
    filters = snapshot["canonical_filters"]
    bucket = bucket_start.isoformat() if bucket_start else None
    start, end = snapshot["start_at"], snapshot["end_at"]
    if bucket_start:
        if not (
            date.fromisoformat(filters["start_date"])
            <= bucket_start
            <= date.fromisoformat(filters["end_date"])
        ):
            raise ApiError(422, "INVALID_BUCKET", "Tanggal bucket berada di luar snapshot.")
        zone = ZoneInfo(snapshot["timezone"])
        start = local_midnight(bucket_start, zone)
        end = local_midnight(bucket_start + timedelta(days=1), zone)
    secret = request.app.state.settings.session_secret.get_secret_value()
    position = read_cursor(cursor, secret, snapshot["workspace_id"], snapshot_id, bucket) if cursor else None
    rows = (
        conn.execute(
            text("""SELECT m.mention_id,m.mention_version_id,m.association_set_id,
        v.text,v.source_url,v.published_at,v.ingested_at,v.language,v.batch_id,v.version,
        s.id AS source_id,s.name AS source_name,a.id AS assessment_id,a.label,a.method,
        a.version AS assessment_version,a.assessed_at,a.actor
        FROM snapshot_mentions m JOIN mention_versions v ON v.id=m.mention_version_id
        JOIN sentiment_assessments a ON a.id=m.assessment_id
        JOIN source_connections s ON s.id=m.source_id
        WHERE m.snapshot_id=:sid AND v.published_at>=:start AND v.published_at<:end
        AND (CAST(:after_time AS timestamptz) IS NULL OR (v.published_at,m.mention_id)<
             (CAST(:after_time AS timestamptz),CAST(:after_id AS uuid)))
        ORDER BY v.published_at DESC,m.mention_id DESC LIMIT :limit"""),
            {
                "sid": snapshot_id,
                "start": start,
                "end": end,
                "after_time": position[0] if position else None,
                "after_id": position[1] if position else None,
                "limit": limit + 1,
            },
        )
        .mappings()
        .all()
    )
    items = []
    for row in rows[:limit]:
        brands = (
            conn.execute(
                text("""SELECT b.brand_id,b.rule_version,b.method,r.brand_name FROM brand_mentions b
            JOIN brand_rule_versions r ON r.workspace_id=b.workspace_id AND r.project_id=b.project_id
              AND r.brand_id=b.brand_id AND r.version=b.rule_version
            WHERE b.association_set_id=:association ORDER BY b.brand_id"""),
                {"association": row["association_set_id"]},
            )
            .mappings()
            .all()
        )
        item = dict(row)
        try:
            item["source_url"] = safe_url(item["source_url"])
        except ValueError:
            item["source_url"] = None
        items.append({**item, "brands": [dict(x) for x in brands]})
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        next_cursor = sign_cursor(
            {
                "workspace": str(snapshot["workspace_id"]),
                "snapshot": str(snapshot_id),
                "bucket": bucket,
                "published_at": last["published_at"].isoformat(),
                "mention_id": str(last["mention_id"]),
            },
            secret,
        )
    return {
        "snapshot_id": snapshot_id,
        "dataset_revision_id": snapshot["dataset_revision_id"],
        "bucket_start": bucket,
        "items": items,
        "next_cursor": next_cursor,
    }
