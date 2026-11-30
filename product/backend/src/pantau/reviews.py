"""M04 review API. No M05 query/aggregation/feed snapshot functionality."""

import hashlib
import json
import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from pantau.auth import connection, require_writer, workspace_access
from pantau.errors import ApiError
from pantau.projects import find_project
from pantau.provenance import (
    association_definition,
    current_rules,
    head_item,
    import_provenance,
    insert_assessment,
    insert_associations,
    latest_revision,
    publish_revision,
)
from pantau.schemas import Input

router = APIRouter(prefix="/v1")
Label = Literal["positive", "negative", "neutral", "unknown"]


class AssessmentInput(Input):
    mention_version_id: UUID
    label: Label
    method: Literal["manual"]
    expected_assessment_version: int = Field(ge=1, strict=True)


class AssociationInput(Input):
    mention_version_id: UUID
    expected_association_revision: int = Field(ge=1, strict=True)
    confirmed_brand_ids: list[UUID] = Field(default_factory=list, max_length=100)
    # Guard against submitting a form rendered with older rules.
    expected_rules: dict[UUID, int]


class AssessmentOut(BaseModel):
    id: UUID
    mention_id: UUID
    mention_version_id: UUID
    version: int
    label: Label
    method: Literal["imported", "manual"]
    source_id: UUID
    batch_id: UUID
    actor: UUID | None
    confidence: float | None
    language: str | None
    model_version: str | None
    rule_version: str | None
    assessed_at: datetime


class RevisionOut(BaseModel):
    id: UUID
    workspace_id: UUID
    project_id: UUID
    revision: int
    parent_id: UUID | None
    reason: str
    status: Literal["committed"]
    import_publication_id: UUID | None
    actor: UUID | None
    project_timezone: str
    created_at: datetime
    published_at: datetime


class MutationOut(BaseModel):
    changed: bool
    assessment: AssessmentOut | None = None
    association_set_id: UUID | None = None
    association_revision: int | None = None
    dataset_revision: RevisionOut | None


def project_access(conn, request, project_id, write=False):
    project = find_project(conn, project_id)
    access = workspace_access(request, conn, project["workspace_id"])
    if write:
        require_writer(access)
    return project


def mention_access(conn, request, mention_id, write=False):
    mention = conn.execute(text("SELECT * FROM mentions WHERE id=:m"), {"m": mention_id}).mappings().first()
    if not mention:
        raise ApiError(404, "NOT_FOUND", "Mention tidak ditemukan.")
    project = project_access(conn, request, mention["project_id"], write)
    return dict(mention), project


def version_access(conn, mention, version_id):
    row = (
        conn.execute(
            text("SELECT * FROM mention_versions WHERE id=:id AND mention_id=:m"),
            {"id": version_id, "m": mention["id"]},
        )
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Versi mention tidak ditemukan.")
    return dict(row)


def replay(conn, request, project, operation, body):
    key = request.headers.get("Idempotency-Key", "")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", key):
        raise ApiError(422, "INVALID_IDEMPOTENCY_KEY", "Idempotency-Key wajib 8–128 karakter aman.")
    digest = hashlib.sha256(json.dumps(jsonable_encoder(body), sort_keys=True).encode()).hexdigest()
    args = {"w": project["workspace_id"], "p": project["id"], "op": operation, "key": key, "hash": digest}
    row = (
        conn.execute(
            text("""SELECT payload_hash,response FROM provenance_operations
        WHERE workspace_id=:w AND operation=:op AND idempotency_key=:key"""),
            args,
        )
        .mappings()
        .first()
    )
    if row and row["payload_hash"] != digest:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "Kunci sudah dipakai untuk perubahan berbeda.")
    return args, row["response"] if row else None


def remember(conn, args, response):
    encoded = jsonable_encoder(MutationOut.model_validate(response))
    conn.execute(
        text("""INSERT INTO provenance_operations(workspace_id,project_id,operation,idempotency_key,
        payload_hash,response) VALUES(:w,:p,:op,:key,:hash,CAST(:response AS jsonb))"""),
        {**args, "response": json.dumps(encoded)},
    )
    return encoded


