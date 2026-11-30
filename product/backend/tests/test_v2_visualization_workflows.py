"""TEST_ONLY chart aggregates, replayable pipelines, alerts and reporting exports."""

import json

from test_connectors_v2 import worker_engine

from pantau.operations_worker import run_once, schedule_once


def project_data(context, workspace):
    c = context[1]["owner"]
    pid = c.post("/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY workflow"}).json()["id"]
    base = f"/v1/projects/{pid}"
    rows = [
        {
            "value": i,
            "group": "a" if i < 10 else "b",
            "platform": "X" if i % 2 else "News",
            "published_at": f"2026-10-{i + 1:02d}T12:00:00+07:00",
            "sentiment": "negative" if i < 15 else "positive",
        }
        for i in range(20)
    ]
    d = c.post(base + "/datasets/import", files={"file": ("test.json", json.dumps(rows).encode())}).json()
    return c, base, d


def test_chart_data_actual_groups_scatter_and_filter(context, workspace):
    c, base, d = project_data(context, workspace)
    endpoint = base + f"/datasets/{d['dataset_id']}/chart-data"
    query = {"revision_id": d["revision_id"], "dimension": "group", "metric": "value", "aggregation": "mean"}
    response = c.post(endpoint, json=query)
    assert response.status_code == 200, response.text
    chart = response.json()
    assert chart["filtered_rows"] == 20
    assert {g["name"]: g["value"] for g in chart["groups"]} == {"a": 4.5, "b": 14.5}
    assert sum(b["value"] for b in chart["histogram"]) == 20
    filtered = c.post(endpoint, json=query | {"filter_column": "group", "filter_value": "a"}).json()
    assert filtered["filtered_rows"] == 10 and filtered["groups"][0]["value"] == 4.5
    grouped = c.post(endpoint, json=query | {"aggregation": "count", "grouping": "platform"}).json()
    assert len(grouped["groups"]) == 4 and sum(g["value"] for g in grouped["groups"]) == 20
    means = c.post(endpoint, json=query | {"grouping": "platform"}).json()
    assert {g["name"]: g["value"] for g in means["dimension_groups"]} == {"a": 4.5, "b": 14.5}
    # Marginals must be recomputed from records, never sums of subgroup means.
    assert sum(g["value"] for g in means["groups"]) == 38
    assert (
        c.post(endpoint, json=query | {"date_from": "2026-10-10", "date_to": "2026-10-05"}).status_code == 422
    )
    assert context[1]["outsider"].post(endpoint, json=query).status_code == 404
    assert c.post(endpoint, json=query | {"dimension": "missing"}).status_code == 422


def test_pipelines_reports_alerts_and_scheduling(context, workspace):
    c, base, d = project_data(context, workspace)
    app = context[0]
    config = {
        "name": "TEST_ONLY report",
        "kind": "report",
        "dataset_id": d["dataset_id"],
        "revision_id": d["revision_id"],
        "interval_seconds": 900,
    }
    report = c.post(base + "/workflows", json=config)
    assert report.status_code == 201, report.text
    rid = report.json()["id"]
    pipeline = c.post(
        base + "/workflows",
        json=config
        | {
            "name": "TEST_ONLY pipeline",
            "kind": "pipeline",
            "interval_seconds": None,
            "steps": [
                {"operation": "filter", "column": "value", "value": 10, "options": {"operator": "gte"}}
            ],
        },
    ).json()["id"]
    alert = c.post(
        base + "/workflows",
        json=config
        | {
            "name": "TEST_ONLY alert",
            "kind": "alert",
            "interval_seconds": None,
            "rule": "metric_threshold",
            "metric": "negative",
            "threshold": 10,
        },
    ).json()["id"]
    assert context[1]["viewer"].post(base + f"/workflows/{rid}/run").status_code == 403
    assert context[1]["outsider"].get(base + "/workflows").status_code == 404
    worker = worker_engine()
    try:
        assert schedule_once(worker) == 1
        assert schedule_once(worker) == 0
        assert run_once(worker, app.state.settings)
        jobs = c.get(base + "/operations").json()
        assert jobs[0]["status"] == "succeeded", jobs
        job = jobs[0]["id"]
        assert jobs[0]["result"]["metrics"]["total"] == 20
        for fmt in ["pdf", "csv", "xlsx", "json"]:
            out = c.get(base + f"/report-runs/{job}/export?format={fmt}")
            assert out.status_code == 200, out.text[:200]
            assert len(out.content) > 20
        assert context[1]["outsider"].get(base + f"/report-runs/{job}/export").status_code == 404
        assert c.post(base + f"/workflows/{pipeline}/run").status_code == 202
        assert run_once(worker, app.state.settings)
        result = c.get(base + "/operations").json()[0]
        assert result["status"] == "succeeded" and result["result"]["output_rows"] == 10
        assert (
            c.get(base + f"/datasets/{d['dataset_id']}/records?revision_id={d['revision_id']}").json()[
                "total"
            ]
            == 20
        )
        assert c.post(base + f"/workflows/{alert}/run").status_code == 202
        assert run_once(worker, app.state.settings)
        result = c.get(base + "/operations").json()[0]
        assert result["status"] == "succeeded" and result["result"]["triggered"] is True
        assert result["result"]["observed"] == 15
    finally:
        worker.dispose()


