"""Batched offline NLP jobs and explicit target-specific manual corrections."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import Connection

from pantau.accounts import audit
from pantau.auth import connection
from pantau.data_studio import load_rows
from pantau.datasets_v2 import dataset, revision, scope, write_revision
from pantau.errors import ApiError
from pantau.resources import create_resource, queue_job
from pantau.schemas import Input

router = APIRouter(prefix="/v1/projects/{project_id}/datasets/{dataset_id}")


class SentimentJob(Input):
    revision_id: UUID
    column: str = Field(max_length=100)
    language: str


@router.post("/sentiment-jobs", status_code=202)
def queue_sentiment(
    project_id: UUID,
    dataset_id: UUID,
    body: SentimentJob,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    _, d = dataset(conn, request, project_id, dataset_id)
    scope(conn, request, project_id, True)
    r = revision(conn, dataset_id, body.revision_id)
    if body.column not in r["columns"] or body.language not in {"id", "en"} or len(r["columns"]) > 94:
        raise ApiError(
            422,
            "INVALID_SENTIMENT_INPUT",
            "Pilih bahasa id/en, kolom teks, dan sisakan sedikitnya enam kolom untuk provenance inference.",
        )
    config = {
        "kind": "pipeline",
        "name": "NLP Sentiment — " + d["name"][:70],
        "dataset_id": str(dataset_id),
        "revision_id": str(r["id"]),
        "follow_latest": False,
        "nlp_staging": True,
        "enabled": True,
        "interval_seconds": None,
        "steps": [
            {
                "operation": "sentiment",
                "column": body.column,
                "options": {"language": body.language, "batch_size": 32},
            }
        ],
    }
    rid = create_resource(conn, request, project_id, "pipeline", config["name"], config)
    return queue_job(
        conn,
        request,
        project_id,
        rid,
        "pipeline",
        {"resource_version": 1, "trigger": "explicit_sentiment_inference"},
    ) | {
        "pipeline_id": rid,
        "batch_size": 32,
        "automatic_continuation": True,
        "entity_sentiment_policy": "never_copy_post_label_to_entities",
    }


class Correction(Input):
    revision_id: UUID
    row_number: int = Field(ge=1, le=50000)
    label: str
    entity: str | None = Field(None, max_length=100)
    reason: str = Field(min_length=3, max_length=500)


@router.post("/sentiment-corrections", status_code=201)
def correct(
    project_id: UUID,
    dataset_id: UUID,
    body: Correction,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    _, d = dataset(conn, request, project_id, dataset_id)
    scope(conn, request, project_id, True)
    r = revision(conn, dataset_id, body.revision_id)
    if body.label not in {"positive", "neutral", "negative", "unknown"} or body.row_number > r["row_count"]:
        raise ApiError(422, "INVALID_SENTIMENT_LABEL", "Label atau nomor record tidak valid.")
    rows = load_rows(conn, r["id"])
    row = rows[body.row_number - 1]
    assessment = {
        "label": body.label,
        "basis": "manual_correction",
        "reviewer": str(request.state.identity["subject"]),
        "reason": body.reason,
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
        "source_revision": str(r["id"]),
    }
    if body.entity:
        available = (
            row.get("entities")
            if isinstance(row.get("entities"), list)
            else [row.get("entity")]
            if row.get("entity")
            else []
        )
        if body.entity not in available:
            raise ApiError(422, "UNKNOWN_ENTITY", "Entitas harus tercantum pada record sumber.")
        prior = row.get("entity_sentiment") if isinstance(row.get("entity_sentiment"), dict) else {}
        row["entity_sentiment"] = {**prior, body.entity: assessment}
    else:
        row.update(
            {
                "sentiment": body.label,
                "sentiment_basis": "manual_correction",
                "sentiment_confidence": None,
                "sentiment_review": assessment,
            }
        )
    written = write_revision(
        conn,
        d,
        rows,
        {
            "operation": "manual_sentiment_correction",
            "parent_revision": str(r["id"]),
            "row_number": body.row_number,
            "entity": body.entity,
        },
    )
    audit(
        conn,
        request.state.identity["subject"],
        "sentiment_corrected",
        {
            "dataset_id": str(dataset_id),
            "revision_id": str(written["revision_id"]),
            "entity_specific": bool(body.entity),
        },
    )
    return written
