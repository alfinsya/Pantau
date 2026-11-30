"""Durable scheduled collection, fenced publication, retries and retained history."""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import text

from pantau.connectors import fetch_source
from pantau.data_studio import load_rows
from pantau.datasets_v2 import write_revision
from pantau.errors import ApiError


def schedule_once(engine):
    now = datetime.now(timezone.utc)
    scheduled = 0
    with engine.begin() as conn:
        sources = (
            conn.execute(
                text(
                    (
                        "SELECT * FROM project_resources WHERE kind IN "
                        "('source','pipeline','report','alert') AND archived_at IS NULL AND "
                        "EXISTS(SELECT 1 FROM projects p WHERE p.id=project_resources.project_id "
                        "AND p.archived_at IS NULL) AND configuration->>'enabled'='true' AND "
                        "configuration->>'interval_seconds' IS NOT NULL AND "
                        "(configuration->>'next_due' IS NULL OR "
                        "(configuration->>'next_due')::timestamptz<=now()) ORDER BY updated_at "
                        "FOR UPDATE SKIP LOCKED LIMIT 100"
                    )
                )
            )
            .mappings()
            .all()
        )
        for source in sources:
            c = dict(source["configuration"])
            if not c.get("interval_seconds"):
                continue
            if c.get("next_due") and datetime.fromisoformat(c["next_due"]) > now:
                continue
            if conn.execute(
                text(
                    (
                        "SELECT 1 FROM operation_jobs WHERE resource_id=:r AND status IN "
                        "('queued','running','retrying') LIMIT 1"
                    )
                ),
                {"r": source["id"]},
            ).first():
                continue
            if (
                conn.execute(
                    text(
                        (
                            "SELECT count(*) FROM operation_jobs WHERE project_id=:p AND status "
                            "IN ('queued','running','retrying')"
                        )
                    ),
                    {"p": source["project_id"]},
                ).scalar_one()
                >= 5
            ):
                continue
            conn.execute(
                text("""INSERT INTO operation_jobs(
                id,workspace_id,project_id,resource_id,kind,status,configuration)
                VALUES(:id,:w,:p,:r,:k,'queued',CAST(:c AS jsonb))"""),
                {
                    "id": uuid4(),
                    "w": source["workspace_id"],
                    "p": source["project_id"],
                    "r": source["id"],
                    "k": "sync" if source["kind"] == "source" else source["kind"],
                    "c": json.dumps({"resource_version": source["version"] + 1, "trigger": "schedule"}),
                },
            )
            c["next_due"] = (now + timedelta(seconds=max(900, int(c["interval_seconds"])))).isoformat()
            conn.execute(
                text(
                    (
                        "UPDATE project_resources SET configuration=CAST(:c AS "
                        "jsonb),version=version+1,updated_at=now() WHERE id=:id"
                    )
                ),
                {"id": source["id"], "c": json.dumps(c)},
            )
            scheduled += 1
    return scheduled