def test_dashboard_layout_duplicate_delete_and_export(context, workspace):
    c, base, d = project_data(context, workspace)
    config = {
        "title": "TEST_ONLY layout",
        "dataset_id": d["dataset_id"],
        "revision_id": d["revision_id"],
        "widgets": ["kpi", "sentiment"],
        "layout": [{"id": "sentiment", "width": 2, "height": 500}],
        "filters": {"sentiment": "negative"},
    }
    saved = c.post(base + "/dashboards", json=config)
    assert saved.status_code == 201, saved.text
    did = saved.json()["id"]
    rows = c.get(base + "/dashboards").json()
    assert rows[0]["configuration"]["layout"] == config["layout"]
    exported = c.get(base + f"/dashboards/{did}/export").json()
    assert exported["computed"]["counts"]["total"] == 15
    assert c.post(base + f"/dashboards/{did}/duplicate").status_code == 201
    assert len(c.get(base + "/dashboards").json()) == 2
    assert context[1]["viewer"].delete(base + f"/dashboards/{did}").status_code == 403
    assert c.delete(base + f"/dashboards/{did}").status_code == 200
    assert len(c.get(base + "/dashboards").json()) == 1
    assert c.get(base + f"/dashboards/{did}/export").status_code == 404


def test_custom_dashboard_widgets_validate_pin_filter_export_and_scope(context, workspace):
    c, base, d = project_data(context, workspace)
    config = {
        "title": "TEST_ONLY custom charts",
        "dataset_id": d["dataset_id"],
        "revision_id": d["revision_id"],
        "widgets": ["kpi", "chart_abcdefgh"],
        "filters": {"sentiment": "negative"},
        "chart_specs": {
            "chart_abcdefgh": {
                "type": "bar",
                "title": "TEST_ONLY actual mean",
                "dimension": "group",
                "metric": "value",
                "aggregation": "mean",
            }
        },
    }
    saved = c.post(base + "/dashboards", json=config)
    assert saved.status_code == 201, saved.text
    identifier = saved.json()["id"]
    exported = c.get(base + f"/dashboards/{identifier}/export")
    assert exported.status_code == 200, exported.text
    chart = exported.json()["charts"]["chart_abcdefgh"]
    assert chart["revision_id"] == d["revision_id"] and chart["filtered_rows"] == 15
    assert {group["name"]: group["value"] for group in chart["groups"]} == {"a": 4.5, "b": 12.0}
    assert context[1]["outsider"].get(base + f"/dashboards/{identifier}/export").status_code == 404
    assert c.post(base + "/dashboards", json=config | {"chart_specs": {}}).status_code == 422
    wrong = dict(config["chart_specs"]["chart_abcdefgh"], dimension="not_in_revision")
    assert (
        c.post(base + "/dashboards", json=config | {"chart_specs": {"chart_abcdefgh": wrong}}).status_code
        == 422
    )
    second = c.post(
        base + "/datasets/import",
        files={
            "file": (
                "bound.json",
                json.dumps([{"group": "other", "value": 90, "sentiment": "negative"}]).encode(),
            )
        },
    ).json()
    bound = config["chart_specs"]["chart_abcdefgh"] | {
        "dataset_id": second["dataset_id"],
        "revision_id": second["revision_id"],
    }
    saved_bound = c.post(base + "/dashboards", json=config | {"chart_specs": {"chart_abcdefgh": bound}})
    assert saved_bound.status_code == 201, saved_bound.text
    bound_data = c.get(base + f"/dashboards/{saved_bound.json()['id']}/export").json()["charts"][
        "chart_abcdefgh"
    ]
    assert bound_data["revision_id"] == second["revision_id"] and bound_data["filtered_rows"] == 1
    assert bound_data["groups"][0]["value"] == 90
    assert (
        c.post(
            base + "/dashboards",
            json=config | {"chart_specs": {"chart_abcdefgh": bound | {"revision_id": d["revision_id"]}}},
        ).status_code
        == 404
    )


