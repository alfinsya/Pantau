"""Explicit project grants within an existing workspace; workspace owners retain recovery access."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import Connection, text

from pantau.accounts import audit
from pantau.auth import connection, require_owner, workspace_access
from pantau.errors import ApiError
from pantau.projects import find_project
from pantau.schemas import Input

router = APIRouter(prefix="/v1/projects/{project_id}")


class Grant(Input):
    subject: UUID
    role: Literal["analyst", "viewer"]


class ProjectAccess(Input):
    expected_version: int = Field(ge=0)
    restricted: bool
    members: list[Grant] = Field(default_factory=list, max_length=200)


@router.get("/access")
def get_access(project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    p = find_project(conn, project_id)
    access = workspace_access(request, conn, p["workspace_id"])
    row = (
        conn.execute(
            text("SELECT restricted,version FROM project_acl WHERE project_id=:p"), {"p": project_id}
        )
        .mappings()
        .first()
    )
    members = [
        dict(row)
        for row in conn.execute(
            text(
                "SELECT m.subject,m.role,d.display_name FROM project_members m JOIN "
                "dev_identities d ON d.subject=m.subject WHERE m.project_id=:p ORDER BY "
                "d.display_name,m.subject"
            ),
            {"p": project_id},
        ).mappings()
    ]
    return {
        "restricted": row["restricted"] if row else False,
        "version": row["version"] if row else 0,
        "members": members,
        "can_manage": access.role == "owner",
        "effective_role": access.role,
        "owner_recovery_access": True,
    }


@router.put("/access")
def update_access(
    project_id: UUID,
    body: ProjectAccess,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    p = find_project(conn, project_id)
    require_owner(workspace_access(request, conn, p["workspace_id"]), lock=True)
    if len({member.subject for member in body.members}) != len(body.members):
        raise ApiError(422, "DUPLICATE_MEMBER", "Anggota proyek tidak boleh duplikat.")
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:p,0))"),
        {"p": "project-access:" + str(project_id)},
    )
    version = (
        conn.execute(
            text("SELECT version FROM project_acl WHERE project_id=:p"), {"p": project_id}
        ).scalar_one_or_none()
        or 0
    )
    if version != body.expected_version:
        raise ApiError(409, "VERSION_CONFLICT", "Izin proyek berubah; muat ulang sebelum menyimpan.")
    for member in body.members:
        if not conn.execute(
            text(
                "SELECT 1 FROM memberships m JOIN dev_identities d ON d.subject=m.subject "
                "LEFT JOIN accounts a ON a.subject=m.subject WHERE m.workspace_id=:w AND "
                "m.subject=:s AND d.active AND coalesce(a.active,true)"
            ),
            {"w": p["workspace_id"], "s": member.subject},
        ).first():
            raise ApiError(
                422,
                "WORKSPACE_MEMBER_REQUIRED",
                "Anggota proyek harus merupakan anggota workspace yang aktif.",
            )
    conn.execute(
        text(
            "INSERT INTO project_acl(project_id,workspace_id,restricted,version) "
            "VALUES(:p,:w,:r,1) ON CONFLICT(project_id) DO UPDATE SET "
            "restricted=:r,version=project_acl.version+1,updated_at=now()"
        ),
        {"p": project_id, "w": p["workspace_id"], "r": body.restricted},
    )
    conn.execute(text("DELETE FROM project_members WHERE project_id=:p"), {"p": project_id})
    for member in body.members:
        conn.execute(
            text("INSERT INTO project_members(project_id,workspace_id,subject,role) VALUES(:p,:w,:s,:r)"),
            {"p": project_id, "w": p["workspace_id"], "s": member.subject, "r": member.role},
        )
    audit(
        conn,
        request.state.identity["subject"],
        "project_access_updated",
        {"project_id": str(project_id), "restricted": body.restricted, "member_count": len(body.members)},
    )
    return get_access(project_id, request, conn)
