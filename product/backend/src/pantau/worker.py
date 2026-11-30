"""Separate PostgreSQL worker: bounded CSV imports, fencing and atomic publication."""

import argparse
import random
import time
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError

from pantau.csv_validation import parse_csv
from pantau.database import make_engine, set_context
from pantau.provenance import current_rules, import_provenance, publish_revision, require_bootstrapped
from pantau.settings import Settings


class LostLease(Exception):
    pass


class TransientImportError(Exception):
    pass


def check_worker(conn):
    role = (
        conn.execute(
            text("""SELECT current_user AS name,rolsuper,rolbypassrls
        FROM pg_roles WHERE rolname=current_user""")
        )
        .mappings()
        .one()
    )
    if role["name"] != "pantau_worker" or role["rolsuper"] or role["rolbypassrls"]:
        raise RuntimeError("Worker memerlukan role pantau_worker terpisah dan tidak privileged.")
    if conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() not in {
        "0005_query_snapshots",
        "0006_reports",
        "0007_session_revocations",
        "0008_v2_foundation",
        "0009_v2_workflows",
        "0010_scheduled_training",
        "0011_project_access",
        "0012_scheduled_insights",
    }:
        raise RuntimeError("Migrasi worker belum siap.")


def retry_or_fail(conn, job, code, transient=True):
    retry = transient and job["attempts"] < 4
    status = "retrying" if retry else "failed"
    delay = min(60, 2 ** job["attempts"]) + random.uniform(0, 1)
    row = conn.execute(
        text("""UPDATE jobs SET status=:status,error_code=:code,lease_token=NULL,
        lease_until=NULL,available_at=clock_timestamp()+:delay*interval '1 second',
        completed_at=CASE WHEN :status='failed' THEN clock_timestamp() ELSE NULL END
        WHERE id=:id AND lease_token=:token RETURNING id"""),
        {"status": status, "code": code, "delay": delay, "id": job["id"], "token": job["lease_token"]},
    ).first()
    if row and job["kind"] == "snapshot_block":
        from pantau.snapshot_worker import block_failure

        block_failure(conn, job, code, retry, transient)
    elif row:
        conn.execute(
            text("""UPDATE import_batches SET status=:status,
            completed_at=CASE WHEN :status='failed' THEN clock_timestamp() ELSE NULL END WHERE job_id=:id"""),
            {"status": status, "id": job["id"]},
        )


def claim(engine, settings):
    with engine.begin() as conn:
        check_worker(conn)
        expired = conn.execute(
            text("""SELECT * FROM jobs WHERE status='running'
            AND lease_until<clock_timestamp() ORDER BY lease_until FOR UPDATE SKIP LOCKED LIMIT 50""")
        )
        for row in expired.mappings().all():
            retry_or_fail(conn, row, "LEASE_EXPIRED")
        stale = (
            conn.execute(
                text("""SELECT j.* FROM jobs j JOIN import_batches b ON b.job_id=j.id
            JOIN import_payloads p ON p.batch_id=b.id WHERE p.expires_at<clock_timestamp()
            AND j.status<>'running' FOR UPDATE OF j SKIP LOCKED LIMIT 50""")
            )
            .mappings()
            .all()
        )
        for job in stale:
            if job["status"] in {"queued", "retrying"}:
                conn.execute(
                    text("""UPDATE jobs SET status='failed',error_code='UPLOAD_EXPIRED',
                    completed_at=clock_timestamp() WHERE id=:id"""),
                    {"id": job["id"]},
                )
                conn.execute(
                    text("""UPDATE import_batches SET status='failed',completed_at=clock_timestamp()
                    WHERE job_id=:id"""),
                    {"id": job["id"]},
                )
            conn.execute(
                text("""DELETE FROM import_payloads WHERE batch_id IN
                (SELECT id FROM import_batches WHERE job_id=:id)"""),
                {"id": job["id"]},
            )
        from pantau.snapshot_worker import expire_blocks

        expire_blocks(conn)
        job = (
            conn.execute(
                text("""SELECT * FROM jobs WHERE status IN ('queued','retrying')
            AND available_at<=clock_timestamp() ORDER BY available_at,created_at
            FOR UPDATE SKIP LOCKED LIMIT 1""")
            )
            .mappings()
            .first()
        )
        if not job:
            return None
        result = (
            conn.execute(
                text("""UPDATE jobs SET status='running',attempts=attempts+1,
            lease_token=:token,lease_until=clock_timestamp()+:seconds*interval '1
            second',progress=10,error_code=NULL
            WHERE id=:id RETURNING *"""),
                {"id": job["id"], "token": uuid4(), "seconds": settings.worker_lease_seconds},
            )
            .mappings()
            .one()
        )
        if job["kind"] == "snapshot_block":
            conn.execute(
                text(
                    "UPDATE snapshot_blocks SET status='running',started_at=clock_timestamp() "
                    "WHERE job_id=:id AND status='pending'"
                ),
                {"id": job["id"]},
            )
        else:
            conn.execute(
                text("UPDATE import_batches SET status='running' WHERE job_id=:id"), {"id": job["id"]}
            )
        return dict(result)