def test_chart_cache_rechecks_authorization_and_geography_respects_filters(context, workspace, monkeypatch):
    from pantau import visualization

    c, base, d = project_data(context, workspace)
    original = visualization.load_rows
    calls = []

    def load(conn, rid):
        calls.append(str(rid))
        return original(conn, rid)

    monkeypatch.setattr(visualization, "load_rows", load)
    endpoint = base + f"/datasets/{d['dataset_id']}"
    query = {"revision_id": d["revision_id"], "dimension": "value", "aggregation": "count"}
    first = c.post(endpoint + "/chart-data", json=query)
    repeated = c.post(endpoint + "/chart-data", json=query)
    assert first.status_code == repeated.status_code == 200 and len(calls) == 1
    assert type(first.json()["preview"][0]["value"]) is int
    assert context[1]["outsider"].post(endpoint + "/chart-data", json=query).status_code == 404
    geographic = c.get(
        endpoint + "/geography",
        params={
            "revision_id": d["revision_id"],
            "filters": json.dumps({"sentiment": "negative"}),
            "date_from": "2026-10-01",
            "date_to": "2026-10-03",
        },
    )
    assert geographic.status_code == 200 and geographic.json()["total"] == 3
    numeric = c.get(endpoint + "/records?sort=value&sort_type=numeric&descending=true").json()
    assert numeric["items"][0]["data"]["value"] == 19
    dates = c.get(endpoint + "/records?sort=published_at&sort_type=datetime&descending=true")
    assert dates.status_code == 200 and dates.json()["items"][0]["data"]["value"] == 19


def test_dashboard_date_filters_pdf_and_timezone_boundaries(context, workspace):
    import io

    from pypdf import PdfReader

    c, base, d = project_data(context, workspace)
    filtered = c.get(
        base + f"/datasets/{d['dataset_id']}/analytics",
        params={"revision_id": d["revision_id"], "date_from": "2026-10-02", "date_to": "2026-10-03"},
    )
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["counts"]["total"] == 2
    config = {
        "title": "TEST_ONLY <unsafe> date report",
        "dataset_id": d["dataset_id"],
        "revision_id": d["revision_id"],
        "widgets": ["kpi", "trend", "chart_abcdefgh", "text"],
        "text_content": "Konteks analis <b>ditampilkan sebagai teks</b>",
        "filters": {"date_from": "2026-10-02", "date_to": "2026-10-03"},
        "chart_specs": {
            "chart_abcdefgh": {
                "type": "bar",
                "title": "TEST_ONLY chart",
                "dimension": "platform",
                "aggregation": "count",
                "x_axis_label": "Platform sumber",
                "y_axis_label": "Jumlah record",
                "show_legend": False,
                "show_tooltip": True,
                "descending": False,
            }
        },
    }
    saved = c.post(base + "/dashboards", json=config)
    assert saved.status_code == 201, saved.text
    endpoint = base + f"/dashboards/{saved.json()['id']}/export"
    output = c.get(endpoint).json()
    assert output["computed"]["counts"]["total"] == 2
    assert output["charts"]["chart_abcdefgh"]["filtered_rows"] == 2
    assert output["configuration"]["chart_specs"]["chart_abcdefgh"]["show_legend"] is False
    assert output["configuration"]["text_content"] == config["text_content"]
    pdf = c.get(endpoint + "?format=pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF"), pdf.text[:200]
    reader = PdfReader(io.BytesIO(pdf.content))
    rendered = "\n".join(page.extract_text() for page in reader.pages)
    assert "TEST_ONLY chart" in rendered and "2026-10-02" in rendered
    assert "Konteks analis" in rendered and "ditampilkan sebagai teks" in rendered
    invalid_spec = config["chart_specs"]["chart_abcdefgh"] | {"show_tooltip": "false"}
    assert (
        c.post(
            base + "/dashboards", json=config | {"chart_specs": {"chart_abcdefgh": invalid_spec}}
        ).status_code
        == 422
    )
    assert context[1]["outsider"].get(endpoint + "?format=pdf").status_code == 404
    assert (
        c.post(
            base + "/dashboards",
            json=config | {"filters": {"date_from": "2026-10-04", "date_to": "2026-10-03"}},
        ).status_code
        == 422
    )
    # Asia/Jakarta midnight boundaries are evaluated in the project zone, not UTC dates.
    boundary = c.post(
        base + "/datasets/import",
        files={
            "file": (
                "zone.json",
                json.dumps(
                    [
                        {"published_at": "2026-10-01T16:59:59Z"},
                        {"published_at": "2026-10-01T17:00:00Z"},
                        {"published_at": "2026-10-02T16:59:59Z"},
                        {"published_at": "2026-10-02T17:00:00Z"},
                    ]
                ).encode(),
            )
        },
    ).json()
    day = c.get(
        base + f"/datasets/{boundary['dataset_id']}/analytics?date_from=2026-10-02&date_to=2026-10-02"
    )
    assert day.status_code == 200 and day.json()["counts"]["total"] == 2, day.text
