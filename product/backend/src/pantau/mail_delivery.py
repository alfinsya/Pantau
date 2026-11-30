"""Single-use password recovery and encrypted durable email delivery."""

import json
import secrets
import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage

from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import text

from pantau.accounts import audit, hasher, valid_password
from pantau.auth import code_hash
from pantau.connectors import credential_cipher
from pantau.database import assert_runtime_role, set_context
from pantau.errors import ApiError
from pantau.schemas import Input

router = APIRouter(prefix="/v1/auth")


def queue_recovery(email, request):
    settings = request.app.state.settings
    if not settings.smtp_host or not settings.smtp_from:
        raise ApiError(
            503,
            "EMAIL_NOT_CONFIGURED",
            "Pengiriman email reset belum dikonfigurasi. Hubungi Admin untuk pemulihan akun.",
        )
    identifier = email.strip().lower()
    limited = False
    with request.app.state.engine.begin() as conn:
        assert_runtime_role(conn)
        keys = [
            "recover-email:" + identifier,
            "recover-client:" + (request.client.host if request.client else ""),
        ]
        for value, limit in zip(sorted(keys), (8, 3), strict=True):
            key = code_hash(value)
            conn.execute(
                text("INSERT INTO login_limits(key_hash) VALUES(:k) ON CONFLICT DO NOTHING"), {"k": key}
            )
            row = (
                conn.execute(text("SELECT * FROM login_limits WHERE key_hash=:k FOR UPDATE"), {"k": key})
                .mappings()
                .one()
            )
            if (datetime.now(timezone.utc) - row["window_start"]).total_seconds() > 900:
                conn.execute(
                    text("UPDATE login_limits SET failures=1,window_start=now() WHERE key_hash=:k"),
                    {"k": key},
                )
            elif row["failures"] >= limit:
                limited = True
            else:
                conn.execute(
                    text("UPDATE login_limits SET failures=failures+1 WHERE key_hash=:k"), {"k": key}
                )
        if not limited:
            conn.execute(text("SELECT set_config('app.auth_lookup',:e,true)"), {"e": identifier})
            account = (
                conn.execute(
                    text("SELECT subject,email FROM accounts WHERE email=:e AND active"), {"e": identifier}
                )
                .mappings()
                .first()
            )
            if account:
                set_context(conn, account["subject"])
                token = secrets.token_urlsafe(48)
                payload = json.dumps(
                    {
                        "recipient": account["email"],
                        "url": settings.frontend_origin + "/reset-password#" + token,
                    }
                )
                encrypted = credential_cipher(settings).encrypt(payload.encode()).decode()
                conn.execute(
                    text(
                        (
                            "UPDATE password_resets SET used_at=now(),encrypted_message=NULL "
                            "WHERE subject=:s AND used_at IS NULL"
                        )
                    ),
                    {"s": account["subject"]},
                )
                conn.execute(
                    text(
                        (
                            "INSERT INTO "
                            "password_resets(token_hash,subject,expires_at,encrypted_message) "
                            "VALUES(:h,:s,now()+interval '30 minutes',:m)"
                        )
                    ),
                    {"h": code_hash(token), "s": account["subject"], "m": encrypted},
                )
                audit(conn, account["subject"], "password_recovery_requested")
    if limited:
        raise ApiError(429, "RECOVERY_RATE_LIMITED", "Terlalu banyak permintaan; coba setelah 15 menit.")
    return {"message": "Jika email terdaftar dan aktif, tautan reset akan dikirim. Tautan berlaku 30 menit."}


class Reset(Input):
    token: str = Field(min_length=40, max_length=200, repr=False)
    password: str = Field(min_length=14, max_length=128, repr=False)


