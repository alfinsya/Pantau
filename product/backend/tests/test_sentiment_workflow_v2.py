"""Actual pinned local NLP, batched publication and target-specific provenance."""

import json

from test_connectors_v2 import worker_engine

from pantau.operations_worker import run_once
from pantau.sentiment_models import analyze


def test_actual_indonesian_and_english_models():
    for language, text, expected in [
        ("en", "I love this wonderful product!", "positive"),
        ("en", "I hate this terrible product!", "negative"),
        ("id", "Layanan ini sangat baik dan memuaskan.", "positive"),
        ("id", "Layanan ini sangat buruk dan mengecewakan.", "negative"),
    ]:
        result = analyze(text, language)
        assert result["label"] == expected
        assert 0 <= result["confidence"] <= 1 and result["calibrated"] is False
        assert result["model_revision"] and result["input_hash"]
    import gc

    from pantau.news_sentiment import _load_model
    from pantau.sentiment_models import english_model

    english_model.cache_clear()
    _load_model.cache_clear()
    gc.collect()


def test_worker_batches_continue_and_manual_entities_stay_separate(context, workspace):
    c = context[1]["owner"]
    p = c.post("/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY NLP"}).json()["id"]
    root = f"/v1/projects/{p}"
    rows = [
        {
            "text": "I love this wonderful product!" if i % 2 else "I hate this terrible product!",
            "entities": ["Brand A", "Brand B"],
            "row_id": i,
        }
        for i in range(35)
    ]
    imported = c.post(
        root + "/datasets/import", files={"file": ("nlp.json", json.dumps(rows).encode())}
    ).json()
    base = root + "/datasets/" + imported["dataset_id"]
    job = c.post(
        base + "/sentiment-jobs",
        json={"revision_id": imported["revision_id"], "column": "text", "language": "en"},
    )
    assert job.status_code == 202, job.text
    worker = worker_engine()
    try:
        assert run_once(worker, context[0].state.settings)
        jobs = c.get(root + "/operations").json()
        assert jobs[0]["status"] == "queued", jobs
        completed = next(j for j in jobs if j["status"] == "succeeded")
        assert completed["result"]["steps"][0]["options"]["sentiment_processed"] == 32
        assert completed["result"]["steps"][0]["options"]["sentiment_remaining"] == 3
        assert completed["result"]["pipeline_complete"] is False
        assert len(c.get(base + "/revisions").json()) == 1
        assert run_once(worker, context[0].state.settings)
        assert not run_once(worker, context[0].state.settings)
    finally:
        worker.dispose()
    current = c.get(base + "/records?limit=100").json()
    assert len(c.get(base + "/revisions").json()) == 2
    assert all(r["data"]["sentiment_inference"]["model_revision"] for r in current["items"])
    assert all(
        r["data"]["entity_sentiment"]["Brand A"]["label"] == "unknown"
        and r["data"]["entity_sentiment"]["Brand B"]["label"] == "unknown"
        for r in current["items"]
    )
    original = c.get(base + "/records?revision_id=" + imported["revision_id"]).json()
    assert "sentiment" not in original["items"][0]["data"]
    corrected = c.post(
        base + "/sentiment-corrections",
        json={
            "revision_id": current["revision_id"],
            "row_number": 1,
            "label": "positive",
            "entity": "Brand A",
            "reason": "TEST_ONLY manual assessment",
        },
    )
    assert corrected.status_code == 201, corrected.text
    record = c.get(base + "/records").json()["items"][0]["data"]
    assert record["entity_sentiment"]["Brand A"]["label"] == "positive"
    assert record["entity_sentiment"]["Brand B"]["label"] == "unknown"
    assert record["sentiment"] == "negative"
    assert (
        context[1]["outsider"]
        .post(
            base + "/sentiment-jobs",
            json={"revision_id": current["revision_id"], "column": "text", "language": "en"},
        )
        .status_code
        == 404
    )
