"""TEST_ONLY regression: copied sessions must be rejected after browser logout."""

from fastapi.testclient import TestClient

from pantau.auth import COOKIE


def test_logout_replay_probe(context):
    app, clients, _, _, _ = context
    owner = clients["owner"]
    copied = owner.cookies.get(COOKIE)
    assert copied
    assert owner.delete("/v1/session").status_code == 204
    assert owner.get("/v1/session").status_code == 401
    with TestClient(app) as replay:
        replay.cookies.set(COOKIE, copied)
        response = replay.get("/v1/session")
        print("TEST_ONLY copied_session_after_logout_status=", response.status_code)
        assert response.status_code == 401
