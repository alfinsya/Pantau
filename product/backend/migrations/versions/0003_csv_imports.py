"""M03: durable CSV inputs/jobs and atomic, source-scoped mention publication."""

from alembic import op

revision = "0003_csv_imports"
down_revision = "0002_projects_brands"
branch_labels = None
depends_on = None

TABLES = (
    "source_connections",
    "jobs",
    "import_batches",
    "import_payloads",
    "row_issues",
    "mentions",
    "mention_versions",
    "import_publications",
)


def upgrade():
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='pantau_worker') THEN
                CREATE ROLE pantau_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
            END IF;
        END $$;
        CREATE TABLE source_connections (
            id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
            name text NOT NULL CHECK (length(name) BETWEEN 1 AND 100), provider text NOT NULL,
            mode text NOT NULL DEFAULT 'csv_import' CHECK (mode='csv_import'),
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','inactive')),
            permission_note text NOT NULL DEFAULT '', retention_note text NOT NULL DEFAULT '',
            created_at timestamptz NOT NULL DEFAULT now(), last_ingested_at timestamptz,
            UNIQUE(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id)
        );
        CREATE TABLE jobs (
            id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
            created_by uuid NOT NULL REFERENCES dev_identities(subject), kind text NOT NULL
            CHECK(kind='csv_import'),
            status text NOT NULL DEFAULT 'queued' CHECK(status IN
            ('queued','running','succeeded','failed','retrying')),
            operation text NOT NULL DEFAULT 'csv_import_v1', idempotency_key text NOT NULL, payload_hash
            text NOT NULL,
            attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 4),
            available_at timestamptz NOT NULL DEFAULT now(), lease_token uuid, lease_until timestamptz,
            progress integer NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 100), error_code text,
            created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz,
            UNIQUE(workspace_id,operation,idempotency_key), UNIQUE(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id)
        );
        CREATE TABLE import_batches (
            id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL, source_id uuid NOT
            NULL,
            job_id uuid NOT NULL UNIQUE, file_hash text NOT NULL, schema_version text NOT NULL
            CHECK(schema_version='1'),
            import_timezone text, total_rows integer NOT NULL CHECK(total_rows BETWEEN 0 AND 50000),
            status text NOT NULL DEFAULT 'queued' CHECK(status IN
            ('queued','running','succeeded','failed','retrying')),
            accepted_count integer NOT NULL DEFAULT 0 CHECK(accepted_count>=0),
            duplicate_count integer NOT NULL DEFAULT 0 CHECK(duplicate_count>=0),
            rejected_count integer NOT NULL DEFAULT 0 CHECK(rejected_count>=0),
            publication_id uuid, created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz,
            UNIQUE(workspace_id,project_id,id), UNIQUE(workspace_id,project_id,source_id,id),
            FOREIGN KEY(workspace_id,project_id,source_id) REFERENCES
            source_connections(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id,job_id) REFERENCES jobs(workspace_id,project_id,id)
        );
        CREATE TABLE import_payloads (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, batch_id uuid PRIMARY KEY,
            data bytea NOT NULL CHECK(octet_length(data)<=10485760), expires_at timestamptz NOT NULL,
            FOREIGN KEY(workspace_id,project_id,batch_id) REFERENCES
            import_batches(workspace_id,project_id,id)
        );
        CREATE TABLE row_issues (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, batch_id uuid NOT NULL,
            row_number integer NOT NULL CHECK(row_number>1), code text NOT NULL, field text NOT NULL,
            message text NOT NULL,
            PRIMARY KEY(batch_id,row_number),
            FOREIGN KEY(workspace_id,project_id,batch_id) REFERENCES
            import_batches(workspace_id,project_id,id)
        );
        CREATE TABLE mentions (
            id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL, source_id uuid NOT
            NULL,
            identity_kind text NOT NULL CHECK(identity_kind IN ('external_id','canonical_url')),
            identity_value text NOT NULL,
            current_version integer NOT NULL CHECK(current_version>0), created_at timestamptz NOT NULL
            DEFAULT now(),
            UNIQUE(workspace_id,source_id,identity_kind,identity_value),
            UNIQUE(workspace_id,project_id,source_id,id),
            FOREIGN KEY(workspace_id,project_id,source_id) REFERENCES
            source_connections(workspace_id,project_id,id)
        );
        CREATE TABLE mention_versions (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, source_id uuid NOT NULL, mention_id uuid
            NOT NULL,
            version integer NOT NULL CHECK(version>0), text text NOT NULL CHECK(length(text)>0), source_url
            text,
            published_at timestamptz NOT NULL, ingested_at timestamptz NOT NULL DEFAULT now(), language text,
            imported_sentiment text CHECK(imported_sentiment IN ('positive','negative','neutral','unknown')),
            reach_estimate numeric CHECK(reach_estimate>=0), reach_definition text, reach_provider text,
            content_hash text NOT NULL, batch_id uuid NOT NULL,
            PRIMARY KEY(workspace_id,project_id,source_id,mention_id,version),
            FOREIGN KEY(workspace_id,project_id,source_id,mention_id)
                REFERENCES mentions(workspace_id,project_id,source_id,id),
            FOREIGN KEY(workspace_id,project_id,source_id,batch_id)
                REFERENCES import_batches(workspace_id,project_id,source_id,id)
        );
        ALTER TABLE mentions ADD CONSTRAINT fk_mention_head
            FOREIGN KEY(workspace_id,project_id,source_id,id,current_version)
            REFERENCES mention_versions(workspace_id,project_id,source_id,mention_id,version)
            DEFERRABLE INITIALLY DEFERRED;
        CREATE TRIGGER immutable_mention_version BEFORE UPDATE OR DELETE ON mention_versions
            FOR EACH ROW EXECUTE FUNCTION prevent_brand_rule_mutation();
        CREATE TABLE import_publications (
            id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
            batch_id uuid NOT NULL UNIQUE, created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id,batch_id) REFERENCES
            import_batches(workspace_id,project_id,id)
        );
        ALTER TABLE import_batches ADD CONSTRAINT fk_import_publication
            FOREIGN KEY(workspace_id,project_id,publication_id) REFERENCES
            import_publications(workspace_id,project_id,id);
        CREATE INDEX ix_job_claim ON jobs(available_at,created_at) WHERE status IN
        ('queued','retrying','running');
        CREATE INDEX ix_import_history ON import_batches(workspace_id,project_id,created_at DESC,id);
        CREATE INDEX ix_source_project ON source_connections(workspace_id,project_id);
        GRANT USAGE ON SCHEMA public TO pantau_worker;
        GRANT SELECT ON memberships,dev_identities,alembic_version TO pantau_worker;
    """)
    for table in TABLES:
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            REVOKE ALL ON {table} FROM PUBLIC;
            CREATE POLICY tenant_read ON {table} FOR SELECT USING (
                EXISTS (SELECT 1 FROM memberships m WHERE m.workspace_id={table}.workspace_id
                        AND m.subject::text=current_setting('app.subject',true))
            );
            CREATE POLICY worker_access ON {table} TO pantau_worker USING (true) WITH CHECK (true);
            GRANT SELECT ON {table} TO pantau_app;
            GRANT SELECT,INSERT,UPDATE,DELETE ON {table} TO pantau_worker;
        """)
    for table in ("source_connections", "jobs", "import_batches", "import_payloads"):
        op.execute(f"""
            CREATE POLICY tenant_insert ON {table} FOR INSERT WITH CHECK (
                workspace_id::text=current_setting('app.workspace_id',true)
                AND current_setting('app.role',true) IN ('owner','analyst')
            );
            GRANT INSERT ON {table} TO pantau_app;
        """)
    op.execute("""
        REVOKE SELECT ON import_payloads FROM pantau_app;
        REVOKE UPDATE,DELETE ON mention_versions,import_publications FROM pantau_worker;
    """)


def downgrade():
    op.execute("ALTER TABLE import_batches DROP CONSTRAINT fk_import_publication")
    op.execute("ALTER TABLE mentions DROP CONSTRAINT fk_mention_head")
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
