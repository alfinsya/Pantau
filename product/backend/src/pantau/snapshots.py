"""M05 snapshot requests, deterministic query identity and immutable membership."""

import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Connection, text

from pantau.auth import connection, require_writer, workspace_access
from pantau.errors import ApiError
from pantau.projects import find_project
from pantau.provenance import latest_revision, require_bootstrapped
from pantau.schemas import Input

router = APIRouter(prefix="/v1")
METRIC_VERSION = "m06-analytics-v1"
Block = Literal["overview", "trend", "sentiment", "sources"]
Sentiment = Literal["positive", "negative", "neutral", "unknown"]


class SnapshotInput(Input):
    brand_ids: list[UUID] | None = Field(default=None, max_length=100)
    source_ids: list[UUID] | None = Field(default=None, max_length=100)
    sentiment_labels: list[Sentiment] | None = Field(default=None, max_length=4)
    start_date: date
    end_date: date  # Inclusive local calendar day; converted to exclusive next midnight.
    timezone: str = Field(max_length=100)
    keyword: str | None = Field(default=None, max_length=200)
    block_types: list[Block] = Field(min_length=1, max_length=4)
    supersedes_id: UUID | None = None


class Created(BaseModel):
    snapshot_id: UUID
    job_ids: list[UUID]
    build_status: str


class EmptyBlockPayload(BaseModel):
    schema_version: Literal[1]
    count: Literal[0]


class SentimentCounts(BaseModel):
    positive: int = Field(ge=0)
    negative: int = Field(ge=0)
    neutral: int = Field(ge=0)
    unknown: int = Field(ge=0)


class OverviewPayload(SentimentCounts):
    kind: Literal["overview"]
    schema_version: Literal[1]
    total: int = Field(ge=0)
    reach: None
    reach_reason: Literal["NOT_CALCULATED"]

    @model_validator(mode="after")
    def consistent_total(self):
        if self.total != self.positive + self.negative + self.neutral + self.unknown:
            raise ValueError("Jumlah sentimen tidak sesuai total.")
        return self


class SentimentPayload(SentimentCounts):
    kind: Literal["sentiment"]
    schema_version: Literal[1]
    opinionated: int = Field(ge=0)
    positive_share: float | None = Field(ge=0, le=1)
    negative_share: float | None = Field(ge=0, le=1)

    @model_validator(mode="after")
    def consistent_shares(self):
        if self.opinionated != self.positive + self.negative:
            raise ValueError("Denominator sentimen tidak sesuai.")
        if not self.opinionated:
            if self.positive_share is not None or self.negative_share is not None:
                raise ValueError("Denominator nol harus memiliki share kosong.")
        elif (
            self.positive_share is None
            or self.negative_share is None
            or abs(self.positive_share - self.positive / self.opinionated) > 1e-9
            or abs(self.negative_share - self.negative / self.opinionated) > 1e-9
        ):
            raise ValueError("Share sentimen tidak sesuai denominator.")
        return self


class TrendBucket(SentimentCounts):
    date: date
    total: int = Field(ge=0)

    @model_validator(mode="after")
    def consistent_total(self):
        if self.total != self.positive + self.negative + self.neutral + self.unknown:
            raise ValueError("Jumlah bucket tidak sesuai total.")
        return self


class TrendPayload(BaseModel):
    kind: Literal["trend"]
    schema_version: Literal[1]
    timezone: str
    buckets: list[TrendBucket]


class SourceCount(BaseModel):
    source_id: UUID
    count: int = Field(ge=0)


class SourcesPayload(BaseModel):
    kind: Literal["sources"]
    schema_version: Literal[1]
    sources: list[SourceCount]


class BlockEnvelope(BaseModel):
    workspace_id: UUID
    project_id: UUID
    snapshot_id: UUID
    block_type: Block
    job_id: UUID
    schema_version: int
    status: Literal["pending", "running", "ready", "empty", "unavailable", "error"]
    data: EmptyBlockPayload | OverviewPayload | SentimentPayload | TrendPayload | SourcesPayload | None
    provenance: dict[str, Any]
    warnings: list[str]
    error_code: str | None
    retryable: bool
    started_at: datetime | None
    finished_at: datetime | None
    deadline: datetime

    @model_validator(mode="after")
    def consistent_status(self):
        if self.status == "empty" and not isinstance(self.data, EmptyBlockPayload):
            raise ValueError("Hasil kosong tidak sesuai status.")
        if self.status == "ready" and (
            self.data is None or isinstance(self.data, EmptyBlockPayload) or self.data.kind != self.block_type
        ):
            raise ValueError("Payload tidak sesuai jenis blok.")
        if self.status not in {"empty", "ready"} and self.data is not None:
            raise ValueError("Status blok tidak memiliki payload.")
        return self


