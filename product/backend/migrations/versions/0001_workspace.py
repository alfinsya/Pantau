"""M01: identitas dev, workspace, membership dan RLS."""

from alembic import op

revision = "0001_workspace"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE dev_identities (
            subject uuid PRIMARY KEY,
            display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 100),
            access_code_hash text UNIQUE NOT NULL,
            active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE workspaces (
            id uuid PRIMARY KEY,
            name text NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE memberships (
            workspace_id uuid NOT NULL REFERENCES workspaces(id),
            subject uuid NOT NULL REFERENCES dev_identities(subject),
            role text NOT NULL CHECK (role IN ('owner', 'analyst', 'viewer')),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, subject)
        );
        ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY;
        ALTER TABLE workspaces FORCE ROW LEVEL SECURITY;
        ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
        ALTER TABLE memberships FORCE ROW LEVEL SECURITY;

        CREATE POLICY membership_read ON memberships FOR SELECT USING (
            subject::text = current_setting('app.subject', true)
            OR (workspace_id::text = current_setting('app.workspace_id', true)
                AND current_setting('app.role', true) = 'owner')
        );
        CREATE POLICY membership_insert ON memberships FOR INSERT WITH CHECK (
            workspace_id::text = current_setting('app.workspace_id', true)
            AND current_setting('app.role', true) = 'owner'
        );
        CREATE POLICY membership_update ON memberships FOR UPDATE USING (
            workspace_id::text = current_setting('app.workspace_id', true)
            AND current_setting('app.role', true) = 'owner'
        ) WITH CHECK (
            workspace_id::text = current_setting('app.workspace_id', true)
            AND current_setting('app.role', true) = 'owner'
        );
        CREATE POLICY workspace_read ON workspaces FOR SELECT USING (
            EXISTS (SELECT 1 FROM memberships m WHERE m.workspace_id = id
                    AND m.subject::text = current_setting('app.subject', true))
        );
        CREATE POLICY workspace_insert ON workspaces FOR INSERT WITH CHECK (
            id::text = current_setting('app.workspace_id', true)
            AND current_setting('app.role', true) = 'owner'
        );

        REVOKE ALL ON dev_identities, workspaces, memberships FROM PUBLIC;
        GRANT USAGE ON SCHEMA public TO pantau_app;
        GRANT SELECT ON dev_identities TO pantau_app;
        GRANT SELECT, INSERT ON workspaces TO pantau_app;
        GRANT SELECT, INSERT, UPDATE ON memberships TO pantau_app;
        GRANT SELECT ON alembic_version TO pantau_app;
    """)


def downgrade():
    op.execute("DROP TABLE memberships; DROP TABLE workspaces; DROP TABLE dev_identities;")
