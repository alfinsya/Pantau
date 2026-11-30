"""Versioned analytical datasets, bounded preview and database aggregates."""

import csv
import hashlib
import io
import json
import zipfile
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from pydantic import Field
from sqlalchemy import Connection, text

from pantau.auth import connection, require_writer, workspace_access
from pantau.errors import ApiError
from pantau.projects import find_project
from pantau.schemas import Input

router = APIRouter(prefix="/v1/projects/{project_id}")
NUMBER_PATTERN = r"^[+-]?[0-9]{1,40}([.][0-9]{1,20})?([eE][+-]?[0-9]{1,2})?$"


def scope(conn, request, project_id, write=False):
    p = find_project(conn, project_id)
    access = workspace_access(request, conn, p["workspace_id"])
    if write:
        require_writer(access)
    return p


def dataset(conn, request, project_id, dataset_id):
    p = scope(conn, request, project_id)
    d = (
        conn.execute(
            text("SELECT * FROM analytical_datasets WHERE id=:id AND project_id=:p AND archived_at IS NULL"),
            {"id": dataset_id, "p": project_id},
        )
        .mappings()
        .first()
    )
    if not d:
        raise ApiError(404, "NOT_FOUND", "Dataset tidak ditemukan pada proyek ini.")
    return p, d


def revision(conn, dataset_id, revision_id=None):
    row = (
        conn.execute(
            text(
                (
                    "SELECT * FROM analytical_revisions WHERE dataset_id=:d AND (CAST(:r AS uuid"
                    ") IS NULL OR id=:r) ORDER BY version DESC LIMIT 1"
                )
            ),
            {"d": dataset_id, "r": revision_id},
        )
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Revisi dataset tidak ditemukan.")
    return row


def write_revision(conn, d, rows, transformation=None):
    if len(rows) > 50000 or not rows:
        raise ApiError(422, "ROW_LIMIT", "Dataset wajib berisi 1–50.000 baris.")
    columns = sorted({k for row in rows for k in row})
    if len(columns) > 100:
        raise ApiError(422, "COLUMN_LIMIT", "Dataset dibatasi 100 kolom.")
    for row in rows:
        if row.get("published_at"):
            try:
                timestamp = datetime.fromisoformat(str(row["published_at"]).replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    raise ValueError
            except ValueError:
                raise ApiError(
                    422, "AMBIGUOUS_TIMESTAMP", "published_at harus ISO 8601 dengan offset."
                ) from None
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:d,0))"), {"d": str(d["id"])})
    version = conn.execute(
        text("SELECT coalesce(max(version),0)+1 FROM analytical_revisions WHERE dataset_id=:d"),
        {"d": d["id"]},
    ).scalar_one()
    try:
        encoded = [json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False) for row in rows]
    except (ValueError, TypeError):
        raise ApiError(
            422, "INVALID_VALUE", "Dataset mengandung nilai yang tidak dapat disimpan sebagai JSON valid."
        ) from None
    if sum(len(value.encode("utf-8")) for value in encoded) > 32 * 1024 * 1024:
        raise ApiError(
            413,
            "DATASET_BYTE_LIMIT",
            "Revisi dibatasi 32 MB JSON; perkecil atau bagi dataset sebelum diproses.",
        )
    rid = uuid4()
    conn.execute(
        text("""INSERT INTO 
analytical_revisions(id,dataset_id,workspace_id,project_id,version,columns,row_count,checksum,transformation)
        VALUES(:id,:d,:w,:p,:v,CAST(:cols AS jsonb),:n,:h,CAST(:t AS jsonb))"""),
        {
            "id": rid,
            "d": d["id"],
            "w": d["workspace_id"],
            "p": d["project_id"],
            "v": version,
            "cols": json.dumps(columns),
            "n": len(rows),
            "h": hashlib.sha256("\n".join(encoded).encode()).hexdigest(),
            "t": json.dumps(transformation or {}),
        },
    )
    conn.execute(
        text(
            (
                "INSERT INTO analytical_records(revision_id,workspace_id,project_id,row_numb"
                "er,data) VALUES(:r,:w,:p,:i,CAST(:data AS jsonb))"
            )
        ),
        [
            {"r": rid, "w": d["workspace_id"], "p": d["project_id"], "i": i + 1, "data": value}
            for i, value in enumerate(encoded)
        ],
    )
    return {"revision_id": rid, "version": version, "row_count": len(rows)}


