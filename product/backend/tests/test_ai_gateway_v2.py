"""TEST_ONLY configuration/security; no fake live-provider success."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import text
from test_accounts_v2 import add, login

from pantau.errors import ApiError


def test_encrypted_provider_config_catalog_and_admin_reset(context):
    app, _, _, admin, _ = context
    aid = add(admin, "ai_admin", "ADMIN")
    uid = add(admin, "ai_user", "USER")
    with admin.begin() as conn:
        conn.execute(
            text("UPDATE accounts SET must_change_password=false WHERE subject IN (:a,:u)"),
            {"a": aid, "u": uid},
        )
    a = TestClient(app, headers={"Origin": "http://127.0.0.1:5173"})
    u = TestClient(app, headers={"Origin": "http://127.0.0.1:5173"})
    assert login(a, "ai_admin").status_code == 200
    assert login(u, "ai_user").status_code == 200
    body = {
        "name": "TEST_ONLY Config",
        "base_url": "https://api-modelhub.aiplayground.id/v1",
        "model_id": "TEST_ONLY-not-requested",
        "api_key": "TEST_ONLY-credential-never-sent",
        "enabled": True,
    }
    response = a.post("/v1/admin/ai-providers", json=body)
    assert response.status_code == 201, response.text
    listing = a.get("/v1/admin/ai-providers")
    assert body["api_key"] not in listing.text and "encrypted_key" not in listing.text
    assert listing.json()[0]["has_api_key"]
    assert u.get("/v1/admin/ai-providers").status_code == 403
    catalog = u.get("/v1/ai-models").json()
    assert catalog[0]["name"] == "TEST_ONLY Config" and "base_url" not in catalog[0]
    denied = a.post("/v1/admin/ai-providers", json={**body, "base_url": "https://127.0.0.1/v1"})
    assert denied.status_code == 422
    malformed = a.post(
        "/v1/admin/ai-providers", json={**body, "base_url": "https://api-modelhub.aiplayground.id:invalid/v1"}
    )
    assert malformed.status_code == 422
    with admin.connect() as conn:
        stored = conn.execute(
            text("SELECT encrypted_key FROM ai_providers WHERE id=:id"), {"id": response.json()["id"]}
        ).scalar_one()
        assert body["api_key"] not in stored
        from pantau.ai_gateway import cipher

        assert cipher(SimpleNamespace(app=app)).decrypt(stored.encode()).decode() == body["api_key"]
    assert (
        a.post(
            "/v1/admin/users/" + uid + "/reset-password", json={"password": "TEST_ONLY_Reset_Password_2026!"}
        ).status_code
        == 200
    )
    assert u.get("/v1/session").status_code == 401
    u.cookies.clear()
    assert login(u, "ai_user", "TEST_ONLY_Reset_Password_2026!").json()["must_change_password"]


def test_default_fallback_configuration_and_credential_destruction(context, monkeypatch):
    from pantau.ai_gateway import complete_with_fallback

    app, _, _, engine, _ = context
    subject = add(engine, "fallback_admin", "ADMIN")
    with engine.begin() as conn:
        conn.execute(text("UPDATE accounts SET must_change_password=false WHERE subject=:s"), {"s": subject})
    client = TestClient(app, headers={"Origin": "http://127.0.0.1:5173"})
    assert login(client, "fallback_admin").status_code == 200
    body = {
        "name": "TEST_ONLY primary",
        "base_url": "https://api-modelhub.aiplayground.id/v1",
        "model_id": "TEST_ONLY_primary",
        "api_key": "TEST_ONLY_NEVER_SENT",
        "enabled": True,
        "configuration": {"default": True},
    }
    primary = client.post("/v1/admin/ai-providers", json=body).json()["id"]
    backup = client.post(
        "/v1/admin/ai-providers", json=body | {"name": "TEST_ONLY backup", "model_id": "TEST_ONLY_backup"}
    ).json()["id"]
    catalog = client.get("/v1/ai-models").json()
    assert catalog[0]["id"] == backup and sum(item["is_default"] for item in catalog) == 1
    edit = body | {"configuration": {"fallback_ids": [backup]}}
    assert client.put(f"/v1/admin/ai-providers/{primary}/configuration", json=edit).status_code == 200
    assert (
        client.put(
            f"/v1/admin/ai-providers/{primary}/configuration",
            json=edit | {"configuration": {"fallback_ids": [primary]}},
        ).status_code
        == 422
    )
    calls = []

    def fixture(request, provider, prompt):
        calls.append(provider["model_id"])
        if provider["model_id"] == "TEST_ONLY_primary":
            raise ApiError(502, "TEST_ONLY_FAILURE", "Controlled provider failure.")
        return {"text": "TEST_ONLY response", "model": provider["model_id"], "latency_ms": 1}

    monkeypatch.setattr("pantau.ai_gateway.complete", fixture)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM ai_providers WHERE id=:id"), {"id": primary}).mappings().one()
        result = complete_with_fallback(SimpleNamespace(app=app), conn, row, "TEST_ONLY no real provider")
    assert result["provider_id"] == backup and result["fallback_used"]
    assert calls == ["TEST_ONLY_primary", "TEST_ONLY_backup"]
    assert client.delete(f"/v1/admin/ai-providers/{backup}").status_code == 200
    assert client.put(f"/v1/admin/ai-providers/{backup}", json={"enabled": True}).status_code == 409
    listed = client.get("/v1/admin/ai-providers").json()
    assert not next(item for item in listed if item["id"] == backup)["has_api_key"]