def local_midnight(day: date, zone: ZoneInfo) -> datetime:
    naive = datetime.combine(day, time.min)
    a, b = naive.replace(tzinfo=zone, fold=0), naive.replace(tzinfo=zone, fold=1)
    if (
        a.utcoffset() != b.utcoffset()
        or a.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != naive
    ):
        raise ApiError(422, "AMBIGUOUS_BOUNDARY", "Batas tengah malam lokal ambigu atau tidak ada.")
    return a.astimezone(timezone.utc)


def canonicalize(body: SnapshotInput, project, revision, metric_version=METRIC_VERSION):
    if body.timezone != project["timezone"]:
        raise ApiError(422, "TIMEZONE_MISMATCH", "Timezone harus sesuai pengaturan proyek saat ini.")
    try:
        if body.end_date < body.start_date or (body.end_date - body.start_date).days >= 90:
            raise ValueError
        start = local_midnight(body.start_date, ZoneInfo(body.timezone))
        end = local_midnight(body.end_date + timedelta(days=1), ZoneInfo(body.timezone))
    except (ValueError, OverflowError):
        raise ApiError(
            422, "INVALID_RANGE", "Rentang tanggal harus valid dan maksimal 90 hari lokal."
        ) from None
    # NFC preserves case and interior whitespace: keyword semantics are case-sensitive literal substring.
    keyword = unicodedata.normalize("NFC", body.keyword.strip()) if body.keyword is not None else None
    if keyword == "":
        keyword = None
    if keyword and any(unicodedata.category(c) == "Cc" for c in keyword):
        raise ApiError(422, "INVALID_KEYWORD", "Kata kunci tidak boleh berisi karakter kontrol.")

    def ids(value):
        return sorted({str(v) for v in value}) if value is not None else None

    filters = {
        "brand_ids": ids(body.brand_ids),
        "source_ids": ids(body.source_ids),
        "sentiment_labels": sorted(set(body.sentiment_labels)) if body.sentiment_labels is not None else None,
        "keyword": keyword,
        "block_types": sorted(set(body.block_types)),
        "start_date": body.start_date.isoformat(),
        "end_date": body.end_date.isoformat(),
        "timezone": body.timezone,
        "start_at": start.isoformat(),
        "end_at": end.isoformat(),
    }
    identity = {
        "workspace_id": str(project["workspace_id"]),
        "project_id": str(project["id"]),
        "dataset_revision_id": str(revision["id"]),
        "metric_version": metric_version,
        "filters": filters,
    }
    digest = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()
    return filters, digest, start, end


