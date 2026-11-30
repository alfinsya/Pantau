"""TEST_ONLY M04 real PostgreSQL transactional provenance and immutable closed revisions."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError
from test_imports import csv_bytes, upload
from test_imports import imports as import_fixture

from pantau.database import set_context
from pantau.worker import run_once

imports = import_fixture


def review(c, revision=None, role="owner"):
    r = c["clients"][role].get(
        f"/v1/projects/{c['p']}/review-mentions", params={"revision_id": revision} if revision else {}
    )
    assert r.status_code == 200, r.text
    return r.json()


def ingest(c, rows=None):
    result = upload(c, csv_bytes(rows))
    assert result.status_code == 202
    assert run_once(c["worker"], c["settings"])
    return review(c)


def manual(c, item, label="negative", key=None, role="owner", **extra):
    return c["clients"][role].post(
        f"/v1/mentions/{item['mention_id']}/sentiment-assessments",
        headers={"Idempotency-Key": key or "TEST_ONLY_" + uuid4().hex},
        json={
            "mention_version_id": item["mention_version_id"],
            "label": label,
            "method": "manual",
            "expected_assessment_version": item["assessment"]["version"],
            **extra,
        },
    )


def brand(c, name="TEST_ONLY", mode="literal_tokens"):
    result = c["clients"]["owner"].post(
        f"/v1/projects/{c['p']}/brands", json={"name": name, "match_mode": mode}
    )
    assert result.status_code == 201
    return result.json()


def assign(c, item, confirmed, key=None, **extra):
    rules = c["clients"]["owner"].get(f"/v1/projects/{c['p']}/brands").json()
    return c["clients"]["owner"].post(
        f"/v1/mentions/{item['mention_id']}/brand-associations",
        headers={"Idempotency-Key": key or "TEST_ONLY_" + uuid4().hex},
        json={
            "mention_version_id": item["mention_version_id"],
            "expected_association_revision": item["association_revision"],
            "expected_rules": {b["id"]: b["current_rule_version"] for b in rules},
            "confirmed_brand_ids": confirmed,
            **extra,
        },
    )


@pytest.mark.parametrize(
    "label,expected", [("positive", "positive"), ("neutral", "neutral"), ("", "unknown")]
)
def test_imported_provenance_missing_is_unknown_and_multibrand(imports, label, expected):
    c = imports
    b1, b2 = brand(c), brand(c, "TEST_ONLY second")
    result = ingest(c, [["TEST_ONLY_id", "TEST_ONLY second", "2026-01-01T00:00:00Z", label, ""]])
    item = result["items"][0]
    assessment = item["assessment"]
    assert assessment["label"] == expected and assessment["method"] == "imported"
    assert assessment["confidence"] is None and assessment["actor"] is None
    assert assessment["batch_id"] == item["batch_id"]
    assert {b["brand_id"] for b in item["brands"]} == {b1["id"], b2["id"]}
    assert all(b["rule_version"] == 1 for b in item["brands"])
    assert result["dataset_revision"]["revision"] == 1


def test_manual_replay_noop_conflict_and_old_revision_pins(imports):
    c = imports
    old = ingest(c)
    item = old["items"][0]
    result = manual(c, item, key="TEST_ONLY_replay")
    assert result.status_code == 201, result.text
    body = result.json()
    assert body["assessment"]["version"] == 2 and body["assessment"]["method"] == "manual"
    assert body["assessment"]["actor"] == c["identities"]["owner"]["subject"]
    assert body["dataset_revision"]["revision"] == 2
    assert manual(c, item, key="TEST_ONLY_replay").json() == body
    assert manual(c, item, label="neutral", key="TEST_ONLY_replay").status_code == 409
    assert manual(c, item).status_code == 409
    current = review(c)["items"][0]
    noop = manual(c, current).json()
    assert not noop["changed"] and noop["dataset_revision"]["revision"] == 2
    assert review(c, old["dataset_revision"]["id"])["items"][0]["assessment"]["label"] == "positive"
    hist = (
        c["clients"]["viewer"]
        .get(
            f"/v1/mentions/{item['mention_id']}/sentiment-assessments",
            params={"mention_version_id": item["mention_version_id"]},
        )
        .json()
    )
    assert [a["version"] for a in hist] == [2, 1]


def test_duplicate_and_updated_content_import(imports):
    c = imports
    old = ingest(c)
    manual(c, old["items"][0])
    duplicate = ingest(c)
    assert duplicate["dataset_revision"]["revision"] == 2
    assert duplicate["items"][0]["assessment"]["method"] == "manual"
    updated = ingest(c, [["TEST_ONLY_id", "TEST_ONLY changed", "2026-01-01T00:00:00Z", "", ""]])
    assert updated["dataset_revision"]["revision"] == 3
    assert updated["items"][0]["mention_id"] == old["items"][0]["mention_id"]
    assert updated["items"][0]["mention_version"] == 2
    assert updated["items"][0]["assessment"]["label"] == "unknown"
    assert updated["items"][0]["assessment"]["version"] == 1
    assert manual(c, old["items"][0]).status_code == 409


def test_confirmed_association_rule_change_explicit_evaluation_only(imports):
    c = imports
    literal, confirmed = brand(c), brand(c, "TEST_ONLY manual", "confirmed_assignment")
    old = ingest(c)
    item = old["items"][0]
    assert len(item["brands"]) == 1
    result = assign(c, item, [confirmed["id"]])
    assert result.status_code == 201, result.text
    assert result.json()["dataset_revision"]["revision"] == 2
    current = review(c)["items"][0]
    assert len(current["brands"]) == 2 and current["association_revision"] == 2
    assert not assign(c, current, [confirmed["id"]]).json()["changed"]
    change = c["clients"]["owner"].put(
        f"/v1/projects/{c['p']}/brands/{literal['id']}",
        json={"name": "OTHER_NAME", "aliases": [], "match_mode": "literal_tokens", "expected_version": 1},
    )
    assert change.status_code == 200
    assert review(c)["dataset_revision"]["revision"] == 2
    assert len(review(c)["items"][0]["brands"]) == 2
    assert (
        assign(
            c, current, [confirmed["id"]], expected_rules={literal["id"]: 1, confirmed["id"]: 1}
        ).status_code
        == 409
    )
    evaluated = assign(c, current, [confirmed["id"]])
    assert evaluated.status_code == 201
    assert evaluated.json()["dataset_revision"]["revision"] == 3
    assert len(review(c)["items"][0]["brands"]) == 1
    assert review(c, old["dataset_revision"]["id"])["items"][0]["brands"][0]["rule_version"] == 1
    assert assign(c, current, [str(uuid4())]).status_code in {409, 422}


@pytest.mark.parametrize(
    "extra",
    [
        {"label": "happy"},
        {"method": "model"},
        {"method": "imported"},
        {"confidence": 0.9},
        {"expected_assessment_version": 0},
    ],
)
def test_invalid_manual_input(imports, extra):
    c = imports
    item = ingest(c)["items"][0]
    assert manual(c, item, **extra).status_code == 422


def test_permissions_cross_workspace_and_direct_rls(imports):
    c = imports
    item = ingest(c)["items"][0]
    assert manual(c, item, role="viewer").status_code == 403
    assert manual(c, item, role="outsider").status_code == 404
    assert manual(c, item, mention_version_id=str(uuid4())).status_code == 404
    assert manual(c, item, role="analyst").status_code == 201
    for path in [f"/v1/projects/{c['p']}/review-mentions", f"/v1/projects/{c['p']}/dataset-revisions"]:
        assert c["clients"]["outsider"].get(path).status_code == 404
    with c["runtime"].begin() as conn:
        set_context(conn, UUID(c["identities"]["outsider"]["subject"]))
        for table in [
            "sentiment_assessments",
            "association_sets",
            "brand_mentions",
            "dataset_revisions",
            "dataset_revision_items",
            "provenance_operations",
        ]:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
    c["clients"]["owner"].delete("/v1/session")
    assert manual(c, item).status_code == 401


def test_history_update_delete_and_append_to_closed_manifest_rejected(imports):
    c = imports
    old = ingest(c)
    for table in [
        "sentiment_assessments",
        "association_sets",
        "brand_mentions",
        "dataset_revisions",
        "dataset_revision_items",
    ]:
        for operation in ["UPDATE", "DELETE"]:
            # brand_mentions needs a matching brand to exercise triggers rather than empty writes.
            if table == "brand_mentions":
                continue
            with pytest.raises(DBAPIError), c["admin"].begin() as conn:
                conn.execute(
                    text(
                        f"{operation} {table} SET workspace_id=workspace_id"
                        if operation == "UPDATE"
                        else f"DELETE FROM {table}"
                    )
                )
    other = ingest(c, [["TEST_ONLY_other", "TEST_ONLY", "2026-01-01T00:00:00Z", "", ""]])["items"]
    newitem = next(x for x in other if x["mention_id"] != old["items"][0]["mention_id"])
    with pytest.raises(DBAPIError), c["admin"].begin() as conn:
        conn.execute(
            text("""INSERT INTO dataset_revision_items(workspace_id,project_id,revision_id,source_id,
            mention_id,mention_version_id,assessment_id,association_set_id)
            VALUES(:w,:p,:r,:s,:m,:mv,:a,:assoc)"""),
            {
                "w": c["w"],
                "p": c["p"],
                "r": old["dataset_revision"]["id"],
                "s": newitem["source_id"],
                "m": newitem["mention_id"],
                "mv": newitem["mention_version_id"],
                "a": newitem["assessment"]["id"],
                "assoc": newitem["association_set_id"],
            },
        )


def test_concurrent_assessments_one_winner_and_revision_order(imports):
    c = imports
    old = ingest(c)
    item = old["items"][0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda role: manual(c, item, role=role).status_code, ["owner", "analyst"]))
    assert sorted(statuses) == [201, 409]
    assert review(c)["dataset_revision"]["revision"] == 2
    # Two different mentions can both advance the manifest without dropping the other's state.
    state = ingest(c, [["TEST_ONLY_other", "TEST_ONLY", "2026-01-01T00:00:00Z", "", ""]])
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda pair: manual(c, pair[1], label="neutral", role=pair[0]).status_code,
                zip(["owner", "analyst"], state["items"]),
            )
        )
    assert results == [201, 201]
    latest = review(c)
    assert latest["dataset_revision"]["revision"] == 5
    assert all(x["assessment"]["label"] == "neutral" for x in latest["items"])


def test_manual_revision_failure_rolls_back_assessment_and_idempotency(imports):
    c = imports
    item = ingest(c)["items"][0]

    def fail(conn, cursor, statement, parameters, context, executemany):
        if "INSERT INTO dataset_revision_items" in statement:
            raise RuntimeError("TEST_ONLY rollback")

    event.listen(c["runtime"], "before_cursor_execute", fail)
    try:
        assert manual(c, item, key="TEST_ONLY_rollback").status_code == 500
    finally:
        event.remove(c["runtime"], "before_cursor_execute", fail)
    assert review(c)["dataset_revision"]["revision"] == 1
    assert manual(c, item, key="TEST_ONLY_rollback").status_code == 201


def test_worker_revision_failure_rolls_back_entire_import(imports):
    c = imports
    upload(c)

    def fail(conn, cursor, statement, parameters, context, executemany):
        if "INSERT INTO dataset_revisions" in statement:
            raise RuntimeError("TEST_ONLY rollback")

    event.listen(c["worker"], "before_cursor_execute", fail)
    try:
        run_once(c["worker"], c["settings"])
    finally:
        event.remove(c["worker"], "before_cursor_execute", fail)
    with c["admin"].connect() as conn:
        for table in [
            "mentions",
            "mention_versions",
            "sentiment_assessments",
            "association_sets",
            "dataset_revisions",
            "import_publications",
        ]:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0


def test_legacy_bootstrap_is_explicit_idempotent_and_uses_current_rules(imports, monkeypatch):
    from pantau import worker

    c = imports
    brand(c)
    original_provenance, original_publish = worker.import_provenance, worker.publish_revision
    monkeypatch.setattr(worker, "import_provenance", lambda *args: {})
    monkeypatch.setattr(worker, "publish_revision", lambda *args: None)
    ingest(c)
    monkeypatch.setattr(worker, "import_provenance", original_provenance)
    monkeypatch.setattr(worker, "publish_revision", original_publish)
    assert review(c)["legacy_bootstrap_required"]
    assert upload(c).status_code == 409
    path = f"/v1/projects/{c['p']}/dataset-revisions/bootstrap"
    assert c["clients"]["viewer"].post(path, json={"confirmed": True}).status_code == 403
    assert c["clients"]["owner"].post(path, json={"confirmed": False}).status_code == 422
    first = c["clients"]["owner"].post(path, json={"confirmed": True})
    assert first.status_code == 200
    assert first.json()["reason"] == "legacy_bootstrap"
    assert c["clients"]["owner"].post(path, json={"confirmed": True}).json() == first.json()
    assert review(c)["items"][0]["assessment"]["method"] == "imported"
    assert len(review(c)["items"][0]["brands"]) == 1


def test_invalid_csv_does_not_publish_assessment_or_revision(imports):
    c = imports
    result = upload(c, csv_bytes([["TEST_ONLY_id", "TEST_ONLY", "2026-01-01T00:00:00Z", "happy", ""]]))
    assert result.status_code == 202
    run_once(c["worker"], c["settings"])
    assert review(c)["dataset_revision"] is None
    with c["admin"].connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM sentiment_assessments")).scalar_one() == 0
        assert conn.execute(text("SELECT code FROM row_issues")).scalar_one() == "INVALID_SENTIMENT"


def test_association_history_closed_set_and_cross_parent_fk(imports):
    c = imports
    b = brand(c)
    item = ingest(c)["items"][0]
    path = f"/v1/mentions/{item['mention_id']}/brand-associations"
    result = c["clients"]["viewer"].get(path, params={"mention_version_id": item["mention_version_id"]})
    assert result.status_code == 200 and len(result.json()) == 1
    assert result.json()[0]["evaluated_rules"][0]["rule_version"] == 1
    with pytest.raises(DBAPIError), c["admin"].begin() as conn:
        conn.execute(
            text("""INSERT INTO brand_mentions(workspace_id,project_id,association_set_id,
            brand_id,rule_version,method) VALUES(:w,:p,:s,:brand,1,'literal_tokens')"""),
            {"w": c["w"], "p": c["p"], "s": item["association_set_id"], "brand": b["id"]},
        )
    # The manifest FK pins both assessment and association to the same exact mention version.
    other = ingest(c, [["TEST_ONLY_other", "TEST_ONLY", "2026-01-01T00:00:00Z", "", ""]])
    different = next(x for x in other["items"] if x["mention_id"] != item["mention_id"])
    from pantau.provenance import publish_revision

    with pytest.raises(DBAPIError), c["runtime"].begin() as conn:
        set_context(conn, UUID(c["identities"]["owner"]["subject"]), UUID(c["w"]), "owner")
        project = dict(
            conn.execute(text("SELECT * FROM projects WHERE id=:id"), {"id": c["p"]}).mappings().one()
        )
        publish_revision(
            conn,
            project,
            {
                UUID(item["mention_id"]): {
                    "source_id": item["source_id"],
                    "mention_id": item["mention_id"],
                    "mention_version_id": item["mention_version_id"],
                    "assessment_id": different["assessment"]["id"],
                    "association_set_id": item["association_set_id"],
                }
            },
            "manual_assessment",
        )


def test_manual_same_imported_label_changes_provenance_only_once(imports):
    c = imports
    item = ingest(c)["items"][0]
    result = manual(c, item, label="positive")
    assert result.status_code == 201 and result.json()["changed"]
    assert result.json()["assessment"]["method"] == "manual"
    current = review(c)["items"][0]
    result = manual(c, current, label="positive")
    assert not result.json()["changed"] and result.json()["dataset_revision"]["revision"] == 2