def _publish_sync(conn, job, source, records, cursor, connector):
    config = dict(source["configuration"])
    observed = datetime.now(timezone.utc).isoformat()
    dataset_id = config.get("dataset_id")
    d = (
        conn.execute(
            text("SELECT * FROM analytical_datasets WHERE id=:d AND project_id=:p AND archived_at IS NULL"),
            {"d": dataset_id, "p": source["project_id"]},
        )
        .mappings()
        .first()
        if dataset_id
        else None
    )
    if dataset_id and not d:
        raise ApiError(409, "SOURCE_DATASET_ARCHIVED", "Dataset sumber diarsipkan; buat binding sumber baru.")
    raw = []
    if d:
        rid = conn.execute(
            text("SELECT id FROM analytical_revisions WHERE dataset_id=:d ORDER BY version DESC LIMIT 1"),
            {"d": d["id"]},
        ).scalar_one()
        raw = load_rows(conn, rid)
    known = {row.get("_source_record_key"): row for row in raw}
    original_keys = set(known)
    replacements = {}
    accepted, duplicates, excluded = [], 0, 0
    keywords = [k.casefold() for k in config.get("keywords", [])]
    for row in records:
        if keywords and not any(k in json.dumps(row, ensure_ascii=False).casefold() for k in keywords):
            excluded += 1
            continue
        # Never trust provenance or synthetic flags supplied by remote payloads.
        clean = {
            k: v
            for k, v in row.items()
            if k.lower()
            not in {
                "password",
                "token",
                "api_key",
                "apikey",
                "access_token",
                "authorization",
                "secret",
                "credentials",
                "is_synthetic",
                "source_type",
                "provenance",
                "generation_timestamp",
                "seed_version",
                "_source_record_key",
                "_source_payload_hash",
                "collected_at",
            }
        }
        key = (
            str(row.get("external_id"))
            if row.get("external_id") is not None
            else hashlib.sha256(json.dumps(clean, sort_keys=True, default=str).encode()).hexdigest()
        )
        payload_hash = hashlib.sha256(json.dumps(clean, sort_keys=True, default=str).encode()).hexdigest()
        if clean.get("external_id") is not None:
            clean["external_id"] = str(clean["external_id"])
        if key in known and known[key].get("_source_payload_hash") == payload_hash:
            duplicates += 1
            continue
        clean.update(
            {
                "_source_record_key": key,
                "_source_payload_hash": payload_hash,
                "is_synthetic": False,
                "source_type": "connector",
                "collected_at": observed,
                "provenance": {
                    "connector_id": str(connector["id"]),
                    "source_id": str(source["id"]),
                    "collection_job_id": str(job["id"]),
                    "observed_at": observed,
                },
            }
        )
        if keywords:
            clean["matched_keywords"] = [
                k
                for k in config["keywords"]
                if k.casefold() in json.dumps(row, ensure_ascii=False).casefold()
            ]
        if key in known:
            replacements[key] = clean
        else:
            accepted.append(clean)
        known[key] = clean
    if len(raw) + len(accepted) > 50000:
        raise ApiError(
            422,
            "DATASET_CAPACITY",
            "Batas 50.000 record tercapai; arsipkan rentang atau buat dataset baru tanpa menghapus riwayat.",
        )
    result = {
        "received": len(records),
        "accepted": len(accepted),
        "duplicates": duplicates,
        "excluded": excluded,
        "updated": len(set(replacements) & original_keys),
    }
    if not accepted and not replacements:
        config.update({"cursor": cursor, "last_sync": observed})
        conn.execute(
            text(
                (
                    "UPDATE project_resources SET configuration=CAST(:c AS "
                    "jsonb),version=version+1,updated_at=now() WHERE id=:id"
                )
            ),
            {"id": source["id"], "c": json.dumps(config)},
        )
        return result | {"dataset_id": str(d["id"]) if d else None, "published": False}
    if not d:
        d = {"id": uuid4(), "workspace_id": source["workspace_id"], "project_id": source["project_id"]}
        conn.execute(
            text("""INSERT INTO analytical_datasets(
            id,workspace_id,project_id,name,source_type,is_synthetic,provenance)
            VALUES(:id,:workspace_id,:project_id,:n,'connector',false,CAST(:c AS jsonb))"""),
            {
                **d,
                "n": source["name"],
                "c": json.dumps(
                    {
                        "connector_id": str(connector["id"]),
                        "source_id": str(source["id"]),
                        "ingestion": "authorized_configured_source",
                    }
                ),
            },
        )
    written = write_revision(
        conn,
        d,
        [replacements.get(row.get("_source_record_key"), row) for row in raw + accepted],
        {
            "operation": "source_sync",
            "job_id": str(job["id"]),
            "accepted": len(accepted),
            "preserves_history": True,
        },
    )
    config.update({"dataset_id": str(d["id"]), "cursor": cursor, "last_sync": observed})
    conn.execute(
        text(
            (
                "UPDATE project_resources SET configuration=CAST(:c AS "
                "jsonb),version=version+1,updated_at=now() WHERE id=:id"
            )
        ),
        {"id": source["id"], "c": json.dumps(config)},
    )
    return result | {
        "dataset_id": str(d["id"]),
        "revision_id": str(written["revision_id"]),
        "published": True,
    }


