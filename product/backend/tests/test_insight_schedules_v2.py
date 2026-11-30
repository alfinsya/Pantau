"""TEST_ONLY scheduled AI uses real DB/worker/facts and a bounded provider fixture."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_connectors_v2 import admin_client, worker_engine

from pantau.auth import code_hash
from pantau.errors import ApiError
from pantau.operations_worker import run_once, schedule_once


def setup(context):
    client = admin_client(context)
    wid = client.post("/v1/workspaces", json={"name": "TEST_ONLY Insight"}).json()["id"]
    pid = client.post("/v1/projects", json={"workspace_id": wid, "name": "TEST_ONLY Insight"}).json()["id"]
    base = f"/v1/projects/{pid}"
    data = client.post(
        base + "/datasets/import",
        files={
            "file": (
                "test.json",
                json.dumps(
                    [{"value": i, "engagement": i * 2, "sentiment": "positive"} for i in range(12)]
                ).encode(),
            )
        },
    ).json()
    provider = client.post(
        "/v1/admin/ai-providers",
        json={
            "name": "TEST_ONLY",
            "base_url": "https://api-modelhub.aiplayground.id/v1",
            "model_id": "TEST_ONLY fixture",
            "api_key": "TEST_ONLY_NOT_A_LIVE_KEY",
            "enabled": True,
        },
    ).json()["id"]
    body = {
        "name": "TEST_ONLY insight schedule",
        "kind": "report",
        "task": "insight",
        "provider_id": provider,
        "dataset_id": data["dataset_id"],
        "revision_id": data["revision_id"],
        "interval_seconds": 900,
        "follow_latest": True,
    }
    created = client.post(base + "/workflows", json=body)
    assert created.status_code == 201, created.text
    return client, base, data, provider, body, created.json()["id"]


def answer(request, provider, prompt):
    assert "TEST_ONLY_NOT_A_LIVE_KEY" not in prompt
    return {
        "text": json.dumps(
            {
                "plan": ["Tinjau kualitas"],
                "findings": [{"metric_ref": "counts.total"}],
                "recommendations": ["Periksa kelengkapan sumber"],
                "widgets": ["kpi"],
            }
        ),
        "latency_ms": 1,
        "model": provider["model_id"],
    }


def test_scheduled_insight_grounding_history_pause_and_sql_privileges(context, monkeypatch):
    client, base, data, _, body, identifier = setup(context)
    monkeypatch.setattr("pantau.ai_gateway.complete", answer)
    worker = worker_engine()
    try:
        with worker.connect() as conn:
            assert not conn.execute(
                text("SELECT has_table_privilege(current_user,'ai_providers','SELECT')")
            ).scalar_one()
            assert not conn.execute(
                text("SELECT has_table_privilege(current_user,'login_limits','UPDATE')")
            ).scalar_one()
            assert (
                list(
                    conn.execute(
                        text("SELECT * FROM pantau_insight_job_providers(:j,:l)"),
                        {"j": uuid4(), "l": uuid4()},
                    )
                )
                == []
            )
        assert schedule_once(worker) == 1
        assert schedule_once(worker) == 0
        assert client.post(base + f"/workflows/{identifier}/run").status_code == 409
        assert run_once(worker, context[0].state.settings)
        job = client.get(base + "/operations").json()[0]
        assert job["status"] == "succeeded", job
        saved = client.get(base + "/insights").json()
        assert len(saved) == 1
        result = saved[0]["configuration"]
        assert result["findings"][0]["value"] == 12 and result["checksum"]
        assert result["supporting_metrics"]["engagement"] == 132
        assert result["generated_at"] and result["analysis_period"]["scope"] == "entire_pinned_revision"
        assert result["limitations"]
        assert result["revision_id"] == data["revision_id"] and result["schedule_id"] == identifier
        assert client.get(base + f"/insights/{saved[0]['id']}/export?format=pdf").content.startswith(b"%PDF")
        assert context[1]["outsider"].get(base + "/insights").status_code == 404
        assert (
            client.put(base + f"/workflows/{identifier}", json=body | {"enabled": False}).status_code == 200
        )
        assert client.post(base + f"/workflows/{identifier}/run").status_code == 409
        assert client.delete(base + f"/workflows/{identifier}").status_code == 200
    finally:
        worker.dispose()
        client.close()


@pytest.mark.parametrize(
    "change,expected",
    [
        ("provider", "AI_PROVIDER_CHANGED"),
        ("revision", "AI_DATA_CHANGED"),
        ("cancel", None),
        ("permission", "JOB_AUTHORIZATION_REVOKED"),
        ("invalid_output", "AI_OUTPUT_UNGROUNDED"),
    ],
)
def test_insight_publication_fences(context, monkeypatch, change, expected):
    client, base, data, provider, _, identifier = setup(context)
    queued = client.post(base + f"/workflows/{identifier}/run").json()["id"]

    def fixture(request, row, prompt):
        if change == "provider":
            with context[3].begin() as conn:
                conn.execute(
                    text("UPDATE ai_providers SET model_id='TEST_ONLY changed' WHERE id=:id"),
                    {"id": provider},
                )
        elif change == "revision":
            result = client.post(
                base + f"/datasets/{data['dataset_id']}/transform",
                json={"revision_id": data["revision_id"], "operation": "remove_duplicates"},
            )
            assert result.status_code == 201
        elif change == "cancel":
            assert client.post(base + f"/operations/{queued}/cancel").status_code == 200
        elif change == "permission":
            with context[3].begin() as conn:
                conn.execute(
                    text(
                        "UPDATE memberships SET role='viewer' WHERE workspace_id=(SELECT workspace_id "
                        "FROM projects WHERE id=:p) AND subject=:s"
                    ),
                    {"p": base.rsplit("/", 1)[1], "s": request.state.identity["subject"]},
                )
        if change == "invalid_output":
            result = answer(request, row, prompt)
            output = json.loads(result["text"])
            output["findings"][0]["metric_ref"] = "counts.invented"
            return result | {"text": json.dumps(output)}
        return answer(request, row, prompt)

    monkeypatch.setattr("pantau.ai_gateway.complete", fixture)
    worker = worker_engine()
    try:
        assert run_once(worker, context[0].state.settings)
        with context[3].connect() as conn:
            status, code = conn.execute(
                text("SELECT status,error_code FROM operation_jobs WHERE id=:id"), {"id": queued}
            ).one()
            assert status == ("cancelled" if change == "cancel" else "failed")
            assert code == expected
            assert (
                conn.execute(text("SELECT count(*) FROM project_resources WHERE kind='insight'")).scalar_one()
                == 0
            )
    finally:
        worker.dispose()
        client.close()


def test_scheduled_and_manual_ai_share_quota_and_require_live_lease(context):
    client, base, _, _, _, identifier = setup(context)
    queued = client.post(base + f"/workflows/{identifier}/run").json()["id"]
    lease = uuid4()
    with context[3].begin() as conn:
        conn.execute(
            text(
                "UPDATE operation_jobs SET status='running',lease_token=:l,"
                "lease_until=now()+interval '1 minute' WHERE id=:id"
            ),
            {"l": lease, "id": queued},
        )
        subject = conn.execute(
            text("SELECT created_by FROM project_resources WHERE id=:id"), {"id": identifier}
        ).scalar_one()
    worker = worker_engine()
    try:
        for _ in range(10):
            with worker.begin() as conn:
                assert conn.execute(
                    text("SELECT pantau_consume_insight_job(:j,:l)"), {"j": queued, "l": lease}
                ).scalar_one()
        with worker.begin() as conn:
            assert not conn.execute(
                text("SELECT pantau_consume_insight_job(:j,:l)"), {"j": queued, "l": lease}
            ).scalar_one()
        from pantau.rate_limits import consume

        with pytest.raises(ApiError) as error:
            consume(context[4], "ai-subject:" + str(subject), 10, 60)
        assert error.value.status == 429
        with context[3].begin() as conn:
            assert (
                conn.execute(
                    text("SELECT failures FROM login_limits WHERE key_hash=:h"),
                    {"h": code_hash("ai-subject:" + str(subject))},
                ).scalar_one()
                == 10
            )
            conn.execute(text("UPDATE operation_jobs SET status='cancelled' WHERE id=:id"), {"id": queued})
        with worker.begin() as conn:
            assert not conn.execute(
                text("SELECT pantau_consume_insight_job(:j,:l)"), {"j": queued, "l": lease}
            ).scalar_one()
    finally:
        worker.dispose()
        client.close()
