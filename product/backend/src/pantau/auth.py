import base64
import hashlib
import hmac
import json
import re
import time
from uuid import UUID, uuid4

from fastapi import Request
from sqlalchemy import text

from pantau.database import Access, assert_runtime_role, set_context
from pantau.errors import ApiError

COOKIE = "pantau_dev_session"


def code_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def sign_session(subject: UUID, secret: str, seconds: int) -> str:
    body = (
        base64.urlsafe_b64encode(
            json.dumps(
                {
                    "sub": str(subject),
                    "exp": int(time.time()) + seconds,
                    "nonce": uuid4().hex,
                },
                separators=(",", ":"),
            ).encode()
        )
        .decode()
        .rstrip("=")
    )
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return body + "." + signature


def verify_session_claims(value: str, secret: str) -> tuple[UUID, int]:
    try:
        if len(value) > 2048:
            raise ValueError
        body, signature = value.split(".")
        expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if type(payload["exp"]) is not int or payload["exp"] <= time.time():
            raise ValueError
        return UUID(payload["sub"]), payload["exp"]
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise ApiError(
            401, "SESSION_INVALID", "Sesi berakhir. Masuk kembali dengan kode akses lokal."
        ) from None


def verify_session(value: str, secret: str) -> UUID:
    return verify_session_claims(value, secret)[0]


def connection(request: Request):
    token = request.cookies.get(COOKIE)
    if not token:
        raise ApiError(401, "SESSION_REQUIRED", "Masuk menggunakan kode akses pengembangan lokal.")
    subject, expires = verify_session_claims(
        token, request.app.state.settings.session_secret.get_secret_value()
    )
    with request.app.state.engine.begin() as conn:
        assert_runtime_role(conn)
        set_context(conn, subject)
        if conn.execute(
            text("SELECT 1 FROM session_revocations WHERE subject=:subject AND token_hash=:hash"),
            {"subject": subject, "hash": code_hash(token)},
        ).first():
            raise ApiError(401, "SESSION_INVALID", "Sesi berakhir. Masuk kembali dengan kode akses lokal.")
        identity = (
            conn.execute(
                text("SELECT subject, display_name FROM dev_identities WHERE subject=:subject AND active"),
                {"subject": subject},
            )
            .mappings()
            .first()
        )
        if not identity:
            raise ApiError(401, "SESSION_INVALID", "Identitas lokal tidak aktif. Masuk kembali.")
        account = (
            conn.execute(
                text(
                    "SELECT username,email,application_role,active,must_change_password "
                    "FROM accounts WHERE subject=:s"
                ),
                {"s": subject},
            )
            .mappings()
            .first()
        )
        result = dict(identity) | {
            "auth_mode": "development",
            "application_role": "USER",
            "must_change_password": False,
        }
        if account:
            if (
                not account["active"]
                or not conn.execute(
                    text(
                        (
                            "SELECT 1 FROM account_sessions WHERE token_hash=:h AND subject=:s AND revok"
                            "ed_at IS NULL AND expires_at>now()"
                        )
                    ),
                    {"h": code_hash(token), "s": subject},
                ).first()
            ):
                raise ApiError(401, "SESSION_INVALID", "Sesi akun sudah berakhir atau dicabut.")
            result.update(dict(account))
            result["auth_mode"] = "account"
        elif request.app.state.settings.app_env == "production":
            raise ApiError(401, "ACCOUNT_REQUIRED", "Identitas pengembangan tidak berlaku pada produksi.")
        conn.execute(
            text("SELECT set_config('app.application_role',:r,true)"), {"r": result["application_role"]}
        )
        if result["must_change_password"] and request.url.path not in {
            "/v1/session",
            "/v1/auth/change-password",
        }:
            raise ApiError(403, "PASSWORD_CHANGE_REQUIRED", "Ganti password awal sebelum membuka workspace.")
        request.state.identity = result
        request.state.session_expires = expires
        yield conn


def workspace_access(request: Request, conn, workspace_id: UUID) -> Access:
    subject = request.state.identity["subject"]
    role = conn.execute(
        text("""
        SELECT role FROM memberships WHERE workspace_id=:workspace AND subject=:subject
    """),
        {"workspace": workspace_id, "subject": subject},
    ).scalar_one_or_none()
    if role is None:
        raise ApiError(404, "NOT_FOUND", "Ruang kerja tidak ditemukan.")
    set_context(conn, subject, workspace_id, role)
    match = re.match(r"^/v1/projects/([0-9a-fA-F-]{36})(?:/|$)", request.url.path)
    if match:
        project_id = UUID(match.group(1))
        if not conn.execute(text("SELECT pantau_project_access(:p,false)"), {"p": project_id}).scalar_one():
            raise ApiError(404, "NOT_FOUND", "Proyek tidak ditemukan.")
        if not conn.execute(text("SELECT pantau_project_access(:p,true)"), {"p": project_id}).scalar_one():
            role = "viewer"
            set_context(conn, subject, workspace_id, role)
    return Access(conn, subject, workspace_id, role, UUID(match.group(1)) if match else None)


def require_owner(access: Access, lock: bool = False):
    if lock:
        access.conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:id, 0))"), {"id": str(access.workspace_id)}
        )
        # Re-read after workspace lock, so concurrent revocation cannot retain write permission.
        role = access.conn.execute(
            text("""
            SELECT role FROM memberships WHERE workspace_id=:workspace AND subject=:subject
        """),
            {"workspace": access.workspace_id, "subject": access.subject},
        ).scalar_one_or_none()
        if role != "owner":
            raise ApiError(403, "FORBIDDEN", "Hanya pemilik yang dapat mengelola anggota.")
    elif access.role != "owner":
        raise ApiError(403, "FORBIDDEN", "Hanya pemilik yang dapat melihat anggota ruang kerja.")


def require_writer(access: Access):
    # Share the M01 membership lock, then refresh permission after a concurrent revocation.
    access.conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:id,0))"), {"id": str(access.workspace_id)}
    )
    role = access.conn.execute(
        text("""
        SELECT role FROM memberships WHERE workspace_id=:workspace AND subject=:subject
    """),
        {"workspace": access.workspace_id, "subject": access.subject},
    ).scalar_one_or_none()
    if role not in {"owner", "analyst"}:
        raise ApiError(403, "FORBIDDEN", "Hanya Pemilik atau Analis yang dapat mengubah proyek dan brand.")
    if access.project_id:
        access.conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:p,0))"),
            {"p": "project-access:" + str(access.project_id)},
        )
        if not access.conn.execute(
            text("SELECT pantau_project_access(:p,true)"), {"p": access.project_id}
        ).scalar_one():
            raise ApiError(403, "FORBIDDEN", "Akses proyek ini hanya mengizinkan pembacaan.")
    set_context(access.conn, access.subject, access.workspace_id, role)
