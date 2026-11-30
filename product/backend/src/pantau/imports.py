"""M03 public API: permission-gated CSV preview and transactional job enqueue."""

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Connection, text
from starlette.datastructures import UploadFile

from pantau.auth import connection, require_owner, require_writer, workspace_access
from pantau.csv_validation import COLUMNS, parse_csv
from pantau.errors import ApiError
from pantau.project_schemas import clean_name
from pantau.projects import find_project
from pantau.provenance import latest_revision, require_bootstrapped
from pantau.schemas import Input

router = APIRouter(prefix="/v1")


class SourceCreate(Input):
    name: str = Field(min_length=1, max_length=100)
    provider: str = Field(min_length=1, max_length=100)
    permission_note: str = Field(default="", max_length=1000)
    retention_note: str = Field(default="", max_length=1000)

    _names = field_validator("name", "provider")(clean_name)


class SourceOut(BaseModel):
    id: UUID
    workspace_id: UUID
    project_id: UUID
    name: str
    provider: str
    mode: str
    status: str
    permission_note: str
    retention_note: str
    created_at: datetime
    last_ingested_at: datetime | None


class BatchOut(BaseModel):
    id: UUID
    workspace_id: UUID
    project_id: UUID
    source_id: UUID
    job_id: UUID
    file_hash: str
    schema_version: str
    import_timezone: str | None
    total_rows: int
    status: str
    accepted_count: int
    duplicate_count: int
    rejected_count: int
    publication_id: UUID | None
    created_at: datetime
    completed_at: datetime | None


class IssueOut(BaseModel):
    row_number: int
    code: str
    field: str
    message: str


class PreviewOut(BaseModel):
    file_hash: str
    bytes: int
    columns: list[str]
    column_mapping: dict[str, str]
    total_rows: int
    valid_count: int
    duplicate_count: int
    rejected_count: int
    requires_timezone: bool
    preview: list[dict]
    issues: list[IssueOut]
    issues_total: int
    max_bytes: int
    max_rows: int


class Enqueued(BaseModel):
    batch_id: UUID
    job_id: UUID
    status: str


class JobOut(BaseModel):
    id: UUID
    project_id: UUID
    batch_id: UUID | None = None
    snapshot_id: UUID | None = None
    block_type: str | None = None
    kind: str = "csv_import"
    status: str
    progress: int
    attempts: int
    available_at: datetime
    lease_until: datetime | None
    error_code: str | None
    message: str
    waiting_for_worker: bool
    accepted_count: int | None
    duplicate_count: int | None
    rejected_count: int | None


def project_access(request, conn, project_id, write=False):
    project = find_project(conn, project_id)
    access = workspace_access(request, conn, project["workspace_id"])
    if write:
        require_writer(access)
    return project


def source_access(conn, project_id, source_id):
    source = (
        conn.execute(
            text("SELECT * FROM source_connections WHERE id=:s AND project_id=:p"),
            {"s": source_id, "p": project_id},
        )
        .mappings()
        .first()
    )
    if source is None:
        raise ApiError(404, "NOT_FOUND", "Sumber CSV tidak ditemukan pada proyek ini.")
    if source["status"] != "active":
        raise ApiError(422, "SOURCE_INACTIVE", "Sumber CSV tidak aktif.")
    return source


