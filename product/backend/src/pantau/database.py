from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Connection, create_engine, text

from pantau.errors import ApiError


def make_engine(url: str):
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args={
            "connect_timeout": 3,
            "options": "-c timezone=UTC -c statement_timeout=15000 -c "
            "idle_in_transaction_session_timeout=180000",
        },
        hide_parameters=True,
    )


def assert_runtime_role(conn: Connection):
    unsafe = conn.execute(
        text("""
        SELECT current_user <> 'pantau_app' OR rolsuper OR rolbypassrls OR EXISTS (
            SELECT 1 FROM pg_class WHERE relname IN ('workspaces','memberships','projects','brands',
                'brand_rule_versions','source_connections','jobs','import_batches','import_payloads',
                'row_issues','mentions','mention_versions','import_publications','sentiment_assessments',
                'association_sets','brand_mentions','dataset_revisions','dataset_revision_items','provenance_operations')
            AND pg_get_userbyid(relowner)=current_user
        ) FROM pg_roles WHERE rolname=current_user
    """)
    ).scalar_one()
    if unsafe:
        raise ApiError(503, "UNSAFE_DATABASE_ROLE", "Role database aplikasi belum terisolasi dengan benar.")


def set_context(conn: Connection, subject: UUID, workspace: UUID | None = None, role: str = ""):
    conn.execute(
        text("""
        SELECT set_config('app.subject', :subject, true),
               set_config('app.workspace_id', :workspace, true),
               set_config('app.role', :role, true)
    """),
        {"subject": str(subject), "workspace": str(workspace) if workspace else "", "role": role},
    )


@dataclass
class Access:
    conn: Connection
    subject: UUID
    workspace_id: UUID
    role: str
    project_id: UUID | None = None
