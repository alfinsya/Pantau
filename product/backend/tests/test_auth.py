"""TEST_ONLY identity/session/permission negative paths."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from pantau.auth import COOKIE, sign_session, verify_session
from pantau.errors import ApiError
from pantau.settings import Settings


def test_session_integrity_expiry_and_missing_fields():
    subject = uuid4()
    value = sign_session(subject, "TEST_ONLY_SECRET", 60)
    assert verify_session(value, "TEST_ONLY_SECRET") == subject
    for invalid in [value + "x", "bad", sign_session(subject, "TEST_ONLY_SECRET", -1), "e30.invalid"]:
        with pytest.raises(ApiError):
            verify_session(invalid, "TEST_ONLY_SECRET")


def test_production_dev_identity_rejected():
    with pytest.raises(ValidationError, match="produksi"):
        Settings(app_env="production", database_url="postgresql://TEST_ONLY", session_secret="x" * 40)


@pytest.mark.integration
def test_anonymous_invalid_codes_and_validation_do_not_leak(context):
    app, _, _, _, _ = context
    with TestClient(app, headers={"Origin": "http://127.0.0.1:5173"}) as client:
        assert client.get("/v1/workspaces").status_code == 401
        response = client.post("/v1/dev/session", json={"access_code": "TEST_ONLY_INVALID_" + "z" * 32})
        assert response.status_code == 401
        response = client.post("/v1/dev/session", json={"access_code": "TEST_ONLY_PRIVATE", "role": "owner"})
        assert response.status_code == 422
        assert "TEST_ONLY_PRIVATE" not in response.text
        assert "correlation_id" in response.json()


@pytest.mark.integration
def test_cookie_logout_and_origin_boundary(context):
    app, clients, _, _, _ = context
    client = clients["owner"]
    assert client.get("/v1/session").json()["auth_mode"] == "development"
    assert (
        client.post(
            "/v1/workspaces", json={"name": "TEST_ONLY"}, headers={"Origin": "https://untrusted.invalid"}
        ).status_code
        == 403
    )
    response = client.delete("/v1/session")
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=strict" in response.headers["set-cookie"]
    assert client.get("/v1/session").status_code == 401
    with TestClient(app, client=("192.0.2.1", 9000)) as remote:
        assert remote.get("/health/live").status_code == 403
    with TestClient(app) as forged:
        forged.cookies.set(COOKIE, "TEST_ONLY.forged")
        assert forged.get("/v1/session").status_code == 401


@pytest.mark.integration
def test_structured_logs_omit_access_codes_and_cookies(context):
    import io
    import json
    import logging

    from pantau.main import logger

    _, clients, identities, _, _ = context
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    logger.addHandler(handler)
    try:
        result = clients["owner"].post("/v1/dev/session", json={"access_code": identities["owner"]["code"]})
        assert result.status_code == 200
        assert result.headers["X-Correlation-ID"]
    finally:
        logger.removeHandler(handler)
    records = [json.loads(line) for line in output.getvalue().splitlines()]
    assert records and records[-1]["route"] == "/v1/dev/session"
    assert identities["owner"]["code"] not in output.getvalue()
    assert "set-cookie" not in output.getvalue().lower()
    assert set(records[-1]) == {"event", "method", "route", "status", "duration_ms", "correlation_id"}


@pytest.mark.integration
def test_logout_revokes_only_one_session_durably_and_isolates_subjects(context):
    from sqlalchemy import text

    from pantau.database import set_context
    from pantau.main import create_app

    app, clients, identities, admin, runtime = context
    first = clients["owner"]
    copied = first.cookies.get(COOKIE)
    with TestClient(app, headers={"Origin": "http://127.0.0.1:5173"}) as second:
        assert (
            second.post("/v1/dev/session", json={"access_code": identities["owner"]["code"]}).status_code
            == 200
        )
        assert second.cookies.get(COOKIE) != copied
        assert first.delete("/v1/session").status_code == 204
        assert second.get("/v1/session").status_code == 200
        with TestClient(app) as replay:
            replay.cookies.set(COOKIE, copied)
            assert replay.get("/v1/session").status_code == 401
        restarted = create_app(app.state.settings, runtime)
        with TestClient(restarted) as replay_after_restart:
            replay_after_restart.cookies.set(COOKIE, copied)
            assert replay_after_restart.get("/v1/session").status_code == 401
        with runtime.begin() as conn:
            set_context(conn, UUID(identities["outsider"]["subject"]))
            assert conn.execute(text("SELECT count(*) FROM session_revocations")).scalar_one() == 0
        with admin.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM session_revocations")).scalar_one() == 1
            assert conn.execute(text("SELECT token_hash FROM session_revocations")).scalar_one() != copied
