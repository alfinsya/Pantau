"""Transactional email outbox with bounded TLS delivery and explicit opt-in."""

import json
import smtplib
import ssl
from email.message import EmailMessage
from uuid import uuid4

from sqlalchemy import text

from pantau.connectors import credential_cipher


def enqueue(conn, source, job, result, settings):
    if not source["configuration"].get("notify_email") or (
        job["kind"] == "alert" and not result.get("triggered")
    ):
        return "in_application_history"
    if not settings.smtp_host or not settings.smtp_from:
        return "email_not_configured"
    recipient = (
        credential_cipher(settings)
        .decrypt(source["configuration"]["notification_recipient"].encode())
        .decode()
    )
    summary = {
        k: result[k]
        for k in (
            "dataset_id",
            "revision_id",
            "checksum",
            "is_synthetic",
            "metrics",
            "rule",
            "observed",
            "threshold",
            "triggered",
        )
        if k in result
    }
    message = {
        "recipient": recipient,
        "subject": "Pantau: " + source["name"],
        "body": json.dumps(summary, ensure_ascii=False, indent=2),
    }
    conn.execute(
        text("""INSERT INTO notification_outbox(id,workspace_id,project_id,job_id,subject,encrypted_message)
        VALUES(:id,:w,:p,:j,:s,:m) ON CONFLICT(job_id) DO NOTHING"""),
        {
            "id": uuid4(),
            "w": job["workspace_id"],
            "p": job["project_id"],
            "j": job["id"],
            "s": source["created_by"],
            "m": credential_cipher(settings).encrypt(json.dumps(message).encode()).decode(),
        },
    )
    return "email_queued_not_yet_delivered"


def deliver_once(engine, settings):
    if not settings.smtp_host or not settings.smtp_from:
        return False
    with engine.begin() as conn:
        row = (
            conn.execute(
                text(
                    "SELECT * FROM notification_outbox WHERE status='queued' AND "
                    "available_at<=now() ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1"
                )
            )
            .mappings()
            .first()
        )
        if not row:
            return False
        try:
            from pantau.job_permissions import assert_job_actor

            assert_job_actor(conn, row["subject"], row["workspace_id"], settings, row["project_id"])
            payload = json.loads(credential_cipher(settings).decrypt(row["encrypted_message"].encode()))
            message = EmailMessage()
            message["From"] = settings.smtp_from
            message["To"] = payload["recipient"]
            message["Subject"] = payload["subject"].replace("\r", " ").replace("\n", " ")[:200]
            message.set_content(payload["body"])
            message["Message-ID"] = "<" + str(row["id"]) + "@pantau.notification>"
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
                    "UPDATE notification_outbox SET "
                    "status='sent',attempts=attempts+1,sent_at=now(),encrypted_message=NULL "
                    "WHERE id=:id"
                ),
                {"id": row["id"]},
            )
        except Exception:
            conn.execute(
                text(
                    "UPDATE notification_outbox SET attempts=attempts+1,status=CASE WHEN "
                    "attempts>=2 THEN 'failed' ELSE 'queued' END,available_at=now()+interval "
                    "'60 seconds' WHERE id=:id"
                ),
                {"id": row["id"]},
            )
    return True
