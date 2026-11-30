"""TEST_ONLY external fixtures: no claim of live platform integration."""

import json

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from pantau.accounts import NewAccount, create_account
from pantau.errors import ApiError
from pantau.operations_worker import run_once, schedule_once
from pantau.outbound import public_target
from pantau.settings import PRODUCT


def admin_client(context):
    app, _, _, db, _ = context
    with db.begin() as conn:
        subject = create_account(
            conn,
            NewAccount(
                username="connector-admin",
                email="connector@example.test",
                name="TEST_ONLY",
                password="TEST_ONLY_Connector_Password!",
                application_role="ADMIN",
            ),
        )
        conn.execute(text("UPDATE accounts SET must_change_password=false WHERE subject=:s"), {"s": subject})
    client = TestClient(app, headers={"Origin": "http://127.0.0.1:5173"})
    assert (
        client.post(
            "/v1/auth/login",
            json={"identifier": "connector-admin", "password": "TEST_ONLY_Connector_Password!"},
        ).status_code
        == 200
    )
    return client


def worker_engine():
    url = make_url(dotenv_values(PRODUCT / ".env")["TEST_WORKER_DATABASE_URL"])
    assert (url.host, url.port, url.database) == ("127.0.0.1", 55432, "pantau_test")
    return create_engine(url, hide_parameters=True)


def test_connector_encryption_mapping_sync_dedup_and_scheduler(context, monkeypatch):
    c = admin_client(context)
    app, clients, _, db, _ = context
    config = {
        "url": "https://www.googleapis.com/test-only",
        "authentication": "bearer",
        "records_path": "items",
        "mapping": {"external_id": "id", "text": "content"},
        "next_cursor_path": "next",
        "cursor_parameter": "cursor",
    }
    saved = c.post(
        "/v1/admin/connectors",
        json={
            "name": "TEST_ONLY fixture",
            "kind": "rest",
            "configuration": config,
            "credentials": {"token": "TEST_ONLY_CONNECTOR_TOKEN"},
            "enabled": True,
        },
    )
    assert saved.status_code == 201, saved.text
    cid = saved.json()["id"]
    assert "TEST_ONLY_CONNECTOR_TOKEN" not in c.get("/v1/admin/connectors").text
    assert "configuration" not in clients["owner"].get("/v1/connectors").text
    assert clients["owner"].get("/v1/admin/connectors").status_code == 403
    calls = []

    def fixture(method, url, hosts, **kwargs):
        calls.append(kwargs)
        assert kwargs["headers"]["Authorization"] == "Bearer TEST_ONLY_CONNECTOR_TOKEN"
        return json.dumps(
            {
                "items": [
                    {"id": "001", "content": "TEST_ONLY brand"},
                    {"id": "002", "content": "TEST_ONLY brand"},
                ],
                "next": "cursor2",
            }
        ).encode(), 200

    monkeypatch.setattr("pantau.connectors.request_public", fixture)
    assert c.post(f"/v1/admin/connectors/{cid}/test").json()["records_received"] == 2
    wid = c.post("/v1/workspaces", json={"name": "TEST_ONLY connectors"}).json()["id"]
    pid = c.post("/v1/projects", json={"workspace_id": wid, "name": "TEST_ONLY"}).json()["id"]
    base = f"/v1/projects/{pid}"
    source = c.post(
        base + "/connector-sources",
        json={"name": "TEST_ONLY feed", "connector_id": cid, "keywords": ["brand"], "interval_seconds": 900},
    )
    assert source.status_code == 201, source.text
    sid = source.json()["id"]
    assert clients["outsider"].get(base + "/connector-sources").status_code == 404
    assert c.post(base + f"/connector-sources/{sid}/sync").status_code == 202
    engine = worker_engine()
    try:
        assert run_once(engine, app.state.settings)
        jobs = c.get(base + "/operations").json()
        assert jobs[0]["status"] == "succeeded", jobs
        assert jobs[0]["result"]["accepted"] == 2
        dataset = c.get(base + "/datasets").json()[0]
        rows = c.get(base + f"/datasets/{dataset['id']}/records").json()
        assert rows["total"] == 2 and rows["items"][0]["data"]["external_id"] == "001"
        assert rows["items"][0]["data"]["is_synthetic"] is False
        assert c.post(base + f"/connector-sources/{sid}/sync").status_code == 202
        assert run_once(engine, app.state.settings)
        latest = c.get(base + "/operations").json()[0]
        assert latest["result"]["accepted"] == 0 and latest["result"]["duplicates"] == 2
        assert calls[-1]["params"]["cursor"] == "cursor2"
        assert len(c.get(base + f"/datasets/{dataset['id']}/revisions").json()) == 1
        assert schedule_once(engine) == 1
        assert schedule_once(engine) == 0
        queued = c.get(base + "/operations").json()[0]
        assert queued["status"] == "queued"
        assert c.post(base + f"/operations/{queued['id']}/cancel").status_code == 200
        assert not run_once(engine, app.state.settings)
    finally:
        engine.dispose()
        c.close()


def test_connector_retry_failure_no_fake_success(context, monkeypatch):
    c = admin_client(context)
    app = context[0]
    saved = c.post(
        "/v1/admin/connectors",
        json={
            "name": "TEST_ONLY failure",
            "kind": "rest",
            "configuration": {"url": "https://www.googleapis.com/test-only"},
            "enabled": True,
        },
    ).json()
    wid = c.post("/v1/workspaces", json={"name": "TEST_ONLY"}).json()["id"]
    pid = c.post("/v1/projects", json={"workspace_id": wid, "name": "TEST_ONLY"}).json()["id"]
    base = f"/v1/projects/{pid}"
    sid = c.post(base + "/connector-sources", json={"name": "failure", "connector_id": saved["id"]}).json()[
        "id"
    ]
    c.post(base + f"/connector-sources/{sid}/sync")

    def failed(*args, **kwargs):
        raise ApiError(502, "SOURCE_CONNECTION_FAILED", "TEST_ONLY", True)

    monkeypatch.setattr("pantau.operations_worker.fetch_source", failed)
    engine = worker_engine()
    try:
        assert run_once(engine, app.state.settings)
        job = c.get(base + "/operations").json()[0]
        assert job["status"] == "retrying" and job["error_code"] == "SOURCE_CONNECTION_FAILED"
        assert c.get(base + "/datasets").json() == []
    finally:
        engine.dispose()
        c.close()


def test_ssrf_validation_and_pinned_https(monkeypatch):
    for url in [
        "http://www.googleapis.com/",
        "https://127.0.0.1/",
        "https://www.googleapis.com:444/",
        "https://u:p@www.googleapis.com/",
        "https://www.googleapis.com/?token=x",
    ]:
        with pytest.raises(ApiError):
            public_target(url, "www.googleapis.com", False)
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(ApiError):
        public_target("https://www.googleapis.com/", "www.googleapis.com")
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("8.8.8.8", 443))])
    assert public_target("https://www.googleapis.com/", "www.googleapis.com")[1] == "8.8.8.8"