def process(engine, job, settings):
    with engine.connect() as conn:
        batch = dict(
            conn.execute(text("SELECT * FROM import_batches WHERE job_id=:id"), {"id": job["id"]})
            .mappings()
            .one()
        )
        payload = conn.execute(
            text("SELECT data FROM import_payloads WHERE batch_id=:b"), {"b": batch["id"]}
        ).scalar_one_or_none()
    if payload is None:
        raise ValueError("UPLOAD_MISSING")
    parsed = parse_csv(bytes(payload), batch["import_timezone"], settings.import_max_rows)
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout='5s'"))
        conn.execute(
            text("SELECT set_config('statement_timeout',:s,true)"),
            {"s": str(settings.worker_lease_seconds * 1000)},
        )
        conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:w,0))"), {"w": str(job["workspace_id"])}
        )
        fenced = conn.execute(
            text("""SELECT id FROM jobs WHERE id=:id AND status='running'
            AND lease_token=:token AND lease_until>clock_timestamp() FOR UPDATE"""),
            {"id": job["id"], "token": job["lease_token"]},
        ).first()
        if not fenced:
            raise LostLease
        set_context(conn, job["created_by"], job["workspace_id"])
        allowed = conn.execute(
            text("""SELECT 1 FROM memberships m JOIN dev_identities d ON d.subject=m.subject
            WHERE m.workspace_id=:w AND m.subject=:s AND m.role IN ('owner','analyst') AND d.active"""),
            {"w": job["workspace_id"], "s": job["created_by"]},
        ).first()
        if (
            not allowed
            or not conn.execute(
                text("SELECT pantau_project_access(:p,true)"), {"p": job["project_id"]}
            ).scalar_one()
        ):
            retry_or_fail(conn, job, "PERMISSION_REVOKED", False)
            return
        source = conn.execute(
            text("SELECT status FROM source_connections WHERE id=:id"), {"id": batch["source_id"]}
        ).scalar_one()
        if source != "active":
            retry_or_fail(conn, job, "SOURCE_INACTIVE", False)
            return
        scope = {
            "w": batch["workspace_id"],
            "p": batch["project_id"],
            "s": batch["source_id"],
            "b": batch["id"],
        }
        issues = list(parsed.issues)
        accepted, duplicates = 0, parsed.duplicates
        require_bootstrapped(conn, batch["project_id"])
        project = dict(
            conn.execute(text("SELECT * FROM projects WHERE id=:id"), {"id": batch["project_id"]})
            .mappings()
            .one()
        )
        rules = current_rules(conn, batch["project_id"])
        changes = {}
        for row in parsed.rows:
            mention = (
                conn.execute(
                    text("""SELECT m.id,m.current_version,v.content_hash FROM mentions m
                JOIN mention_versions v ON v.mention_id=m.id AND v.version=m.current_version
                WHERE m.source_id=:s AND m.identity_kind=:kind AND m.identity_value=:value"""),
                    {"s": batch["source_id"], "kind": row["identity_kind"], "value": row["identity_value"]},
                )
                .mappings()
                .first()
            )
            if mention and mention["content_hash"] == row["content_hash"]:
                duplicates += 1
                issues.append(
                    {
                        "row_number": row["row_number"],
                        "code": "ALREADY_IMPORTED",
                        "field": "row",
                        "message": "Identitas dan konten ini sudah tersimpan pada sumber yang sama.",
                    }
                )
                continue
            mid, version = (mention["id"], mention["current_version"] + 1) if mention else (uuid4(), 1)
            args = {**scope, **row, "m": mid, "v": version}
            if not mention:
                conn.execute(
                    text("""INSERT INTO mentions(id,workspace_id,project_id,source_id,
                    identity_kind,identity_value,current_version)
                    VALUES(:m,:w,:p,:s,:identity_kind,:identity_value,:v)"""),
                    args,
                )
            else:
                conn.execute(text("UPDATE mentions SET current_version=:v WHERE id=:m"), args)
            mv = (
                conn.execute(
                    text("""INSERT INTO mention_versions(workspace_id,project_id,source_id,mention_id,version,
                text,source_url,published_at,language,imported_sentiment,reach_estimate,reach_definition,reach_provider,
                content_hash,batch_id)
                VALUES(:w,:p,:s,:m,:v,:text,:source_url,:published_at,:language,:imported_sentiment,
                :reach_estimate,:reach_definition,:reach_provider,:content_hash,:b) RETURNING *"""),
                    args,
                )
                .mappings()
                .one()
            )
            changes[mid] = import_provenance(conn, mv, rules)
            accepted += 1
        if issues:
            conn.execute(
                text("""INSERT INTO row_issues(workspace_id,project_id,batch_id,row_number,code,field,message)
                VALUES(:w,:p,:b,:row_number,:code,:field,:message)"""),
                [{**scope, **i} for i in issues],
            )
        rejected = parsed.total - accepted - duplicates
        publication = None
        if accepted:
            publication = uuid4()
            conn.execute(
                text("""INSERT INTO import_publications(id,workspace_id,project_id,batch_id)
                VALUES(:id,:w,:p,:b)"""),
                {**scope, "id": publication},
            )
            conn.execute(
                text("UPDATE source_connections SET last_ingested_at=clock_timestamp() WHERE id=:s"), scope
            )
            publish_revision(conn, project, changes, "import", job["created_by"], publication)
        success = accepted + duplicates > 0
        args = {
            "id": job["id"],
            "token": job["lease_token"],
            "a": accepted,
            "d": duplicates,
            "r": rejected,
            "pub": publication,
            "status": "succeeded" if success else "failed",
            "code": None if success else "NO_ACCEPTED_ROWS",
        }
        finished = conn.execute(
            text("""UPDATE jobs SET status=:status,progress=100,error_code=:code,
            lease_token=NULL,lease_until=NULL,completed_at=clock_timestamp()
            WHERE id=:id AND lease_token=:token AND lease_until>clock_timestamp() RETURNING id"""),
            args,
        ).first()
        if not finished:
            raise LostLease
        conn.execute(
            text("""UPDATE import_batches SET status=:status,accepted_count=:a,duplicate_count=:d,
            rejected_count=:r,publication_id=:pub,completed_at=clock_timestamp() WHERE job_id=:id"""),
            args,
        )
        if success:
            conn.execute(text("DELETE FROM import_payloads WHERE batch_id=:b"), scope)


