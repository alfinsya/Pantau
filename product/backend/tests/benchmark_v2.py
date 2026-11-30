"""Explicit TEST_ONLY local measurements; not a production capacity/load acceptance test."""

import json
import math
from pathlib import Path
from time import perf_counter

import psutil


def test_v2_local_scale(context, workspace):
    with context[3].connect() as conn:
        from sqlalchemy import text

        assert conn.execute(
            text("SELECT current_database()='pantau_test' AND inet_server_port()=55432")
        ).scalar_one()
    client = context[1]["owner"]
    project = client.post("/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY V2 benchmark"})
    assert project.status_code == 201
    base = "/v1/projects/" + project.json()["id"]
    observations = []
    for size in (100, 1000, 10000):
        rows = [
            {
                "value": index,
                "platform": "TEST_ONLY_" + str(index % 4),
                "sentiment": "positive" if index % 2 else "negative",
                "published_at": f"2026-10-{1 + index % 28:02d}T12:00:00+07:00",
            }
            for index in range(size)
        ]
        started = perf_counter()
        uploaded = client.post(
            base + "/datasets/import", files={"file": ("TEST_ONLY_benchmark.json", json.dumps(rows).encode())}
        )
        import_seconds = perf_counter() - started
        assert uploaded.status_code == 201
        data = uploaded.json()
        endpoint = base + "/datasets/" + data["dataset_id"]
        samples = []
        for _ in range(5):
            started = perf_counter()
            summary = client.get(endpoint + "/analytics", params={"revision_id": data["revision_id"]})
            samples.append(perf_counter() - started)
            assert summary.status_code == 200 and summary.json()["counts"]["total"] == size
        started = perf_counter()
        chart = client.post(
            endpoint + "/chart-data",
            json={"revision_id": data["revision_id"], "dimension": "platform", "aggregation": "count"},
        )
        chart_seconds = perf_counter() - started
        assert chart.status_code == 200 and sum(group["value"] for group in chart.json()["groups"]) == size
        observations.append(
            {
                "rows": size,
                "import_seconds": import_seconds,
                "analytics_samples_seconds": samples,
                "analytics_p95_seconds": sorted(samples)[math.ceil(len(samples) * 0.95) - 1],
                "first_chart_seconds": chart_seconds,
                "api_process_rss_bytes": psutil.Process().memory_info().rss,
            }
        )
    report = {
        "scope": "TEST_ONLY pantau_test:55432, sequential in-process HTTP; local shared 8GB Windows host",
        "status": "MEASURED_NOT_PRODUCTION_SLO_ACCEPTANCE",
        "concurrent_users": 1,
        "observations": observations,
        "limits": [
            "No concurrent load, external source, network/TLS or long-running worker benchmark.",
            "Five latency samples per size do not establish a stable production percentile.",
        ],
    }
    target = Path(__file__).resolve().parents[3] / "docs/phase-v2/local-performance.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf8")
