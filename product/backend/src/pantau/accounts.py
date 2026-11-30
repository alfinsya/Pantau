"""Provisioned accounts, Argon2id passwords and persistent session revocation."""

import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import Field, field_validator
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from pantau.auth import COOKIE, code_hash, connection, sign_session
from pantau.database import assert_runtime_role, set_context
from pantau.errors import ApiError
from pantau.schemas import Input

router = APIRouter(prefix="/v1")
hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
dummy_hash = hasher.hash(secrets.token_urlsafe(32))
FIELDS = (
    "a.subject,d.display_name,a.username,a.email,a.application_role,a.active,a.m"
    "ust_change_password,a.created_at,a.last_login"
)


def audit(conn, subject, event, details=None):
    conn.execute(
        text("INSERT INTO audit_events(id,subject,event,details) VALUES(:id,:s,:event,CAST(:d AS jsonb))"),
        {"id": uuid4(), "s": subject, "event": event, "d": json.dumps(details or {})},
    )


def valid_password(value):
    if (
        len(value) < 14
        or len(value) > 128
        or value.casefold() in {"passwordpassword", "12345678901234", "adminadminadmin"}
        or len(set(value)) < 7
    ):
        raise ApiError(
            422, "WEAK_PASSWORD", "Password wajib 14–128 karakter dengan variasi karakter yang memadai."
        )
    return value


class Credentials(Input):
    identifier: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128, repr=False)


class NewAccount(Input):
    username: str = Field(min_length=3, max_length=50)
    email: str = Field(max_length=254)
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=14, max_length=128, repr=False)
    application_role: str = "USER"

    @field_validator("username")
    @classmethod
    def username_format(cls, v):
        v = v.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{2,49}", v):
            raise ValueError("Invalid username")
        return v

    @field_validator("email")
    @classmethod
    def email_format(cls, v):
        v = v.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", v):
            raise ValueError("Invalid email")
        return v

    @field_validator("application_role")
    @classmethod
    def role_format(cls, v):
        if v not in {"ADMIN", "USER"}:
            raise ValueError("Invalid application role")
        return v


def create_account(conn, body: NewAccount, subject=None):
    subject = subject or uuid4()
    valid_password(body.password)
    conn.execute(
        text("INSERT INTO dev_identities(subject,display_name,access_code_hash) VALUES(:s,:n,:h)"),
        {"s": subject, "n": body.name.strip(), "h": code_hash(secrets.token_urlsafe(48))},
    )
    conn.execute(
        text("""INSERT INTO accounts(subject,username,email,password_hash,application_role)
        VALUES(:s,:u,:e,:h,:r)"""),
        {
            "s": subject,
            "u": body.username,
            "e": body.email,
            "h": hasher.hash(body.password),
            "r": body.application_role,
        },
    )
    return subject


def admin(request):
    if request.state.identity.get("application_role") != "ADMIN":
        raise ApiError(403, "ADMIN_REQUIRED", "Akses ini hanya tersedia bagi Admin.")


