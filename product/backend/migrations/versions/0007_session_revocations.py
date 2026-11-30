"""Persist logout revocations for development sessions."""

from alembic import op

revision = "0007_session_revocations"
down_revision = "0006_reports"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE session_revocations (
            subject uuid NOT NULL REFERENCES dev_identities(subject) ON DELETE CASCADE,
            token_hash char(64) NOT NULL,
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(subject, token_hash)
        );
        ALTER TABLE session_revocations ENABLE ROW LEVEL SECURITY;
        ALTER TABLE session_revocations FORCE ROW LEVEL SECURITY;
        REVOKE ALL ON session_revocations FROM PUBLIC;
        GRANT SELECT, INSERT ON session_revocations TO pantau_app;
        CREATE POLICY session_revocations_read ON session_revocations FOR SELECT USING (
            subject::text = current_setting('app.subject', true));
        CREATE POLICY session_revocations_insert ON session_revocations FOR INSERT WITH CHECK (
            subject::text = current_setting('app.subject', true));
    """)


def downgrade():
    op.execute("DROP TABLE session_revocations")
