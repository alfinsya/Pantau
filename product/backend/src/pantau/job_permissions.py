"""Re-check job actors after permission revocation, before work or outbound delivery."""

from sqlalchemy import text

from pantau.database import set_context
from pantau.errors import ApiError


def assert_job_actor(conn, subject, workspace_id, settings=None, project_id=None):
    if not subject:
        if settings and settings.app_env == "production":
            raise ApiError(
                403, "JOB_ACTOR_REQUIRED", "Job produksi memerlukan aktor yang dapat diverifikasi."
            )
        return
    set_context(conn, subject, workspace_id)
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:w,0))"), {"w": str(workspace_id)})
    if project_id:
        conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:p,0))"),
            {"p": "project-access:" + str(project_id)},
        )
    identity = conn.execute(
        text("SELECT 1 FROM dev_identities WHERE subject=:s AND active"), {"s": subject}
    ).first()
    role = conn.execute(
        text("SELECT role FROM memberships WHERE workspace_id=:w AND subject=:s"),
        {"w": workspace_id, "s": subject},
    ).scalar_one_or_none()
    account = conn.execute(
        text("SELECT active FROM accounts WHERE subject=:s"), {"s": subject}
    ).scalar_one_or_none()
    if (
        not identity
        or role not in {"owner", "analyst"}
        or account is False
        or (settings and settings.app_env == "production" and account is None)
    ):
        raise ApiError(
            403, "JOB_AUTHORIZATION_REVOKED", "Aktor tidak lagi memiliki akses tulis yang diperlukan."
        )
    if (
        project_id
        and not conn.execute(text("SELECT pantau_project_access(:p,true)"), {"p": project_id}).scalar_one()
    ):
        raise ApiError(403, "JOB_AUTHORIZATION_REVOKED", "Aktor tidak lagi memiliki akses tulis proyek.")
