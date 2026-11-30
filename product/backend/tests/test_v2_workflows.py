"""TEST_ONLY transformations, dashboard revision pinning and model execution."""

from pantau.ml_v2 import calculate


def test_import_transform_and_saved_dashboard(context, workspace):
    _, clients, _, _, _ = context
    c = clients["owner"]
    p = c.post("/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY Generic"}).json()["id"]
    base = f"/v1/projects/{p}"
    uploaded = c.post(
        base + "/datasets/import",
        files={
            "file": (
                "sample.csv",
                b"quantity,price,label,reference\n1,10,a,001\n1,10,a,001\n3,20,b,9007199254740993\n",
                "text/csv",
            )
        },
    )
    assert uploaded.status_code == 201, uploaded.text
    d = uploaded.json()
    did = d["dataset_id"]
    before = c.get(base + f"/datasets/{did}/records").json()
    assert before["total"] == 3
    assert before["items"][0]["data"]["quantity"] == "1"
    assert before["items"][0]["data"]["reference"] == "001"
    assert before["items"][2]["data"]["reference"] == "9007199254740993"
    numeric = c.get(base + f"/datasets/{did}/statistics?column=price")
    assert numeric.status_code == 200 and numeric.json()["numeric_count"] == 3
    transformed = c.post(
        base + f"/datasets/{did}/transform",
        json={"revision_id": d["revision_id"], "operation": "remove_duplicates"},
    )
    assert transformed.status_code == 201, transformed.text
    assert transformed.json()["row_count"] == 2
    assert c.get(base + f"/datasets/{did}/records?revision_id={d['revision_id']}").json()["total"] == 3
    config = {
        "title": "TEST_ONLY Dashboard",
        "dataset_id": did,
        "revision_id": d["revision_id"],
        "widgets": ["kpi", "trend"],
    }
    saved = c.post(base + "/dashboards", json=config)
    assert saved.status_code == 201, saved.text
    listing = c.get(base + "/dashboards").json()
    assert listing[0]["configuration"]["revision_id"] == d["revision_id"]
    assert (
        c.put(base + "/dashboards/" + saved.json()["id"], json={**config, "expected_version": 9}).status_code
        == 409
    )
    assert clients["outsider"].get(base + "/dashboards").status_code == 404


def test_training_has_real_split_and_json_artifact():
    rows = [
        {"x": float(i), "target": "high" if i > 50 else "low", "value": float(i * 3 + 7)} for i in range(120)
    ]
    classification = calculate(rows, "classification", {"features": ["x"], "target": "target"})
    assert classification["test_rows"] == 30 and classification["train_rows"] == 90
    assert classification["metrics"]["accuracy"] > 0.85
    assert classification["artifact"]["classes"] == ["high", "low"]
    regression = calculate(rows, "regression", {"features": ["x"], "target": "value"})
    assert regression["metrics"]["r2"] > 0.95
    cluster = calculate(rows, "clustering", {"features": ["x"]})
    assert len(cluster["artifact"]["centers"]) == 3
    assert -1 <= cluster["metrics"]["silhouette"] <= 1
