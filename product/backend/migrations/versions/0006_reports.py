"""M08 report revisions: isolated test migration; not activated on normal database."""

from alembic import op

revision = "0006_reports"
down_revision = "0005_query_snapshots"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE reports (
            id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
            current_revision integer NOT NULL CHECK(current_revision>0),
            created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id)
        );
        CREATE TABLE report_revisions (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, report_id uuid NOT NULL,
            revision integer NOT NULL CHECK(revision>0),
            title text NOT NULL CHECK(length(title) BETWEEN 1 AND 100),
            snapshot_id uuid NOT NULL, blocks jsonb NOT NULL CHECK(jsonb_typeof(blocks)='array'),
            actor uuid NOT NULL REFERENCES dev_identities(subject),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(workspace_id,project_id,report_id,revision),
            FOREIGN KEY(workspace_id,project_id,report_id) REFERENCES reports(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id,snapshot_id)
                REFERENCES query_snapshots(workspace_id,project_id,id)
        );
        ALTER TABLE reports ADD CONSTRAINT fk_report_head
            FOREIGN KEY(workspace_id,project_id,id,current_revision)
            REFERENCES report_revisions(workspace_id,project_id,report_id,revision)
            DEFERRABLE INITIALLY DEFERRED;
        CREATE TABLE report_operations (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, operation text NOT NULL,
            idempotency_key text NOT NULL, payload_hash text NOT NULL,
            report_id uuid NOT NULL, revision integer NOT NULL,
            PRIMARY KEY(workspace_id,operation,idempotency_key),
            FOREIGN KEY(workspace_id,project_id,report_id,revision)
                REFERENCES report_revisions(workspace_id,project_id,report_id,revision)
        );
        CREATE FUNCTION guard_report_revision_insert() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE head integer;
        BEGIN
            SELECT current_revision INTO head FROM reports WHERE id=NEW.report_id FOR UPDATE;
            IF NEW.actor::text IS DISTINCT FROM current_setting('app.subject',true) OR head IS NULL OR
               (NEW.revision<>head+1 AND NOT (head=1 AND NEW.revision=1)) OR
               (NEW.revision=head+1 AND NOT EXISTS (SELECT 1 FROM report_revisions
                   WHERE report_id=NEW.report_id AND revision=head)) THEN
                RAISE EXCEPTION 'Versi laporan tidak valid' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $$;
        CREATE FUNCTION seal_report_revision() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS(SELECT 1 FROM reports WHERE id=NEW.report_id
                AND current_revision>=NEW.revision) THEN
                RAISE EXCEPTION 'Versi laporan belum dipublikasikan' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER guard_report_revision BEFORE INSERT ON report_revisions
            FOR EACH ROW EXECUTE FUNCTION guard_report_revision_insert();
        CREATE CONSTRAINT TRIGGER seal_report_revision AFTER INSERT ON report_revisions
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION seal_report_revision();
        CREATE TRIGGER immutable_report_revisions BEFORE UPDATE OR DELETE ON report_revisions
            FOR EACH ROW EXECUTE FUNCTION prevent_brand_rule_mutation();
        CREATE INDEX ix_reports_project ON reports(workspace_id,project_id,updated_at DESC,id);
    """)
    for table in ("reports", "report_revisions", "report_operations"):
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            REVOKE ALL ON {table} FROM PUBLIC;
            GRANT SELECT,INSERT ON {table} TO pantau_app;
            CREATE POLICY tenant_read ON {table} FOR SELECT USING (
                EXISTS (SELECT 1 FROM memberships m WHERE m.workspace_id={table}.workspace_id
                    AND m.subject::text=current_setting('app.subject',true)));
            CREATE POLICY tenant_insert ON {table} FOR INSERT WITH CHECK (
                workspace_id::text=current_setting('app.workspace_id',true)
                AND current_setting('app.role',true) IN ('owner','analyst'));
        """)
    op.execute("""
        GRANT UPDATE(current_revision,updated_at) ON reports TO pantau_app;
        CREATE POLICY tenant_update ON reports FOR UPDATE USING (
            workspace_id::text=current_setting('app.workspace_id',true)
            AND current_setting('app.role',true) IN ('owner','analyst')) WITH CHECK (
            workspace_id::text=current_setting('app.workspace_id',true)
            AND current_setting('app.role',true) IN ('owner','analyst'));
    """)


def downgrade():
    op.execute("DROP TABLE report_operations")
    op.execute("ALTER TABLE reports DROP CONSTRAINT fk_report_head")
    op.execute("DROP TABLE report_revisions")
    op.execute("DROP TABLE reports")
    op.execute("DROP FUNCTION guard_report_revision_insert(); DROP FUNCTION seal_report_revision()")