@router.post("/auth/login")
def login(body: Credentials, request: Request, response: Response):
    identifier = body.identifier.strip().lower()
    now = datetime.now(timezone.utc)
    invalid = False
    with request.app.state.engine.begin() as conn:
        assert_runtime_role(conn)
        # Two durable limits: per identifier and per client, both serialized by row locks.
        keys = [
            code_hash("account:" + identifier),
            code_hash("client:" + (request.client.host if request.client else "unknown")),
        ]
        for key, limit in zip(keys, (8, 50), strict=True):
            conn.execute(
                text("INSERT INTO login_limits(key_hash) VALUES(:k) ON CONFLICT DO NOTHING"), {"k": key}
            )
            row = (
                conn.execute(text("SELECT * FROM login_limits WHERE key_hash=:k FOR UPDATE"), {"k": key})
                .mappings()
                .one()
            )
            if now - row["window_start"] >= timedelta(minutes=15):
                conn.execute(
                    text("UPDATE login_limits SET failures=0,window_start=:n WHERE key_hash=:k"),
                    {"n": now, "k": key},
                )
            elif row["failures"] >= limit:
                raise ApiError(
                    429, "LOGIN_RATE_LIMITED", "Terlalu banyak percobaan. Coba lagi setelah 15 menit."
                )
        conn.execute(text("SELECT set_config('app.auth_lookup',:v,true)"), {"v": identifier})
        row = (
            conn.execute(
                text(
                    f"SELECT {FIELDS},a.password_hash FROM accounts a "
                    "JOIN dev_identities d USING(subject) WHERE a.username=:v OR a.email=:v"
                ),
                {"v": identifier},
            )
            .mappings()
            .first()
        )
        try:
            verified = hasher.verify(row["password_hash"] if row else dummy_hash, body.password)
        except (VerificationError, InvalidHashError):
            verified = False
        if not row or not row["active"] or not verified:
            for key in keys:
                conn.execute(
                    text("UPDATE login_limits SET failures=failures+1 WHERE key_hash=:k"), {"k": key}
                )
            invalid = True
        else:
            set_context(conn, row["subject"])
            conn.execute(
                text("SELECT set_config('app.application_role',:r,true)"), {"r": row["application_role"]}
            )
            token = sign_session(
                row["subject"],
                request.app.state.settings.session_secret.get_secret_value(),
                request.app.state.settings.session_seconds,
            )
            conn.execute(
                text("INSERT INTO account_sessions(token_hash,subject,expires_at) VALUES(:h,:s,:e)"),
                {
                    "h": code_hash(token),
                    "s": row["subject"],
                    "e": now + timedelta(seconds=request.app.state.settings.session_seconds),
                },
            )
            conn.execute(
                text("UPDATE accounts SET last_login=:n WHERE subject=:s"), {"n": now, "s": row["subject"]}
            )
            audit(conn, row["subject"], "account_login")
            result = {k: v for k, v in dict(row).items() if k != "password_hash"}
    if invalid:
        raise ApiError(401, "LOGIN_INVALID", "Username/email atau password tidak valid.")
    response.set_cookie(
        COOKIE,
        token,
        max_age=request.app.state.settings.session_seconds,
        httponly=True,
        samesite="strict",
        secure=request.app.state.settings.app_env == "production",
        path="/",
    )
    return {**result, "auth_mode": "account"}


class PasswordChange(Input):
    current_password: str = Field(min_length=1, max_length=128, repr=False)
    new_password: str = Field(min_length=14, max_length=128, repr=False)


