"""TEST_ONLY SMTP/AI fixtures. Computations and authorization use real PostgreSQL."""

import json

from sqlalchemy import text
from test_connectors_v2 import admin_client, worker_engine

from pantau.connectors import credential_cipher
from pantau.mail_delivery import deliver_once


def test_single_use_recovery_email_worker_and_sessions(context, monkeypatch):
    client = admin_client(context)
    app, _, _, db, _ = context
    settings = app.state.settings
    settings.smtp_host = "smtp.example.test"
    settings.smtp_from = "pantau@example.test"
    received = []

    class SMTP:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def starttls(self, **k):
            pass

        def send_message(self, message):
            received.append(message)

    monkeypatch.setattr("smtplib.SMTP", SMTP)
    known = client.post("/v1/auth/forgot-password", json={"email": "connector@example.test"})
    missing = client.post("/v1/auth/forgot-password", json={"email": "missing@example.test"})
    assert known.status_code == missing.status_code == 202 and known.json() == missing.json()
    with db.connect() as conn:
        row = conn.execute(text("SELECT * FROM password_resets")).mappings().one()
        payload = json.loads(credential_cipher(settings).decrypt(row["encrypted_message"].encode()))
        token = payload["url"].split("#")[1]
        assert token not in row["encrypted_message"] and token not in known.text
    worker = worker_engine()
    try:
        assert deliver_once(worker, settings)
        assert len(received) == 1 and token in received[0].get_content()
        assert not deliver_once(worker, settings)
    finally:
        worker.dispose()
    assert (
        client.post(
            "/v1/auth/reset-password", json={"token": token, "password": "TEST_ONLY_Recovery_New_Password!"}
        ).status_code
        == 200
    )
    assert client.get("/v1/session").status_code == 401
    assert (
        client.post(
            "/v1/auth/reset-password", json={"token": token, "password": "TEST_ONLY_Other_Password!"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/v1/auth/login",
            json={"identifier": "connector-admin", "password": "TEST_ONLY_Recovery_New_Password!"},
        ).status_code
        == 200
    )
    active = client.get("/v1/auth/sessions")
    assert active.status_code == 200 and len(active.json()) == 1
    assert client.delete("/v1/auth/sessions/" + active.json()[0]["fingerprint"]).status_code == 200
    assert client.get("/v1/session").status_code == 401
    client.close()


def test_assistant_grounding_history_dashboard_and_rejection(context, monkeypatch):
    c = admin_client(context)
    wid = c.post("/v1/workspaces", json={"name": "TEST_ONLY Analyst"}).json()["id"]
    pid = c.post("/v1/projects", json={"workspace_id": wid, "name": "TEST_ONLY Analyst"}).json()["id"]
    base = f"/v1/projects/{pid}"
    data = c.post(
        base + "/datasets/import",
        files={"file": ("test.csv", b"x,sentiment\n1,positive\n2,negative\n3,positive\n")},
    ).json()
    provider = c.post(
        "/v1/admin/ai-providers",
        json={
            "name": "TEST_ONLY model",
            "base_url": "https://api-modelhub.aiplayground.id/v1",
            "model_id": "TEST_ONLY fixture",
            "api_key": "TEST_ONLY_NOT_LIVE",
            "enabled": True,
        },
    ).json()["id"]
    chat = c.post(
        base + "/assistant/conversations",
        json={"title": "TEST_ONLY", "dataset_id": data["dataset_id"], "revision_id": data["revision_id"]},
    ).json()["id"]
    output = {
        "plan": ["Periksa kualitas dan sentimen"],
        "findings": [
            {"metric_ref": "counts.total"},
            {"metric_ref": "counts.positive", "comparison_ref": "counts.negative", "operator": "gt"},
        ],
        "recommendations": ["Tinjau provenance sebelum interpretasi"],
        "widgets": ["kpi", "sentiment"],
    }
    calls = []

    def fixture(request, conn, row, prompt):
        calls.append(prompt)
        assert "TEST_ONLY_NOT_LIVE" not in prompt
        return {
            "text": json.dumps(output),
            "latency_ms": 2,
            "model": "TEST_ONLY fixture",
            "usage": {"total_tokens": 30},
        }

    monkeypatch.setattr("pantau.ai_assistant.complete_with_fallback", fixture)
    monkeypatch.setattr("pantau.ai_gateway.complete_with_fallback", fixture)
    insight_endpoint = base + f"/datasets/{data['dataset_id']}/insight"
    generated = c.post(insight_endpoint, json={"revision_id": data["revision_id"], "provider_id": provider})
    assert generated.status_code == 200 and generated.json()["findings"][0]["value"] == 3
    history = c.get(base + "/insights").json()
    assert len(history) == 1 and history[0]["configuration"]["checksum"]
    for fmt in ["pdf", "json"]:
        exported = c.get(base + f"/insights/{history[0]['id']}/export?format={fmt}")
        assert exported.status_code == 200 and len(exported.content) > 100
    assert context[1]["outsider"].get(base + f"/insights/{history[0]['id']}/export").status_code == 404
    endpoint = base + f"/assistant/conversations/{chat}/messages"
    result = c.post(
        endpoint, json={"question": "Bandingkan sentimen", "provider_id": provider, "build_dashboard": True}
    )
    assert result.status_code == 200, result.text
    assert result.json()["findings"][0]["value"] == 3
    assert result.json()["findings"][1]["value"] == 2
    assert result.json()["grounding"]["checksum"] and result.json()["dashboard_id"]
    assert len(c.get(base + "/dashboards").json()) == 1
    assert (
        c.post(endpoint, json={"question": "Jelaskan kelengkapan data", "provider_id": provider}).status_code
        == 200
    )
    assert len(c.get(base + f"/assistant/conversations/{chat}").json()["configuration"]["messages"]) == 4
    assert "Bandingkan sentimen" in calls[-1]
    output["findings"] = [
        {"metric_ref": "counts.negative", "comparison_ref": "counts.positive", "operator": "gt"}
    ]
    rejected = c.post(
        endpoint, json={"question": "Coba klaim salah", "provider_id": provider, "build_dashboard": True}
    )
    assert rejected.status_code == 502 and rejected.json()["code"] == "AI_OUTPUT_UNGROUNDED"
    assert (
        c.post(
            insight_endpoint, json={"revision_id": data["revision_id"], "provider_id": provider}
        ).status_code
        == 502
    )
    assert len(c.get(base + "/insights").json()) == 1
    assert len(c.get(base + "/dashboards").json()) == 1
    assert context[1]["outsider"].get(base + f"/assistant/conversations/{chat}").status_code == 404
    assert (
        context[1]["outsider"]
        .post(endpoint, json={"question": "blocked", "provider_id": provider})
        .status_code
        == 404
    )
    c.close()


def test_assistant_preparation_preview_approval_revision_and_stale_rejection(context, monkeypatch):
    c = admin_client(context)
    wid = c.post("/v1/workspaces", json={"name": "TEST_ONLY preparation"}).json()["id"]
    pid = c.post("/v1/projects", json={"workspace_id": wid, "name": "TEST_ONLY preparation"}).json()["id"]
    base = f"/v1/projects/{pid}"
    d = c.post(
        base + "/datasets/import",
        files={"file": ("test.csv", b"x,sentiment\n1,positive\n1,positive\n3,negative\n")},
    ).json()
    provider = c.post(
        "/v1/admin/ai-providers",
        json={
            "name": "TEST_ONLY",
            "base_url": "https://api-modelhub.aiplayground.id/v1",
            "model_id": "TEST_ONLY",
            "api_key": "TEST_ONLY_NOT_LIVE",
            "enabled": True,
        },
    ).json()["id"]
    chat = c.post(
        base + "/assistant/conversations",
        json={"title": "TEST_ONLY", "dataset_id": d["dataset_id"], "revision_id": d["revision_id"]},
    ).json()["id"]
    output = {
        "plan": ["Periksa duplikasi"],
        "findings": [{"metric_ref": "counts.total"}],
        "widgets": ["kpi"],
        "preparation_steps": [{"operation": "remove_duplicates"}],
    }
    monkeypatch.setattr(
        "pantau.ai_assistant.complete_with_fallback",
        lambda *args: {"text": json.dumps(output), "model": "TEST_ONLY", "latency_ms": 1},
    )
    endpoint = base + f"/assistant/conversations/{chat}"
    first = c.post(
        endpoint + "/messages",
        json={"question": "Siapkan data dan dashboard", "provider_id": provider, "build_dashboard": True},
    )
    assert first.status_code == 200, first.text
    analysis = first.json()
    assert len(analysis["workflow_stages"]) == 12
    assert analysis["preparation_proposal"]["input_rows"] == 3
    assert analysis["preparation_proposal"]["output_rows"] == 2
    assert "dashboard_id" not in analysis
    assert len(c.get(base + f"/datasets/{d['dataset_id']}/revisions").json()) == 1
    version = c.get(endpoint).json()["version"]
    approve = {"expected_version": version, "message_index": 1}
    assert context[1]["outsider"].post(endpoint + "/preparation/apply", json=approve).status_code == 404
    assert (
        c.post(endpoint + "/preparation/apply", json=approve | {"expected_version": version - 1}).status_code
        == 409
    )
    applied = c.post(endpoint + "/preparation/apply", json=approve)
    assert applied.status_code == 201 and applied.json()["row_count"] == 2, applied.text
    assert c.post(endpoint + "/preparation/apply", json=approve).status_code == 409
    after = c.get(endpoint).json()
    assert after["configuration"]["revision_id"] == applied.json()["revision_id"]
    assert after["configuration"]["messages"][1]["analysis"]["preparation_proposal"]["status"] == "applied"
    assert (
        c.get(base + f"/datasets/{d['dataset_id']}/records?revision_id={d['revision_id']}").json()["total"]
        == 3
    )
    output["preparation_steps"] = []
    rerun = c.post(
        endpoint + "/messages",
        json={
            "question": "Buat dashboard hasil preparation",
            "provider_id": provider,
            "build_dashboard": True,
        },
    )
    assert rerun.status_code == 200 and rerun.json()["findings"][0]["value"] == 2
    assert rerun.json()["dashboard_id"]
    output["preparation_steps"] = [{"operation": "remove_duplicates"}]
    pending = c.post(endpoint + "/messages", json={"question": "Periksa ulang data", "provider_id": provider})
    assert pending.status_code == 200
    stale_chat = c.get(endpoint).json()
    external_change = c.post(
        base + f"/datasets/{d['dataset_id']}/transform",
        json={"revision_id": applied.json()["revision_id"], "operation": "remove_duplicates"},
    )
    assert external_change.status_code == 201
    stale = c.post(
        endpoint + "/preparation/apply",
        json={
            "expected_version": stale_chat["version"],
            "message_index": len(stale_chat["configuration"]["messages"]) - 1,
        },
    )
    assert stale.status_code == 409 and stale.json()["code"] == "AI_PREPARATION_STALE"
    output["preparation_steps"] = [{"operation": "drop_column", "column": "x"}]
    assert (
        c.post(endpoint + "/messages", json={"question": "Invalid tool", "provider_id": provider}).status_code
        == 502
    )
    c.close()
