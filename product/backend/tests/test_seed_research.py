"""TEST_ONLY additive reproducible seed and explicit hypothetical seat conservation."""

from sqlalchemy import text

from pantau.seed_research import seed_extended


def test_extended_seed_is_additive_idempotent_and_grounded(context):
    _, clients, identities, db, _ = context
    with db.begin() as conn:
        result = seed_extended(conn, identities["owner"]["subject"], identities["analyst"]["subject"])
        repeat = seed_extended(conn, identities["owner"]["subject"], identities["analyst"]["subject"])
        assert all(d["status"] == "already_exists" for d in repeat["extended_datasets"])
        assert conn.execute(text("SELECT count(*) FROM analytical_datasets")).scalar_one() == 9
        assert conn.execute(text("SELECT count(*) FROM analytical_dashboards")).scalar_one() == 5
    base = f"/v1/projects/{result['project_id']}"
    c = clients["owner"]
    geo = next(d for d in result["extended_datasets"] if d["kind"] == "geographic_mentions")
    distribution = c.get(base + f"/datasets/{geo['dataset_id']}/geography").json()
    assert distribution["is_synthetic"] and distribution["located"] == 10000
    scenarios = next(d for d in result["extended_datasets"] if d["kind"] == "institutional_scenarios")
    body = {
        "name": "TEST_ONLY hypothetical",
        "dataset_id": str(scenarios["dataset_id"]),
        "revision_id": str(scenarios["revision_id"]),
        "uncommitted_share_to_a": 0.6,
    }
    preview = c.post(base + "/scenarios/preview", json=body)
    assert preview.status_code == 200, preview.text
    out = preview.json()
    assert out["is_synthetic"] and sum(out["hypothetical_allocation"].values()) == out["total_seats"]
    assert all(s["target_a"] + s["target_b"] == out["total_seats"] for s in out["sensitivity"])
    assert c.post(base + "/scenarios", json=body).status_code == 201
    assert len(c.get(base + "/scenarios").json()) == 1
    assert clients["outsider"].post(base + "/scenarios/preview", json=body).status_code == 404
    assert clients["analyst"].get(base + "/datasets").status_code == 200
    assert len(c.get(base + "/dashboards").json()) == 5
    boards = c.get(base + "/dashboards").json()
    assert all(board["configuration"]["chart_specs"] for board in boards)
    forecast_board = next(board for board in boards if "forecasts" in board["configuration"]["widgets"])
    assert len(forecast_board["configuration"]["forecast_run_ids"]) == 3
    exported = c.get(base + f"/dashboards/{forecast_board['id']}/export")
    assert exported.status_code == 200 and len(exported.json()["forecasts"]) == 3
    news_board = next(board for board in boards if board["title"].startswith("1."))
    executive = c.get(base + f"/dashboards/{news_board['id']}/export")
    assert executive.status_code == 200
    news_widget = next(
        chart for chart in executive.json()["charts"].values() if chart["filtered_rows"] == 2000
    )
    assert news_widget["groups"][0]["value"] == 2000
