"""Permit the worker to enqueue actor-scoped scheduled training.

Revision ID: 0010_scheduled_training
Revises: 0009_v2_workflows
"""

from alembic import op

revision = "0010_scheduled_training"
down_revision = "0009_v2_workflows"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    GRANT INSERT ON analytical_runs, audit_events TO pantau_worker;
    CREATE POLICY worker_schedule_insert ON analytical_runs FOR INSERT TO pantau_worker
    WITH CHECK (
      workspace_id::text=current_setting('app.workspace_id',true)
      AND config->>'actor_subject'=current_setting('app.subject',true)
      AND status='queued'
      AND EXISTS(SELECT 1 FROM dev_identities d
        WHERE d.subject::text=current_setting('app.subject',true) AND d.active)
      AND NOT EXISTS(SELECT 1 FROM accounts a
        WHERE a.subject::text=current_setting('app.subject',true) AND NOT a.active)
      AND EXISTS(SELECT 1 FROM memberships m WHERE m.workspace_id=analytical_runs.workspace_id
        AND m.subject::text=current_setting('app.subject',true) AND m.role IN ('owner','analyst'))
      AND EXISTS(SELECT 1 FROM projects p WHERE p.id=analytical_runs.project_id
        AND p.workspace_id=analytical_runs.workspace_id AND p.archived_at IS NULL)
      AND EXISTS(SELECT 1 FROM analytical_revisions r JOIN analytical_datasets d ON d.id=r.dataset_id
        WHERE r.id=analytical_runs.revision_id AND r.project_id=analytical_runs.project_id
        AND r.workspace_id=analytical_runs.workspace_id AND d.archived_at IS NULL)
    );
    """)


def downgrade():
    op.execute("""
    DROP POLICY worker_schedule_insert ON analytical_runs;
    REVOKE INSERT ON analytical_runs, audit_events FROM pantau_worker;
    """)
