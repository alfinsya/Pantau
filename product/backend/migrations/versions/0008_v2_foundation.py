"""V2 accounts, authenticated administration and versioned analytical datasets.

Existing identity subjects and workspace ownership are preserved.
"""

from alembic import op

revision = "0008_v2_foundation"
down_revision = "0007_session_revocations"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE accounts (
      subject uuid PRIMARY KEY REFERENCES dev_identities(subject),
      username text NOT NULL UNIQUE CHECK(username=lower(username) AND username ~ 
'^[a-z0-9][a-z0-9_-]{2,49}$'),
      email text NOT NULL UNIQUE CHECK(email=lower(email) AND length(email)<=254),
      password_hash text NOT NULL, application_role text NOT NULL CHECK(application_role IN 
('ADMIN','USER')),
      active boolean NOT NULL DEFAULT true, must_change_password boolean NOT NULL DEFAULT true,
      last_login timestamptz, created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE account_sessions (
      token_hash text PRIMARY KEY, subject uuid NOT NULL REFERENCES accounts(subject),
      expires_at timestamptz NOT NULL, revoked_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX account_sessions_subject ON account_sessions(subject);
    CREATE TABLE login_limits (key_hash text PRIMARY KEY, failures int NOT NULL DEFAULT 0,
      window_start timestamptz NOT NULL DEFAULT now());
    CREATE TABLE audit_events (id uuid PRIMARY KEY, subject uuid REFERENCES dev_identities(subject),
      event text NOT NULL, details jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL 
DEFAULT now());
    CREATE TABLE analytical_datasets (
      id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
      project_id uuid NOT NULL REFERENCES projects(id), name text NOT NULL,
      source_type text NOT NULL CHECK(source_type IN ('synthetic','csv','json','connector')),
      is_synthetic boolean NOT NULL, provenance jsonb NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(id,workspace_id,project_id)
    );
    CREATE TABLE analytical_revisions (
      id uuid PRIMARY KEY, dataset_id uuid NOT NULL, workspace_id uuid NOT NULL,project_id uuid NOT NULL,
      version int NOT NULL CHECK(version>0), columns jsonb NOT NULL, row_count int NOT NULL 
CHECK(row_count>=0),
      checksum text NOT NULL, transformation jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT
 NULL DEFAULT now(),
      FOREIGN KEY(dataset_id,workspace_id,project_id) REFERENCES 
analytical_datasets(id,workspace_id,project_id),
      UNIQUE(dataset_id,version),UNIQUE(id,workspace_id,project_id)
    );
    CREATE TABLE analytical_records (
      revision_id uuid NOT NULL, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
      row_number int NOT NULL, data jsonb NOT NULL,
      FOREIGN KEY(revision_id,workspace_id,project_id) REFERENCES 
analytical_revisions(id,workspace_id,project_id),
      PRIMARY KEY(revision_id,row_number)
    );
    CREATE INDEX analytical_records_scope ON analytical_records(project_id,revision_id);
    CREATE TABLE ai_providers (
      id uuid PRIMARY KEY,name text NOT NULL,base_url text NOT NULL,model_id text NOT NULL,
      encrypted_key text NOT NULL,enabled boolean NOT NULL DEFAULT false,
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE analytical_runs (
      id uuid PRIMARY KEY, workspace_id uuid NOT NULL,project_id uuid NOT NULL,revision_id uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN ('forecast','classification','regression','clustering')),
      status text NOT NULL CHECK(status IN ('queued','running','succeeded','failed')),
      config jsonb NOT NULL, result jsonb, error_code text, created_at timestamptz NOT NULL DEFAULT now(),
      started_at timestamptz,finished_at timestamptz,
      FOREIGN KEY(revision_id,workspace_id,project_id) REFERENCES 
analytical_revisions(id,workspace_id,project_id)
    );
    CREATE TABLE analytical_dashboards (
      id uuid PRIMARY KEY,workspace_id uuid NOT NULL REFERENCES workspaces(id),project_id uuid NOT 
NULL REFERENCES projects(id),
      title text NOT NULL, configuration jsonb NOT NULL,version int NOT NULL DEFAULT 1,
      updated_at timestamptz NOT NULL DEFAULT now()
    );
    """)
    for table in ("accounts", "account_sessions", "login_limits", "audit_events", "ai_providers"):
        op.execute(
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY; "
            f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY; REVOKE ALL ON {table} FROM PUBLIC; "
            f"GRANT SELECT,INSERT,UPDATE ON {table} TO pantau_app"
        )
    op.execute("""
    CREATE POLICY accounts_read ON accounts FOR SELECT USING (
      subject::text=current_setting('app.subject',true) OR 
current_setting('app.application_role',true)='ADMIN'
      OR username=current_setting('app.auth_lookup',true) OR email=current_setting('app.auth_lookup',true));
    CREATE POLICY accounts_write ON accounts FOR ALL USING (
      subject::text=current_setting('app.subject',true) OR 
current_setting('app.application_role',true)='ADMIN')
      WITH CHECK(subject::text=current_setting('app.subject',true) OR 
current_setting('app.application_role',true)='ADMIN');
    CREATE POLICY sessions_owner ON account_sessions FOR ALL USING (
      subject::text=current_setting('app.subject',true) OR 
current_setting('app.application_role',true)='ADMIN')
      WITH CHECK(subject::text=current_setting('app.subject',true) OR 
current_setting('app.application_role',true)='ADMIN');
    CREATE POLICY login_limit_access ON login_limits FOR ALL USING (true) WITH CHECK (true);
    CREATE POLICY audit_read ON audit_events FOR SELECT USING (
      subject::text=current_setting('app.subject',true) OR 
current_setting('app.application_role',true)='ADMIN');
    CREATE POLICY audit_insert ON audit_events FOR INSERT WITH 
CHECK(subject::text=current_setting('app.subject',true));
    CREATE POLICY providers_read ON ai_providers FOR SELECT USING (
      current_setting('app.application_role',true)='ADMIN' OR (enabled AND 
current_setting('app.subject',true)<>''));
    CREATE POLICY providers_write ON ai_providers FOR ALL USING 
(current_setting('app.application_role',true)='ADMIN')
      WITH CHECK(current_setting('app.application_role',true)='ADMIN');
    GRANT INSERT ON dev_identities TO pantau_app;
    """)
    for table in (
        "analytical_datasets",
        "analytical_revisions",
        "analytical_records",
        "analytical_runs",
        "analytical_dashboards",
    ):
        op.execute(f"""ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
        REVOKE ALL ON {table} FROM PUBLIC; GRANT SELECT,INSERT ON {table} TO pantau_app;
        CREATE POLICY scoped_read ON {table} FOR SELECT USING (
          workspace_id::text=current_setting('app.workspace_id',true) AND EXISTS(SELECT 1 FROM memberships m
          WHERE m.workspace_id={table}.workspace_id AND m.subject::text=current_setting('app.subject',true)));
        CREATE POLICY scoped_write ON {table} FOR INSERT WITH CHECK (
          workspace_id::text=current_setting('app.workspace_id',true)
          AND current_setting('app.role',true) IN ('owner','analyst'));
        """)
    for table in ("analytical_runs", "analytical_dashboards"):
        op.execute(f"""GRANT UPDATE ON {table} TO pantau_app;
        CREATE POLICY scoped_update ON {table} FOR UPDATE
        USING (workspace_id::text=current_setting('app.workspace_id',true)
        AND current_setting('app.role',true) IN ('owner','analyst'))
        WITH CHECK(workspace_id::text=current_setting('app.workspace_id',true)
        AND current_setting('app.role',true) IN ('owner','analyst'));""")
    for table in ("analytical_datasets", "analytical_revisions", "analytical_records", "analytical_runs"):
        op.execute(
            f"GRANT SELECT ON {table} TO pantau_worker; "
            f"CREATE POLICY worker_read ON {table} FOR SELECT TO pantau_worker USING (true);"
        )
    op.execute("""GRANT UPDATE ON analytical_runs TO pantau_worker;
    CREATE POLICY worker_update ON analytical_runs FOR UPDATE TO pantau_worker USING (true) WITH 
CHECK (true);""")


def downgrade():
    from sqlalchemy import text

    conn = op.get_bind()
    if (
        conn.execute(
            text("SELECT current_database() = 'pantau_test' AND inet_server_port() = 55432")
        ).scalar_one()
        is not True
    ):
        raise RuntimeError(
            "Use the verified backup and restore procedure; V2 records must not be dropped implicitly."
        )
    for table in (
        "analytical_dashboards",
        "analytical_runs",
        "ai_providers",
        "analytical_records",
        "analytical_revisions",
        "analytical_datasets",
        "audit_events",
        "login_limits",
        "account_sessions",
        "accounts",
    ):
        op.execute(f"DROP TABLE {table}")
