"""Public-source adapter and optional explicit live TEST_ONLY integration."""

import json
import os
from pathlib import Path

import pytest
from test_connectors_v2 import admin_client, worker_engine

from pantau.connector_templates import TemplateParameters, build
from pantau.connectors import credential_cipher, fetch_source
from pantau.errors import ApiError
from pantau.operations_worker import run_once, schedule_once


def test_hacker_news_connector_excludes_unmatched_and_preserves_source(context, monkeypatch):
    config = build("hacker_news", TemplateParameters(keyword="TEST_ONLY"))["configuration"]
    source = {
        "kind": "hacker_news",
        "configuration": config,
        "encrypted_credentials": credential_cipher(context[0].state.settings).encrypt(b"{}").decode(),
    }
    calls = []

    def fetch(method, url, allowed_hosts, **kwargs):
        calls.append((method, url, kwargs["params"]))
        return json.dumps(
            {
                "hits": [
                    {
                        "objectID": "123",
                        "created_at": "2026-10-01T00:00:00Z",
                        "comment_text": "TEST_ONLY <b>comment</b>",
                    },
                    {"objectID": "234", "created_at": "2026-10-01T00:00:00Z", "comment_text": "unrelated"},
                ]
            }
        ).encode(), 200

    monkeypatch.setattr("pantau.connectors.request_public", fetch)
    rows, cursor = fetch_source(source, context[0].state.settings)
    assert cursor is None and len(rows) == 1
    assert rows[0]["text"] == "TEST_ONLY comment" and rows[0]["sentiment"] == "unknown"
    assert rows[0]["original_url"] == "https://news.ycombinator.com/item?id=123"
    assert calls[0][2]["query"] == "TEST_ONLY"


@pytest.mark.parametrize(
    "kind,url",
    [
        ("google_news", "https://news.google.com/rss/search"),
        ("rss", "https://news.google.com/rss/search"),
        ("rest", "https://news.google.com/rss/search"),
    ],
)
def test_policy_blocked_news_feed_does_not_issue_request(context, monkeypatch, kind, url):
    monkeypatch.setattr(
        "pantau.connectors.request_public", lambda *args, **kwargs: pytest.fail("request sent")
    )
    with pytest.raises(ApiError) as error:
        fetch_source(
            {"kind": kind, "configuration": {"url": url}, "encrypted_credentials": ""},
            context[0].state.settings,
        )
    assert error.value.code == "SOURCE_POLICY_BLOCKED"


@pytest.mark.skipif(os.environ.get("PANTAU_RUN_PUBLIC_TEST") != "1", reason="Explicit live test only")
def test_public_hacker_news_to_dataset_and_analytics(context):
    client = admin_client(context)
    app = context[0]
    config = build("hacker_news", TemplateParameters(keyword="OpenAI"))["configuration"]
    saved = client.post(
        "/v1/admin/connectors",
        json={
            "name": "LIVE_TEST Hacker News",
            "kind": "hacker_news",
            "configuration": config,
            "enabled": True,
        },
    )
    assert saved.status_code == 201, saved.text
    cid = saved.json()["id"]
    probe = client.post(f"/v1/admin/connectors/{cid}/test")
    assert probe.status_code == 200, probe.text
    assert probe.json()["records_received"] > 0
    wid = client.post("/v1/workspaces", json={"name": "LIVE_TEST workspace"}).json()["id"]
    pid = client.post("/v1/projects", json={"workspace_id": wid, "name": "LIVE_TEST social"}).json()["id"]
    base = f"/v1/projects/{pid}"
    result = client.post(
        base + "/connector-sources",
        json={
            "name": "LIVE_TEST source",
            "connector_id": cid,
            "keywords": ["OpenAI"],
            "interval_seconds": 900,
        },
    )
    assert result.status_code == 201, result.text
    sid = result.json()["id"]
    assert client.post(base + f"/connector-sources/{sid}/sync").status_code == 202
    engine = worker_engine()
    try:
        assert run_once(engine, app.state.settings)
        job = client.get(base + "/operations").json()[0]
        assert job["status"] == "succeeded", job
        sync = job["result"]
        assert sync["accepted"] > 0 and sync["published"]
        dataset = sync["dataset_id"]
        records = client.get(base + f"/datasets/{dataset}/records").json()
        first = records["items"][0]["data"]
        assert first["original_url"].startswith("https://news.ycombinator.com/item?id=")
        assert first["sentiment"] == "unknown" and first["is_synthetic"] is False
        analysis = client.get(
            base + f"/datasets/{dataset}/social-analytics",
            params={"revision_id": sync["revision_id"], "window_days": 90},
        )
        assert analysis.status_code == 200, analysis.text
        assert analysis.json()["filtered_dataset_records"] == records["total"]
        assert schedule_once(engine) == 1
        assert run_once(engine, app.state.settings)
        scheduled = client.get(base + "/operations").json()[0]
        assert scheduled["status"] == "succeeded", scheduled
        assert scheduled["id"] != job["id"]
        latest = client.get(base + f"/datasets/{dataset}/records?limit=100").json()
        latest_revision = latest["revision_id"]
        assert len({item["data"]["external_id"] for item in latest["items"]}) == latest["total"]
        inference = client.post(
            base + f"/datasets/{dataset}/sentiment-jobs",
            json={
                "revision_id": latest_revision,
                "column": "text",
                "language": "en",
            },
        )
        assert inference.status_code == 202, inference.text
        assert run_once(engine, app.state.settings)
        jobs = client.get(base + "/operations").json()
        nlp = next(job for job in jobs if job["id"] == inference.json()["id"])
        assert nlp["status"] == "succeeded", nlp
        assert nlp["result"]["pipeline_complete"] is True
        enriched = client.get(base + f"/datasets/{dataset}/records?limit=100").json()
        assert enriched["revision_id"] != latest_revision
        assert all(
            item["data"].get("sentiment_inference", {}).get("model_revision") for item in enriched["items"]
        )
        analyzed = client.get(
            base + f"/datasets/{dataset}/social-analytics",
            params={"revision_id": enriched["revision_id"], "window_days": 90},
        ).json()
        output = {
            "source": "Hacker News Search API",
            "keyword": "OpenAI",
            "received": sync["received"],
            "accepted": sync["accepted"],
            "duplicates": sync["duplicates"],
            "stored_records": records["total"],
            "revision_id": sync["revision_id"],
            "example_text": first["text"][:300],
            "example_url": first["original_url"],
            "sentiment": {
                "mode": "manual explicit English model on collected text; not target-specific",
                "model": enriched["items"][0]["data"]["sentiment_inference"]["model"],
                "counts": analyzed["counts"],
                "revision_id": enriched["revision_id"],
            },
            "scheduled_interval_seconds": 900,
            "scheduled_run_status": scheduled["status"],
            "scheduled_run_result": scheduled["result"],
            "scope": "live public search into isolated TEST_ONLY database; not normal-user data",
        }
        Path("../../docs/phase-v2/live-listening-evidence.json").write_text(
            json.dumps(output, ensure_ascii=False, indent=2), encoding="utf8"
        )
    finally:
        engine.dispose()
        client.close()
