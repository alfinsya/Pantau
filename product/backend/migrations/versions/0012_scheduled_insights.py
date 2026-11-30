"""Lease-scoped AI credentials and shared quota for scheduled insights.

The worker receives no general SELECT privilege on provider credentials or rate counters.
"""

from alembic import op
from sqlalchemy import text

revision = "0012_scheduled_insights"
down_revision = "0011_project_access"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE FUNCTION pantau_insight_job_providers(target uuid, lease uuid)
      RETURNS SETOF jsonb LANGUAGE sql STABLE SECURITY DEFINER
      SET search_path=pg_catalog,public SET row_security=off AS $$
      WITH authorized AS (
        SELECT r.configuration FROM public.operation_jobs j
        JOIN public.project_resources r ON r.id=j.resource_id
          AND r.project_id=j.project_id AND r.workspace_id=j.workspace_id
        JOIN public.projects p ON p.id=j.project_id AND p.archived_at IS NULL
        JOIN public.dev_identities d ON d.subject=r.created_by AND d.active
        LEFT JOIN public.accounts a ON a.subject=d.subject
        JOIN public.memberships m ON m.subject=d.subject AND m.workspace_id=j.workspace_id
        LEFT JOIN public.project_acl acl ON acl.project_id=j.project_id
        LEFT JOIN public.project_members pm ON pm.project_id=j.project_id AND pm.subject=d.subject
        WHERE j.id=target AND j.lease_token=lease AND j.status='running' AND j.lease_until>now()
        AND j.configuration->>'resource_version'=r.version::text
        AND j.kind='report' AND r.kind='report' AND r.configuration->>'task'='insight'
        AND r.archived_at IS NULL AND r.configuration->>'enabled'='true' AND coalesce(a.active,true)
        AND m.role IN ('owner','analyst')
        AND (m.role='owner' OR NOT coalesce(acl.restricted,false) OR pm.role='analyst')
        AND EXISTS(SELECT 1 FROM public.analytical_datasets ds
          WHERE ds.id::text=r.configuration->>'dataset_id' AND ds.project_id=j.project_id
          AND ds.archived_at IS NULL)
      ), primary_provider AS (
        SELECT v.* FROM public.ai_providers v JOIN authorized x
          ON v.id::text=x.configuration->>'provider_id'
        WHERE v.enabled AND v.encrypted_key<>''
      )
      SELECT to_jsonb(v) FROM public.ai_providers v CROSS JOIN primary_provider primary_config
      WHERE v.enabled AND v.encrypted_key<>'' AND (v.id=primary_config.id OR v.id::text IN (
        SELECT jsonb_array_elements_text(coalesce(primary_config.configuration->'fallback_ids','[]'))))
      ORDER BY (v.id=primary_config.id) DESC,
        array_position(ARRAY(SELECT jsonb_array_elements_text(
          coalesce(primary_config.configuration->'fallback_ids','[]'))),v.id::text),v.id;
    $$;
    REVOKE ALL ON FUNCTION pantau_insight_job_providers(uuid,uuid) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION pantau_insight_job_providers(uuid,uuid) TO pantau_worker;
    CREATE FUNCTION pantau_consume_insight_job(target uuid, lease uuid)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
      SET search_path=pg_catalog,public SET row_security=off AS $$
    DECLARE actor uuid; hashed text; started timestamptz; used integer;
    BEGIN
      IF NOT EXISTS(SELECT 1 FROM public.pantau_insight_job_providers(target,lease)) THEN
        RETURN false;
      END IF;
      SELECT r.created_by INTO actor FROM public.operation_jobs j
        JOIN public.project_resources r ON r.id=j.resource_id WHERE j.id=target;
      hashed:=encode(sha256(convert_to('ai-subject:'||actor::text,'UTF8')),'hex');
      INSERT INTO public.login_limits(key_hash) VALUES(hashed) ON CONFLICT DO NOTHING;
      SELECT failures,window_start INTO used,started FROM public.login_limits
        WHERE key_hash=hashed FOR UPDATE;
      IF now()-started>=interval '60 seconds' THEN
        UPDATE public.login_limits SET failures=1,window_start=now() WHERE key_hash=hashed;
      ELSIF used>=10 THEN
        RETURN false;
      ELSE
        UPDATE public.login_limits SET failures=failures+1 WHERE key_hash=hashed;
      END IF;
      RETURN true;
    END $$;
    REVOKE ALL ON FUNCTION pantau_consume_insight_job(uuid,uuid) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION pantau_consume_insight_job(uuid,uuid) TO pantau_worker;
    """)


def downgrade():
    if (
        not op.get_bind()
        .execute(text("SELECT current_database()='pantau_test' AND inet_server_port()=55432"))
        .scalar_one()
    ):
        raise RuntimeError("Normal downgrade refused; use verified backup recovery.")
    op.execute("DROP FUNCTION pantau_consume_insight_job(uuid,uuid)")
    op.execute("DROP FUNCTION pantau_insight_job_providers(uuid,uuid)")