def get_snapshot(conn, request, snapshot_id):
    row = (
        conn.execute(text("SELECT * FROM query_snapshots WHERE id=:id"), {"id": snapshot_id})
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Snapshot tidak ditemukan.")
    workspace_access(request, conn, row["workspace_id"])
    return dict(row)


def find_scoped(conn, table, project_id, values):
    if values is None or not values:
        return
    # table is an internal constant, never input from the request.
    count = conn.execute(
        text(f"SELECT count(*) FROM {table} WHERE project_id=:p AND id=ANY(CAST(:ids AS uuid[]))"),
        {"p": project_id, "ids": values},
    ).scalar_one()
    if count != len(values):
        raise ApiError(404, "NOT_FOUND", "Brand atau sumber tidak ditemukan pada proyek ini.")


@router.post("/projects/{project_id}/snapshots", response_model=Created, status_code=202)
def create_snapshot(
    project_id: UUID,
    body: SnapshotInput,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project = find_project(conn, project_id)
    require_writer(workspace_access(request, conn, project["workspace_id"]))
    project = find_project(conn, project_id)
    key = request.headers.get("Idempotency-Key", "")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", key):
        raise ApiError(422, "INVALID_IDEMPOTENCY_KEY", "Idempotency-Key wajib 8–128 karakter aman.")
    payload_hash = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
    existing = (
        conn.execute(
            text("SELECT * FROM snapshot_requests WHERE workspace_id=:w AND idempotency_key=:k"),
            {"w": project["workspace_id"], "k": key},
        )
        .mappings()
        .first()
    )
    if existing:
        if existing["project_id"] != project_id or existing["payload_hash"] != payload_hash:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "Kunci sudah digunakan untuk permintaan berbeda.")
        snap = get_snapshot(conn, request, existing["snapshot_id"])
        jobs = (
            conn.execute(
                text("SELECT job_id FROM snapshot_blocks WHERE snapshot_id=:s ORDER BY block_type"),
                {"s": snap["id"]},
            )
            .scalars()
            .all()
        )
        return {"snapshot_id": snap["id"], "job_ids": jobs, "build_status": snap["build_status"]}
    require_bootstrapped(conn, project_id)
    revision = latest_revision(conn, project_id)
    if body.supersedes_id:
        old = get_snapshot(conn, request, body.supersedes_id)
        if old["project_id"] != project_id:
            raise ApiError(404, "NOT_FOUND", "Snapshot sebelumnya tidak ditemukan.")
        if old["build_status"] == "building":
            raise ApiError(409, "SNAPSHOT_BUILDING", "Tunggu snapshot sebelumnya selesai sebelum retry.")
        if not conn.execute(
            text("SELECT 1 FROM snapshot_blocks WHERE snapshot_id=:s AND status='error'"), {"s": old["id"]}
        ).first():
            raise ApiError(409, "NO_FAILED_BLOCK", "Snapshot sebelumnya tidak memiliki blok gagal.")
        revision = dict(
            conn.execute(
                text("SELECT * FROM dataset_revisions WHERE id=:id"), {"id": old["dataset_revision_id"]}
            )
            .mappings()
            .one()
        )
    if not revision:
        raise ApiError(409, "NO_DATASET", "Belum ada revisi dataset. Impor data sebelum membuat snapshot.")
    metric_version = old["metric_version"] if body.supersedes_id else METRIC_VERSION
    filters, digest, start, end = canonicalize(
        body,
        {**project, "timezone": old["timezone"]} if body.supersedes_id else project,
        revision,
        metric_version,
    )
    if body.supersedes_id and digest != old["filter_hash"]:
        raise ApiError(
            409, "RETRY_FILTER_MISMATCH", "Retry harus memakai filter dan revisi snapshot sebelumnya."
        )
    if not body.supersedes_id and filters["brand_ids"] is not None and len(filters["brand_ids"]) > 1:
        raise ApiError(422, "MULTIBRAND_UNSUPPORTED", "Pilih paling banyak satu brand untuk analitik ini.")
    find_scoped(conn, "brands", project_id, filters["brand_ids"])
    find_scoped(conn, "source_connections", project_id, filters["source_ids"])
    sources = (
        conn.execute(
            text("""SELECT id,name,status,last_ingested_at FROM source_connections
        WHERE project_id=:p AND (CAST(:ids AS uuid[]) IS NULL OR id=ANY(CAST(:ids AS uuid[])))
            ORDER BY id"""),
            {"p": project_id, "ids": filters["source_ids"]},
        )
        .mappings()
        .all()
    )
    coverage = [
        {
            "id": str(s["id"]),
            "name": s["name"],
            "status": s["status"],
            "last_ingested_at": s["last_ingested_at"].isoformat() if s["last_ingested_at"] else None,
            "mode": "csv_import",
        }
        for s in sources
    ]
    sid = uuid4()
    common = {
        "id": sid,
        "w": project["workspace_id"],
        "p": project_id,
        "r": revision["id"],
        "filters": json.dumps(filters),
        "hash": digest,
        "metric": metric_version,
        "tz": body.timezone,
        "start": start,
        "end": end,
        "coverage": json.dumps(coverage),
        "actor": request.state.identity["subject"],
        "asof": revision["published_at"],
        "old": body.supersedes_id,
    }
    conn.execute(
        text("""INSERT INTO query_snapshots(id,workspace_id,project_id,dataset_revision_id,
        canonical_filters,filter_hash,metric_version,timezone,start_at,end_at,source_coverage,created_by,as_of,supersedes_id)
        VALUES(:id,:w,:p,:r,CAST(:filters AS jsonb),:hash,:metric,:tz,:start,:end,CAST(:coverage AS
            jsonb),:actor,:asof,:old)"""),
        common,
    )
    conn.execute(
        text("""INSERT INTO snapshot_mentions(workspace_id,project_id,snapshot_id,dataset_revision_id,
        source_id,mention_id,mention_version_id,assessment_id,association_set_id)
        SELECT i.workspace_id,i.project_id,:id,i.revision_id,i.source_id,i.mention_id,i.mention_version_id,
               i.assessment_id,i.association_set_id FROM dataset_revision_items i
        JOIN mention_versions v ON v.id=i.mention_version_id JOIN sentiment_assessments a ON
            a.id=i.assessment_id
        WHERE i.revision_id=:r AND v.published_at>=:start AND v.published_at<:end
        AND (CAST(:sources AS uuid[]) IS NULL OR i.source_id=ANY(CAST(:sources AS uuid[])))
        AND (CAST(:labels AS text[]) IS NULL OR a.label=ANY(CAST(:labels AS text[])))
        AND (CAST(:keyword AS text) IS NULL OR position(CAST(:keyword AS text) in normalize(v.text,NFC))>0)
        AND (CAST(:brands AS uuid[]) IS NULL OR EXISTS(SELECT 1 FROM brand_mentions b
             WHERE b.association_set_id=i.association_set_id AND b.brand_id=ANY(CAST(:brands AS
                 uuid[]))))"""),
        {
            **common,
            "sources": filters["source_ids"],
            "labels": filters["sentiment_labels"],
            "keyword": filters["keyword"],
            "brands": filters["brand_ids"],
        },
    )
    jobs = []
    for block in filters["block_types"]:
        jid = uuid4()
        jobs.append(jid)
        conn.execute(
            text("""INSERT INTO jobs(id,workspace_id,project_id,created_by,kind,operation,
            idempotency_key,payload_hash)
                VALUES(:j,:w,:p,:actor,'snapshot_block','snapshot_block',:key,:hash)"""),
            {**common, "j": jid, "key": str(jid)},
        )
        provenance = json.dumps(
            {
                "snapshot_id": str(sid),
                "dataset_revision_id": str(revision["id"]),
                "metric_version": metric_version,
                "filter_hash": digest,
                "as_of": revision["published_at"].isoformat(),
                "source_coverage": coverage,
            }
        )
        conn.execute(
            text("""INSERT INTO snapshot_blocks(workspace_id,project_id,snapshot_id,block_type,job_id,
            provenance,deadline) VALUES(:w,:p,:id,:block,:j,CAST(:provenance AS
                jsonb),clock_timestamp()+interval '30 seconds')"""),
            {**common, "block": block, "j": jid, "provenance": provenance},
        )
    conn.execute(
        text("""INSERT INTO
            snapshot_requests(workspace_id,project_id,idempotency_key,payload_hash,snapshot_id)
        VALUES(:w,:p,:key,:payload,:id)"""),
        {**common, "key": key, "payload": payload_hash},
    )
    return {"snapshot_id": sid, "job_ids": jobs, "build_status": "building"}


@router.get("/projects/{project_id}/snapshots")
def list_snapshots(
    project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    project = find_project(conn, project_id)
    workspace_access(request, conn, project["workspace_id"])
    rows = (
        conn.execute(
            text("""SELECT id,dataset_revision_id,metric_version,created_at,as_of,build_status,
            canonical_filters
            FROM query_snapshots WHERE project_id=:p ORDER BY created_at DESC,id DESC LIMIT 50"""),
            {"p": project_id},
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


@router.get("/snapshots/{snapshot_id}")
def snapshot_detail(
    snapshot_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    snapshot = get_snapshot(conn, request, snapshot_id)
    blocks = (
        conn.execute(
            text("""SELECT block_type,status,job_id,error_code,retryable,warnings,
            deadline,started_at,finished_at
        FROM snapshot_blocks WHERE snapshot_id=:s ORDER BY block_type"""),
            {"s": snapshot_id},
        )
        .mappings()
        .all()
    )
    return {k: v for k, v in snapshot.items() if k not in {"publication_xid", "created_by"}} | {
        "blocks": blocks
    }


@router.get("/snapshots/{snapshot_id}/blocks/{block_type}", response_model=BlockEnvelope)
def block_detail(
    snapshot_id: UUID,
    block_type: Block,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    get_snapshot(conn, request, snapshot_id)
    row = (
        conn.execute(
            text("SELECT * FROM snapshot_blocks WHERE snapshot_id=:s AND block_type=:b"),
            {"s": snapshot_id, "b": block_type},
        )
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Blok snapshot tidak ditemukan.")
    return dict(row)
