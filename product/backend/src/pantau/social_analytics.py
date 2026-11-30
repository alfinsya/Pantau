"""Bounded, revision-pinned social aggregates; dataset records do not imply complete platform coverage."""

import json
import math
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import Connection

from pantau.auth import connection
from pantau.data_studio import load_rows
from pantau.datasets_v2 import dataset, revision
from pantau.errors import ApiError
from pantau.record_filters import date_bounds, filter_records

router = APIRouter(prefix="/v1/projects/{project_id}/datasets/{dataset_id}")
LABELS = ("positive", "negative", "neutral", "unknown")


def label(row):
    value = row.get("sentiment")
    return value if isinstance(value, str) and value in LABELS[:3] else "unknown"


def engagement(row):
    try:
        value = row.get("engagement")
        if isinstance(value, bool):
            return None
        number = float(value)
        return number if math.isfinite(number) and 0 <= number < 1e100 else None
    except (ValueError, TypeError, OverflowError):
        return None


def metrics(rows):
    counts = Counter(label(row) for row in rows)
    valid = [value for row in rows if (value := engagement(row)) is not None]
    denominator = sum(counts[key] for key in LABELS[:3])
    return {
        "total": len(rows),
        **{key: counts[key] for key in LABELS},
        "engagement": sum(valid) if valid else None,
        "engagement_observed_rows": len(valid),
        "net_sentiment_score": (counts["positive"] - counts["negative"]) / denominator * 100
        if denominator
        else None,
    }


def day_of(row, zone):
    try:
        stamp = datetime.fromisoformat(str(row.get("published_at", "")).replace("Z", "+00:00"))
        return stamp.astimezone(zone).date() if stamp.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def group_metrics(rows, field):
    groups = defaultdict(list)
    missing = 0
    for row in rows:
        value = row.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            missing += 1
            continue
        groups[value].append(row)
    denominator = len(rows) - missing
    ordered = sorted(groups, key=lambda name: (-len(groups[name]), name))

    def sentiment_rows(name):
        if field != "entity":
            return groups[name]
        result = []
        for row in groups[name]:
            assessments = row.get("entity_sentiment")
            assessment = assessments.get(name) if isinstance(assessments, dict) else None
            value = assessment.get("label") if isinstance(assessment, dict) else None
            result.append(row | {"sentiment": value})
        return result

    return {
        "items": [
            {
                "name": name,
                **metrics(sentiment_rows(name)),
                "share_percent": len(groups[name]) / denominator * 100 if denominator else None,
            }
            for name in ordered[:100]
        ],
        "labelled_records": denominator,
        "missing_or_unsupported_label_records": missing,
        "group_count": len(groups),
        "truncated": len(groups) > 100,
        "share_denominator": "records_with_one_nonempty_scalar_label_in_this_dimension",
        "sentiment_scope": "explicit_entity_assessments_only" if field == "entity" else "record_labels",
    }


def author_ranking(rows):
    groups = defaultdict(list)
    missing = 0
    for row in rows:
        field = next(
            (
                key
                for key in ("author", "author_id")
                if isinstance(row.get(key), str) and row[key].strip() and len(row[key]) <= 200
            ),
            None,
        )
        if field is None:
            missing += 1
            continue
        platform = row.get("platform")
        platform = platform if isinstance(platform, str) and len(platform) <= 200 else None
        groups[(platform, field, row[field])].append(row)
    ordered = sorted(groups, key=lambda key: (-len(groups[key]), key[0] or "", key[1], key[2]))
    return {
        "items": [
            {"platform": key[0], "identity_field": key[1], "author": key[2], **metrics(groups[key])}
            for key in ordered[:100]
        ],
        "labelled_records": len(rows) - missing,
        "missing_or_unsupported_label_records": missing,
        "group_count": len(groups),
        "truncated": len(groups) > 100,
        "identity_scope": (
            "platform_plus_source_field_plus_exact_label; not unique people or verified public accounts"
        ),
    }


def text_of(row):
    return " ".join(
        value
        for field in ("text", "content", "title", "description")
        if isinstance((value := row.get(field)), str)
    )


