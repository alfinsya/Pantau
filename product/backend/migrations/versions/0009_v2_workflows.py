"""Durable V2 resources, source definitions and non-destructive lifecycle."""

from alembic import op

revision = "0009_v2_workflows"
down_revision = "0008_v2_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    ALTER TABLE analytical_datasets ADD COLUMN archived_at timestamptz;
    ALTER TABLE analytical_dashboards ADD COLUMN archived_at timestamptz;
    ALTER TABLE accounts ADD COLUMN preferences jsonb NOT NULL DEFAULT '{}';
    ALTER TABLE ai_providers ADD COLUMN configuration jsonb NOT NULL DEFAULT '{}';
    ALTER TABLE projects ADD COLUMN settings jsonb NOT NULL DEFAULT '{}';
    ALTER TABLE projects ADD COLUMN archived_at timestamptz;
    GRANT UPDATE(settings,archived_at) ON projects TO pantau_app;
    ALTER TABLE analytical_datasets ADD CONSTRAINT dataset_project_scope
      FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id);
    ALTER TABLE analytical_dashboards ADD CONSTRAINT dashboard_project_scope
      FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id);
    CREATE TABLE project_resources (
      id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN
      ('pipeline','conversation','insight','report','alert','scenario','source')),
      name text NOT NULL CHECK(length(name) BETWEEN 1 AND 100),
      configuration jsonb NOT NULL DEFAULT '{}', version int NOT NULL DEFAULT 1 CHECK(version>0),
      created_by uuid NOT NULL REFERENCES dev_identities(subject),
      created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
      archived_at timestamptz,
      UNIQUE(id,workspace_id,project_id),
      FOREIGN KEY(project_id,workspace_id) REFERENCES projects(id,workspace_id)
    );
    CREATE INDEX resources_project_kind ON project_resources(project_id,kind,updated_at DESC);
    CREATE TABLE nlp_results (
      resource_id uuid NOT NULL,workspace_id uuid NOT NULL,project_id uuid NOT NULL,
      revision_id uuid NOT NULL,model_revision text NOT NULL,row_number int NOT NULL CHECK(row_number>0),
      assessment jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(resource_id,revision_id,model_revision,row_number),
      FOREIGN KEY(resource_id,workspace_id,project_id) REFERENCES project_resources(id,workspace_id,project_id),
      FOREIGN KEY(revision_id,workspace_id,project_id) REFERENCES analytical_revisions(id,workspace_id,project_id)
    );
    ALTER TABLE nlp_results ENABLE ROW LEVEL SECURITY;
    ALTER TABLE nlp_results FORCE ROW LEVEL SECURITY;
    REVOKE ALL ON nlp_results FROM PUBLIC;
    GRANT SELECT ON nlp_results TO pantau_app;
    GRANT SELECT,INSERT ON nlp_results TO pantau_worker;
    CREATE POLICY nlp_read ON nlp_results FOR SELECT USING (
      workspace_id::text=current_setting('app.workspace_id',true) AND EXISTS(SELECT 1 FROM memberships m
      WHERE m.workspace_id=nlp_results.workspace_id AND m.subject::text=current_setting('app.subject',true)));
    CREATE POLICY nlp_worker ON nlp_results TO pantau_worker USING(true) WITH CHECK(true);
    CREATE TABLE global_connectors (
      id uuid PRIMARY KEY, name text NOT NULL CHECK(length(name) BETWEEN 1 AND 100),
      kind text NOT NULL, configuration jsonb NOT NULL,
      encrypted_credentials text NOT NULL, enabled boolean NOT NULL DEFAULT false,
      created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE operation_jobs (
      id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
      resource_id uuid NOT NULL REFERENCES project_resources(id),
      kind text NOT NULL CHECK(kind IN ('sync','pipeline','report','alert','insight')),
      status text NOT NULL CHECK(status IN ('queued','running','retrying','succeeded','failed','cancelled')),
      configuration jsonb NOT NULL, result jsonb, error_code text,
      attempts int NOT NULL DEFAULT 0, max_attempts int NOT NULL DEFAULT 3 CHECK(max_attempts
      BETWEEN 1 AND 5),
      available_at timestamptz NOT NULL DEFAULT now(), lease_token uuid, lease_until timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, finished_at timestamptz,
      FOREIGN KEY(project_id,workspace_id) REFERENCES projects(id,workspace_id)
    );
    ALTER TABLE operation_jobs ADD CONSTRAINT operation_resource_scope
      FOREIGN KEY(resource_id,workspace_id,project_id) REFERENCES project_resources(id,workspace_id,project_id);
    CREATE INDEX operation_queue ON operation_jobs(status,available_at,created_at);
    CREATE TABLE notification_outbox (
      id uuid PRIMARY KEY,workspace_id uuid NOT NULL,project_id uuid NOT NULL,job_id uuid NOT NULL UNIQUE,
      subject uuid NOT NULL REFERENCES dev_identities(subject),encrypted_message text,
      status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','sent','failed')),
      attempts int NOT NULL DEFAULT 0,available_at timestamptz NOT NULL DEFAULT now(),
      created_at timestamptz NOT NULL DEFAULT now(),sent_at timestamptz,
      FOREIGN KEY(job_id) REFERENCES operation_jobs(id),
      FOREIGN KEY(project_id,workspace_id) REFERENCES projects(id,workspace_id)
    );
    ALTER TABLE notification_outbox ENABLE ROW LEVEL SECURITY;
    ALTER TABLE notification_outbox FORCE ROW LEVEL SECURITY;
    REVOKE ALL ON notification_outbox FROM PUBLIC;
    GRANT SELECT ON notification_outbox TO pantau_app;
    GRANT SELECT,INSERT,UPDATE ON notification_outbox TO pantau_worker;
    CREATE POLICY notification_read ON notification_outbox FOR SELECT USING (
      workspace_id::text=current_setting('app.workspace_id',true) AND EXISTS(SELECT 1 FROM memberships m
      WHERE m.workspace_id=notification_outbox.workspace_id AND m.subject::text=current_setting('app.subject',true)));
    CREATE POLICY notification_worker ON notification_outbox TO pantau_worker USING(true) WITH CHECK(true);
    GRANT SELECT(subject,active) ON accounts TO pantau_worker;
    CREATE POLICY account_worker_status ON accounts FOR SELECT TO pantau_worker USING(true);
    CREATE TABLE password_resets (
      token_hash text PRIMARY KEY, subject uuid NOT NULL REFERENCES accounts(subject),
      expires_at timestamptz NOT NULL, used_at timestamptz, created_at timestamptz NOT NULL DEFAULT now()
    );
    ALTER TABLE password_resets ADD COLUMN encrypted_message text;
    ALTER TABLE password_resets ADD COLUMN delivery_status text NOT NULL DEFAULT 'queued'
      CHECK(delivery_status IN ('queued','sent','failed'));
    ALTER TABLE password_resets ADD COLUMN delivery_attempts int NOT NULL DEFAULT 0;
    ALTER TABLE password_resets ADD COLUMN next_attempt timestamptz NOT NULL DEFAULT now();
    CREATE INDEX password_reset_subject ON password_resets(subject);
    CREATE TABLE runtime_heartbeats (
      service text NOT NULL CHECK(service IN ('api','worker')), instance text NOT NULL,
      metrics jsonb NOT NULL, observed_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(service,instance)
    );
    ALTER TABLE runtime_heartbeats ENABLE ROW LEVEL SECURITY;
    ALTER TABLE runtime_heartbeats FORCE ROW LEVEL SECURITY;
    REVOKE ALL ON runtime_heartbeats FROM PUBLIC;
    GRANT SELECT,INSERT,UPDATE ON runtime_heartbeats TO pantau_app;
    GRANT SELECT,INSERT,UPDATE ON runtime_heartbeats TO pantau_worker;
    CREATE POLICY heartbeat_admin_read ON runtime_heartbeats FOR SELECT USING (
      current_setting('app.application_role',true)='ADMIN');
    CREATE POLICY heartbeat_api_write ON runtime_heartbeats FOR INSERT TO pantau_app WITH
      CHECK(service='api');
    CREATE POLICY heartbeat_api_update ON runtime_heartbeats FOR UPDATE TO pantau_app
      USING(service='api') WITH CHECK(service='api');
    CREATE POLICY heartbeat_worker ON runtime_heartbeats TO pantau_worker USING(service='worker')
      WITH CHECK(service='worker');
    ALTER TABLE analytical_runs DROP CONSTRAINT analytical_runs_status_check;
    ALTER TABLE analytical_runs ADD CONSTRAINT analytical_runs_status_check
      CHECK(status IN ('queued','running','succeeded','failed','cancelled'));
    CREATE FUNCTION pantau_admin_project_counts() RETURNS TABLE(subject uuid,project_count bigint)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    BEGIN
      IF current_setting('app.application_role',true)<>'ADMIN' OR NOT EXISTS(
        SELECT 1 FROM public.accounts a WHERE a.subject::text=current_setting('app.subject',true)
        AND a.active AND a.application_role='ADMIN') THEN
        RAISE insufficient_privilege;
      END IF;
      RETURN QUERY SELECT m.subject,count(DISTINCT p.id) FROM public.memberships m
      JOIN public.projects p ON p.workspace_id=m.workspace_id AND p.archived_at IS NULL GROUP BY m.subject;
    END $$;
    REVOKE ALL ON FUNCTION pantau_admin_project_counts() FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION pantau_admin_project_counts() TO pantau_app;
    """)
    for table in ("analytical_datasets",):
        op.execute(f"""GRANT UPDATE ON {table} TO pantau_app;
        CREATE POLICY scoped_update ON {table} FOR UPDATE USING (
          workspace_id::text=current_setting('app.workspace_id',true)
          AND current_setting('app.role',true) IN ('owner','analyst'))
        WITH CHECK(workspace_id::text=current_setting('app.workspace_id',true)
          AND current_setting('app.role',true) IN ('owner','analyst'));""")
    for table in ("project_resources", "operation_jobs"):
        op.execute(f"""ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE {table} FORCE ROW LEVEL SECURITY; REVOKE ALL ON {table} FROM PUBLIC;
        GRANT SELECT,INSERT,UPDATE ON {table} TO pantau_app;
        CREATE POLICY scoped_read ON {table} FOR SELECT USING (
          workspace_id::text=current_setting('app.workspace_id',true) AND EXISTS (
          SELECT 1 FROM memberships m WHERE m.workspace_id={table}.workspace_id
          AND m.subject::text=current_setting('app.subject',true)));
        CREATE POLICY scoped_write ON {table} FOR INSERT WITH CHECK (
          workspace_id::text=current_setting('app.workspace_id',true)
          AND current_setting('app.role',true) IN ('owner','analyst'));
        CREATE POLICY scoped_update ON {table} FOR UPDATE USING (
          workspace_id::text=current_setting('app.workspace_id',true)
          AND current_setting('app.role',true) IN ('owner','analyst')) WITH CHECK (
          workspace_id::text=current_setting('app.workspace_id',true)
          AND current_setting('app.role',true) IN ('owner','analyst'));
        GRANT SELECT,INSERT,UPDATE ON {table} TO pantau_worker;
        CREATE POLICY worker_access ON {table} TO pantau_worker USING(true) WITH CHECK(true);""")
    op.execute("""ALTER TABLE global_connectors ENABLE ROW LEVEL SECURITY;
    ALTER TABLE global_connectors FORCE ROW LEVEL SECURITY;
    REVOKE ALL ON global_connectors FROM PUBLIC;
    GRANT SELECT,INSERT,UPDATE ON global_connectors TO pantau_app;
    GRANT SELECT ON global_connectors TO pantau_worker;
    CREATE POLICY connector_read ON global_connectors FOR SELECT USING (
      current_setting('app.application_role',true)='ADMIN' OR
      (enabled AND current_setting('app.subject',true)<>''));
    CREATE POLICY connector_write ON global_connectors FOR ALL USING (
      current_setting('app.application_role',true)='ADMIN') WITH CHECK (
      current_setting('app.application_role',true)='ADMIN');
    CREATE POLICY connector_worker ON global_connectors FOR SELECT TO pantau_worker USING(true);
    ALTER TABLE password_resets ENABLE ROW LEVEL SECURITY;
    ALTER TABLE password_resets FORCE ROW LEVEL SECURITY;
    REVOKE ALL ON password_resets FROM PUBLIC;
    GRANT SELECT,INSERT,UPDATE ON password_resets TO pantau_app;
    CREATE POLICY reset_scope ON password_resets FOR ALL USING (
      subject::text=current_setting('app.subject',true)) WITH CHECK (
      subject::text=current_setting('app.subject',true));
    CREATE POLICY reset_lookup ON password_resets FOR SELECT USING (
      token_hash=current_setting('app.reset_lookup',true));
    GRANT SELECT,UPDATE ON password_resets TO pantau_worker;
    CREATE POLICY reset_worker ON password_resets TO pantau_worker USING(true) WITH CHECK(true);
    """)
    for table in ("analytical_datasets", "analytical_revisions", "analytical_records"):
        op.execute(f"""GRANT INSERT ON {table} TO pantau_worker;
        CREATE POLICY worker_insert ON {table} FOR INSERT TO pantau_worker WITH CHECK(true);""")


def downgrade():
    from sqlalchemy import text

    conn = op.get_bind()
    if not conn.execute(
        text("SELECT current_database()='pantau_test' AND inet_server_port()=55432")
    ).scalar_one():
        raise RuntimeError("Normal downgrade refused; use verified backup recovery.")
    op.execute("DROP FUNCTION IF EXISTS pantau_admin_project_counts()")
    for table in (
        "nlp_results",
        "notification_outbox",
        "runtime_heartbeats",
        "password_resets",
        "operation_jobs",
        "global_connectors",
        "project_resources",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table}")
    for table in ("analytical_datasets", "analytical_revisions", "analytical_records"):
        op.execute(
            f"DROP POLICY IF EXISTS worker_insert ON {table}; REVOKE INSERT ON {table} FROM pantau_worker"
        )
    op.execute("""DROP POLICY scoped_update ON analytical_datasets;
    DROP POLICY IF EXISTS account_worker_status ON accounts;
    REVOKE SELECT(subject,active) ON accounts FROM pantau_worker;
    ALTER TABLE analytical_datasets DROP CONSTRAINT IF EXISTS dataset_project_scope;
    ALTER TABLE analytical_dashboards DROP CONSTRAINT IF EXISTS dashboard_project_scope;
    REVOKE UPDATE ON analytical_datasets FROM pantau_app;
    ALTER TABLE analytical_datasets DROP COLUMN archived_at;
    ALTER TABLE analytical_dashboards DROP COLUMN archived_at;
    ALTER TABLE accounts DROP COLUMN preferences;
    ALTER TABLE ai_providers DROP COLUMN IF EXISTS configuration;
    REVOKE UPDATE(settings,archived_at) ON projects FROM pantau_app;
    ALTER TABLE projects DROP COLUMN settings;
    ALTER TABLE projects DROP COLUMN archived_at;
    ALTER TABLE analytical_runs DROP CONSTRAINT analytical_runs_status_check;
    ALTER TABLE analytical_runs ADD CONSTRAINT analytical_runs_status_check
      CHECK(status IN ('queued','running','succeeded','failed'));
    """)