@router.get("/datasets")
def datasets(project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    scope(conn, request, project_id)
    return [
        dict(r)
        for r in conn.execute(
            text("""SELECT d.*,r.id AS revision_id,r.version,r.row_count,r.columns,r.checksum
        FROM analytical_datasets d LEFT JOIN LATERAL (SELECT * FROM analytical_revisions WHERE 
dataset_id=d.id ORDER BY version DESC LIMIT 1) r ON true
        WHERE d.project_id=:p AND d.archived_at IS NULL ORDER BY d.created_at DESC LIMIT 100"""),
            {"p": project_id},
        ).mappings()
    ]


@router.post("/datasets/import", status_code=201)
async def import_dataset(
    project_id: UUID,
    request: Request,
    file: UploadFile = File(...),
    conn: Connection = Depends(connection, scope="function"),
):
    p = scope(conn, request, project_id, True)
    payload = await file.read(2 * 1024 * 1024 + 1)
    if len(payload) > 2 * 1024 * 1024:
        raise ApiError(413, "FILE_TOO_LARGE", "Impor analitik dibatasi 2 MB.")
    name = (file.filename or "dataset")[:100]
    try:
        if name.lower().endswith(".xlsx"):
            from openpyxl import load_workbook

            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                if (
                    len(archive.infolist()) > 1000
                    or sum(x.file_size for x in archive.infolist()) > 30_000_000
                ):
                    raise ValueError
            book = load_workbook(io.BytesIO(payload), read_only=True, data_only=False, keep_links=False)
            try:
                sheet = book.active
                if sheet.max_row and sheet.max_row > 50001:
                    raise ValueError
                if sheet.max_column and sheet.max_column > 100:
                    raise ValueError
                values = sheet.iter_rows(values_only=True)
                fields = list(next(values))
                if (
                    not fields
                    or any(not isinstance(k, str) or not k for k in fields)
                    or len(set(fields)) != len(fields)
                ):
                    raise ValueError
                rows = []
                for i, cells in enumerate(values):
                    if i >= 50000:
                        raise ValueError
                    rows.append(
                        {
                            k: (v.isoformat() if isinstance(v, datetime) else v)
                            for k, v in zip(fields, cells, strict=True)
                        }
                    )
                source = "json"  # Stored typed records; original file format retained in provenance.
            finally:
                book.close()
        elif name.lower().endswith(".json"):
            value = payload.decode("utf-8-sig")
            rows = json.loads(value)
            source = "json"
        elif name.lower().endswith(".csv"):
            value = payload.decode("utf-8-sig")
            parsed = csv.DictReader(io.StringIO(value))
            if not parsed.fieldnames or len(set(parsed.fieldnames)) != len(parsed.fieldnames):
                raise ValueError
            rows = list(parsed)
            source = "csv"
            for row in rows:
                for v in row.values():
                    if v is None:
                        raise ValueError
        else:
            raise ValueError
        if (
            not isinstance(rows, list)
            or not rows
            or not all(
                isinstance(r, dict) and all(isinstance(k, str) and 1 <= len(k) <= 100 for k in r)
                for r in rows
            )
        ):
            raise ValueError
        # Missing provenance is never inferred as synthetic or as licensed external data.
        if any(r.get("is_synthetic") not in (None, False) for r in rows):
            raise ApiError(
                422,
                "SYNTHETIC_USE_SEED",
                "Dataset sintetis harus memakai perintah seed dengan provenance eksplisit.",
            )
    except (ValueError, UnicodeError, TypeError, csv.Error, zipfile.BadZipFile, KeyError, StopIteration):
        raise ApiError(
            422,
            "INVALID_DATASET",
            "Gunakan CSV/JSON UTF-8 atau XLSX satu sheet dengan header unik, maksimal 50.000 "
            "baris/100 kolom.",
        ) from None
    d = {"id": uuid4(), "workspace_id": p["workspace_id"], "project_id": project_id}
    conn.execute(
        text(
            (
                "INSERT INTO analytical_datasets(id,workspace_id,project_id,name,source_type"
                ",is_synthetic,provenance) VALUES(:id,:workspace_id,:project_id,:n,:s,false,"
                "CAST(:prov AS jsonb))"
            )
        ),
        {
            **d,
            "n": name,
            "s": source,
            "prov": json.dumps(
                {
                    "source": "user_upload",
                    "format": name.rsplit(".", 1)[-1].lower(),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "uploaded_by": str(request.state.identity["subject"]),
                }
            ),
        },
    )
    result = write_revision(conn, d, rows)
    from pantau.accounts import audit

    audit(
        conn,
        request.state.identity["subject"],
        "dataset_imported",
        {
            "dataset_id": str(d["id"]),
            "revision_id": str(result["revision_id"]),
            "source_type": source,
            "row_count": len(rows),
        },
    )
    return {"dataset_id": d["id"], **result}


@router.get("/datasets/{dataset_id}/revisions")
def revisions(
    project_id: UUID,
    dataset_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    dataset(conn, request, project_id, dataset_id)
    return [
        dict(r)
        for r in conn.execute(
            text("SELECT * FROM analytical_revisions WHERE dataset_id=:d ORDER BY version DESC LIMIT 100"),
            {"d": dataset_id},
        ).mappings()
    ]


@router.get("/datasets/{dataset_id}/revisions/{revision_id}")
def revision_metadata(
    project_id: UUID,
    dataset_id: UUID,
    revision_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    dataset(conn, request, project_id, dataset_id)
    return dict(revision(conn, dataset_id, revision_id))


@router.get("/datasets/{dataset_id}/records")
def records(
    project_id: UUID,
    dataset_id: UUID,
    request: Request,
    revision_id: UUID | None = None,
    page: int = Query(1, ge=1, le=50000),
    limit: int = Query(50, ge=1, le=100),
    search: str = Query("", max_length=200),
    sort: str | None = Query(None, max_length=100),
    descending: bool = False,
    sort_type: str = "text",
    filter_column: str | None = Query(None, max_length=100),
    filter_value: str | None = Query(None, max_length=500),
    conn: Connection = Depends(connection, scope="function"),
):
    dataset(conn, request, project_id, dataset_id)
    r = revision(conn, dataset_id, revision_id)
    if (sort and sort not in r["columns"]) or (filter_column and filter_column not in r["columns"]):
        raise ApiError(422, "INVALID_COLUMN", "Kolom tidak tersedia pada revisi ini.")
    if sort_type not in {"text", "numeric", "datetime"}:
        raise ApiError(422, "INVALID_SORT_TYPE", "Pilih pengurutan text, numeric atau datetime.")
    params = {
        "r": r["id"],
        "q": search,
        "limit": limit,
        "offset": (page - 1) * limit,
        "sort": sort,
        "fc": filter_column,
        "fv": filter_value,
        "number": NUMBER_PATTERN,
    }
    where = (
        "revision_id=:r AND (:q='' OR strpos(lower(data::text),lower(:q))>0) AND (CAST(:fc AS "
        "text) IS NULL OR data->>:fc=:fv OR (:fc='sentiment' AND :fv='unknown' AND "
        "coalesce(data->>'sentiment','') NOT IN ('positive','negative','neutral')))"
    )
    expression = {
        "text": "data->>:sort",
        "numeric": "CASE WHEN data->>:sort ~ :number THEN (data->>:sort)::numeric END",
        "datetime": "CASE WHEN pg_input_is_valid(data->>:sort,'timestamptz') THEN "
        "(data->>:sort)::timestamptz END",
    }[sort_type]
    order = (
        "row_number"
        if not sort
        else expression + " " + ("DESC" if descending else "ASC") + " NULLS LAST,row_number"
    )
    total = conn.execute(text("SELECT count(*) FROM analytical_records WHERE " + where), params).scalar_one()
    items = [
        dict(row)
        for row in conn.execute(
            text(
                "SELECT row_number,data FROM analytical_records WHERE "
                + where
                + " ORDER BY "
                + order
                + " LIMIT :limit OFFSET :offset"
            ),
            params,
        ).mappings()
    ]
    return {"revision_id": r["id"], "columns": r["columns"], "total": total, "page": page, "items": items}


@router.get("/datasets/{dataset_id}/analytics")
def analytics(
    project_id: UUID,
    dataset_id: UUID,
    request: Request,
    revision_id: UUID | None = None,
    platform: str | None = Query(None, max_length=100),
    sentiment: str | None = Query(None, max_length=20),
    conn: Connection = Depends(connection, scope="function"),
    date_from: str | None = None,
    date_to: str | None = None,
):
    p, d = dataset(conn, request, project_id, dataset_id)
    r = revision(conn, dataset_id, revision_id)
    if sentiment not in {None, "positive", "negative", "neutral", "unknown"}:
        raise ApiError(422, "INVALID_SENTIMENT", "Filter sentimen tidak didukung.")
    from pantau.record_filters import date_bounds

    start, end = date_bounds(r["columns"], p["timezone"], date_from, date_to)
    args = {
        "r": r["id"],
        "platform": platform,
        "sentiment": sentiment,
        "zone": p["timezone"],
        "number": NUMBER_PATTERN,
        "date_start": start,
        "date_end": end,
    }
    where = (
        "revision_id=:r AND (CAST(:platform AS text) IS NULL OR data->>'platform'=:p"
        "latform) AND (CAST(:sentiment AS text) IS NULL OR data->>'sentiment'=:sentiment "
        "OR (:sentiment='unknown' AND coalesce(data->>'sentiment','') NOT IN "
        "('positive','negative','neutral')))"
    )
    stamp = (
        "CASE WHEN pg_input_is_valid(data->>'published_at','timestamptz') THEN "
        "(data->>'published_at')::timestamptz END"
    )
    if start or end:
        where += (
            f" AND (CAST(:date_start AS timestamptz) IS NULL OR ({stamp})>=:date_start)"
            f" AND (CAST(:date_end AS timestamptz) IS NULL OR ({stamp})<:date_end)"
        )
    counts = dict(
        conn.execute(
            text(
                """SELECT count(*) AS total,
                count(*) FILTER(WHERE data->>'sentiment'='positive') AS positive,
                count(*) FILTER(WHERE data->>'sentiment'='negative') AS negative,
                count(*) FILTER(WHERE data->>'sentiment'='neutral') AS neutral,
                sum(CASE WHEN data->>'engagement' ~ :number
                    THEN (data->>'engagement')::numeric ELSE NULL END) AS engagement
                FROM analytical_records WHERE """
                + where
            ),
            args,
        )
        .mappings()
        .one()
    )
    counts["unknown"] = counts["total"] - sum(counts[k] for k in ("positive", "negative", "neutral"))
    denom = sum(counts[k] for k in ("positive", "negative", "neutral"))
    counts["net_sentiment_score"] = (counts["positive"] - counts["negative"]) / denom * 100 if denom else None
    groups = {}
    for field in ("platform", "topic", "entity", "sentiment"):
        if field not in r["columns"]:
            continue
        groups[field] = [
            dict(row)
            for row in conn.execute(
                text(
                    f"SELECT data->>'{field}' AS name,count(*) AS value FROM analytical_records "
                    f"WHERE {where} GROUP BY data->>'{field}' ORDER BY value DESC LIMIT 30"
                ),
                args,
            ).mappings()
        ]
    trend = []
    if "published_at" in r["columns"]:
        trend = [
            dict(row)
            for row in conn.execute(
                text(
                    (
                        f"SELECT to_char(({stamp}) AT TIME ZONE :zone,'YYY"
                        "Y-MM-DD') AS date,count(*) AS total,count(*) FILTER(WHERE data->>'sentiment"
                        "'='positive') AS positive,count(*) FILTER(WHERE data->>'sentiment'='negativ"
                        "e') AS negative,count(*) FILTER(WHERE data->>'sentiment'='neutral') AS neut"
                        "ral FROM analytical_records WHERE "
                    )
                    + where
                    + f" AND ({stamp}) IS NOT NULL GROUP BY 1 ORDER BY 1 DESC LIMIT 1001"
                ),
                args,
            ).mappings()
        ]
    trend_truncated = len(trend) > 1000
    trend = sorted(trend[:1000], key=lambda item: item["date"])
    comparison = None
    if trend:
        first, last = (
            datetime.fromisoformat(trend[0]["date"]).date(),
            datetime.fromisoformat(trend[-1]["date"]).date(),
        )
        if (last - first).days >= 13:
            current_from, previous_from = last - timedelta(days=6), last - timedelta(days=13)
            current = sum(
                item["total"] for item in trend if datetime.fromisoformat(item["date"]).date() >= current_from
            )
            previous = sum(
                item["total"]
                for item in trend
                if previous_from <= datetime.fromisoformat(item["date"]).date() < current_from
            )
            comparison = {
                "current_from": current_from.isoformat(),
                "current_to": last.isoformat(),
                "previous_from": previous_from.isoformat(),
                "previous_to": (current_from - timedelta(days=1)).isoformat(),
                "current_count": current,
                "previous_count": previous,
                "growth_percent": (current - previous) / previous * 100 if previous else None,
                "basis": "two_equal_seven_day_windows_anchored_to_latest_observed_date",
                "limitation": "Hari tanpa record dihitung nol volume tercatat; kelengkapan sumber tidak "
                "diasumsikan.",
            }
    return {
        "dataset_id": dataset_id,
        "revision_id": r["id"],
        "checksum": r["checksum"],
        "is_synthetic": d["is_synthetic"],
        "timezone": p["timezone"],
        "counts": counts,
        "groups": groups,
        "trend": trend,
        "trend_truncated": trend_truncated,
        "period_comparison": comparison,
        "label_basis": "dataset_record_not_automatic_inference",
        "analysis_period": {
            "date_from": date_from,
            "date_to": date_to,
            "timezone": p["timezone"],
            "end_semantics": "exclusive_next_local_midnight",
        },
    }


@router.get("/datasets/{dataset_id}/statistics")
def statistics(
    project_id: UUID,
    dataset_id: UUID,
    request: Request,
    column: str = Query(max_length=100),
    revision_id: UUID | None = None,
    conn: Connection = Depends(connection, scope="function"),
):
    dataset(conn, request, project_id, dataset_id)
    r = revision(conn, dataset_id, revision_id)
    if column not in r["columns"]:
        raise ApiError(422, "INVALID_COLUMN", "Kolom tidak tersedia pada revisi ini.")
    args = {"r": r["id"], "c": column, "number": NUMBER_PATTERN}
    result = dict(
        conn.execute(
            text("""WITH values AS (SELECT data->:c AS value FROM analytical_records WHERE revision_id=:r),
        numeric AS (SELECT (value#>>'{}')::numeric AS x FROM values WHERE (value#>>'{}') ~ :number)
        SELECT count(*) AS numeric_count,avg(x) AS mean,min(x) AS minimum,max(x) AS 
maximum,stddev_samp(x) AS standard_deviation,
        percentile_cont(0.5) WITHIN GROUP(ORDER BY x) AS median,
        percentile_cont(0.25) WITHIN GROUP(ORDER BY x) AS q1,percentile_cont(0.75) WITHIN 
GROUP(ORDER BY x) AS q3 FROM numeric"""),
            args,
        )
        .mappings()
        .one()
    )
    result["missing_count"] = conn.execute(
        text(
            (
                "SELECT count(*) FROM analytical_records WHERE revision_id=:r AND (NOT data "
                "? :c OR data->:c='null'::jsonb OR data->>:c='')"
            )
        ),
        args,
    ).scalar_one()
    return {"revision_id": r["id"], "column": column, "row_count": r["row_count"], **result}


class Transform(Input):
    revision_id: UUID
    operation: str
    column: str | None = Field(None, max_length=100)
    value: str | None = Field(None, max_length=100)


@router.post("/datasets/{dataset_id}/transform", status_code=201)
def transform(
    project_id: UUID,
    dataset_id: UUID,
    body: Transform,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    p, d = dataset(conn, request, project_id, dataset_id)
    require_writer(workspace_access(request, conn, p["workspace_id"]))
    r = revision(conn, dataset_id, body.revision_id)
    if body.operation not in {"remove_duplicates", "drop_missing", "rename_column"}:
        raise ApiError(
            422, "INVALID_TRANSFORM", "Operasi didukung: remove_duplicates, drop_missing, rename_column."
        )
    rows = list(
        conn.execute(
            text("SELECT data FROM analytical_records WHERE revision_id=:r ORDER BY row_number"),
            {"r": r["id"]},
        ).scalars()
    )
    if body.operation == "remove_duplicates":
        seen = set()
        filtered = []
        for row in rows:
            key = json.dumps(row, sort_keys=True)
            if key not in seen:
                seen.add(key)
                filtered.append(row)
        rows = filtered
    else:
        if body.column not in r["columns"]:
            raise ApiError(422, "INVALID_COLUMN", "Kolom tidak ditemukan.")
        if body.operation == "drop_missing":
            rows = [row for row in rows if row.get(body.column) not in (None, "")]
        else:
            if (
                not body.value
                or body.value in r["columns"]
                or body.column
                in {
                    "is_synthetic",
                    "source_type",
                    "generation_timestamp",
                    "seed_version",
                    "provenance",
                    "published_at",
                }
            ):
                raise ApiError(422, "INVALID_RENAME", "Nama kolom konflik atau kolom provenance dilindungi.")
            rows = [{(body.value if k == body.column else k): v for k, v in row.items()} for row in rows]
    return write_revision(
        conn,
        d,
        rows,
        {
            "parent_revision": str(r["id"]),
            "operation": body.operation,
            "column": body.column,
            "value": body.value,
        },
    )
