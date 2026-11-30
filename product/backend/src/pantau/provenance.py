"""M04 publication services. Call only inside the shared workspace write lock/transaction."""

import json
import unicodedata
from uuid import uuid4

from sqlalchemy import text

from pantau.errors import ApiError
from pantau.matching import NORMALIZER_VERSION, TOKENIZER_VERSION, matches


def latest_revision(conn, project_id):
    row = (
        conn.execute(
            text("SELECT * FROM dataset_revisions WHERE project_id=:p ORDER BY revision DESC LIMIT 1"),
            {"p": project_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def head_item(conn, mention):
    return (
        conn.execute(
            text("""SELECT i.*,a.version AS assessment_version,a.label,a.method,
        s.revision AS association_revision FROM dataset_revision_items i
        JOIN sentiment_assessments a ON a.id=i.assessment_id
        JOIN association_sets s ON s.id=i.association_set_id
        WHERE i.revision_id=(SELECT id FROM dataset_revisions WHERE project_id=:p
            ORDER BY revision DESC LIMIT 1) AND i.mention_id=:m"""),
            {"p": mention["project_id"], "m": mention["mention_id"]},
        )
        .mappings()
        .first()
    )


def current_rules(conn, project_id):
    rules = (
        conn.execute(
            text("""SELECT r.* FROM brands b JOIN brand_rule_versions r
        ON r.brand_id=b.id AND r.version=b.current_rule_version WHERE b.project_id=:p ORDER BY b.id"""),
            {"p": project_id},
        )
        .mappings()
        .all()
    )
    for rule in rules:
        if (
            rule["normalizer_version"] != NORMALIZER_VERSION
            or rule["tokenizer_version"] != TOKENIZER_VERSION
            or rule["unicode_version"] != unicodedata.unidata_version
        ):
            raise ApiError(
                409, "MATCHER_VERSION_UNAVAILABLE", "Versi normalisasi aturan belum didukung runtime ini."
            )
    return rules


def insert_assessment(conn, mv, label, method="imported", actor=None, version=1):
    assessment_id = uuid4()
    conn.execute(
        text("""INSERT INTO sentiment_assessments(id,workspace_id,project_id,source_id,mention_id,
        mention_version_id,version,label,method,batch_id,actor,language)
        VALUES(:id,:w,:p,:s,:m,:mv,:v,:label,:method,:b,:actor,:language)"""),
        {
            "id": assessment_id,
            "w": mv["workspace_id"],
            "p": mv["project_id"],
            "s": mv["source_id"],
            "m": mv["mention_id"],
            "mv": mv["id"],
            "v": version,
            "label": label,
            "method": method,
            "b": mv["batch_id"],
            "actor": actor,
            "language": mv["language"],
        },
    )
    return assessment_id


def association_definition(mv, rules, confirmed=()):
    confirmed = set(str(x) for x in confirmed)
    valid = {str(r["brand_id"]) for r in rules if r["match_mode"] == "confirmed_assignment"}
    if not confirmed.issubset(valid):
        raise ApiError(
            422, "INVALID_ASSIGNMENT", "Konfirmasi hanya untuk brand mode penetapan pada proyek ini."
        )
    evaluated, entries = [], []
    for rule in rules:
        evaluated.append({"brand_id": str(rule["brand_id"]), "rule_version": rule["version"]})
        if matches(
            mv["text"],
            rule["tokenized_terms"],
            rule["match_mode"],
            confirmed=str(rule["brand_id"]) in confirmed,
        ):
            entries.append(
                {
                    "brand_id": str(rule["brand_id"]),
                    "rule_version": rule["version"],
                    "method": rule["match_mode"],
                }
            )
    return evaluated, entries


def insert_associations(conn, mv, evaluated, entries, revision=1, actor=None):
    sid = uuid4()
    args = {
        "id": sid,
        "w": mv["workspace_id"],
        "p": mv["project_id"],
        "s": mv["source_id"],
        "m": mv["mention_id"],
        "mv": mv["id"],
        "v": revision,
        "rules": json.dumps(evaluated),
        "actor": actor,
    }
    conn.execute(
        text("""INSERT INTO association_sets(id,workspace_id,project_id,source_id,mention_id,
        mention_version_id,revision,evaluated_rules,actor)
        VALUES(:id,:w,:p,:s,:m,:mv,:v,CAST(:rules AS jsonb),:actor)"""),
        args,
    )
    if entries:
        conn.execute(
            text("""INSERT INTO brand_mentions(workspace_id,project_id,association_set_id,brand_id,
            rule_version,method) VALUES(:w,:p,:id,:brand_id,:rule_version,:method)"""),
            [{**args, **e} for e in entries],
        )
    return sid


def import_provenance(conn, mv, rules):
    aid = insert_assessment(conn, mv, mv["imported_sentiment"] or "unknown")
    evaluated, entries = association_definition(mv, rules)
    sid = insert_associations(conn, mv, evaluated, entries)
    return {
        "source_id": mv["source_id"],
        "mention_id": mv["mention_id"],
        "mention_version_id": mv["id"],
        "assessment_id": aid,
        "association_set_id": sid,
    }


def publish_revision(conn, project, changes, reason, actor=None, publication=None):
    if not changes:
        return latest_revision(conn, project["id"])
    parent = latest_revision(conn, project["id"])
    rid = uuid4()
    result = dict(
        conn.execute(
            text("""INSERT INTO dataset_revisions(id,workspace_id,project_id,revision,
        parent_id,reason,import_publication_id,actor,project_timezone)
        VALUES(:id,:w,:p,:v,:parent,:reason,:pub,:actor,:tz) RETURNING *"""),
            {
                "id": rid,
                "w": project["workspace_id"],
                "p": project["id"],
                "v": parent["revision"] + 1 if parent else 1,
                "parent": parent["id"] if parent else None,
                "reason": reason,
                "pub": publication,
                "actor": actor,
                "tz": project["timezone"],
            },
        )
        .mappings()
        .one()
    )
    # Full closed manifest, copied with relational INSERT SELECT, not a query/aggregate snapshot.
    if parent:
        conn.execute(
            text("""INSERT INTO dataset_revision_items(workspace_id,project_id,revision_id,source_id,
            mention_id,mention_version_id,assessment_id,association_set_id)
            SELECT
            workspace_id,project_id,:id,source_id,mention_id,mention_version_id,assessment_id,association_set_id
            FROM dataset_revision_items WHERE revision_id=:parent
            AND NOT (mention_id=ANY(CAST(:changed AS uuid[])))"""),
            {"id": rid, "parent": parent["id"], "changed": list(changes)},
        )
    conn.execute(
        text("""INSERT INTO dataset_revision_items(workspace_id,project_id,revision_id,source_id,
        mention_id,mention_version_id,assessment_id,association_set_id)
        VALUES(:w,:p,:id,:source_id,:mention_id,:mention_version_id,:assessment_id,:association_set_id)"""),
        [{"w": project["workspace_id"], "p": project["id"], "id": rid, **item} for item in changes.values()],
    )
    return result


def require_bootstrapped(conn, project_id):
    missing = conn.execute(
        text("""SELECT 1 FROM mentions m WHERE m.project_id=:p AND NOT EXISTS(
        SELECT 1 FROM dataset_revision_items i JOIN dataset_revisions r ON r.id=i.revision_id
        JOIN mention_versions v ON v.id=i.mention_version_id
        WHERE r.id=(SELECT id FROM dataset_revisions WHERE project_id=:p ORDER BY revision DESC LIMIT 1)
          AND i.mention_id=m.id AND v.version=m.current_version) LIMIT 1"""),
        {"p": project_id},
    ).first()
    if missing:
        raise ApiError(
            409,
            "LEGACY_BOOTSTRAP_REQUIRED",
            "Data M03 memerlukan inisialisasi provenance eksplisit pada halaman tinjauan.",
        )
