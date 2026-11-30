"""TEST_ONLY persisted synthetic data, aggregate and training isolation."""

from sqlalchemy import text

from pantau.seed_v2 import seed


def test_dataset_persistence_aggregates_and_scope(context):
    _, clients, identities, admin, _ = context
    with admin.begin() as conn:
        result = seed(conn, identities["owner"]["subject"], identities["analyst"]["subject"])
        repeated = seed(conn, identities["owner"]["subject"], identities["analyst"]["subject"])
        assert all(d["status"] == "already_exists" for d in repeated["datasets"])
    project = str(result["project_id"])
    base = f"/v1/projects/{project}"
    client = clients["owner"]
    ds = client.get(base + "/datasets")
    assert ds.status_code == 200, ds.text
    assert sorted(d["row_count"] for d in ds.json()) == [2000, 5000, 10000]
    d = next(d for d in ds.json() if d["row_count"] == 10000)
    stats = client.get(base + f"/datasets/{d['id']}/analytics").json()
    assert stats["is_synthetic"] and stats["counts"]["total"] == 10000
    assert sum(v["value"] for v in stats["groups"]["platform"]) == 10000
    assert sum(v["total"] for v in stats["trend"]) == 10000
    page = client.get(base + f"/datasets/{d['id']}/records?limit=10").json()
    assert len(page["items"]) == 10 and page["total"] == 10000
    assert all(r["data"]["is_synthetic"] and r["data"]["original_url"] is None for r in page["items"])
    numeric = client.get(base + f"/datasets/{d['id']}/statistics?column=engagement")
    assert numeric.status_code == 200, numeric.text
    assert numeric.json()["numeric_count"] == 10000
    assert clients["outsider"].get(base + "/datasets").status_code == 404
    rid = client.post(
        base + "/ml-runs", json={"dataset_id": d["id"], "revision_id": d["revision_id"], "kind": "forecast"}
    )
    assert rid.status_code == 202, rid.text
    from dotenv import dotenv_values
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url

    from pantau.ml_v2 import run_once
    from pantau.settings import PRODUCT

    u = make_url(dotenv_values(PRODUCT / ".env")["TEST_WORKER_DATABASE_URL"])
    assert (u.host, u.port, u.database) == ("127.0.0.1", 55432, "pantau_test")
    worker = create_engine(u, hide_parameters=True)
    assert run_once(worker)
    runs = client.get(base + "/ml-runs").json()
    assert runs[0]["status"] == "succeeded", runs[0].get("error_code")
    assert runs[0]["result"]["is_synthetic"] and runs[0]["result"]["metrics"]["rmse"] >= 0
    assert len(runs[0]["result"]["predictions"]) == 7
    export = client.get(base + f"/ml-runs/{rid.json()['id']}/export")
    assert export.status_code == 200 and "evaluation_preview_only" in export.text
    artifact = client.get(base + f"/ml-runs/{rid.json()['id']}/artifact")
    assert artifact.status_code == 200 and artifact.json()["is_synthetic_training"]
    assert clients["outsider"].get(base + f"/ml-runs/{rid.json()['id']}/artifact").status_code == 404
    classification = client.post(
        base + "/ml-runs",
        json={
            "dataset_id": d["id"],
            "revision_id": d["revision_id"],
            "kind": "classification",
            "features": ["engagement"],
            "target": "sentiment",
        },
    )
    assert classification.status_code == 202
    assert run_once(worker)
    prediction = client.post(
        base + "/ml-runs/" + classification.json()["id"] + "/predict",
        json={"records": [{"engagement": 500.0}]},
    )
    assert prediction.status_code == 200, prediction.text
    assert prediction.json()["predictions"][0] in {"positive", "negative", "neutral", "unknown"}
    assert prediction.json()["is_synthetic_training"]
    comparison = client.post(
        base + "/ml-runs/compare", json={"run_ids": [rid.json()["id"], classification.json()["id"]]}
    )
    assert comparison.status_code == 200 and comparison.json()["comparable_protocol"] is False
    assert len(comparison.json()["items"]) == 2
    assert (
        clients["outsider"]
        .post(
            base + "/ml-runs/" + classification.json()["id"] + "/predict",
            json={"records": [{"engagement": 500.0}]},
        )
        .status_code
        == 404
    )
    worker.dispose()
    with admin.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM analytical_datasets")).scalar_one() == 3