def assert_head(mv, mention, item):
    if not item:
        raise ApiError(409, "LEGACY_BOOTSTRAP_REQUIRED", "Inisialisasi provenance data M03 sebelum meninjau.")
    if mv["version"] != mention["current_version"] or item["mention_version_id"] != mv["id"]:
        raise ApiError(
            409, "MENTION_VERSION_CONFLICT", "Konten mention sudah diperbarui. Muat ulang sebelum menyimpan."
        )


@router.post("/mentions/{mention_id}/sentiment-assessments", response_model=MutationOut, status_code=201)
def manual(
    mention_id: UUID,
    body: AssessmentInput,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    mention, project = mention_access(conn, request, mention_id, True)
    args, previous = replay(
        conn, request, project, "manual_assessment", {"mention": mention_id, **body.model_dump()}
    )
    if previous:
        return previous
    # Re-read after the workspace lock to reject concurrent content changes.
    mention, _ = mention_access(conn, request, mention_id)
    mv = version_access(conn, mention, body.mention_version_id)
    item = head_item(conn, mv)
    assert_head(mv, mention, item)
    if body.expected_assessment_version != item["assessment_version"]:
        raise ApiError(
            409,
            "ASSESSMENT_VERSION_CONFLICT",
            "Penilaian telah berubah. Muat ulang histori sebelum menyimpan.",
        )
    old = dict(
        conn.execute(text("SELECT * FROM sentiment_assessments WHERE id=:id"), {"id": item["assessment_id"]})
        .mappings()
        .one()
    )
    # The first explicit manual confirmation changes provenance even if the label is equal.
    if old["label"] == body.label and old["method"] == "manual":
        return remember(
            conn,
            args,
            {"changed": False, "assessment": old, "dataset_revision": latest_revision(conn, project["id"])},
        )
    aid = insert_assessment(
        conn, mv, body.label, "manual", request.state.identity["subject"], old["version"] + 1
    )
    changed = {
        "source_id": mv["source_id"],
        "mention_id": mv["mention_id"],
        "mention_version_id": mv["id"],
        "assessment_id": aid,
        "association_set_id": item["association_set_id"],
    }
    revision = publish_revision(
        conn, project, {mv["mention_id"]: changed}, "manual_assessment", request.state.identity["subject"]
    )
    assessment = (
        conn.execute(text("SELECT * FROM sentiment_assessments WHERE id=:id"), {"id": aid}).mappings().one()
    )
    return remember(
        conn, args, {"changed": True, "assessment": dict(assessment), "dataset_revision": revision}
    )


@router.post("/mentions/{mention_id}/brand-associations", response_model=MutationOut, status_code=201)
def associate(
    mention_id: UUID,
    body: AssociationInput,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    mention, project = mention_access(conn, request, mention_id, True)
    args, previous = replay(
        conn, request, project, "brand_association", {"mention": mention_id, **body.model_dump()}
    )
    if previous:
        return previous
    mention, _ = mention_access(conn, request, mention_id)
    mv = version_access(conn, mention, body.mention_version_id)
    item = head_item(conn, mv)
    assert_head(mv, mention, item)
    if item["association_revision"] != body.expected_association_revision:
        raise ApiError(
            409, "ASSOCIATION_VERSION_CONFLICT", "Asosiasi telah berubah. Muat ulang sebelum konfirmasi."
        )
    rules = current_rules(conn, project["id"])
    if {r["brand_id"]: r["version"] for r in rules} != body.expected_rules:
        raise ApiError(
            409, "RULE_VERSION_CONFLICT", "Aturan brand berubah. Muat ulang sebelum evaluasi ulang."
        )
    evaluated, entries = association_definition(mv, rules, body.confirmed_brand_ids)
    old = (
        conn.execute(text("SELECT * FROM association_sets WHERE id=:id"), {"id": item["association_set_id"]})
        .mappings()
        .one()
    )
    old_entries = [
        dict(r)
        for r in conn.execute(
            text("""SELECT brand_id::text,rule_version,method
        FROM brand_mentions WHERE association_set_id=:id ORDER BY brand_id"""),
            {"id": old["id"]},
        ).mappings()
    ]
    if old["evaluated_rules"] == evaluated and old_entries == entries:
        return remember(
            conn,
            args,
            {
                "changed": False,
                "association_set_id": old["id"],
                "association_revision": old["revision"],
                "dataset_revision": latest_revision(conn, project["id"]),
            },
        )
    sid = insert_associations(
        conn, mv, evaluated, entries, old["revision"] + 1, request.state.identity["subject"]
    )
    changed = {
        "source_id": mv["source_id"],
        "mention_id": mv["mention_id"],
        "mention_version_id": mv["id"],
        "assessment_id": item["assessment_id"],
        "association_set_id": sid,
    }
    revision = publish_revision(
        conn, project, {mv["mention_id"]: changed}, "brand_association", request.state.identity["subject"]
    )
    return remember(
        conn,
        args,
        {
            "changed": True,
            "association_set_id": sid,
            "association_revision": old["revision"] + 1,
            "dataset_revision": revision,
        },
    )


@router.get("/mentions/{mention_id}/sentiment-assessments", response_model=list[AssessmentOut])
def assessment_history(
    mention_id: UUID,
    request: Request,
    mention_version_id: UUID,
    before_version: int | None = Query(default=None, ge=1),
    conn: Connection = Depends(connection, scope="function"),
):
    mention, _ = mention_access(conn, request, mention_id)
    version_access(conn, mention, mention_version_id)
    return (
        conn.execute(
            text("""SELECT * FROM sentiment_assessments WHERE mention_version_id=:mv
        AND (CAST(:before AS int) IS NULL OR version<:before) ORDER BY version DESC LIMIT 50"""),
            {"mv": mention_version_id, "before": before_version},
        )
        .mappings()
        .all()
    )


@router.get("/projects/{project_id}/dataset-revisions", response_model=list[RevisionOut])
def revisions(
    project_id: UUID,
    request: Request,
    before: int | None = Query(default=None, ge=1),
    conn: Connection = Depends(connection, scope="function"),
):
    project_access(conn, request, project_id)
    return (
        conn.execute(
            text("""SELECT * FROM dataset_revisions WHERE project_id=:p
        AND (CAST(:before AS bigint) IS NULL OR revision<:before) ORDER BY revision DESC LIMIT 50"""),
            {"p": project_id, "before": before},
        )
        .mappings()
        .all()
    )


class ReviewItem(BaseModel):
    mention_id: UUID
    mention_version_id: UUID
    mention_version: int
    text: str
    published_at: datetime
    source_id: UUID
    source_name: str
    batch_id: UUID
    assessment: AssessmentOut
    association_set_id: UUID
    association_revision: int
    brands: list[dict]


class ReviewOut(BaseModel):
    dataset_revision: RevisionOut | None
    items: list[ReviewItem]
    next_after: UUID | None
    legacy_bootstrap_required: bool


@router.get("/projects/{project_id}/review-mentions", response_model=ReviewOut)
def review_list(
    project_id: UUID,
    request: Request,
    revision_id: UUID | None = None,
    after: UUID | None = None,
    conn: Connection = Depends(connection, scope="function"),
):
    project_access(conn, request, project_id)
    revision = latest_revision(conn, project_id)
    if revision_id:
        row = (
            conn.execute(
                text("SELECT * FROM dataset_revisions WHERE id=:id AND project_id=:p"),
                {"id": revision_id, "p": project_id},
            )
            .mappings()
            .first()
        )
        if not row:
            raise ApiError(404, "NOT_FOUND", "Revisi dataset tidak ditemukan.")
        revision = dict(row)
    if not revision:
        legacy = conn.execute(
            text("SELECT EXISTS(SELECT 1 FROM mentions WHERE project_id=:p)"), {"p": project_id}
        ).scalar_one()
        return {
            "dataset_revision": None,
            "items": [],
            "next_after": None,
            "legacy_bootstrap_required": legacy,
        }
    rows = (
        conn.execute(
            text("""SELECT i.*,v.text,v.version AS mention_version,v.published_at,v.batch_id,
        s.name AS source_name,a.revision AS association_revision
        FROM dataset_revision_items i JOIN mention_versions v ON v.id=i.mention_version_id
        JOIN source_connections s ON s.id=i.source_id JOIN association_sets a ON a.id=i.association_set_id
        WHERE i.revision_id=:r AND (CAST(:after AS uuid) IS NULL OR i.mention_id>:after)
        ORDER BY i.mention_id LIMIT 51"""),
            {"r": revision["id"], "after": after},
        )
        .mappings()
        .all()
    )
    items = []
    for row in rows[:50]:
        assessment = dict(
            conn.execute(
                text("SELECT * FROM sentiment_assessments WHERE id=:id"), {"id": row["assessment_id"]}
            )
            .mappings()
            .one()
        )
        brands = [
            dict(r)
            for r in conn.execute(
                text("""SELECT b.brand_id,b.rule_version,b.method,r.brand_name
            FROM brand_mentions b JOIN brand_rule_versions r ON r.brand_id=b.brand_id AND
            r.version=b.rule_version
            WHERE b.association_set_id=:id ORDER BY b.brand_id"""),
                {"id": row["association_set_id"]},
            ).mappings()
        ]
        items.append({**row, "assessment": assessment, "brands": brands})
    return {
        "dataset_revision": revision,
        "items": items,
        "next_after": rows[49]["mention_id"] if len(rows) > 50 else None,
        "legacy_bootstrap_required": False,
    }


class BootstrapInput(Input):
    confirmed: Literal[True]


class AssociationHistoryOut(BaseModel):
    id: UUID
    mention_version_id: UUID
    revision: int
    evaluated_rules: list[dict]
    actor: UUID | None
    created_at: datetime
    brands: list[dict]


@router.get("/mentions/{mention_id}/brand-associations", response_model=list[AssociationHistoryOut])
def association_history(
    mention_id: UUID,
    request: Request,
    mention_version_id: UUID,
    before_revision: int | None = Query(default=None, ge=1),
    conn: Connection = Depends(connection, scope="function"),
):
    mention, _ = mention_access(conn, request, mention_id)
    version_access(conn, mention, mention_version_id)
    rows = (
        conn.execute(
            text("""SELECT * FROM association_sets WHERE mention_version_id=:mv
        AND (CAST(:before AS int) IS NULL OR revision<:before) ORDER BY revision DESC LIMIT 50"""),
            {"mv": mention_version_id, "before": before_revision},
        )
        .mappings()
        .all()
    )
    return [
        {
            **row,
            "brands": [
                dict(b)
                for b in conn.execute(
                    text("""SELECT brand_id,rule_version,method
        FROM brand_mentions WHERE association_set_id=:id ORDER BY brand_id"""),
                    {"id": row["id"]},
                ).mappings()
            ],
        }
        for row in rows
    ]


@router.post("/projects/{project_id}/dataset-revisions/bootstrap", response_model=RevisionOut | None)
def bootstrap(
    project_id: UUID,
    body: BootstrapInput,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    project = project_access(conn, request, project_id, True)
    existing = latest_revision(conn, project_id)
    if existing:
        return existing
    rows = (
        conn.execute(
            text("""SELECT v.* FROM mentions m JOIN mention_versions v ON v.mention_id=m.id
        AND v.version=m.current_version WHERE m.project_id=:p ORDER BY m.id"""),
            {"p": project_id},
        )
        .mappings()
        .all()
    )
    if not rows:
        return None
    historical_versions = (
        conn.execute(
            text("""SELECT v.* FROM mention_versions v JOIN mentions m
        ON m.id=v.mention_id WHERE m.project_id=:p AND v.version<>m.current_version"""),
            {"p": project_id},
        )
        .mappings()
        .all()
    )
    for mv in historical_versions:
        # Label lineage is known from M03; historical associations are deliberately not invented.
        insert_assessment(conn, mv, mv["imported_sentiment"] or "unknown")
    rules = current_rules(conn, project_id)
    # Explicit legacy activation: current head data and rules, not invented historical M04 revisions.
    changes = {mv["mention_id"]: import_provenance(conn, mv, rules) for mv in rows}
    return publish_revision(conn, project, changes, "legacy_bootstrap", request.state.identity["subject"])
