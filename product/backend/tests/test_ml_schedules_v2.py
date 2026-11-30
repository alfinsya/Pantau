"""TEST_ONLY scheduled training uses the same validation, permissions and bounded worker."""

from sqlalchemy import text
from test_connectors_v2 import worker_engine
from test_v2_visualization_workflows import project_data

from pantau.ml_v2 import run_once as train_once
from pantau.operations_worker import run_once, schedule_once


def schedule_body(d):
    return {
        "name": "TEST_ONLY scheduled forecast",
        "kind": "pipeline",
        "task": "ml",
        "dataset_id": d["dataset_id"],
        "revision_id": d["revision_id"],
        "interval_seconds": 900,
        "ml": {
            "dataset_id": d["dataset_id"],
            "revision_id": d["revision_id"],
            "kind": "forecast",
            "algorithm": "moving_average",
            "horizon": 3,
        },
    }


def test_scheduled_training_actual_forecast_pause_and_isolation(context, workspace):
    c, base, d = project_data(context, workspace)
    body = schedule_body(d)
    created = c.post(base + "/workflows", json=body)
    assert created.status_code == 201, created.text
    identifier = created.json()["id"]
    assert context[1]["viewer"].post(base + "/workflows", json=body).status_code == 403
    assert context[1]["outsider"].post(base + f"/workflows/{identifier}/run").status_code == 404
    worker = worker_engine()
    try:
        assert schedule_once(worker) == 1
        assert schedule_once(worker) == 0
        assert run_once(worker, context[0].state.settings)
        operation = c.get(base + "/operations").json()[0]
        assert operation["status"] == "succeeded", operation
        run_id = operation["result"]["training_run_id"]
        training = c.get(base + f"/ml-runs/{run_id}").json()
        assert training["status"] == "queued"
        assert training["config"]["schedule_id"] == identifier
        assert training["revision_id"] == d["revision_id"]
        # Repeated dispatch cannot overlap an active run, even when manually triggered.
        assert c.post(base + f"/workflows/{identifier}/run").status_code == 202
        assert run_once(worker, context[0].state.settings)
        assert c.get(base + "/operations").json()[0]["error_code"] == "SCHEDULE_TRAINING_ACTIVE"
        assert train_once(worker, context[0].state.settings)
        result = c.get(base + f"/ml-runs/{run_id}").json()
        assert result["status"] == "succeeded", result.get("error_code")
        assert len(result["result"]["predictions"]) == 3
        assert result["result"]["metrics"]["mae"] == 0
        assert c.put(base + f"/workflows/{identifier}", json=body | {"enabled": False}).status_code == 200
        assert c.post(base + f"/workflows/{identifier}/run").status_code == 409
        assert c.delete(base + f"/workflows/{identifier}").status_code == 200
        assert c.get(base + "/workflows").json() == []
    finally:
        worker.dispose()


def test_training_schedule_validation_and_revoked_actor(context, workspace):
    c, base, d = project_data(context, workspace)
    body = schedule_body(d)
    for invalid in [
        body | {"steps": [{"operation": "remove_duplicates"}]},
        body | {"kind": "report"},
        body | {"ml": None},
        body | {"ml": body["ml"] | {"date_column": "missing"}},
        body | {"ml": body["ml"] | {"revision_id": "00000000-0000-0000-0000-000000000000"}},
        body | {"task": "execute_code"},
        body | {"interval_seconds": 5},
    ]:
        assert c.post(base + "/workflows", json=invalid).status_code == 422
    created = c.post(base + "/workflows", json=body).json()["id"]
    assert c.post(base + f"/workflows/{created}/run").status_code == 202
    with context[3].begin() as conn:
        conn.execute(
            text("UPDATE dev_identities SET active=false WHERE subject=:s"),
            {"s": context[2]["owner"]["subject"]},
        )
    worker = worker_engine()
    try:
        assert run_once(worker, context[0].state.settings)
        with context[3].connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM analytical_runs")).scalar_one() == 0
            assert (
                conn.execute(text("SELECT error_code FROM operation_jobs")).scalar_one()
                == "JOB_AUTHORIZATION_REVOKED"
            )
    finally:
        worker.dispose()
