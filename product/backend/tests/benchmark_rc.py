"""Explicit TEST_ONLY performance probe; never run against the normal database."""

import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from sqlalchemy import text
from test_imports import csv_bytes, upload
from test_imports import imports as import_fixture

from pantau.worker import run_once

imports = import_fixture


def test_pilot_scale(imports):
    c = imports
    # Match the local default; the fixture's ten-second lease is intended for fencing tests.
    c["settings"] = c["settings"].model_copy(update={"worker_lease_seconds": 300})
    with c["admin"].connect() as conn:
        assert conn.execute(text("select current_database()")).scalar_one() == "pantau_test"
    out = Path(__file__).resolve().parents[3] / "docs/phase-4/rc-performance-samples.json"
    observations = []
    previous = 0
    client = c["clients"]["owner"]
    for size in (100, 1000, 10000):
        rows = [
            [f"TEST_ONLY_rc_perf_{i}", "TEST_ONLY benchmark", "2026-01-01T00:00:00Z", "positive", ""]
            for i in range(previous, size)
        ]
        data = csv_bytes(rows)
        start = perf_counter()
        preview = upload(c, data, preview=True)
        preview_done = perf_counter()
        assert preview.status_code == 200, preview.text
        result = upload(c, data)
        enqueued = perf_counter()
        assert result.status_code == 202, result.text
        assert run_once(c["worker"], c["settings"])
        imported = perf_counter()
        job = client.get(f"/v1/jobs/{result.json()['job_id']}")
        assert job.status_code == 200 and job.json()["status"] == "succeeded", job.text
        response = client.post(
            f"/v1/projects/{c['p']}/snapshots",
            headers={"Idempotency-Key": "TEST_ONLY_" + uuid4().hex},
            json={
                "start_date": "2026-01-01",
                "end_date": "2026-01-01",
                "timezone": "Asia/Jakarta",
                "block_types": ["overview", "trend"],
            },
        )
        created = perf_counter()
        assert response.status_code == 202, response.text
        sid = response.json()["snapshot_id"]
        assert run_once(c["worker"], c["settings"])
        assert run_once(c["worker"], c["settings"])
        aggregated = perf_counter()
        overview = client.get(f"/v1/snapshots/{sid}/blocks/overview")
        assert overview.status_code == 200 and overview.json()["data"]["total"] == size, overview.text
        feed = client.get(f"/v1/snapshots/{sid}/mentions")
        feed_done = perf_counter()
        assert feed.status_code == 200, feed.text
        report = client.post(
            f"/v1/projects/{c['p']}/reports",
            headers={"Idempotency-Key": "TEST_ONLY_" + uuid4().hex},
            json={
                "title": "TEST_ONLY performance",
                "snapshot_id": sid,
                "blocks": ["overview", "trend", "mentions"],
            },
        )
        assert report.status_code == 201, report.text
        rid = report.json()["id"]
        loaded = client.get(f"/v1/reports/{rid}")
        report_done = perf_counter()
        assert loaded.status_code == 200
        export = client.get(f"/v1/reports/{rid}/export.csv")
        exported = perf_counter()
        assert export.status_code == (413 if size > 5000 else 200), export.text[:200]
        row = {
            "total_mentions": size,
            "new_rows": len(rows),
            "csv_preview_s": round(preview_done - start, 3),
            "enqueue_s": round(enqueued - preview_done, 3),
            "import_worker_publication_s": round(imported - enqueued, 3),
            "snapshot_create_s": round(created - imported, 3),
            "two_block_worker_s": round(aggregated - created, 3),
            "mention_page_s": round(feed_done - aggregated, 3),
            "report_create_and_load_s": round(report_done - feed_done, 3),
            "csv_export_s": round(exported - report_done, 3),
            "csv_export_status": export.status_code,
        }
        observations.append(row)
        out.write_text(
            json.dumps(
                {
                    "environment": "TEST_ONLY pantau_test:55432; cumulative rows; one sample per size",
                    "measurements": observations,
                    "limits": (
                        "Import worker includes dataset publication; no separate CPU/memory "
                        "or production capacity claim."
                    ),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print("TEST_ONLY_RC_PERF", json.dumps(row), flush=True)
        previous = size