@router.post("/reset-password")
def reset(body: Reset, request: Request):
    valid_password(body.password)
    with request.app.state.engine.begin() as conn:
        assert_runtime_role(conn)
        hashed = code_hash(body.token)
        conn.execute(text("SELECT set_config('app.reset_lookup',:h,true)"), {"h": hashed})
        # SELECT lookup then lock under subject scope: no session or arbitrary subject input.
        row = (
            conn.execute(
                text(
                    (
                        "SELECT subject FROM password_resets WHERE token_hash=:h AND used_at IS "
                        "NULL AND expires_at>now()"
                    )
                ),
                {"h": hashed},
            )
            .mappings()
            .first()
        )
        if not row:
            raise ApiError(400, "RESET_INVALID", "Tautan reset tidak valid atau telah kedaluwarsa.")
        set_context(conn, row["subject"])
        changed = conn.execute(
            text(
                (
                    "UPDATE password_resets SET used_at=now(),encrypted_message=NULL WHERE "
                    "token_hash=:h AND used_at IS NULL AND expires_at>now() RETURNING subject"
                )
            ),
            {"h": hashed},
        ).first()
        if not changed:
            raise ApiError(400, "RESET_INVALID", "Tautan reset tidak valid atau telah digunakan.")
        conn.execute(
            text(
                "UPDATE accounts SET password_hash=:h,must_change_password=false WHERE subject=:s AND active"
            ),
            {"s": row["subject"], "h": hasher.hash(body.password)},
        )
        conn.execute(
            text("UPDATE account_sessions SET revoked_at=now() WHERE subject=:s AND revoked_at IS NULL"),
            {"s": row["subject"]},
        )
        conn.execute(
            text(
                (
                    "UPDATE password_resets SET used_at=now(),encrypted_message=NULL WHERE "
                    "subject=:s AND used_at IS NULL"
                )
            ),
            {"s": row["subject"]},
        )
        audit(conn, row["subject"], "password_recovered")
    return {"changed": True, "reauthentication_required": True}


def deliver_once(engine, settings):
    if not settings.smtp_host or not settings.smtp_from:
        return False
    with engine.begin() as conn:
        row = (
            conn.execute(
                text(
                    (
                        "SELECT * FROM password_resets WHERE encrypted_message IS NOT NULL AND "
                        "used_at IS NULL AND expires_at>now() AND delivery_status='queued' AND "
                        "next_attempt<=now() ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1"
                    )
                )
            )
            .mappings()
            .first()
        )
        if not row:
            return False
        try:
            payload = json.loads(credential_cipher(settings).decrypt(row["encrypted_message"].encode()))
            message = EmailMessage()
            message["Subject"] = "Reset password Pantau"
            message["From"] = settings.smtp_from
            message["To"] = payload["recipient"]
            message.set_content(
                "Gunakan tautan berikut untuk mengubah password Pantau. Berlaku 30 menit.\n\n"
                + payload["url"]
                + "\n\nAbaikan jika Anda tidak meminta perubahan ini."
            )
            context = ssl.create_default_context()
            transport = (
                smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10, context=context)
                if settings.smtp_port == 465
                else smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10)
            )
            with transport as smtp:
                if settings.smtp_port != 465:
                    smtp.starttls(context=context)
                if settings.smtp_username:
                    smtp.login(
                        settings.smtp_username,
                        settings.smtp_password.get_secret_value() if settings.smtp_password else "",
                    )
                smtp.send_message(message)
            conn.execute(
                text(
                    (
                        "UPDATE password_resets SET "
                        "delivery_status='sent',encrypted_message=NULL,delivery_attempts=delivery_attempts+1"
                        " WHERE token_hash=:h"
                    )
                ),
                {"h": row["token_hash"]},
            )
        except Exception:
            conn.execute(
                text("""UPDATE password_resets SET delivery_attempts=delivery_attempts+1,
                delivery_status=CASE WHEN delivery_attempts>=2 THEN 'failed' ELSE 'queued' END,
                next_attempt=now()+interval '60 seconds' WHERE token_hash=:h"""),
                {"h": row["token_hash"]},
            )
    return True
