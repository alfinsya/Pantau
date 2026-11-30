from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from pantau.auth import COOKIE, code_hash, connection, require_owner, sign_session, workspace_access
from pantau.database import assert_runtime_role, set_context
from pantau.errors import ApiError
from pantau.schemas import (
    Identity,
    Login,
    MemberCreate,
    MemberOut,
    MemberUpdate,
    WorkspaceCreate,
    WorkspaceOut,
)

router = APIRouter(prefix="/v1")


@router.post("/dev/session", response_model=Identity, summary="Masuk khusus pengembangan lokal")
def login(body: Login, request: Request, response: Response):
    if request.app.state.settings.app_env == "production":
        raise ApiError(404, "NOT_FOUND", "Endpoint tidak tersedia.")
    with request.app.state.engine.begin() as conn:
        assert_runtime_role(conn)
        identity = (
            conn.execute(
                text("""
            SELECT subject, display_name FROM dev_identities WHERE access_code_hash=:hash AND active
        """),
                {"hash": code_hash(body.access_code)},
            )
            .mappings()
            .first()
        )
        if not identity:
            raise ApiError(401, "ACCESS_CODE_INVALID", "Kode akses lokal tidak valid.")
    settings = request.app.state.settings
    response.set_cookie(
        COOKIE,
        sign_session(
            identity["subject"], settings.session_secret.get_secret_value(), settings.session_seconds
        ),
        max_age=settings.session_seconds,
        httponly=True,
        samesite="strict",
        secure=False,
        path="/",
    )
    return dict(identity)


@router.get("/session", response_model=Identity, summary="Profil pengembang yang sedang masuk")
def session(request: Request, conn: Connection = Depends(connection, scope="function")):
    return request.state.identity


@router.delete("/session", status_code=204, summary="Keluar dari sesi lokal")
def logout(request: Request, response: Response, conn: Connection = Depends(connection, scope="function")):
    from pantau.accounts import audit

    conn.execute(
        text("""INSERT INTO session_revocations(subject,token_hash,expires_at)
        VALUES(:subject,:hash,to_timestamp(:expires)) ON CONFLICT DO NOTHING"""),
        {
            "subject": request.state.identity["subject"],
            "hash": code_hash(request.cookies[COOKIE]),
            "expires": request.state.session_expires,
        },
    )
    conn.execute(
        text(
            (
                "UPDATE account_sessions SET revoked_at=now() WHERE subject=:s AND token_hash=:h "
                "AND revoked_at IS NULL"
            )
        ),
        {"s": request.state.identity["subject"], "h": code_hash(request.cookies[COOKIE])},
    )
    audit(conn, request.state.identity["subject"], "logout")
    response.delete_cookie(COOKIE, path="/", samesite="strict", httponly=True)


@router.get("/workspaces", response_model=list[WorkspaceOut], summary="Ruang kerja milik anggota")
def list_workspaces(request: Request, conn: Connection = Depends(connection, scope="function")):
    return (
        conn.execute(
            text("""
        SELECT w.id, w.name, w.created_at, m.role FROM workspaces w
        JOIN memberships m ON m.workspace_id=w.id
        WHERE m.subject=:subject ORDER BY w.created_at, w.id
    """),
            {"subject": request.state.identity["subject"]},
        )
        .mappings()
        .all()
    )


@router.post("/workspaces", response_model=WorkspaceOut, status_code=201, summary="Buat ruang kerja")
def create_workspace(
    body: WorkspaceCreate, request: Request, conn: Connection = Depends(connection, scope="function")
):
    workspace_id = uuid4()
    subject = request.state.identity["subject"]
    set_context(conn, subject, workspace_id, "owner")
    # No RETURNING: workspace SELECT policy requires the membership inserted immediately afterward.
    conn.execute(
        text("INSERT INTO workspaces (id,name) VALUES (:id,:name)"), {"id": workspace_id, "name": body.name}
    )
    conn.execute(
        text("INSERT INTO memberships (workspace_id,subject,role) VALUES (:w,:s,'owner')"),
        {"w": workspace_id, "s": subject},
    )
    return (
        conn.execute(
            text("SELECT id,name,created_at,'owner' AS role FROM workspaces WHERE id=:id"),
            {"id": workspace_id},
        )
        .mappings()
        .one()
    )


@router.get("/workspaces/{workspace_id}/members", response_model=list[MemberOut], summary="Daftar anggota")
def list_members(
    workspace_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    access = workspace_access(request, conn, workspace_id)
    require_owner(access)
    return (
        conn.execute(
            text("""
        SELECT m.subject,d.display_name,m.role FROM memberships m JOIN dev_identities d USING(subject)
        WHERE m.workspace_id=:workspace ORDER BY d.display_name,m.subject
    """),
            {"workspace": workspace_id},
        )
        .mappings()
        .all()
    )


@router.post(
    "/workspaces/{workspace_id}/members",
    response_model=MemberOut,
    status_code=201,
    summary="Tambahkan anggota yang identitas lokalnya sudah tersedia",
)
def add_member(
    workspace_id: UUID,
    body: MemberCreate,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    access = workspace_access(request, conn, workspace_id)
    require_owner(access, lock=True)
    identity = conn.execute(
        text("SELECT display_name FROM dev_identities WHERE subject=:s AND active"), {"s": body.subject}
    ).scalar_one_or_none()
    if identity is None:
        raise ApiError(422, "IDENTITY_UNAVAILABLE", "Identitas lokal belum tersedia atau tidak aktif.")
    try:
        with conn.begin_nested():
            conn.execute(
                text("INSERT INTO memberships (workspace_id,subject,role) VALUES (:w,:s,:r)"),
                {"w": workspace_id, "s": body.subject, "r": body.role},
            )
    except IntegrityError:
        raise ApiError(409, "MEMBERSHIP_EXISTS", "Identitas tersebut sudah menjadi anggota.") from None
    return {"subject": body.subject, "display_name": identity, "role": body.role}


@router.put(
    "/workspaces/{workspace_id}/members/{subject}", response_model=MemberOut, summary="Ubah peran anggota"
)
def update_member(
    workspace_id: UUID,
    subject: UUID,
    body: MemberUpdate,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    access = workspace_access(request, conn, workspace_id)
    require_owner(access, lock=True)
    current = (
        conn.execute(
            text("""
        SELECT m.role,d.display_name FROM memberships m JOIN dev_identities d USING(subject)
        WHERE workspace_id=:w AND subject=:s
    """),
            {"w": workspace_id, "s": subject},
        )
        .mappings()
        .first()
    )
    if not current:
        raise ApiError(404, "NOT_FOUND", "Anggota tidak ditemukan.")
    owners = conn.execute(
        text("SELECT count(*) FROM memberships WHERE workspace_id=:w AND role='owner'"), {"w": workspace_id}
    ).scalar_one()
    if current["role"] == "owner" and body.role != "owner" and owners <= 1:
        raise ApiError(409, "LAST_OWNER", "Ruang kerja harus tetap memiliki minimal satu pemilik.")
    conn.execute(
        text("UPDATE memberships SET role=:r WHERE workspace_id=:w AND subject=:s"),
        {"r": body.role, "w": workspace_id, "s": subject},
    )
    return {"subject": subject, "display_name": current["display_name"], "role": body.role}