def summarize(
    rows, columns, timezone, date_from=None, date_to=None, window_days=7, keywords=None, row_numbers=None
):
    zone = ZoneInfo(timezone)
    date_bounds(columns, timezone, date_from, date_to)
    observed = [day for row in rows if (day := day_of(row, zone)) is not None]
    period = comparison = None
    current, previous = rows, []
    if observed or date_to:
        last = date.fromisoformat(date_to) if date_to else max(observed)
        try:
            first = date.fromisoformat(date_from) if date_from else last - timedelta(days=window_days - 1)
            length = (last - first).days + 1
            if not 1 <= length <= 366:
                raise ValueError
            prior_first, prior_last = first - timedelta(days=length), first - timedelta(days=1)
        except (ValueError, OverflowError):
            raise ApiError(422, "INVALID_COMPARISON_PERIOD", "Periode perbandingan wajib 1–366 hari.")

        current = [row for row in rows if (day := day_of(row, zone)) is not None and first <= day <= last]
        previous = [
            row for row in rows if (day := day_of(row, zone)) is not None and prior_first <= day <= prior_last
        ]
        period = {
            "current_from": first.isoformat(),
            "current_to": last.isoformat(),
            "previous_from": prior_first.isoformat(),
            "previous_to": prior_last.isoformat(),
            "days_each": length,
            "timezone": timezone,
            "end_semantics": "inclusive_local_dates",
        }
        old, new = metrics(previous), metrics(current)
        comparison = {
            "current": new,
            "previous": old,
            "mention_growth_percent": (new["total"] - old["total"]) / old["total"] * 100
            if old["total"]
            else None,
            "nss_change_percentage_points": new["net_sentiment_score"] - old["net_sentiment_score"]
            if new["net_sentiment_score"] is not None and old["net_sentiment_score"] is not None
            else None,
        }
    elif date_from:
        # A requested period without any dated records is empty, never all undated records.
        current = []
    grouped = {
        field: group_metrics(current, field) for field in ("platform", "topic", "entity") if field in columns
    }
    keyword_rows = {}
    for keyword in keywords or []:
        matches = [row for row in current if keyword.casefold() in text_of(row).casefold()]
        keyword_rows[keyword] = metrics(matches)
    hashtags, words = Counter(), Counter()
    for row in current:
        value = text_of(row).casefold()
        # Document frequency: repeated text/hashtags inside one record count once.
        hashtags.update(set(re.findall(r"(?<!\w)#[^\W_][\w]{0,99}", value)))
        words.update(
            set(
                word
                for word in re.findall(r"[^\W\d_]{3,40}", value)
                if word not in {"dan", "yang", "untuk", "dari", "pada", "dengan", "the", "and", "for"}
            )
        )
    indices = row_numbers or {id(row): index for index, row in enumerate(rows, 1)}

    def top_content(sentiment):
        ordered = sorted(
            (row for row in current if label(row) == sentiment),
            key=lambda row: (engagement(row) is None, -(engagement(row) or 0), indices[id(row)]),
        )
        return [
            {
                "row_number": indices[id(row)],
                "text": text_of(row)[:800],
                "sentiment": sentiment,
                "engagement": engagement(row),
                "platform": row.get("platform") if isinstance(row.get("platform"), str) else None,
                "published_at": row.get("published_at") if day_of(row, zone) is not None else None,
            }
            for row in ordered[:10]
        ]

    daily = defaultdict(list)
    for row in current:
        if (day := day_of(row, zone)) is not None:
            daily[day.isoformat()].append(row)
    trend = [{"date": key, **metrics(daily[key])} for key in sorted(daily)]
    return {
        "counts": metrics(current),
        "filtered_dataset_records": len(rows),
        "period": period,
        "comparison": comparison,
        "groups": grouped,
        "authors": author_ranking(current) if {"author", "author_id"}.intersection(columns) else None,
        "keywords": keyword_rows,
        "trend": trend,
        "hashtags": [
            {"name": name, "records": count}
            for name, count in sorted(hashtags.items(), key=lambda item: (-item[1], item[0]))[:30]
        ],
        "words": [
            {"name": name, "records": count}
            for name, count in sorted(words.items(), key=lambda item: (-item[1], item[0]))[:50]
        ],
        "top_positive": top_content("positive"),
        "top_negative": top_content("negative"),
        "undated_records": len(rows) - len(observed),
        "timezone": timezone,
        "definitions": {
            "total": "dataset_records_not_unique_social_mentions",
            "net_sentiment_score": "100*(positive-negative)/(positive+negative+neutral); unknown excluded",
            "share_of_voice": "within_labelled_dataset_records; not market/platform coverage",
            "entity_sentiment": (
                "explicit entity_sentiment[label].label only; never copied from post sentiment"
            ),
            "keywords": "case-insensitive substring match; one record may match multiple keywords",
            "hashtag_word_count": "record_frequency; repeated terms inside a record counted once",
            "top_content": (
                "observed nonnegative engagement descending, then original order; "
                "missing engagement remains null"
            ),
            "periods": "equal consecutive local calendar windows; missing source coverage not assumed",
        },
        "limitations": [
            "Tidak membuktikan cakupan platform, unique mention, sebab-akibat atau opini populasi.",
            "Perbandingan memakai data yang tercatat; kelengkapan kedua periode tidak diasumsikan.",
            "Entity/topic/platform mendukung satu label string per record; "
            "label hilang/non-scalar dilaporkan terpisah.",
            "Sentimen entitas tanpa assessment eksplisit adalah unknown. Ranking akun memakai label "
            "sumber per platform; identitas unik orang dan status publik akun tidak diverifikasi.",
        ],
    }


@router.get("/social-analytics")
def social_analytics(
    project_id: UUID,
    dataset_id: UUID,
    request: Request,
    revision_id: UUID | None = None,
    date_from: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$", max_length=10),
    date_to: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$", max_length=10),
    window_days: int = Query(7, ge=1, le=90),
    filters: str | None = None,
    keywords: str = Query("", max_length=1000),
    conn: Connection = Depends(connection, scope="function"),
):
    p, d = dataset(conn, request, project_id, dataset_id)
    r = revision(conn, dataset_id, revision_id)
    selected_keywords = list(dict.fromkeys(value.strip() for value in keywords.split(",") if value.strip()))
    if len(selected_keywords) > 20 or any(len(value) > 100 for value in selected_keywords):
        raise ApiError(422, "INVALID_KEYWORDS", "Maksimal 20 keyword, masing-masing 100 karakter.")
    raw = load_rows(conn, r["id"])
    positions = {id(row): index for index, row in enumerate(raw, 1)}
    rows = filter_records(raw, r["columns"], p["timezone"], filters)
    result = summarize(
        rows, r["columns"], p["timezone"], date_from, date_to, window_days, selected_keywords, positions
    )
    return {
        "dataset_id": str(dataset_id),
        "revision_id": str(r["id"]),
        "checksum": r["checksum"],
        "is_synthetic": d["is_synthetic"],
        "method_version": "social-record-analytics-v1",
        "applied_filters": json.loads(filters) if filters else {},
        "requested_keywords": selected_keywords,
        **result,
    }
