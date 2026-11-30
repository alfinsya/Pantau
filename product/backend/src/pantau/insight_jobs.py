"""Read-only scheduled AI analysis with lease/authorization/provider/publication fencing."""

import hashlib
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import text

from pantau.errors import ApiError


def provider_snapshot(providers):
    return hashlib.sha256(json.dumps(providers, sort_keys=True, default=str).encode()).hexdigest()


def providers_for(conn, job_id, lease):
    candidates = list(
        conn.execute(
            text("SELECT * FROM pantau_insight_job_providers(:j,:l)"), {"j": job_id, "l": lease}
        ).scalars()
    )
    if not candidates:
        raise ApiError(409, "AI_JOB_UNAVAILABLE", "Provider, aktor, atau lease jadwal tidak lagi tersedia.")
    return candidates


def precompute(engine, settings, job, source, lease):
    from pantau.ai_assistant import context_for
    from pantau.ai_gateway import generate_insight
    from pantau.datasets_v2 import revision
    from pantau.job_permissions import assert_job_actor

    request = SimpleNamespace(
        url=SimpleNamespace(path="/v1/projects/" + str(job["project_id"]) + "/insights"),
        state=SimpleNamespace(
            identity={"subject": source["created_by"]}, ai_job_id=job["id"], ai_job_lease=lease
        ),
        app=SimpleNamespace(state=SimpleNamespace(engine=engine, settings=settings)),
    )
    config = source["configuration"]
    with engine.begin() as conn:
        assert_job_actor(conn, source["created_by"], job["workspace_id"], settings, job["project_id"])
        providers = providers_for(conn, job["id"], lease)
        did = UUID(config["dataset_id"])
        r = revision(conn, did, None if config.get("follow_latest") else UUID(config["revision_id"]))
        grounding = context_for(conn, request, job["project_id"], did, r["id"])
    # No database transaction or permission lock held over outbound provider calls.
    output = generate_insight(request, grounding, providers[0], authorized_candidates=providers)
    return {"output": output, "providers_snapshot": provider_snapshot(providers)}


def publish(conn, job, source, prepared, lease):
    from pantau.resources import create_resource

    providers = providers_for(conn, job["id"], lease)
    if provider_snapshot(providers) != prepared["providers_snapshot"]:
        raise ApiError(409, "AI_PROVIDER_CHANGED", "Konfigurasi provider berubah selama analisis.")
    output = dict(prepared["output"])
    config = source["configuration"]
    # Serialize follow-latest verification with dataset revision publication.
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:d,0))"), {"d": config["dataset_id"]})
    revision_id = conn.execute(
        text(
            "SELECT r.id FROM analytical_revisions r JOIN analytical_datasets d ON d.id=r.dataset_id "
            "WHERE d.id=:d AND d.project_id=:p AND d.archived_at IS NULL "
            "AND (CAST(:r AS uuid) IS NULL OR r.id=:r) ORDER BY r.version DESC LIMIT 1"
        ),
        {
            "d": config["dataset_id"],
            "p": job["project_id"],
            "r": None if config.get("follow_latest") else config["revision_id"],
        },
    ).scalar_one_or_none()
    if str(revision_id) != output["revision_id"]:
        raise ApiError(409, "AI_DATA_CHANGED", "Revisi berubah selama analisis; hasil tidak diterbitkan.")
    output.update(
        {
            "schedule_id": str(source["id"]),
            "operation_job_id": str(job["id"]),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    request = SimpleNamespace(
        url=SimpleNamespace(path="/v1/projects/" + str(job["project_id"]) + "/insights"),
        state=SimpleNamespace(identity={"subject": source["created_by"]}),
    )
    insight_id = create_resource(conn, request, job["project_id"], "insight", source["name"], output)
    return {
        "insight_id": str(insight_id),
        "revision_id": output["revision_id"],
        "dataset_id": output["dataset_id"],
        "checksum": output["checksum"],
        "is_synthetic": output["is_synthetic"],
        "provider_id": output["provider_id"],
        "model": output["model"],
        "notification": "in_application_history",
    }
