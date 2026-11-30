"""Workspace-scoped reusable resource records with optimistic versioning."""

import json
from uuid import uuid4

from sqlalchemy import text

from pantau.accounts import audit
from pantau.datasets_v2 import scope
from pantau.errors import ApiError


def resource(conn, project_id, rid, kind=None):
    row = (
        conn.execute(
            text("SELECT * FROM project_resources WHERE id=:id AND project_id=:p AND archived_at IS NULL"),
            {"id": rid, "p": project_id},
        )
        .mappings()
        .first()
    )
    if not row or (kind and row["kind"] != kind):
        raise ApiError(404, "NOT_FOUND", "Resource tidak ditemukan pada proyek ini.")
    return dict(row)


def create_resource(conn, request, project_id, kind, name, configuration):
    p = scope(conn, request, project_id, True)
    rid = uuid4()
    conn.execute(
        text("""INSERT INTO project_resources(id,workspace_id,project_id,kind,name,configuration,created_by)
        VALUES(:id,:w,:p,:k,:n,CAST(:c AS jsonb),:s)"""),
        {
            "id": rid,
            "w": p["workspace_id"],
            "p": project_id,
            "k": kind,
            "n": name,
            "c": json.dumps(configuration),
            "s": request.state.identity["subject"],
        },
    )
    audit(
        conn,
        request.state.identity["subject"],
        kind + "_created",
        {"resource_id": str(rid), "project_id": str(project_id)},
    )
    return rid


def save_resource(conn, request, project_id, rid, version, configuration, name=None):
    scope(conn, request, project_id, True)
    if not conn.execute(
        text("""UPDATE project_resources SET configuration=CAST(:c AS jsonb),name=coalesce(:n,name),
        version=version+1,updated_at=now() WHERE id=:id AND project_id=:p
        AND version=:v AND archived_at IS NULL RETURNING id"""),
        {"id": rid, "p": project_id, "v": version, "c": json.dumps(configuration), "n": name},
    ).first():
        raise ApiError(409, "VERSION_CONFLICT", "Resource berubah; muat ulang sebelum menyimpan.")


def queue_job(conn, request, project_id, rid, kind, configuration):
    p = scope(conn, request, project_id, True)
    resource(conn, project_id, rid)
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:v,0))"), {"v": "operation:" + str(project_id)}
    )
    if (
        conn.execute(
            text(
                (
                    "SELECT count(*) FROM operation_jobs WHERE project_id=:p AND status IN "
                    "('queued','running','retrying')"
                )
            ),
            {"p": project_id},
        ).scalar_one()
        >= 5
    ):
        raise ApiError(429, "QUEUE_FULL", "Maksimal lima pekerjaan aktif per proyek.")
    if conn.execute(
        text(
            "SELECT 1 FROM operation_jobs WHERE resource_id=:id AND status IN "
            "('queued','running','retrying') LIMIT 1"
        ),
        {"id": rid},
    ).first():
        raise ApiError(409, "WORKFLOW_ALREADY_QUEUED", "Workflow ini masih mempunyai pekerjaan aktif.")
    jid = uuid4()
    conn.execute(
        text("""INSERT INTO operation_jobs(id,workspace_id,project_id,resource_id,kind,status,configuration)
        VALUES(:id,:w,:p,:r,:k,'queued',CAST(:c AS jsonb))"""),
        {
            "id": jid,
            "w": p["workspace_id"],
            "p": project_id,
            "r": rid,
            "k": kind,
            "c": json.dumps(configuration),
        },
    )
    return {"id": jid, "status": "queued"}