@router.post("/auth/change-password")
def change_password(
    body: PasswordChange,
    request: Request,
    response: Response,
    conn: Connection = Depends(connection, scope="function"),
):
    subject = request.state.identity["subject"]
    row = (
        conn.execute(text("SELECT password_hash FROM accounts WHERE subject=:s FOR UPDATE"), {"s": subject})
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(409, "ACCOUNT_REQUIRED", "Identitas ini masih memakai akses pengembang.")
    try:
        hasher.verify(row["password_hash"], body.current_password)
    except (VerificationError, InvalidHashError):
        raise ApiError(401, "PASSWORD_INVALID", "Password saat ini tidak valid.") from None
    valid_password(body.new_password)
    if body.current_password == body.new_password:
        raise ApiError(422, "PASSWORD_UNCHANGED", "Gunakan password baru yang berbeda.")
    conn.execute(
        text("UPDATE accounts SET password_hash=:h,must_change_password=false WHERE subject=:s"),
        {"h": hasher.hash(body.new_password), "s": subject},
    )
    conn.execute(
        text("UPDATE account_sessions SET revoked_at=now() WHERE subject=:s AND revoked_at IS NULL"),
        {"s": subject},
    )
    audit(conn, subject, "password_changed")
    response.delete_cookie(COOKIE, path="/")
    return {"changed": True, "reauthentication_required": True}


class Recovery(Input):
    email: str = Field(min_length=3, max_length=254)


@router.post("/auth/forgot-password", status_code=202)
def recover(body: Recovery, request: Request):
    from pantau.mail_delivery import queue_recovery

    return queue_recovery(body.email, request)


@router.get("/admin/users")
def users(
    request: Request,
    search: str = Query("", max_length=200),
    role: str | None = None,
    active: bool | None = None,
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(50, ge=1, le=200),
    conn: Connection = Depends(connection, scope="function"),
):
    admin(request)
    if role not in {None, "ADMIN", "USER"}:
        raise ApiError(422, "INVALID_ROLE", "Role harus ADMIN atau USER.")
    return [
        dict(row)
        for row in conn.execute(
            text(
                f"SELECT {FIELDS},coalesce(pc.project_count,0) AS total_projects FROM accounts a "
                "JOIN dev_identities d USING(subject) LEFT JOIN pantau_admin_project_counts()"
                " pc ON pc.subject=a.subject "
                "WHERE (:q='' OR strpos(lower(a.username||' '||a.email||' '||d.display_name),lower(:q))>0) "
                "AND (CAST(:role AS text) IS NULL OR a.application_role=:role) "
                "AND (CAST(:active AS boolean) IS NULL OR a.active=:active) ORDER BY "
                "a.created_at LIMIT :limit OFFSET :offset"
            ),
            {"q": search, "role": role, "active": active, "limit": limit, "offset": (page - 1) * limit},
        ).mappings()
    ]


@router.get("/admin/users-summary")
def users_summary(request: Request, conn: Connection = Depends(connection, scope="function")):
    admin(request)
    return dict(
        conn.execute(
            text(
                "SELECT count(*) AS total,count(*) FILTER(WHERE active) AS active,count(*) "
                "FILTER(WHERE NOT active) AS inactive,count(*) FILTER(WHERE "
                "application_role='ADMIN') AS admins FROM accounts"
            )
        )
        .mappings()
        .one()
    )


@router.get("/auth/sessions")
def sessions(request: Request, conn: Connection = Depends(connection, scope="function")):
    return [
        {
            "fingerprint": r["token_hash"][:16],
            "created_at": r["created_at"],
            "expires_at": r["expires_at"],
            "current": r["token_hash"] == code_hash(request.cookies.get(COOKIE, "")),
        }
        for r in conn.execute(
            text(
                "SELECT token_hash,created_at,expires_at FROM account_sessions WHERE "
                "subject=:s AND revoked_at IS NULL AND expires_at>now() ORDER BY created_at "
                "DESC LIMIT 100"
            ),
            {"s": request.state.identity["subject"]},
        ).mappings()
    ]


@router.delete("/auth/sessions/{fingerprint}")
def revoke_session(
    fingerprint: str, request: Request, conn: Connection = Depends(connection, scope="function")
):
    if not re.fullmatch(r"[0-9a-f]{16}", fingerprint):
        raise ApiError(422, "INVALID_SESSION", "ID sesi tidak valid.")
    conn.execute(
        text(
            "UPDATE account_sessions SET revoked_at=now() WHERE subject=:s AND "
            "left(token_hash,16)=:f AND revoked_at IS NULL"
        ),
        {"s": request.state.identity["subject"], "f": fingerprint},
    )
    audit(conn, request.state.identity["subject"], "session_revoked")
    return {"revoked": True}


@router.post("/admin/users/{subject}/revoke-sessions")
def revoke_user_sessions(
    subject: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    admin(request)
    conn.execute(
        text("UPDATE account_sessions SET revoked_at=now() WHERE subject=:s AND revoked_at IS NULL"),
        {"s": subject},
    )
    audit(conn, request.state.identity["subject"], "admin_sessions_revoked", {"subject": str(subject)})
    return {"revoked": True}


class AccountEdit(Input):
    username: str = Field(min_length=3, max_length=50)
    email: str = Field(max_length=254)

    _username = field_validator("username")(NewAccount.username_format.__func__)
    _email = field_validator("email")(NewAccount.email_format.__func__)


@router.put("/admin/users/{subject}/identity")
def edit_identity(
    subject: UUID,
    body: AccountEdit,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    admin(request)
    try:
        with conn.begin_nested():
            if not conn.execute(
                text("UPDATE accounts SET username=:u,email=:e WHERE subject=:s RETURNING subject"),
                {"u": body.username, "e": body.email, "s": subject},
            ).first():
                raise ApiError(404, "NOT_FOUND", "Akun tidak ditemukan.")
    except IntegrityError:
        raise ApiError(409, "ACCOUNT_EXISTS", "Username atau email sudah digunakan.") from None
    audit(conn, request.state.identity["subject"], "user_identity_updated", {"subject": str(subject)})
    return {"updated": True}


class Preferences(Input):
    theme: str = "light"
    locale: str = "id"


@router.get("/auth/preferences")
def preferences(request: Request, conn: Connection = Depends(connection, scope="function")):
    value = conn.execute(
        text("SELECT preferences FROM accounts WHERE subject=:s"), {"s": request.state.identity["subject"]}
    ).scalar_one_or_none()
    return value or {"theme": "light", "locale": "id"}


@router.put("/auth/preferences")
def save_preferences(
    body: Preferences, request: Request, conn: Connection = Depends(connection, scope="function")
):
    if body.theme not in {"light", "dark"} or body.locale != "id":
        raise ApiError(422, "INVALID_PREFERENCES", "Tema light/dark dan locale id didukung.")
    conn.execute(
        text("UPDATE accounts SET preferences=CAST(:v AS jsonb) WHERE subject=:s"),
        {"s": request.state.identity["subject"], "v": body.model_dump_json()},
    )
    return body


@router.post("/admin/users", status_code=201)
def add_user(body: NewAccount, request: Request, conn: Connection = Depends(connection, scope="function")):
    admin(request)
    try:
        with conn.begin_nested():
            subject = create_account(conn, body)
            audit(
                conn,
                request.state.identity["subject"],
                "user_created",
                {"subject": str(subject), "role": body.application_role},
            )
    except IntegrityError:
        raise ApiError(409, "ACCOUNT_EXISTS", "Username atau email sudah digunakan.") from None
    return {"subject": subject, "must_change_password": True}


class UserUpdate(Input):
    active: bool
    application_role: str


@router.put("/admin/users/{subject}")
def update_user(
    subject: UUID,
    body: UserUpdate,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    admin(request)
    if body.application_role not in {"ADMIN", "USER"}:
        raise ApiError(422, "INVALID_ROLE", "Role harus ADMIN atau USER.")
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('pantau-admin-role',0))"))
    row = (
        conn.execute(text("SELECT * FROM accounts WHERE subject=:s FOR UPDATE"), {"s": subject})
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Akun tidak ditemukan.")
    if (
        row["active"]
        and row["application_role"] == "ADMIN"
        and (not body.active or body.application_role != "ADMIN")
    ):
        if (
            conn.execute(
                text("SELECT count(*) FROM accounts WHERE active AND application_role='ADMIN'")
            ).scalar_one()
            <= 1
        ):
            raise ApiError(409, "LAST_ADMIN", "Admin aktif terakhir harus dipertahankan.")
    conn.execute(
        text("UPDATE accounts SET active=:a,application_role=:r WHERE subject=:s"),
        {"s": subject, "a": body.active, "r": body.application_role},
    )
    conn.execute(
        text("UPDATE account_sessions SET revoked_at=now() WHERE subject=:s AND revoked_at IS NULL"),
        {"s": subject},
    )
    audit(
        conn,
        request.state.identity["subject"],
        "user_updated",
        {"subject": str(subject), "active": body.active, "role": body.application_role},
    )
    return {"updated": True}


@router.get("/admin/activity")
def activity(request: Request, conn: Connection = Depends(connection, scope="function")):
    admin(request)
    return [
        dict(r)
        for r in conn.execute(
            text(
                "SELECT id,subject,event,details,created_at FROM audit_events "
                "ORDER BY created_at DESC LIMIT 200"
            )
        ).mappings()
    ]


class ResetPassword(Input):
    password: str = Field(min_length=14, max_length=128, repr=False)


@router.post("/admin/users/{subject}/reset-password")
def reset_password(
    subject: UUID,
    body: ResetPassword,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    admin(request)
    valid_password(body.password)
    changed = conn.execute(
        text(
            "UPDATE accounts SET password_hash=:h,must_change_password=true "
            "WHERE subject=:s RETURNING subject"
        ),
        {"h": hasher.hash(body.password), "s": subject},
    ).first()
    if not changed:
        raise ApiError(404, "NOT_FOUND", "Akun tidak ditemukan.")
    conn.execute(
        text("UPDATE account_sessions SET revoked_at=now() WHERE subject=:s AND revoked_at IS NULL"),
        {"s": subject},
    )
    audit(conn, request.state.identity["subject"], "admin_password_reset", {"subject": str(subject)})
    return {"reset": True, "must_change_password": True, "sessions_revoked": True}