def run_once(engine, settings):
    with engine.begin() as conn:
        job = (
            conn.execute(
                text("""SELECT * FROM operation_jobs WHERE
            (status IN ('queued','retrying') AND available_at<=now())
            OR (status='running' AND lease_until<now())
            ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1""")
            )
            .mappings()
            .first()
        )
        if not job:
            return False
        job = dict(job)
        if job["attempts"] >= job["max_attempts"]:
            conn.execute(
                text(
                    (
                        "UPDATE operation_jobs SET "
                        "status='failed',error_code='RETRY_EXHAUSTED',finished_at=now() WHERE "
                        "id=:id"
                    )
                ),
                {"id": job["id"]},
            )
            return True
        token = uuid4()
        conn.execute(
            text(
                (
                    "UPDATE operation_jobs SET "
                    "status='running',attempts=attempts+1,started_at=now(),lease_token=:l,lease_until=now()+interval"
                    " '120 seconds' WHERE id=:id"
                )
            ),
            {"id": job["id"], "l": token},
        )
        source = (
            conn.execute(
                text("SELECT * FROM project_resources WHERE id=:id AND archived_at IS NULL"),
                {"id": job["resource_id"]},
            )
            .mappings()
            .first()
        )
        if source:
            source = dict(source)
            connector = (
                conn.execute(
                    text("SELECT * FROM global_connectors WHERE id=:id AND enabled"),
                    {"id": source["configuration"].get("connector_id")},
                )
                .mappings()
                .first()
                if job["kind"] == "sync"
                else None
            )
    try:
        if not source or not source["configuration"].get("enabled", True):
            raise ApiError(409, "SOURCE_DISABLED", "Sumber dinonaktifkan.")
        if job["configuration"].get("resource_version", source["version"]) != source["version"]:
            raise ApiError(
                409, "SOURCE_CHANGED", "Konfigurasi berubah setelah job dijadwalkan; jalankan kembali."
            )
        from pantau.job_permissions import assert_job_actor

        with engine.connect() as conn:
            assert_job_actor(conn, source["created_by"], job["workspace_id"], settings, job["project_id"])
        with engine.connect() as conn:
            if not conn.execute(
                text("SELECT 1 FROM projects WHERE id=:p AND archived_at IS NULL"), {"p": job["project_id"]}
            ).first():
                raise ApiError(409, "PROJECT_ARCHIVED", "Proyek diarsipkan; pekerjaan dihentikan.")
        if job["kind"] not in {"sync", "pipeline", "report", "alert"}:
            raise ApiError(422, "UNSUPPORTED_OPERATION", "Jenis operasi tidak didukung worker.")
        if job["kind"] == "sync" and not connector:
            raise ApiError(409, "CONNECTOR_DISABLED", "Connector dinonaktifkan.")
        records, cursor = (
            fetch_source(dict(connector), settings, source["configuration"].get("cursor"))
            if job["kind"] == "sync"
            else (None, None)
        )
        prepared = None
        if job["kind"] == "pipeline":
            from pantau.workflows import precompute

            prepared = precompute(engine, job, source)
        insight_task = job["kind"] == "report" and source["configuration"].get("task") == "insight"
        if insight_task:
            from pantau.insight_jobs import precompute as prepare_insight

            prepared = prepare_insight(engine, settings, job, source, token)
        with engine.begin() as conn:
            # Match API mutations' lock order: workspace, project, then job/resource.
            assert_job_actor(conn, source["created_by"], job["workspace_id"], settings, job["project_id"])
            active = conn.execute(
                text(
                    (
                        "SELECT id FROM operation_jobs WHERE id=:id AND status='running' AND "
                        "lease_token=:l AND lease_until>now() FOR UPDATE"
                    )
                ),
                {"id": job["id"], "l": token},
            ).first()
            if not active:
                return True  # Cancelled or lease lost: never publish.
            # Serialize manual/scheduled publication against latest source state.
            latest = (
                conn.execute(
                    text("SELECT * FROM project_resources WHERE id=:id FOR UPDATE"), {"id": source["id"]}
                )
                .mappings()
                .one()
            )
            if (
                latest["version"] != source["version"]
                or not latest["configuration"].get("enabled", True)
                or latest["archived_at"]
            ):
                raise ApiError(409, "SOURCE_CHANGED", "Binding sumber berubah sebelum publikasi.")
            if job["kind"] == "sync":
                if not conn.execute(
                    text("SELECT enabled FROM global_connectors WHERE id=:id"), {"id": connector["id"]}
                ).scalar_one():
                    raise ApiError(409, "CONNECTOR_DISABLED", "Connector dinonaktifkan sebelum publikasi.")
                result = _publish_sync(conn, job, dict(latest), records, cursor, connector)
            elif insight_task:
                from pantau.insight_jobs import publish as publish_insight

                result = publish_insight(conn, job, dict(latest), prepared, token)
            else:
                from pantau.workflows import execute

                result = execute(conn, job, dict(latest), prepared)
                from pantau.notifications import enqueue

                result["notification"] = enqueue(conn, dict(latest), job, result, settings)
            conn.execute(
                text(
                    (
                        "UPDATE operation_jobs SET status='succeeded',result=CAST(:r AS "
                        "jsonb),lease_token=NULL,lease_until=NULL,finished_at=now() WHERE id=:id "
                        "AND lease_token=:l"
                    )
                ),
                {"id": job["id"], "l": token, "r": json.dumps(result)},
            )
            remaining = max(
                (step.get("options", {}).get("sentiment_remaining", 0) for step in result.get("steps", [])),
                default=0,
            )
            if remaining and (
                latest["configuration"].get("follow_latest") or latest["configuration"].get("nlp_staging")
            ):
                active = conn.execute(
                    text(
                        "SELECT count(*) FROM operation_jobs WHERE project_id=:p AND status "
                        "IN ('queued','running','retrying')"
                    ),
                    {"p": job["project_id"]},
                ).scalar_one()
                if (
                    active < 5
                    and not conn.execute(
                        text(
                            "SELECT 1 FROM operation_jobs WHERE resource_id=:id AND status IN"
                            " ('queued','running','retrying') LIMIT 1"
                        ),
                        {"id": source["id"]},
                    ).first()
                ):
                    next_id = uuid4()
                    conn.execute(
                        text(
                            "INSERT INTO "
                            "operation_jobs(id,workspace_id,project_id,resource_id,kind,status,configuration)"
                            " VALUES(:id,:w,:p,:r,'pipeline','queued',CAST(:c AS jsonb))"
                        ),
                        {
                            "id": next_id,
                            "w": job["workspace_id"],
                            "p": job["project_id"],
                            "r": source["id"],
                            "c": json.dumps(
                                {"resource_version": latest["version"], "trigger": "sentiment_continuation"}
                            ),
                        },
                    )
    except Exception as exc:
        retry = isinstance(exc, ApiError) and exc.retryable and job["attempts"] + 1 < job["max_attempts"]
        allowed = {
            "TRANSFORMATION_INVALID",
            "SENTIMENT_MODEL_UNAVAILABLE",
            "SENTIMENT_INPUT_INVALID",
            "SENTIMENT_OUTPUT_INVALID",
            "TRAINING_TIMEOUT",
            "TRAINING_MEMORY_LIMIT",
            "TRAINING_CANCELLED",
            "TRAINING_PROCESS_FAILED",
            "TRAINING_FAILED",
        }
        code = (
            exc.code
            if isinstance(exc, ApiError)
            else str(exc)
            if isinstance(exc, ValueError) and str(exc) in allowed
            else "WORKFLOW_FAILED"
            if job["kind"] != "sync"
            else "SYNC_FAILED"
        )
        with engine.begin() as conn:
            conn.execute(
                text("""UPDATE operation_jobs SET status=:s,error_code=:e,lease_token=NULL,lease_until=NULL,
                available_at=now()+:delay*interval '1 second',
                finished_at=CASE WHEN :s='failed' THEN now() ELSE NULL END
                WHERE id=:id AND lease_token=:l AND status='running'"""),
                {
                    "id": job["id"],
                    "l": token,
                    "s": "retrying" if retry else "failed",
                    "e": code,
                    "delay": min(900, 30 * 2 ** job["attempts"]),
                },
            )
    return True
