"""M04: immutable assessments, brand association sets and closed dataset manifests."""

from alembic import op

revision = "0004_provenance"
down_revision = "0003_csv_imports"
branch_labels = None
depends_on = None
TABLES = (
    "sentiment_assessments",
    "association_sets",
    "brand_mentions",
    "dataset_revisions",
    "dataset_revision_items",
    "provenance_operations",
)


def upgrade():
    op.execute("""
        ALTER TABLE mention_versions ADD COLUMN id uuid NOT NULL DEFAULT gen_random_uuid();
        ALTER TABLE mention_versions ADD CONSTRAINT uq_mv_opaque
        UNIQUE(workspace_id,project_id,source_id,mention_id,id);
        ALTER TABLE mention_versions ADD CONSTRAINT uq_mv_id UNIQUE(id);
        CREATE TABLE sentiment_assessments (
            id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL, source_id uuid NOT
            NULL,
            mention_id uuid NOT NULL, mention_version_id uuid NOT NULL, version integer NOT NULL
            CHECK(version>0),
            label text NOT NULL CHECK(label IN ('positive','negative','neutral','unknown')),
            method text NOT NULL CHECK(method IN ('imported','manual')),
            batch_id uuid NOT NULL, actor uuid REFERENCES dev_identities(subject),
            confidence numeric CHECK(confidence BETWEEN 0 AND 1), language text,
            model_version text CHECK(model_version IS NULL), rule_version text CHECK(rule_version IS NULL),
            assessed_at timestamptz NOT NULL DEFAULT now(),
            CHECK((method='manual' AND actor IS NOT NULL) OR (method='imported' AND actor IS NULL)),
            CHECK(confidence IS NULL),
            UNIQUE(mention_version_id,version),
            UNIQUE(workspace_id,project_id,source_id,mention_id,mention_version_id,id),
            FOREIGN KEY(workspace_id,project_id,source_id,mention_id,mention_version_id)
                REFERENCES mention_versions(workspace_id,project_id,source_id,mention_id,id),
            FOREIGN KEY(workspace_id,project_id,source_id,batch_id)
                REFERENCES import_batches(workspace_id,project_id,source_id,id)
        );
        CREATE UNIQUE INDEX uq_imported_assessment ON sentiment_assessments(mention_version_id) WHERE
        method='imported';
        CREATE TABLE association_sets (
            id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL, source_id uuid NOT
            NULL,
            mention_id uuid NOT NULL, mention_version_id uuid NOT NULL,
            revision integer NOT NULL CHECK(revision>0), evaluated_rules jsonb NOT NULL,
            actor uuid REFERENCES dev_identities(subject), created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE(mention_version_id,revision), UNIQUE(workspace_id,project_id,id),
            UNIQUE(workspace_id,project_id,source_id,mention_id,mention_version_id,id),
            FOREIGN KEY(workspace_id,project_id,source_id,mention_id,mention_version_id)
                REFERENCES mention_versions(workspace_id,project_id,source_id,mention_id,id)
        );
        CREATE TABLE brand_mentions (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, association_set_id uuid NOT NULL,
            brand_id uuid NOT NULL, rule_version integer NOT NULL,
            method text NOT NULL CHECK(method IN ('literal_tokens','confirmed_assignment')),
            PRIMARY KEY(association_set_id,brand_id),
            FOREIGN KEY(workspace_id,project_id,association_set_id)
                REFERENCES association_sets(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id,brand_id,rule_version)
                REFERENCES brand_rule_versions(workspace_id,project_id,brand_id,version)
        );
        CREATE TABLE dataset_revisions (
            id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
            revision bigint NOT NULL CHECK(revision>0), parent_id uuid,
            reason text NOT NULL CHECK(reason IN
            ('import','manual_assessment','brand_association','legacy_bootstrap')),
            status text NOT NULL DEFAULT 'committed' CHECK(status='committed'),
            import_publication_id uuid, actor uuid REFERENCES dev_identities(subject),
            project_timezone text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
            published_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE(workspace_id,project_id,id), UNIQUE(project_id,revision),
            FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id),
            FOREIGN KEY(workspace_id,project_id,parent_id) REFERENCES
            dataset_revisions(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id,import_publication_id)
                REFERENCES import_publications(workspace_id,project_id,id)
        );
        CREATE UNIQUE INDEX uq_revision_publication ON dataset_revisions(import_publication_id)
            WHERE import_publication_id IS NOT NULL;
        CREATE TABLE dataset_revision_items (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, revision_id uuid NOT NULL,
            source_id uuid NOT NULL, mention_id uuid NOT NULL, mention_version_id uuid NOT NULL,
            assessment_id uuid NOT NULL, association_set_id uuid NOT NULL,
            PRIMARY KEY(revision_id,mention_id),
            FOREIGN KEY(workspace_id,project_id,revision_id) REFERENCES
            dataset_revisions(workspace_id,project_id,id),
            FOREIGN KEY(workspace_id,project_id,source_id,mention_id,mention_version_id,assessment_id)
                REFERENCES
                sentiment_assessments(workspace_id,project_id,source_id,mention_id,mention_version_id,id),
            FOREIGN KEY(workspace_id,project_id,source_id,mention_id,mention_version_id,association_set_id)
                REFERENCES
                association_sets(workspace_id,project_id,source_id,mention_id,mention_version_id,id)
        );
        CREATE TABLE provenance_operations (
            workspace_id uuid NOT NULL, project_id uuid NOT NULL, operation text NOT NULL,
            idempotency_key text NOT NULL, payload_hash text NOT NULL, response jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(workspace_id,operation,idempotency_key),
            FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id)
        );
        CREATE INDEX ix_assessment_history ON sentiment_assessments(mention_version_id,version DESC);
        CREATE INDEX ix_association_history ON association_sets(mention_version_id,revision DESC);
        CREATE INDEX ix_revision_project ON dataset_revisions(workspace_id,project_id,revision DESC);
        CREATE INDEX ix_revision_items ON
        dataset_revision_items(workspace_id,project_id,revision_id,mention_id);
        GRANT SELECT ON projects,brands,brand_rule_versions TO pantau_worker;
        CREATE POLICY worker_rule_read ON projects FOR SELECT TO pantau_worker USING (true);
        CREATE POLICY worker_rule_read ON brands FOR SELECT TO pantau_worker USING (true);
        CREATE POLICY worker_rule_read ON brand_rule_versions FOR SELECT TO pantau_worker USING (true);
    """)
    for table in TABLES:
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            REVOKE ALL ON {table} FROM PUBLIC;
            GRANT SELECT,INSERT ON {table} TO pantau_app,pantau_worker;
            CREATE POLICY tenant_read ON {table} FOR SELECT USING (
                EXISTS(SELECT 1 FROM memberships m WHERE m.workspace_id={table}.workspace_id
                    AND m.subject::text=current_setting('app.subject',true))
            );
            CREATE POLICY tenant_write ON {table} FOR INSERT WITH CHECK (
                workspace_id::text=current_setting('app.workspace_id',true)
                AND current_setting('app.role',true) IN ('owner','analyst')
            );
            CREATE POLICY worker_access ON {table} TO pantau_worker USING(true) WITH CHECK(true);
            CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON {table}
                FOR EACH ROW EXECUTE FUNCTION prevent_brand_rule_mutation();
        """)
    # A manifest can only be populated in the transaction that creates its revision.
    # This blocks later INSERT from silently extending an already-published manifest.
    op.execute("""
        ALTER TABLE dataset_revisions ADD COLUMN publication_xid xid8 NOT NULL DEFAULT pg_current_xact_id();
        CREATE FUNCTION enforce_open_manifest() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS(SELECT 1 FROM dataset_revisions r WHERE r.id=NEW.revision_id
                AND r.publication_xid=pg_current_xact_id()) THEN
                RAISE EXCEPTION 'Manifest revisi yang terbit sudah tertutup.' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END; $$;
        CREATE TRIGGER closed_manifest BEFORE INSERT ON dataset_revision_items
            FOR EACH ROW EXECUTE FUNCTION enforce_open_manifest();
        ALTER TABLE association_sets ADD COLUMN publication_xid xid8 NOT NULL DEFAULT pg_current_xact_id();
        CREATE FUNCTION enforce_open_association() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS(SELECT 1 FROM association_sets s WHERE s.id=NEW.association_set_id
                AND s.publication_xid=pg_current_xact_id()) THEN
                RAISE EXCEPTION 'Set asosiasi yang terbit sudah tertutup.' USING ERRCODE='23514';
            END IF;
            RETURN NEW;
        END; $$;
        CREATE TRIGGER closed_association BEFORE INSERT ON brand_mentions
            FOR EACH ROW EXECUTE FUNCTION enforce_open_association();
    """)


def downgrade():
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE {table}")
    op.execute("DROP FUNCTION enforce_open_manifest(); DROP FUNCTION enforce_open_association();")
    for table in ("projects", "brands", "brand_rule_versions"):
        op.execute(f"DROP POLICY worker_rule_read ON {table}; REVOKE SELECT ON {table} FROM pantau_worker")
    op.execute("ALTER TABLE mention_versions DROP CONSTRAINT uq_mv_opaque")
    op.execute("ALTER TABLE mention_versions DROP CONSTRAINT uq_mv_id")
    op.execute("ALTER TABLE mention_versions DROP COLUMN id")
