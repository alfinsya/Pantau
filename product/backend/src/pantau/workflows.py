"""Persisted preparation pipelines, reports and actual metric alerts."""

import io
import json
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import Connection, text

from pantau.auth import connection
from pantau.data_studio import Step, load_rows
from pantau.dataset_lifecycle import export_bytes
from pantau.datasets_v2 import dataset, revision, scope, write_revision
from pantau.errors import ApiError
from pantau.ml_v2 import Run, enqueue_run, validate_run
from pantau.preparation import apply_steps
from pantau.resources import create_resource, queue_job, resource, save_resource
from pantau.schemas import Input

router = APIRouter(prefix="/v1/projects/{project_id}")


class Workflow(Input):
    name: str = Field(min_length=1, max_length=100)
    kind: str
    dataset_id: UUID
    revision_id: UUID
    interval_seconds: int | None = Field(None, ge=900, le=2592000)
    enabled: bool = True
    steps: list[Step] = Field(default_factory=list, max_length=30)
    rule: str = "metric_threshold"
    metric: str = "negative"
    threshold: float = Field(10, ge=0, le=1e12)
    follow_latest: bool = False
    keyword: str | None = Field(None, max_length=100)
    notify_email: bool = False
    task: str = "preparation"
    ml: Run | None = None
    provider_id: UUID | None = None


def validate(body, conn, request, project_id):
    if body.kind not in {"pipeline", "report", "alert"}:
        raise ApiError(422, "INVALID_WORKFLOW", "Jenis workflow tidak didukung.")
    dataset(conn, request, project_id, body.dataset_id)
    pinned = revision(conn, body.dataset_id, body.revision_id)
    if body.task not in {"preparation", "ml", "insight"}:
        raise ApiError(422, "INVALID_WORKFLOW_TASK", "Task workflow tidak didukung.")
    if body.task == "insight":
        if body.kind != "report" or body.steps or body.ml or not body.provider_id or body.notify_email:
            raise ApiError(
                422,
                "INVALID_INSIGHT_WORKFLOW",
                "Insight terjadwal memerlukan model dan task report baca-saja.",
            )
        if not conn.execute(
            text("SELECT 1 FROM ai_providers WHERE id=:id AND enabled AND encrypted_key<>''"),
            {"id": body.provider_id},
        ).first():
            raise ApiError(409, "AI_NOT_CONFIGURED", "Pilih model aktif yang sudah dikonfigurasi Admin.")
    elif body.provider_id is not None:
        raise ApiError(422, "INVALID_INSIGHT_WORKFLOW", "Provider hanya dapat diikat ke task insight.")
    if body.task == "ml":
        if body.kind != "pipeline" or body.steps or not body.ml or body.notify_email:
            raise ApiError(
                422,
                "INVALID_ML_WORKFLOW",
                "Jadwal ML memerlukan konfigurasi training tanpa langkah persiapan atau email.",
            )
        if body.ml.dataset_id != body.dataset_id or body.ml.revision_id != body.revision_id:
            raise ApiError(
                422, "INVALID_ML_BINDING", "Dataset dan revisi training harus sama dengan binding workflow."
            )
        validate_run(body.ml, pinned)
    elif body.ml is not None:
        raise ApiError(422, "INVALID_ML_WORKFLOW", "Konfigurasi training hanya untuk task ML.")
    if any(step.operation == "sentiment" for step in body.steps) and len(body.steps) != 1:
        raise ApiError(
            422,
            "NLP_SEPARATE_PIPELINE",
            "Inference sentimen memakai pipeline terpisah; jalankan transformasi lain sebelum"
            " atau sesudahnya.",
        )
    if body.notify_email and (
        not request.app.state.settings.smtp_host or not request.app.state.settings.smtp_from
    ):
        raise ApiError(
            503, "EMAIL_NOT_CONFIGURED", "Konfigurasikan SMTP sebelum mengaktifkan email workflow."
        )
    if body.notify_email and not request.state.identity.get("email"):
        raise ApiError(
            409, "ACCOUNT_EMAIL_REQUIRED", "Notifikasi memerlukan akun dengan email yang disediakan Admin."
        )
    if (
        body.kind == "pipeline"
        and body.task != "ml"
        and (not body.steps or any(s.operation in {"join", "merge"} for s in body.steps))
    ):
        raise ApiError(
            422,
            "INVALID_PIPELINE",
            "Workflow pipeline memerlukan langkah unary; join/merge tersedia pada Preparation Studio.",
        )
    if body.rule not in {
        "metric_threshold",
        "negative_spike",
        "keyword_spike",
        "source_failure",
        "data_freshness",
        "training_failure",
    } or body.metric not in {"total", "positive", "negative", "neutral", "unknown", "engagement"}:
        raise ApiError(422, "INVALID_ALERT", "Rule atau metric alert tidak didukung.")


