"""M08 report API draft; not yet mounted pending isolated migration verification."""

import csv
import hashlib
import io
import json
import re
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import Field, ValidationError
from sqlalchemy import Connection, text

from pantau.auth import connection, require_writer, workspace_access
from pantau.errors import ApiError
from pantau.pdf_reports import render_report_pdf
from pantau.projects import find_project
from pantau.schemas import Input
from pantau.snapshots import BlockEnvelope, get_snapshot


def require_report_schema(conn: Connection = Depends(connection, scope="function")):
    if conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() not in {
        "0007_session_revocations",
        "0008_v2_foundation",
        "0009_v2_workflows",
        "0010_scheduled_training",
        "0011_project_access",
        "0012_scheduled_insights",
    }:
        raise ApiError(503, "REPORTS_NOT_READY", "Laporan belum diaktifkan pada database ini.", True)


router = APIRouter(prefix="/v1", dependencies=[Depends(require_report_schema)])
ReportBlock = Literal["overview", "trend", "sentiment", "sources", "mentions", "coverage"]


class ReportBody(Input):
    title: str = Field(min_length=1, max_length=100)
    snapshot_id: UUID
    blocks: list[ReportBlock] = Field(max_length=6)


class ReportUpdate(ReportBody):
    expected_revision: int = Field(ge=1, strict=True)


def validate_content(conn, request, project, body):
    title = body.title.strip()
    if not title or len(set(body.blocks)) != len(body.blocks):
        raise ApiError(422, "INVALID_REPORT", "Judul harus diisi dan blok harus unik.")
    snap = get_snapshot(conn, request, body.snapshot_id)
    if snap["project_id"] != project["id"]:
        raise ApiError(404, "NOT_FOUND", "Snapshot tidak ditemukan pada proyek ini.")
    if snap["build_status"] == "building":
        raise ApiError(409, "SNAPSHOT_BUILDING", "Tunggu snapshot selesai sebelum menyimpan laporan.")
    available = set(
        conn.execute(
            text("SELECT block_type FROM snapshot_blocks WHERE snapshot_id=:id"), {"id": body.snapshot_id}
        ).scalars()
    )
    if any(block not in available for block in body.blocks if block not in {"mentions", "coverage"}):
        raise ApiError(
            409, "BLOCK_NOT_REQUESTED", "Blok belum dihitung pada snapshot ini; buat snapshot baru."
        )
    return title


def report_access(conn, request, report_id, write=False):
    row = conn.execute(text("SELECT * FROM reports WHERE id=:id"), {"id": report_id}).mappings().first()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Laporan tidak ditemukan.")
    access = workspace_access(request, conn, row["workspace_id"])
    if write:
        require_writer(access)
    return dict(row)