@router.get("/projects/{project_id}/sources", response_model=list[SourceOut])
def list_sources(
    project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    project_access(request, conn, project_id)
    return (
        conn.execute(
            text("SELECT * FROM source_connections WHERE project_id=:p ORDER BY created_at,id"),
            {"p": project_id},
        )
        .mappings()
        .all()
    )


@router.post("/projects/{project_id}/sources", response_model=SourceOut, status_code=201)
def create_source(
    project_id: UUID,
    body: SourceCreate,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project = project_access(request, conn, project_id)
    require_owner(workspace_access(request, conn, project["workspace_id"]), lock=True)
    return (
        conn.execute(
            text("""
        INSERT INTO source_connections(id,workspace_id,project_id,name,provider,
                                       permission_note,retention_note)
        VALUES(:id,:w,:p,:n,:provider,:permission,:retention) RETURNING *
    """),
            {
                "id": uuid4(),
                "w": project["workspace_id"],
                "p": project_id,
                "n": clean_name(body.name),
                "provider": clean_name(body.provider),
                "permission": body.permission_note,
                "retention": body.retention_note,
            },
        )
        .mappings()
        .one()
    )


class DataStatusOut(BaseModel):
    has_imported_data: bool
    last_import_at: datetime | None
    dataset_revision: int | None = None


@router.get("/projects/{project_id}/data-status", response_model=DataStatusOut)
def data_status(project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    project_access(request, conn, project_id)
    result = dict(
        conn.execute(
            text("""SELECT EXISTS(SELECT 1 FROM import_publications WHERE project_id=:p)
        AS has_imported_data, (SELECT max(completed_at) FROM import_batches
        WHERE project_id=:p AND status='succeeded') AS last_import_at"""),
            {"p": project_id},
        )
        .mappings()
        .one()
    )
    revision = latest_revision(conn, project_id)
    return {**result, "dataset_revision": revision["revision"] if revision else None}


async def upload(request: Request, conn, project_id):
    settings = request.app.state.settings
    try:
        async with request.form(max_files=1, max_fields=3, max_part_size=2048) as form:
            if set(form.keys()) - {"file", "source_id", "schema_version", "import_timezone"}:
                raise ApiError(422, "INVALID_FORM", "Gunakan field unggahan yang didokumentasikan.")
            if any(len(form.getlist(k)) != 1 for k in form):
                raise ApiError(422, "INVALID_FORM", "Field unggahan tidak boleh berulang.")
            file = form.get("file")
            if not isinstance(file, UploadFile):
                raise ApiError(422, "FILE_REQUIRED", "Pilih satu file CSV UTF-8.")
            try:
                source_id = UUID(str(form.get("source_id", "")))
            except ValueError:
                raise ApiError(422, "SOURCE_REQUIRED", "Pilih sumber CSV yang sah.") from None
            source_access(conn, project_id, source_id)
            if form.get("schema_version") != "1":
                raise ApiError(422, "INVALID_SCHEMA", "Versi schema yang didukung adalah 1.")
            zone = form.get("import_timezone") or None
            if zone is not None and not isinstance(zone, str):
                raise ApiError(422, "INVALID_TIMEZONE", "Timezone impor harus nama IANA.")
            data = await file.read(settings.import_max_bytes + 1)
            if len(data) > settings.import_max_bytes:
                raise ApiError(413, "FILE_TOO_LARGE", "Ukuran CSV melampaui batas unggahan lokal.")
    except ApiError:
        raise
    except Exception:
        raise ApiError(
            422, "INVALID_MULTIPART", "Format multipart CSV tidak sah atau field terlalu besar."
        ) from None
    parsed = parse_csv(data, zone, settings.import_max_rows)
    return source_id, zone, data, parsed


@router.post("/projects/{project_id}/imports/preview", response_model=PreviewOut)
async def preview(
    project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    project_access(request, conn, project_id, True)
    _, _, data, parsed = await upload(request, conn, project_id)
    return {
        "file_hash": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "columns": parsed.columns,
        "column_mapping": {c: c for c in parsed.columns if c in COLUMNS},
        "total_rows": parsed.total,
        "valid_count": len(parsed.rows),
        "duplicate_count": parsed.duplicates,
        "rejected_count": len(parsed.issues) - parsed.duplicates,
        "requires_timezone": any(i["code"] == "TIMEZONE_REQUIRED" for i in parsed.issues),
        "preview": parsed.preview,
        "issues": parsed.issues[:100],
        "issues_total": len(parsed.issues),
        "max_bytes": request.app.state.settings.import_max_bytes,
        "max_rows": request.app.state.settings.import_max_rows,
    }


@router.post("/projects/{project_id}/imports", response_model=Enqueued, status_code=202)
async def enqueue(
    project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    project = project_access(request, conn, project_id, True)
    require_bootstrapped(conn, project_id)
    key = request.headers.get("Idempotency-Key", "")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", key):
        raise ApiError(422, "INVALID_IDEMPOTENCY_KEY", "Idempotency-Key wajib 8–128 karakter aman.")
    source_id, zone, data, parsed = await upload(request, conn, project_id)
    if any(i["code"] == "TIMEZONE_REQUIRED" for i in parsed.issues):
        raise ApiError(
            422, "TIMEZONE_REQUIRED", "Pilih timezone impor lalu ulangi preview sebelum konfirmasi."
        )
    file_hash = hashlib.sha256(data).hexdigest()
    payload_hash = hashlib.sha256(
        json.dumps([str(project_id), str(source_id), "1", zone, file_hash]).encode()
    ).hexdigest()
    # require_writer holds the same workspace lock for idempotency and membership changes.
    existing = (
        conn.execute(
            text("""
        SELECT j.*, b.id AS batch_id FROM jobs j JOIN import_batches b ON b.job_id=j.id
        WHERE j.workspace_id=:w AND j.operation='csv_import_v1' AND j.idempotency_key=:key
    """),
            {"w": project["workspace_id"], "key": key},
        )
        .mappings()
        .first()
    )
    if existing:
        if existing["payload_hash"] != payload_hash:
            raise ApiError(
                409, "IDEMPOTENCY_CONFLICT", "Kunci ini sudah dipakai untuk payload impor berbeda."
            )
        return {"batch_id": existing["batch_id"], "job_id": existing["id"], "status": existing["status"]}
    job, batch = uuid4(), uuid4()
    args = {
        "j": job,
        "b": batch,
        "w": project["workspace_id"],
        "p": project_id,
        "s": source_id,
        "actor": request.state.identity["subject"],
        "key": key,
        "hash": payload_hash,
        "file_hash": file_hash,
        "zone": zone,
        "total": parsed.total,
        "data": data,
        "expires": datetime.now(timezone.utc)
        + timedelta(hours=request.app.state.settings.upload_retention_hours),
    }
    conn.execute(
        text("""INSERT INTO jobs(id,workspace_id,project_id,created_by,kind,idempotency_key,payload_hash)
        VALUES(:j,:w,:p,:actor,'csv_import',:key,:hash)"""),
        args,
    )
    conn.execute(
        text("""INSERT INTO import_batches(id,workspace_id,project_id,source_id,job_id,file_hash,
        schema_version,import_timezone,total_rows) VALUES(:b,:w,:p,:s,:j,:file_hash,'1',:zone,:total)"""),
        args,
    )
    conn.execute(
        text("""INSERT INTO import_payloads(workspace_id,project_id,batch_id,data,expires_at)
        VALUES(:w,:p,:b,:data,:expires)"""),
        args,
    )
    return {"batch_id": batch, "job_id": job, "status": "queued"}


@router.get("/projects/{project_id}/imports", response_model=list[BatchOut])
def history(
    project_id: UUID,
    request: Request,
    before: datetime | None = None,
    conn: Connection = Depends(connection, scope="function"),
):
    project_access(request, conn, project_id)
    return (
        conn.execute(
            text("""SELECT * FROM import_batches WHERE project_id=:p
        AND (CAST(:before AS timestamptz) IS NULL OR created_at<:before)
        ORDER BY created_at DESC,id LIMIT 50"""),
            {"p": project_id, "before": before},
        )
        .mappings()
        .all()
    )


@router.get("/projects/{project_id}/imports/{batch_id}", response_model=BatchOut)
def batch_detail(
    project_id: UUID,
    batch_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project_access(request, conn, project_id)
    row = (
        conn.execute(
            text("SELECT * FROM import_batches WHERE id=:b AND project_id=:p"),
            {"b": batch_id, "p": project_id},
        )
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Batch impor tidak ditemukan.")
    return row


@router.get("/projects/{project_id}/imports/{batch_id}/issues", response_model=list[IssueOut])
def row_issues(
    project_id: UUID,
    batch_id: UUID,
    request: Request,
    after_row: int = 1,
    conn: Connection = Depends(connection, scope="function"),
):
    batch_detail(project_id, batch_id, request, conn)
    return (
        conn.execute(
            text("""SELECT row_number,code,field,message FROM row_issues
        WHERE batch_id=:b AND row_number>:after ORDER BY row_number LIMIT 100"""),
            {"b": batch_id, "after": max(1, after_row)},
        )
        .mappings()
        .all()
    )


@router.get("/jobs/{job_id}", response_model=JobOut)
def job_status(job_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    job = (
        conn.execute(
            text("""SELECT j.*,b.id AS batch_id,b.accepted_count,b.duplicate_count,b.rejected_count,
               sb.snapshot_id,sb.block_type
        FROM jobs j LEFT JOIN import_batches b ON b.job_id=j.id
        LEFT JOIN snapshot_blocks sb ON sb.job_id=j.id WHERE j.id=:j"""),
            {"j": job_id},
        )
        .mappings()
        .first()
    )
    if not job:
        raise ApiError(404, "NOT_FOUND", "Pekerjaan tidak ditemukan.")
    workspace_access(request, conn, job["workspace_id"])
    waiting = (
        job["status"] in {"queued", "retrying", "running"}
        and (datetime.now(timezone.utc) - job["created_at"]).total_seconds() > 30
    )
    messages = {
        "queued": "Menunggu worker lokal.",
        "running": "Worker sedang memproses CSV.",
        "retrying": "Gangguan sementara; retry terjadwal, paling banyak tiga kali.",
        "succeeded": "Impor selesai. Periksa jumlah diterima, duplikat dan ditolak.",
        "failed": "Impor gagal. Periksa masalah baris/kode error; dataset tidak dipublikasikan.",
    }
    message = (
        messages[job["status"]]
        if job["kind"] == "csv_import"
        else "Status pemrosesan blok snapshot: " + job["status"]
    )
    return {**job, "waiting_for_worker": waiting, "message": message}
