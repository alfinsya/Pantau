"""M05: pinned snapshot manifests and independently leased block jobs."""

from alembic import op

revision = "0005_query_snapshots"
down_revision = "0004_provenance"
branch_labels = None
depends_on = None
TABLES = ("query_snapshots", "snapshot_mentions", "snapshot_blocks", "snapshot_requests")


def upgrade():
    op.execute("""
        ALTER TABLE jobs DROP CONSTRAINT jobs_kind_check;
        ALTER TABLE jobs ADD CONSTRAINT jobs_kind_check CHECK(kind IN ('csv_import','snapshot_block'));
        CREATE TABLE query_snapshots (
            id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
            dataset_revision_id uuid NOT NULL, canonical_filters jsonb NOT NULL, filter_hash text NOT NULL,
            metric_version text NOT NULL, timezone text NOT NULL, start_at timestamptz NOT NULL,
            end_at timestamptz NOT NULL, source_coverage jsonb NOT NULL,
            created_by uuid NOT NULL REFERENCES dev_identities(subject),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(), as_of timestamptz NOT NULL,
            build_status text NOT NULL DEFAULT 'building' CHECK(build_status IN
                ('building','complete','failed')),
            partial_failure boolean NOT NULL DEFAULT false, supersedes_id uuid,
            publication_xid xid8 NOT NULL DEFAULT pg_current_xact_id(),
            CHECK(start_at<end_at), UNIQUE(workspace_id,project_id,id),
            UNIQUE(workspace_id,project_id,id,dataset_revision_id),
            FOREIGN KEY(workspace_id,project_id,dataset_revision_id)
                REFERENCES dataset_revisions(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id,supersedes_id)
                REFERENCES query_snapshots(workspace_id,project_id,id)
        );
        ALTER TABLE dataset_revision_items ADD CONSTRAINT uq_revision_item_pin
            UNIQUE(workspace_id,project_id,revision_id,source_id,mention_id,mention_version_id,
                   assessment_id,association_set_id);
        CREATE TABLE snapshot_mentions (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, snapshot_id uuid NOT NULL,
            dataset_revision_id uuid NOT NULL, source_id uuid NOT NULL, mention_id uuid NOT NULL,
            mention_version_id uuid NOT NULL, assessment_id uuid NOT NULL, association_set_id uuid NOT NULL,
            PRIMARY KEY(snapshot_id,mention_id),
            FOREIGN KEY(workspace_id,project_id,snapshot_id,dataset_revision_id)
                REFERENCES query_snapshots(workspace_id,project_id,id,dataset_revision_id),
            FOREIGN KEY(workspace_id,project_id,dataset_revision_id,source_id,mention_id,mention_version_id,
                        assessment_id,association_set_id)
                REFERENCES dataset_revision_items(workspace_id,project_id,revision_id,source_id,mention_id,
                                                  mention_version_id,assessment_id,association_set_id)
        );
        CREATE TABLE snapshot_blocks (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, snapshot_id uuid NOT NULL,
            block_type text NOT NULL CHECK(block_type IN ('overview','trend','sentiment','sources')),
            job_id uuid NOT NULL UNIQUE, schema_version integer NOT NULL DEFAULT 1,
            status text NOT NULL DEFAULT 'pending' CHECK(status IN
                ('pending','running','ready','empty','unavailable','error')),
            data jsonb, provenance jsonb NOT NULL, warnings jsonb NOT NULL DEFAULT '[]',
            error_code text, retryable boolean NOT NULL DEFAULT false,
            started_at timestamptz, finished_at timestamptz, deadline timestamptz NOT NULL,
            PRIMARY KEY(snapshot_id,block_type),
            FOREIGN KEY(workspace_id,project_id,snapshot_id) REFERENCES
                query_snapshots(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id,job_id) REFERENCES jobs(workspace_id,project_id,id),
            CHECK ((status IN ('ready','empty') AND data IS NOT NULL)
                OR (status NOT IN ('ready','empty') AND data IS NULL))
        );
        CREATE TABLE snapshot_requests (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, idempotency_key text NOT NULL,
            payload_hash text NOT NULL, snapshot_id uuid NOT NULL, created_at timestamptz NOT NULL
                DEFAULT now(),
            PRIMARY KEY(workspace_id,idempotency_key),
            FOREIGN KEY(workspace_id,project_id,snapshot_id) REFERENCES
                query_snapshots(workspace_id,project_id,id)
        );
        CREATE INDEX ix_snapshot_project ON query_snapshots(workspace_id,project_id,created_at DESC);
        CREATE INDEX ix_snapshot_block_deadline ON snapshot_blocks(deadline) WHERE status IN
            ('pending','running');
        CREATE FUNCTION enforce_snapshot_membership() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM query_snapshots s WHERE s.id=NEW.snapshot_id
                AND s.publication_xid=pg_current_xact_id()) THEN
                RAISE EXCEPTION 'Keanggotaan snapshot sudah tertutup.' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END; $$;
        CREATE TRIGGER closed_snapshot_membership BEFORE INSERT ON snapshot_mentions
            FOR EACH ROW EXECUTE FUNCTION enforce_snapshot_membership();
        CREATE TRIGGER immutable_snapshot_mentions BEFORE UPDATE OR DELETE ON snapshot_mentions
            FOR EACH ROW EXECUTE FUNCTION prevent_brand_rule_mutation();
        CREATE TRIGGER immutable_snapshot_requests BEFORE UPDATE OR DELETE ON snapshot_requests
            FOR EACH ROW EXECUTE FUNCTION prevent_brand_rule_mutation();
        CREATE FUNCTION guard_snapshot_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='DELETE' OR OLD.build_status<>'building' OR
               (to_jsonb(NEW)-'build_status'-'partial_failure') IS DISTINCT FROM
               (to_jsonb(OLD)-'build_status'-'partial_failure') OR
               NEW.build_status NOT IN ('complete','failed') THEN
                RAISE EXCEPTION 'Snapshot tidak dapat diubah.' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END; $$;
        CREATE TRIGGER immutable_snapshot BEFORE UPDATE OR DELETE ON query_snapshots
            FOR EACH ROW EXECUTE FUNCTION guard_snapshot_update();
        CREATE FUNCTION guard_block_update() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='DELETE' OR OLD.status IN ('ready','empty','unavailable','error') OR
               (to_jsonb(NEW)-'status'-'data'-'warnings'-'error_code'-'retryable'-'started_at'-'finished_at')
                 IS DISTINCT FROM
               (to_jsonb(OLD)-'status'-'data'-'warnings'-'error_code'-'retryable'
                  -'started_at'-'finished_at') OR
               NOT ((OLD.status='pending' AND NEW.status IN ('running','error')) OR
                    (OLD.status='running' AND NEW.status IN
                        ('pending','ready','empty','unavailable','error'))) THEN
                RAISE EXCEPTION 'Transisi blok tidak sah.' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END; $$;
        CREATE TRIGGER closed_snapshot_blocks BEFORE INSERT ON snapshot_blocks
            FOR EACH ROW EXECUTE FUNCTION enforce_snapshot_membership();
        CREATE TRIGGER immutable_terminal_block BEFORE UPDATE OR DELETE ON snapshot_blocks
            FOR EACH ROW EXECUTE FUNCTION guard_block_update();
    """)
    for table in TABLES:
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            REVOKE ALL ON {table} FROM PUBLIC;
            GRANT SELECT,INSERT ON {table} TO pantau_app,pantau_worker;
            CREATE POLICY tenant_read ON {table} FOR SELECT USING (
                EXISTS(SELECT 1 FROM memberships m WHERE m.workspace_id={table}.workspace_id
                       AND m.subject::text=current_setting('app.subject',true)));
            CREATE POLICY tenant_write ON {table} FOR INSERT WITH CHECK (
                workspace_id::text=current_setting('app.workspace_id',true)
                AND current_setting('app.role',true) IN ('owner','analyst'));
            CREATE POLICY worker_access ON {table} TO pantau_worker USING(true) WITH CHECK(true);
        """)
    op.execute("""
        GRANT UPDATE(build_status,partial_failure) ON query_snapshots TO pantau_worker;
        GRANT UPDATE(status,data,warnings,error_code,retryable,started_at,finished_at)
            ON snapshot_blocks TO pantau_worker;
    """)


def downgrade():
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
    op.execute("""
        DROP FUNCTION enforce_snapshot_membership(); DROP FUNCTION guard_snapshot_update();
        DROP FUNCTION guard_block_update();
        ALTER TABLE dataset_revision_items DROP CONSTRAINT uq_revision_item_pin;
        ALTER TABLE jobs DROP CONSTRAINT jobs_kind_check;
        ALTER TABLE jobs ADD CONSTRAINT jobs_kind_check CHECK(kind='csv_import');
    """)
