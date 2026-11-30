"""TEST_ONLY project authorization at API, PostgreSQL RLS and queued-job boundaries."""

from sqlalchemy import text
from test_connectors_v2 import worker_engine
from test_v2_visualization_workflows import project_data

from pantau.database import set_context
from pantau.ml_v2 import run_once as train_once


def test_project_grants_hide_data_and_cannot_elevate_workspace_viewer(context, workspace):
    c, base, d = project_data(context, workspace)
    owner, analyst, viewer = context[1]["owner"], context[1]["analyst"], context[1]["viewer"]
    initial = c.get(base + "/access").json()
    assert initial["version"] == 0 and initial["restricted"] is False
    assert analyst.get(base + f"/datasets/{d['dataset_id']}/records").status_code == 200
    body = {
        "expected_version": 0,
        "restricted": True,
        "members": [{"subject": context[2]["analyst"]["subject"], "role": "viewer"}],
    }
    assert analyst.put(base + "/access", json=body).status_code == 403
    restricted = owner.put(base + "/access", json=body)
    assert restricted.status_code == 200, restricted.text
    assert owner.put(base + "/access", json=body).status_code == 409
    assert viewer.get(base).status_code == 404
    assert viewer.get(base + "/datasets").status_code == 404
    assert viewer.get(f"/v1/projects?workspace_id={workspace}").json() == []
    assert not any(
        item["project_id"] == base.rsplit("/", 1)[1]
        for item in viewer.get("/v1/search?q=TEST_ONLY").json()["items"]
    )
    assert analyst.get(base + "/access").json()["effective_role"] == "viewer"
    assert (
        analyst.post(
            base + "/ml-runs",
            json={"dataset_id": d["dataset_id"], "revision_id": d["revision_id"], "kind": "forecast"},
        ).status_code
        == 403
    )
    assert (
        analyst.post(
            base + f"/datasets/{d['dataset_id']}/transform",
            json={"revision_id": d["revision_id"], "operation": "remove_duplicates"},
        ).status_code
        == 403
    )
    with context[4].begin() as conn:
        set_context(conn, context[2]["viewer"]["subject"], workspace, "viewer")
        for table in ["projects", "analytical_datasets", "analytical_revisions", "analytical_records"]:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
    body["expected_version"] = restricted.json()["version"]
    body["members"].append({"subject": context[2]["viewer"]["subject"], "role": "analyst"})
    assert owner.put(base + "/access", json=body).status_code == 200
    assert viewer.get(base + "/access").json()["effective_role"] == "viewer"
    assert viewer.get(base + "/datasets").status_code == 200
    assert (
        viewer.post(
            base + "/ml-runs",
            json={"dataset_id": d["dataset_id"], "revision_id": d["revision_id"], "kind": "forecast"},
        ).status_code
        == 403
    )
    # Recover inherited workspace access without deleting any dataset or grants history.
    body["expected_version"] += 1
    body["restricted"] = False
    assert owner.put(base + "/access", json=body).status_code == 200
    assert analyst.get(base + "/access").json()["effective_role"] == "analyst"


def test_project_permission_revocation_fences_previously_queued_training(context, workspace):
    c, base, d = project_data(context, workspace)
    analyst = context[1]["analyst"]
    created = analyst.post(
        base + "/ml-runs",
        json={
            "dataset_id": d["dataset_id"],
            "revision_id": d["revision_id"],
            "kind": "forecast",
            "algorithm": "moving_average",
        },
    )
    assert created.status_code == 202
    restricted = c.put(base + "/access", json={"expected_version": 0, "restricted": True, "members": []})
    assert restricted.status_code == 200
    worker = worker_engine()
    try:
        assert train_once(worker, context[0].state.settings)
        row = c.get(base + "/ml-runs/" + created.json()["id"]).json()
        assert row["status"] == "failed" and row["error_code"] == "JOB_AUTHORIZATION_REVOKED"
        assert row["result"] is None
    finally:
        worker.dispose()
