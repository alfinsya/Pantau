"""Independent, fenced snapshot block processing on the durable job queue."""

from sqlalchemy import text

from pantau.analytics import aggregate_snapshot


def finish_snapshot(conn, snapshot_id):
    conn.execute(
        text("""UPDATE query_snapshots SET
        build_status=CASE WHEN NOT EXISTS (SELECT 1 FROM snapshot_blocks b
            WHERE b.snapshot_id=:s AND b.status<>'error') THEN 'failed' ELSE 'complete' END,
        partial_failure=EXISTS (SELECT 1 FROM snapshot_blocks b WHERE b.snapshot_id=:s AND b.status='error')
          AND EXISTS (SELECT 1 FROM snapshot_blocks b WHERE b.snapshot_id=:s AND b.status<>'error')
        WHERE id=:s AND build_status='building' AND NOT EXISTS
        (SELECT 1 FROM snapshot_blocks b WHERE b.snapshot_id=:s AND b.status IN ('pending','running'))"""),
        {"s": snapshot_id},
    )


def block_failure(conn, job, code, retry, transient):
    conn.execute(
        text(
            "SELECT s.id FROM query_snapshots s JOIN snapshot_blocks b ON b.snapshot_id=s.id "
            "WHERE b.job_id=:j FOR UPDATE OF s"
        ),
        {"j": job["id"]},
    )
    row = conn.execute(
        text("""UPDATE snapshot_blocks SET status=:status,error_code=:code,
        retryable=:transient,finished_at=CASE WHEN :retry THEN NULL ELSE clock_timestamp() END
        WHERE job_id=:j AND status='running' RETURNING snapshot_id"""),
        {
            "status": "pending" if retry else "error",
            "code": code,
            "retry": retry,
            "transient": transient,
            "j": job["id"],
        },
    ).first()
    if row and not retry:
        finish_snapshot(conn, row[0])


def expire_blocks(conn):
    rows = conn.execute(
        text("""SELECT j.id,b.snapshot_id FROM jobs j JOIN snapshot_blocks b ON b.job_id=j.id
        WHERE b.status IN ('pending','running') AND b.deadline<=clock_timestamp()
        FOR UPDATE OF j SKIP LOCKED LIMIT 50""")
    ).all()
    for job_id, snapshot_id in rows:
        conn.execute(text("SELECT id FROM query_snapshots WHERE id=:s FOR UPDATE"), {"s": snapshot_id})
        conn.execute(
            text("""UPDATE jobs SET status='failed',error_code='DEADLINE_EXCEEDED',
            lease_token=NULL,lease_until=NULL,completed_at=clock_timestamp() WHERE id=:j"""),
            {"j": job_id},
        )
        conn.execute(
            text("""UPDATE snapshot_blocks SET status='error',error_code='DEADLINE_EXCEEDED',
            retryable=true,finished_at=clock_timestamp() WHERE job_id=:j AND status IN
                ('pending','running')"""),
            {"j": job_id},
        )
        finish_snapshot(conn, snapshot_id)


def process_snapshot(engine, job, settings):
    from pantau.worker import LostLease

    with engine.begin() as conn:
        from pantau.job_permissions import assert_job_actor

        assert_job_actor(conn, job["created_by"], job["workspace_id"], settings, job["project_id"])
        row = (
            conn.execute(
                text("""SELECT b.snapshot_id,b.block_type,s.metric_version,s.source_coverage,
            s.canonical_filters,
            (SELECT count(*) FROM snapshot_mentions m WHERE m.snapshot_id=b.snapshot_id) AS count
            FROM snapshot_blocks b JOIN query_snapshots s ON s.id=b.snapshot_id
            JOIN jobs j ON j.id=b.job_id WHERE j.id=:id AND j.status='running'
            AND j.lease_token=:token AND j.lease_until>clock_timestamp()
            AND b.deadline>clock_timestamp() FOR UPDATE OF j"""),
                {"id": job["id"], "token": job["lease_token"]},
            )
            .mappings()
            .first()
        )
        if not row:
            raise LostLease
        conn.execute(text("SELECT id FROM query_snapshots WHERE id=:s FOR UPDATE"), {"s": row["snapshot_id"]})
        coverage = row["source_coverage"]
        missing = any(source["status"] != "active" for source in coverage)
        if missing:
            status, data, warning = "unavailable", None, '["SOURCE_INACTIVE"]'
        elif row["count"] == 0:
            status, data, warning = "empty", '{"schema_version":1,"count":0}', "[]"
        elif row["metric_version"] == "m05-contract-v1":
            status, data, warning = "unavailable", None, '["METRIC_NOT_IMPLEMENTED_M05"]'
        elif row["metric_version"] != "m06-analytics-v1":
            status, data, warning = "unavailable", None, '["METRIC_VERSION_UNSUPPORTED"]'
        else:
            result = aggregate_snapshot(conn, row["snapshot_id"], row["canonical_filters"], row["block_type"])
            if result is None:
                status, data, warning = "unavailable", None, '["MULTIBRAND_NOT_SUPPORTED"]'
            else:
                from pantau.snapshots import OverviewPayload, SentimentPayload, SourcesPayload, TrendPayload

                models = {
                    "overview": OverviewPayload,
                    "trend": TrendPayload,
                    "sentiment": SentimentPayload,
                    "sources": SourcesPayload,
                }
                data = models[row["block_type"]].model_validate(result).model_dump_json()
                status, warning = "ready", "[]"
        result = conn.execute(
            text("""UPDATE jobs SET status='succeeded',progress=100,lease_token=NULL,
            lease_until=NULL,completed_at=clock_timestamp() WHERE id=:id AND lease_token=:token
            AND lease_until>clock_timestamp() AND EXISTS (SELECT 1 FROM snapshot_blocks b WHERE
                b.job_id=jobs.id AND b.deadline>clock_timestamp()) RETURNING id"""),
            {"id": job["id"], "token": job["lease_token"]},
        ).first()
        if not result:
            raise LostLease
        conn.execute(
            text("""UPDATE snapshot_blocks SET status=:status,data=CAST(:data AS jsonb),
            warnings=CAST(:warning AS jsonb),error_code=NULL,retryable=false,finished_at=clock_timestamp()
            WHERE job_id=:id AND status='running'"""),
            {"status": status, "data": data, "warning": warning, "id": job["id"]},
        )
        finish_snapshot(conn, row["snapshot_id"])