def representation(conn, report_id, revision=None):
    row = (
        conn.execute(
            text("""SELECT r.id,r.workspace_id,r.project_id,r.current_revision,r.created_at,r.updated_at,
        v.revision,v.title,v.snapshot_id,v.blocks,v.actor,v.created_at AS revision_created_at
        FROM reports r JOIN report_revisions v ON v.report_id=r.id
        AND v.revision=coalesce(:revision,r.current_revision) WHERE r.id=:id"""),
            {"id": report_id, "revision": revision},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Revisi laporan tidak ditemukan.")
    return dict(row)


def operation(conn, request, project, name, body, report_id=None):
    key = request.headers.get("Idempotency-Key", "")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", key):
        raise ApiError(422, "INVALID_IDEMPOTENCY_KEY", "Idempotency-Key wajib 8–128 karakter aman.")
    payload = {"project": str(project["id"]), "report": str(report_id), "body": body.model_dump(mode="json")}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    args = {"w": project["workspace_id"], "p": project["id"], "op": name, "key": key, "hash": digest}
    existing = (
        conn.execute(
            text("""SELECT project_id,payload_hash,report_id,revision FROM report_operations
        WHERE workspace_id=:w AND operation=:op AND idempotency_key=:key"""),
            args,
        )
        .mappings()
        .first()
    )
    if existing:
        if existing["project_id"] != project["id"] or existing["payload_hash"] != digest:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "Kunci sudah digunakan untuk permintaan berbeda.")
        report_access(conn, request, existing["report_id"])
        return args, representation(conn, existing["report_id"], existing["revision"])
    return args, None


def remember_operation(conn, args, report_id, revision):
    conn.execute(
        text("""INSERT INTO report_operations(workspace_id,project_id,operation,idempotency_key,
        payload_hash,report_id,revision) VALUES(:w,:p,:op,:key,:hash,:report,:revision)"""),
        {**args, "report": report_id, "revision": revision},
    )


@router.post("/projects/{project_id}/reports", status_code=201)
def create_report(
    project_id: UUID,
    body: ReportBody,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project = find_project(conn, project_id)
    require_writer(workspace_access(request, conn, project["workspace_id"]))
    operation_args, existing = operation(conn, request, project, "report_create", body)
    if existing:
        return existing
    title = validate_content(conn, request, project, body)
    args = {
        "id": uuid4(),
        "w": project["workspace_id"],
        "p": project_id,
        "title": title,
        "s": body.snapshot_id,
        "blocks": json.dumps(body.blocks),
        "actor": request.state.identity["subject"],
    }
    conn.execute(
        text("INSERT INTO reports(id,workspace_id,project_id,current_revision) VALUES(:id,:w,:p,1)"), args
    )
    conn.execute(
        text("""INSERT INTO report_revisions(workspace_id,project_id,report_id,revision,
        title,snapshot_id,blocks,actor)
        VALUES(:w,:p,:id,1,:title,:s,CAST(:blocks AS jsonb),:actor)"""),
        args,
    )
    remember_operation(conn, operation_args, args["id"], 1)
    return representation(conn, args["id"])


@router.put("/reports/{report_id}")
def update_report(
    report_id: UUID,
    body: ReportUpdate,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    report = report_access(conn, request, report_id, write=True)
    report = report_access(conn, request, report_id)
    project = find_project(conn, report["project_id"])
    operation_args, existing = operation(conn, request, project, "report_update", body, report_id)
    if existing:
        return existing
    if report["current_revision"] != body.expected_revision:
        raise ApiError(409, "REPORT_VERSION_CONFLICT", "Laporan telah berubah. Muat ulang sebelum menyimpan.")
    title = validate_content(conn, request, project, body)
    args = {
        "id": report_id,
        "w": report["workspace_id"],
        "p": report["project_id"],
        "v": body.expected_revision + 1,
        "title": title,
        "s": body.snapshot_id,
        "blocks": json.dumps(body.blocks),
        "actor": request.state.identity["subject"],
    }
    conn.execute(
        text("""INSERT INTO report_revisions(workspace_id,project_id,report_id,revision,
        title,snapshot_id,blocks,actor)
        VALUES(:w,:p,:id,:v,:title,:s,CAST(:blocks AS jsonb),:actor)"""),
        args,
    )
    conn.execute(text("UPDATE reports SET current_revision=:v,updated_at=now() WHERE id=:id"), args)
    remember_operation(conn, operation_args, report_id, args["v"])
    return representation(conn, report_id)


@router.get("/reports/{report_id}")
def get_report(
    report_id: UUID,
    request: Request,
    revision: int | None = None,
    conn: Connection = Depends(connection, scope="function"),
):
    report_access(conn, request, report_id)
    return representation(conn, report_id, revision)


@router.get("/projects/{project_id}/reports")
def list_reports(
    project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    project = find_project(conn, project_id)
    workspace_access(request, conn, project["workspace_id"])
    rows = (
        conn.execute(
            text("""SELECT r.id,r.current_revision,r.updated_at,v.title,v.snapshot_id
        FROM reports r JOIN report_revisions v ON v.report_id=r.id AND v.revision=r.current_revision
        WHERE r.project_id=:p ORDER BY r.updated_at DESC,r.id DESC LIMIT 100"""),
            {"p": project_id},
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


@router.get("/reports/{report_id}/revisions")
def report_history(
    report_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    report_access(conn, request, report_id)
    rows = (
        conn.execute(
            text("""SELECT revision,title,snapshot_id,blocks,actor,created_at FROM report_revisions
        WHERE report_id=:id ORDER BY revision DESC LIMIT 100"""),
            {"id": report_id},
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def csv_safe(value):
    text_value = "" if value is None else str(value)
    if text_value.lstrip().startswith(("=", "+", "-", "@")) or (text_value and ord(text_value[0]) < 32):
        return "'" + text_value
    return text_value


@router.get("/reports/{report_id}/export.csv")
def export_report_csv(
    report_id: UUID,
    request: Request,
    revision: int | None = None,
    conn: Connection = Depends(connection, scope="function"),
):
    return _export_report_csv(report_id, request, revision, conn, neutralize=True)


def _export_report_csv(report_id, request, revision, conn, *, neutralize):
    report_access(conn, request, report_id)
    report = representation(conn, report_id, revision)
    snapshot = get_snapshot(conn, request, report["snapshot_id"])
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")

    def row(kind, field, value):
        values = (kind, field, value)
        writer.writerow([csv_safe(item) for item in values] if neutralize else values)
        if output.tell() > 16_000_000:
            raise ApiError(413, "EXPORT_TOO_LARGE", "Laporan terlalu besar untuk ekspor lokal.")

    writer.writerow(["bagian", "kolom", "nilai"])
    for field, value in (
        ("judul", report["title"]),
        ("report_id", report_id),
        ("revisi_laporan", report["revision"]),
        ("snapshot_id", snapshot["id"]),
        ("dataset_revision_id", snapshot["dataset_revision_id"]),
        ("metric_version", snapshot["metric_version"]),
        ("timezone", snapshot["timezone"]),
        ("filter", json.dumps(snapshot["canonical_filters"], ensure_ascii=False, sort_keys=True)),
        ("as_of", snapshot["as_of"].isoformat()),
    ):
        row("provenance", field, value)
    for block in report["blocks"]:
        if block == "coverage":
            row("coverage", "sources", json.dumps(snapshot["source_coverage"], ensure_ascii=False))
        elif block == "mentions":
            count = conn.execute(
                text("SELECT count(*) FROM snapshot_mentions WHERE snapshot_id=:s"), {"s": snapshot["id"]}
            ).scalar_one()
            if count > 5000:
                raise ApiError(413, "EXPORT_TOO_LARGE", "Ekspor mention dibatasi 5000 baris.")
            mentions = conn.execute(
                text("""SELECT v.text,v.published_at,s.name,a.label,a.method
                FROM snapshot_mentions m JOIN mention_versions v ON v.id=m.mention_version_id
                JOIN source_connections s ON s.id=m.source_id
                JOIN sentiment_assessments a ON a.id=m.assessment_id
                WHERE m.snapshot_id=:s ORDER BY v.published_at DESC,m.mention_id DESC"""),
                {"s": snapshot["id"]},
            ).mappings()
            for index, mention in enumerate(mentions, 1):
                for field in ("text", "published_at", "name", "label", "method"):
                    row(f"mention_{index}", field, mention[field])
        else:
            result = (
                conn.execute(
                    text("SELECT * FROM snapshot_blocks WHERE snapshot_id=:s AND block_type=:b"),
                    {"s": snapshot["id"], "b": block},
                )
                .mappings()
                .first()
            )
            if result is None:
                raise ApiError(409, "BLOCK_NOT_REQUESTED", "Blok laporan tidak tersedia pada snapshot.")
            try:
                validated = BlockEnvelope.model_validate(dict(result)).model_dump(mode="json")
            except ValidationError:
                raise ApiError(409, "INVALID_BLOCK_DATA", "Data blok snapshot tidak valid.") from None
            row(block, "status", validated["status"])
            for field in ("data", "provenance", "warnings"):
                row(block, field, json.dumps(validated[field], ensure_ascii=False))
    encoded = output.getvalue().encode("utf-8")
    if len(encoded) > 16_000_000:
        raise ApiError(413, "EXPORT_TOO_LARGE", "Laporan terlalu besar untuk ekspor lokal.")
    return Response(
        content=b"\xef\xbb\xbf" + encoded,
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="pantau-report.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/reports/{report_id}/export.pdf")
def export_report_pdf(
    report_id: UUID,
    request: Request,
    revision: int | None = None,
    conn: Connection = Depends(connection, scope="function"),
):
    csv_response = _export_report_csv(report_id, request, revision, conn, neutralize=False)
    return Response(
        content=render_report_pdf(csv_response.body),
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="pantau-report.pdf"',
            "Cache-Control": "no-store",
        },
    )
