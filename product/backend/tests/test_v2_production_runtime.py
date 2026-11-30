"""Production-mode ASGI verification on guarded TEST_ONLY DB, not a public deployment."""

import secrets

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_accounts_v2 import PASSWORD, add

from pantau.auth import COOKIE, sign_session
from pantau.main import create_app
from pantau.settings import Settings


def test_production_mode_rejects_dev_auth_and_requires_secure_sessions(context):
    _, _, identities, admin, runtime = context
    add(admin, "production-test-user", "USER")
    from sqlalchemy import text

    with admin.begin() as conn:
        conn.execute(
            text("UPDATE accounts SET must_change_password=false WHERE username='production-test-user'")
        )
    settings = Settings(
        _env_file=None,
        app_env="production",
        database_url=runtime.url.render_as_string(hide_password=False),
        worker_database_url=runtime.url.set(username="pantau_worker").render_as_string(hide_password=False),
        session_secret=secrets.token_urlsafe(64),
        credential_secret=secrets.token_urlsafe(64),
        frontend_origin="https://pantau.example.test",
        production_host="pantau.example.test",
    )
    app = create_app(settings, runtime)
    with TestClient(
        app,
        base_url="https://pantau.example.test",
        headers={"Origin": "https://pantau.example.test"},
        client=("192.0.2.10", 9000),
    ) as c:
        assert c.get("/health/ready").status_code == 200
        assert c.get("/v1/public/runtime").json()["development_access"] is False
        assert c.get("/docs").status_code == 404
        assert c.post("/v1/dev/session", json={"access_code": identities["owner"]["code"]}).status_code == 404
        assert c.post("/v1/dev/session", json={}).status_code == 404
        assert c.get("/v1/workspaces").status_code == 401
        result = c.post("/v1/auth/login", json={"identifier": "production-test-user", "password": PASSWORD})
        assert result.status_code == 200, result.text
        assert (
            "Secure" in result.headers["set-cookie"]
            and "HttpOnly" in result.headers["set-cookie"]
            and "SameSite=strict" in result.headers["set-cookie"]
        )
        assert c.get("/v1/session").json()["auth_mode"] == "account"
        assert (
            c.post(
                "/v1/workspaces", json={"name": "blocked"}, headers={"Origin": "http://127.0.0.1:5173"}
            ).status_code
            == 403
        )
        assert c.get("/health/live", headers={"Host": "attacker.invalid"}).status_code == 400
        assert "max-age" in result.headers["Strict-Transport-Security"]
        c.cookies.clear()
        c.cookies.set(
            COOKIE,
            sign_session(identities["owner"]["subject"], settings.session_secret.get_secret_value(), 60),
        )
        assert c.get("/v1/session").status_code == 401


def test_http_contracts_have_no_method_path_collisions(context):
    import re

    seen = set()
    for route in context[0].routes:
        for method in getattr(route, "methods", ()):
            contract = (method, re.sub(r"\{[^}]+\}", "{}", route.path))
            assert contract not in seen, f"Duplicate HTTP contract: {contract}"
            seen.add(contract)


def test_production_rejects_weak_or_shared_secrets_and_http():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="production",
            database_url="postgresql://pantau_app@127.0.0.1/test",
            session_secret="x" * 64,
            credential_secret="x" * 64,
            frontend_origin="http://pantau.example.test",
            production_host="pantau.example.test",
        )