def run_once(engine, settings, handler=process):
    job = claim(engine, settings)
    if not job:
        return False
    try:
        if job["kind"] == "snapshot_block":
            from pantau.snapshot_worker import process_snapshot

            process_snapshot(engine, job, settings)
        else:
            handler(engine, job, settings)
    except LostLease:
        pass
    except Exception as exc:
        transient = (
            isinstance(exc, TransientImportError)
            or isinstance(exc, DBAPIError)
            and (
                exc.connection_invalidated
                or isinstance(exc, OperationalError)
                and getattr(exc.orig, "sqlstate", None) is None
                or getattr(exc.orig, "sqlstate", "") in {"40001", "40P01", "55P03", "57014", "08006", "08003"}
            )
        )
        with engine.begin() as conn:
            retry_or_fail(
                conn,
                job,
                "TRANSIENT_DATABASE_ERROR"
                if transient
                else ("BLOCK_FAILED" if job["kind"] == "snapshot_block" else "IMPORT_FAILED"),
                transient,
            )
    return True


def main():
    parser = argparse.ArgumentParser(description="Worker impor CSV lokal Pantau.")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    if not settings.worker_database_url:
        parser.exit(1, "WORKER_DATABASE_URL belum dikonfigurasi. Jalankan scripts/configure_worker.py.\n")
    engine = make_engine(settings.worker_database_url.get_secret_value())
    try:
        with engine.connect() as conn:
            check_worker(conn)
        if args.check:
            print("Worker siap; role terpisah dan versi migrasi didukung.")
            return
        print("Worker CSV lokal aktif. Hentikan dengan Ctrl+C.", flush=True)
        position = 0
        while True:
            try:
                from pantau.monitoring import worker_heartbeat
                from pantau.operations_worker import run_once as run_operation
                from pantau.operations_worker import schedule_once

                worker_heartbeat(engine)
                schedule_once(engine)
                from pantau.mail_delivery import deliver_once

                deliver_once(engine, settings)
                from pantau.notifications import deliver_once as deliver_notification

                deliver_notification(engine, settings)
                from pantau.ml_v2 import run_once as run_ml_once

                handlers = [
                    lambda: run_once(engine, settings),
                    lambda: run_ml_once(engine, settings),
                    lambda: run_operation(engine, settings),
                ]
                found = False
                for offset in range(3):
                    index = (position + offset) % 3
                    if handlers[index]():
                        position = (index + 1) % 3
                        found = True
                        break
            except DBAPIError:
                print(
                    "Database worker belum tersedia; mencoba kembali tanpa mencetak data/credential.",
                    flush=True,
                )
                found = False
            if args.once:
                return
            if not found:
                time.sleep(1)
    except KeyboardInterrupt:
        print("Worker dihentikan. Lease terputus akan dipulihkan setelah kedaluwarsa.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
