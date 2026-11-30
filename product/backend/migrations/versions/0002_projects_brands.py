"""M02: proyek, brand dan definisi aturan immutable dengan foreign key tenant-composite."""

from alembic import op

revision = "0002_projects_brands"
down_revision = "0001_workspace"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE projects (
            id uuid PRIMARY KEY,
            workspace_id uuid NOT NULL REFERENCES workspaces(id),
            name text NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
            timezone text NOT NULL DEFAULT 'Asia/Jakarta',
            version integer NOT NULL DEFAULT 1 CHECK (version > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (workspace_id, id)
        );
        CREATE TABLE brands (
            id uuid PRIMARY KEY,
            workspace_id uuid NOT NULL,
            project_id uuid NOT NULL,
            name text NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
            name_key text NOT NULL,
            current_rule_version integer NOT NULL DEFAULT 1 CHECK (current_rule_version > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (workspace_id, project_id) REFERENCES projects(workspace_id, id),
            UNIQUE (workspace_id, project_id, id),
            CONSTRAINT uq_brand_name UNIQUE (workspace_id, project_id, name_key)
        );
        CREATE TABLE brand_rule_versions (
            workspace_id uuid NOT NULL,
            project_id uuid NOT NULL,
            brand_id uuid NOT NULL,
            version integer NOT NULL CHECK (version > 0),
            brand_name text NOT NULL,
            aliases jsonb NOT NULL CHECK (jsonb_typeof(aliases)='array'),
            match_mode text NOT NULL CHECK (match_mode IN ('literal_tokens','confirmed_assignment')),
            normalized_terms jsonb NOT NULL CHECK (jsonb_typeof(normalized_terms)='array'),
            tokenized_terms jsonb NOT NULL CHECK (jsonb_typeof(tokenized_terms)='array'),
            normalizer_version text NOT NULL,
            tokenizer_version text NOT NULL,
            unicode_version text NOT NULL,
            created_by uuid NOT NULL REFERENCES dev_identities(subject),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, project_id, brand_id, version),
            FOREIGN KEY (workspace_id, project_id, brand_id)
                REFERENCES brands(workspace_id, project_id, id)
        );
        ALTER TABLE brands ADD CONSTRAINT fk_brand_current_rule
            FOREIGN KEY (workspace_id, project_id, id, current_rule_version)
            REFERENCES brand_rule_versions(workspace_id, project_id, brand_id, version)
            DEFERRABLE INITIALLY DEFERRED;
        CREATE INDEX ix_projects_workspace ON projects(workspace_id, created_at, id);
        CREATE INDEX ix_brands_project ON brands(workspace_id, project_id, created_at, id);

        CREATE FUNCTION prevent_brand_rule_mutation() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Versi aturan yang tersimpan tidak dapat diubah atau dihapus.'
                    USING ERRCODE='23514';
            END;
            $$;
        CREATE TRIGGER immutable_brand_rule BEFORE UPDATE OR DELETE ON brand_rule_versions
            FOR EACH ROW EXECUTE FUNCTION prevent_brand_rule_mutation();
    """)
    for table in ("projects", "brands", "brand_rule_versions"):
        # Identifiers below are fixed migration constants, never target/user data.
        op.execute(f"""
            ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
            ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
            CREATE POLICY tenant_read ON {table} FOR SELECT USING (
                EXISTS (SELECT 1 FROM memberships m WHERE m.workspace_id={table}.workspace_id
                        AND m.subject::text=current_setting('app.subject',true))
            );
            CREATE POLICY tenant_insert ON {table} FOR INSERT WITH CHECK (
                workspace_id::text=current_setting('app.workspace_id',true)
                AND current_setting('app.role',true) IN ('owner','analyst')
            );
            REVOKE ALL ON {table} FROM PUBLIC;
            GRANT SELECT,INSERT ON {table} TO pantau_app;
        """)
    for table in ("projects", "brands"):
        op.execute(f"""
            CREATE POLICY tenant_update ON {table} FOR UPDATE USING (
                workspace_id::text=current_setting('app.workspace_id',true)
                AND current_setting('app.role',true) IN ('owner','analyst')
            ) WITH CHECK (
                workspace_id::text=current_setting('app.workspace_id',true)
                AND current_setting('app.role',true) IN ('owner','analyst')
            );
        """)
    op.execute("""
        GRANT UPDATE(name,timezone,version,updated_at) ON projects TO pantau_app;
        GRANT UPDATE(name,name_key,current_rule_version,updated_at) ON brands TO pantau_app;
    """)


def downgrade():
    op.execute("""
        ALTER TABLE brands DROP CONSTRAINT fk_brand_current_rule;
        DROP TABLE brand_rule_versions;
        DROP FUNCTION prevent_brand_rule_mutation();
        DROP TABLE brands;
        DROP TABLE projects;
    """)
