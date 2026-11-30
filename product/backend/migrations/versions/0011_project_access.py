"""Enforce explicit project sharing in PostgreSQL and retain inherited workspace access.

Revision ID: 0011_project_access
Revises: 0010_scheduled_training
"""

from alembic import op
from sqlalchemy import text

revision = "0011_project_access"
down_revision = "0010_scheduled_training"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE project_acl (
      project_id uuid PRIMARY KEY, workspace_id uuid NOT NULL,
      restricted boolean NOT NULL DEFAULT false, version integer NOT NULL DEFAULT 1 CHECK(version>0),
      updated_at timestamptz NOT NULL DEFAULT now(),
      FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id)
    );
    CREATE TABLE project_members (
      project_id uuid NOT NULL, workspace_id uuid NOT NULL, subject uuid NOT NULL,
      role text NOT NULL CHECK(role IN ('analyst','viewer')),
      PRIMARY KEY(project_id,subject),
      FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id),
      FOREIGN KEY(workspace_id,subject) REFERENCES memberships(workspace_id,subject) ON DELETE CASCADE
    );
    CREATE INDEX project_members_subject ON project_members(subject,project_id);
    CREATE FUNCTION pantau_allowed_projects(write_required boolean DEFAULT false)
      RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER
      SET search_path=pg_catalog,public SET row_security=off AS $$
        SELECT p.id FROM public.projects p
        JOIN public.memberships m ON m.workspace_id=p.workspace_id
        JOIN public.dev_identities d ON d.subject=m.subject AND d.active
        LEFT JOIN public.accounts a ON a.subject=m.subject
        LEFT JOIN public.project_acl acl ON acl.project_id=p.id
        LEFT JOIN public.project_members pm ON pm.project_id=p.id AND pm.subject=m.subject
        WHERE m.subject::text=current_setting('app.subject',true)
        AND coalesce(a.active,true)
        AND (m.role='owner' OR NOT coalesce(acl.restricted,false) OR pm.subject IS NOT NULL)
        AND (NOT write_required OR (m.role IN ('owner','analyst') AND
          (m.role='owner' OR NOT coalesce(acl.restricted,false) OR pm.role='analyst')))
      ;
    $$;
    CREATE FUNCTION pantau_project_access(target uuid,write_required boolean DEFAULT false)
      RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
      SET search_path=pg_catalog,public SET row_security=off AS $$
      SELECT EXISTS(SELECT 1 FROM public.pantau_allowed_projects(write_required) AS p(id)
        WHERE p.id=target);
    $$;
    REVOKE ALL ON FUNCTION pantau_allowed_projects(boolean) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION pantau_allowed_projects(boolean) TO pantau_app,pantau_worker;
    REVOKE ALL ON FUNCTION pantau_project_access(uuid,boolean) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION pantau_project_access(uuid,boolean) TO pantau_app,pantau_worker;
    """)
    for table in ("project_acl", "project_members"):
        op.execute(f"""
        ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
        REVOKE ALL ON {table} FROM PUBLIC;
        GRANT SELECT,INSERT,UPDATE ON {table} TO pantau_app;
        GRANT SELECT ON {table} TO pantau_worker;
        CREATE POLICY project_grant_read ON {table} FOR SELECT TO pantau_app
          USING(pantau_project_access(project_id,false));
        CREATE POLICY project_grant_worker ON {table} FOR SELECT TO pantau_worker USING(true);
        CREATE POLICY project_grant_manage ON {table} FOR ALL TO pantau_app
          USING(EXISTS(SELECT 1 FROM memberships m WHERE m.workspace_id={table}.workspace_id
            AND m.subject::text=current_setting('app.subject',true) AND m.role='owner'))
          WITH CHECK(EXISTS(SELECT 1 FROM memberships m WHERE m.workspace_id={table}.workspace_id
            AND m.subject::text=current_setting('app.subject',true) AND m.role='owner'));
        """)
    op.execute("GRANT DELETE ON project_members TO pantau_app")
    for action in ("SELECT", "UPDATE", "DELETE"):
        write = "false" if action == "SELECT" else "true"
        check = " WITH CHECK(id IN (SELECT pantau_allowed_projects(true)))" if action == "UPDATE" else ""
        op.execute(
            f"CREATE POLICY project_acl_{action.lower()} ON projects AS RESTRICTIVE "
            f"FOR {action} TO pantau_app USING(id IN (SELECT pantau_allowed_projects({write}))){check}"
        )
    tables = (
        op.get_bind()
        .execute(
            text(
                "SELECT table_name FROM information_schema.columns "
                "WHERE table_schema='public' AND column_name='project_id' "
                "AND table_name NOT IN ('project_acl','project_members')"
            )
        )
        .scalars()
        .all()
    )
    for table in tables:
        # Names originate from PostgreSQL's schema inventory, never user input.
        op.execute(
            f'CREATE POLICY project_access_boundary ON "{table}" AS RESTRICTIVE '
            "FOR ALL TO pantau_app USING(project_id IN (SELECT pantau_allowed_projects(false))) "
            "WITH CHECK(project_id IN (SELECT pantau_allowed_projects(true)))"
        )


def downgrade():
    conn = op.get_bind()
    if not conn.execute(
        text("SELECT current_database()='pantau_test' AND inet_server_port()=55432")
    ).scalar_one():
        raise RuntimeError("Normal downgrade refused; use verified backup recovery.")
    for table in conn.execute(
        text(
            "SELECT tablename FROM pg_policies WHERE schemaname='public' "
            "AND policyname='project_access_boundary'"
        )
    ).scalars():
        op.execute(f'DROP POLICY project_access_boundary ON "{table}"')
    for action in ("select", "update", "delete"):
        op.execute(f"DROP POLICY project_acl_{action} ON projects")
    op.execute("DROP TABLE project_members,project_acl CASCADE")
    op.execute("DROP FUNCTION pantau_project_access(uuid,boolean)")
    op.execute("DROP FUNCTION IF EXISTS pantau_allowed_projects(boolean)")