@router.get("/workflows")
def listing(project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    scope(conn, request, project_id)
    rows = [
        dict(r)
        for r in conn.execute(
            text(
                (
                    "SELECT * FROM project_resources WHERE project_id=:p AND kind IN "
                    "('pipeline','report','alert') AND archived_at IS NULL ORDER BY updated_at "
                    "DESC LIMIT 100"
                )
            ),
            {"p": project_id},
        ).mappings()
    ]
    for row in rows:
        row["configuration"].pop("notification_recipient", None)
    return rows


def workflow_configuration(body, request):
    value = body.model_dump(mode="json")
    if len(body.steps) == 1 and body.steps[0].operation == "sentiment":
        value.update({"nlp_staging": True, "follow_latest": False})
    if body.notify_email:
        from pantau.connectors import credential_cipher

        value["notification_recipient"] = (
            credential_cipher(request.app.state.settings)
            .encrypt(request.state.identity["email"].encode())
            .decode()
        )
    return value


@router.post("/workflows", status_code=201)
def create(
    project_id: UUID,
    body: Workflow,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    validate(body, conn, request, project_id)
    return {
        "id": create_resource(
            conn, request, project_id, body.kind, body.name, workflow_configuration(body, request)
        )
    }


@router.put("/workflows/{workflow_id}")
def update(
    project_id: UUID,
    workflow_id: UUID,
    body: Workflow,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    validate(body, conn, request, project_id)
    scope(conn, request, project_id, True)
    row = resource(conn, project_id, workflow_id)
    if row["kind"] != body.kind:
        raise ApiError(422, "WORKFLOW_KIND_IMMUTABLE", "Jenis workflow tidak dapat diubah.")
    save_resource(
        conn,
        request,
        project_id,
        workflow_id,
        row["version"],
        workflow_configuration(body, request),
        body.name,
    )
    return {"updated": True}


@router.delete("/workflows/{workflow_id}")
def archive(
    project_id: UUID,
    workflow_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    scope(conn, request, project_id, True)
    row = resource(conn, project_id, workflow_id)
    if row["kind"] not in {"pipeline", "report", "alert"}:
        raise ApiError(404, "NOT_FOUND", "Workflow tidak ditemukan.")
    conn.execute(
        text("UPDATE project_resources SET archived_at=now(),version=version+1 WHERE id=:id"),
        {"id": workflow_id},
    )
    return {"archived": True}


@router.post("/workflows/{workflow_id}/run", status_code=202)
def run(
    project_id: UUID,
    workflow_id: UUID,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    scope(conn, request, project_id, True)
    row = resource(conn, project_id, workflow_id)
    if row["kind"] not in {"pipeline", "report", "alert"}:
        raise ApiError(404, "NOT_FOUND", "Workflow tidak ditemukan.")
    if not row["configuration"].get("enabled"):
        raise ApiError(409, "WORKFLOW_DISABLED", "Aktifkan workflow sebelum dijalankan.")
    return queue_job(
        conn, request, project_id, workflow_id, row["kind"], {"resource_version": row["version"]}
    )


def aggregate(rows):
    counts = {
        "total": len(rows),
        "positive": 0,
        "negative": 0,
        "neutral": 0,
        "unknown": 0,
        "engagement": None,
    }
    for row in rows:
        label = (
            row.get("sentiment")
            if str(row.get("sentiment")) in {"positive", "negative", "neutral"}
            else "unknown"
        )
        counts[label] += 1
        try:
            value = float(row.get("engagement"))
            if value == value and abs(value) < 1e100:
                counts["engagement"] = (counts["engagement"] or 0) + value
        except (ValueError, TypeError):
            pass
    denominator = counts["positive"] + counts["negative"] + counts["neutral"]
    counts["net_sentiment_score"] = (
        (counts["positive"] - counts["negative"]) / denominator * 100 if denominator else None
    )
    return counts


def precompute(engine, job, source):
    config = source["configuration"]
    if config.get("task") == "ml":
        return None  # Training is queued atomically, executed by the bounded ML worker.
    with engine.connect() as conn:
        r = (
            conn.execute(
                text(
                    "SELECT * FROM analytical_revisions WHERE dataset_id=:d AND project_id=:p"
                    " AND (CAST(:r AS uuid) IS NULL OR id=:r) ORDER BY version DESC LIMIT 1"
                ),
                {
                    "d": config["dataset_id"],
                    "p": job["project_id"],
                    "r": None if config.get("follow_latest") else config["revision_id"],
                },
            )
            .mappings()
            .first()
        )
        if not r:
            raise ApiError(409, "WORKFLOW_DATA_UNAVAILABLE", "Revisi pipeline tidak tersedia.")
        rows = load_rows(conn, r["id"])
        stage_model = None
        prior = {}
        if config.get("nlp_staging"):
            from pantau.news_sentiment import MODEL_REVISION
            from pantau.sentiment_models import ENGLISH_REVISION

            stage_model = (
                MODEL_REVISION
                if config["steps"][0].get("options", {}).get("language", "id") == "id"
                else ENGLISH_REVISION
            )
            finished = conn.execute(
                text(
                    "SELECT result FROM operation_jobs WHERE resource_id=:id AND "
                    "status='succeeded' AND result->>'pipeline_complete'='true' AND "
                    "result->>'revision_id'=:r ORDER BY finished_at DESC LIMIT 1"
                ),
                {"id": source["id"], "r": str(r["id"])},
            ).scalar_one_or_none()
            if (
                finished
                and finished.get("steps", [{}])[0].get("options", {}).get("model_revision") == stage_model
            ):
                current = conn.execute(
                    text(
                        "SELECT id FROM analytical_revisions WHERE dataset_id=:d ORDER BY "
                        "version DESC LIMIT 1"
                    ),
                    {"d": config["dataset_id"]},
                ).scalar_one()
                if str(current) == finished.get("output_revision_id"):
                    return {
                        "already_completed": True,
                        "previous_result": finished,
                        "revision_id": str(r["id"]),
                    }
            prior = {
                v["row_number"]: v["assessment"]
                for v in conn.execute(
                    text(
                        "SELECT row_number,assessment FROM nlp_results WHERE resource_id=:id "
                        "AND revision_id=:r AND model_revision=:m"
                    ),
                    {"id": source["id"], "r": r["id"], "m": stage_model},
                ).mappings()
            }
            rows = [dict(row) | prior.get(i + 1, {}) for i, row in enumerate(rows)]
    from pantau.ml_process import isolated_calculate

    calculated = isolated_calculate(
        rows, {**job, "kind": "prepare", "config": {"steps": config["steps"]}}, engine, "operation_jobs"
    )
    return calculated | {
        "revision_id": str(r["id"]),
        "stage_model": stage_model,
        "prior_staged_rows": list(prior),
    }


def execute(conn, job, source, prepared=None):
    config = source["configuration"]
    # Trusted worker still checks project/revision binding explicitly.
    d = (
        conn.execute(
            text("SELECT * FROM analytical_datasets WHERE id=:d AND project_id=:p AND archived_at IS NULL"),
            {"d": config["dataset_id"], "p": job["project_id"]},
        )
        .mappings()
        .first()
    )
    r = (
        conn.execute(
            text(
                (
                    "SELECT * FROM analytical_revisions WHERE (CAST(:r AS uuid) IS NULL OR id=:r)"
                    " AND dataset_id=:d AND project_id=:p ORDER BY version DESC LIMIT 1"
                )
            ),
            {
                "r": None if config.get("follow_latest") else config["revision_id"],
                "d": config["dataset_id"],
                "p": job["project_id"],
            },
        )
        .mappings()
        .first()
    )
    if not d or not r:
        raise ApiError(409, "WORKFLOW_DATA_UNAVAILABLE", "Dataset atau revisi workflow tidak tersedia.")
    if job["kind"] == "pipeline" and config.get("task") == "ml":
        from pantau.job_permissions import assert_job_actor

        assert_job_actor(conn, source["created_by"], job["workspace_id"], project_id=job["project_id"])
        p = (
            conn.execute(text("SELECT * FROM projects WHERE id=:p"), {"p": job["project_id"]})
            .mappings()
            .one()
        )
        body = Run.model_validate(config["ml"] | {"revision_id": str(r["id"])})
        validate_run(body, r)
        # A schedule never starts a second training while its earlier run is outstanding.
        if conn.execute(
            text(
                "SELECT 1 FROM analytical_runs WHERE config->>'schedule_id'=:id AND status IN"
                " ('queued','running') LIMIT 1"
            ),
            {"id": str(source["id"])},
        ).first():
            raise ApiError(409, "SCHEDULE_TRAINING_ACTIVE", "Eksperimen jadwal sebelumnya masih aktif.")
        queued = enqueue_run(
            conn,
            p,
            body,
            r,
            source["created_by"],
            {"schedule_id": str(source["id"]), "operation_job_id": str(job["id"])},
        )
        return {
            "training_run_id": str(queued["id"]),
            "training_status": "queued",
            "revision_id": str(r["id"]),
            "dataset_id": str(d["id"]),
            "is_synthetic": d["is_synthetic"],
            "checksum": r["checksum"],
        }
    rows = load_rows(conn, r["id"])
    provenance = {
        "dataset_id": str(d["id"]),
        "revision_id": str(r["id"]),
        "checksum": r["checksum"],
        "is_synthetic": d["is_synthetic"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "record_count_definition": "dataset_records_not_unique_social_mentions",
    }
    if job["kind"] == "pipeline":
        if prepared and prepared.get("already_completed"):
            return prepared["previous_result"] | {"already_completed": True}
        if prepared is not None:
            if prepared["revision_id"] != str(r["id"]):
                raise ApiError(
                    409,
                    "DATA_CHANGED_DURING_PREPARATION",
                    "Revisi berubah ketika pipeline menghitung; jalankan kembali.",
                )
            output, history = prepared["rows"], prepared["history"]
        else:
            output, history = apply_steps(rows, config["steps"])
        if config.get("nlp_staging") and prepared:
            completed = 0
            prior_staged = set(prepared["prior_staged_rows"])
            fields = {
                "sentiment",
                "sentiment_confidence",
                "sentiment_inference",
                "sentiment_basis",
                "entity_sentiment",
            }
            for i, row in enumerate(output, 1):
                inference = row.get("sentiment_inference")
                if isinstance(inference, dict) and inference.get("model_revision") == prepared["stage_model"]:
                    completed += 1
                    if i not in prior_staged and row != rows[i - 1]:
                        conn.execute(
                            text(
                                "INSERT INTO "
                                "nlp_results(resource_id,workspace_id,project_id,revision_id,model_revision,row_number,assessment)"
                                " VALUES(:id,:w,:p,:r,:m,:n,CAST(:a AS jsonb)) ON CONFLICT DO"
                                " NOTHING"
                            ),
                            {
                                "id": source["id"],
                                "w": job["workspace_id"],
                                "p": job["project_id"],
                                "r": r["id"],
                                "m": prepared["stage_model"],
                                "n": i,
                                "a": json.dumps({k: row[k] for k in fields if k in row}),
                            },
                        )
            remaining = history[0].get("options", {}).get("sentiment_remaining", 0)
            if remaining:
                return provenance | {
                    "steps": history,
                    "pipeline_complete": False,
                    "staged_rows": completed,
                    "remaining_rows": remaining,
                    "output_revision_id": None,
                }
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:d,0))"), {"d": str(d["id"])})
            latest = conn.execute(
                text("SELECT id FROM analytical_revisions WHERE dataset_id=:d ORDER BY version DESC LIMIT 1"),
                {"d": d["id"]},
            ).scalar_one()
            if latest != r["id"]:
                raise ApiError(
                    409,
                    "DATA_CHANGED_DURING_PREPARATION",
                    "Dataset berubah selama inference; hasil batch ditahan dan revisi lain tidak ditimpa.",
                )
        if d["is_synthetic"]:
            for row in output:
                row.update(
                    {
                        k: rows[0].get(k)
                        for k in ("source_type", "generation_timestamp", "seed_version", "provenance")
                    }
                )
                row["is_synthetic"] = True
        written = write_revision(
            conn,
            d,
            output,
            {
                "operation": "saved_pipeline",
                "resource_id": str(source["id"]),
                "resource_version": source["version"],
                "parent_revision": str(r["id"]),
                "steps": history,
            },
        )
        return provenance | {
            "output_revision_id": str(written["revision_id"]),
            "output_rows": written["row_count"],
            "steps": history,
            "pipeline_complete": True,
        }
    metrics = aggregate(rows)
    result = provenance | {
        "metrics": metrics,
        "name": source["name"],
        "notification": "in_application_history",
    }
    if job["kind"] == "report":
        return result
    rule = config["rule"]
    available, reason, observed = True, None, metrics.get(config["metric"])
    if rule in {"source_failure", "training_failure"}:
        table, extra = (
            ("operation_jobs", " AND kind='sync'") if rule == "source_failure" else ("analytical_runs", "")
        )
        observed = conn.execute(
            text(
                f"SELECT count(*) FROM {table} WHERE project_id=:p AND status='failed' "
                "AND created_at>now()-interval '24 hours'" + extra
            ),
            {"p": job["project_id"]},
        ).scalar_one()
    elif rule == "data_freshness":
        observed = (datetime.now(timezone.utc) - r["created_at"]).total_seconds()
    elif rule in {"negative_spike", "keyword_spike"}:
        # Compare equal, non-overlapping recent seven-day windows using source timestamps.
        from collections import Counter
        from datetime import timedelta

        daily = Counter()
        for row in rows:
            if (
                rule == "keyword_spike"
                and config.get("keyword")
                and config["keyword"].casefold() not in json.dumps(row, ensure_ascii=False).casefold()
            ):
                continue
            if rule == "negative_spike" and row.get("sentiment") != "negative":
                continue
            if not row.get("published_at"):
                continue
            day = datetime.fromisoformat(row["published_at"].replace("Z", "+00:00")).date()
            daily[day] += 1
        if not daily or (max(daily) - min(daily)).days < 13:
            available, reason, observed = False, "INSUFFICIENT_TWO_WEEK_HISTORY", None
        else:
            end = max(daily)
            current = sum(v for day, v in daily.items() if end - timedelta(days=6) <= day <= end)
            previous = sum(
                v for day, v in daily.items() if end - timedelta(days=13) <= day < end - timedelta(days=6)
            )
            if previous:
                observed = (current - previous) / previous * 100
            else:
                available, reason, observed = False, "ZERO_BASELINE", None
            result["comparison"] = {
                "current": current,
                "previous": previous,
                "window_days": 7,
                "end": end.isoformat(),
            }
    if observed is None:
        available = False
    return result | {
        "rule": rule,
        "observed": observed,
        "threshold": config["threshold"],
        "triggered": observed >= config["threshold"] if available else None,
        "available": available,
        "reason": reason,
        "threshold_unit": "percent_change"
        if rule.endswith("spike")
        else "seconds_since_revision"
        if rule == "data_freshness"
        else "selected_metric_units",
    }


@router.get("/report-runs/{job_id}/export")
def export_report(
    project_id: UUID,
    job_id: UUID,
    request: Request,
    format: str = "pdf",
    conn: Connection = Depends(connection, scope="function"),
):
    scope(conn, request, project_id)
    row = (
        conn.execute(
            text(
                (
                    "SELECT result FROM operation_jobs WHERE id=:id AND project_id=:p AND "
                    "kind='report' AND status='succeeded'"
                )
            ),
            {"id": job_id, "p": project_id},
        )
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Hasil laporan selesai tidak ditemukan.")
    result = row["result"]
    records = [{"field": k, "value": v} for k, v in result.items() if k != "metrics"] + [
        {"field": k, "value": v} for k, v in result["metrics"].items()
    ]
    if format != "pdf":
        data, media = export_bytes(records, ["field", "value"], format)
    else:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

        from pantau.pdf_reports import PDF_RENDER_LOCK, _safe_text

        out = io.BytesIO()
        style = ParagraphStyle("body", fontName="PantauVera", fontSize=10, leading=15)
        story = [Paragraph(_safe_text("Laporan Pantau: " + result["name"]), style), Spacer(1, 15)]
        for entry in records:
            story.append(Paragraph(_safe_text(f"{entry['field']}: {entry['value']}"), style))
        with PDF_RENDER_LOCK:
            SimpleDocTemplate(out, pagesize=A4).build(story)
        data, media = out.getvalue(), "application/pdf"
    return Response(
        data,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="pantau-report-{job_id}.{format}"'},
    )
