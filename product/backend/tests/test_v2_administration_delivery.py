"""TEST_ONLY admin lifecycle and encrypted SMTP outbox with controlled delivery transport."""

import json

from fastapi.testclient import TestClient
from sqlalchemy import text
from test_accounts_v2 import add, login
from test_connectors_v2 import worker_engine

from pantau.notifications import deliver_once
from pantau.operations_worker import run_once


def administrator(context):
    app, _, _, engine, _ = context
    subject = add(engine, "delivery_admin", "ADMIN")
    with engine.begin() as conn:
        conn.execute(text("UPDATE accounts SET must_change_password=false WHERE subject=:s"), {"s": subject})
    client = TestClient(app, headers={"Origin": "http://127.0.0.1:5173"})
    assert login(client, "delivery_admin").status_code == 200
    return client, subject


def test_admin_search_pagination_counts_and_session_revocation(context):
    client, subject = administrator(context)
    engine = context[3]
    second = add(engine, "delivery_second", "USER")
    third = add(engine, "delivery_third", "USER")
    workspace = client.post("/v1/workspaces", json={"name": "TEST_ONLY project count"}).json()["id"]
    assert (
        client.post(
            "/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY scoped count"}
        ).status_code
        == 201
    )
    rows = client.get("/v1/admin/users?limit=2&page=1").json()
    later = client.get("/v1/admin/users?limit=2&page=2").json()
    assert len(rows) == 2 and len(later) == 1
    assert len({row["subject"] for row in rows + later}) == 3
    own = client.get("/v1/admin/users?role=ADMIN&active=true&search=delivery_admin").json()
    assert len(own) == 1 and own[0]["total_projects"] == 1
    summary = client.get("/v1/admin/users-summary").json()
    assert summary == {"total": 3, "active": 3, "inactive": 0, "admins": 1}
    assert (
        client.put(
            f"/v1/admin/users/{second}/identity",
            json={"username": "delivery_renamed", "email": "renamed@example.test"},
        ).status_code
        == 200
    )
    assert client.get("/v1/admin/users?search=renamed@example.test").json()[0]["subject"] == second
    assert (
        client.put(
            f"/v1/admin/users/{third}/identity",
            json={"username": "delivery_renamed", "email": "third@example.test"},
        ).status_code
        == 409
    )
    sessions = client.get("/v1/auth/sessions").json()
    assert len(sessions) == 1 and sessions[0]["current"]
    assert client.delete("/v1/auth/sessions/" + sessions[0]["fingerprint"]).status_code == 200
    assert client.get("/v1/session").status_code == 401
    assert login(client, "delivery_admin").status_code == 200
    assert client.post(f"/v1/admin/users/{subject}/revoke-sessions").status_code == 200
    assert client.get("/v1/session").status_code == 401


def test_report_email_encrypted_outbox_tls_and_single_delivery(context, monkeypatch):
    client, _ = administrator(context)
    app, _, _, admin_engine, _ = context
    app.state.settings = app.state.settings.model_copy(
        update={"smtp_host": "smtp.example.test", "smtp_from": "pantau@example.test"}
    )
    workspace = client.post("/v1/workspaces", json={"name": "TEST_ONLY email workspace"}).json()["id"]
    project = client.post(
        "/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY email project"}
    ).json()["id"]
    base = f"/v1/projects/{project}"
    imported = client.post(
        base + "/datasets/import",
        files={"file": ("test.json", json.dumps([{"sentiment": "positive", "text": "TEST_ONLY"}]).encode())},
    ).json()
    saved = client.post(
        base + "/workflows",
        json={
            "name": "TEST_ONLY email report",
            "kind": "report",
            "dataset_id": imported["dataset_id"],
            "revision_id": imported["revision_id"],
            "notify_email": True,
        },
    )
    assert saved.status_code == 201, saved.text
    assert "notification_recipient" not in client.get(base + "/workflows").text
    assert client.post(base + f"/workflows/{saved.json()['id']}/run").status_code == 202
    worker = worker_engine()
    calls = []

    class SMTPFixture:
        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ("smtp.example.test", 587, 10)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, context):
            assert context.check_hostname
            calls.append("tls")

        def send_message(self, message):
            assert message["To"] == "delivery_admin@example.test"
            assert "TEST_ONLY email report" in message["Subject"]
            assert '"total": 1' in message.get_content()
            calls.append("sent")

    monkeypatch.setattr("pantau.notifications.smtplib.SMTP", SMTPFixture)
    try:
        assert run_once(worker, app.state.settings)
        with admin_engine.connect() as conn:
            row = (
                conn.execute(text("SELECT encrypted_message,status FROM notification_outbox"))
                .mappings()
                .one()
            )
            assert row["status"] == "queued" and "delivery_admin@example.test" not in row["encrypted_message"]
        assert deliver_once(worker, app.state.settings)
        assert not deliver_once(worker, app.state.settings)
        assert calls == ["tls", "sent"]
        with admin_engine.connect() as conn:
            row = (
                conn.execute(text("SELECT encrypted_message,status,attempts FROM notification_outbox"))
                .mappings()
                .one()
            )
            assert row == {"encrypted_message": None, "status": "sent", "attempts": 1}
    finally:
        worker.dispose()
