"""TEST_ONLY: PostgreSQL terpisah, guard nama/port sebelum mutation atau truncation."""

from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from pantau.auth import code_hash
from pantau.database import make_engine
from pantau.main import create_app
from pantau.settings import PRODUCT, Settings


class SafeTestUrl(str):
    def __repr__(self):
        return "<TEST_ONLY_DATABASE_URL_REDACTED>"


@pytest.fixture(scope="session")
def databases():
    values = dotenv_values(PRODUCT / ".env")
    urls = [values.get("TEST_MIGRATION_DATABASE_URL"), values.get("TEST_DATABASE_URL")]
    for url in urls:
        if not url:
            pytest.fail("Database TEST_ONLY belum dikonfigurasi; bukan fallback SQLite atau production.")
        parsed = make_url(url)
        if parsed.host != "127.0.0.1" or parsed.port != 55432 or parsed.database != "pantau_test":
            pytest.fail("Guard TEST_ONLY menolak database selain pantau_test pada loopback:55432.")
    import os

    old = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = urls[0]
    try:
        command.upgrade(Config(str(PRODUCT / "backend/alembic.ini")), "head")
    finally:
        if old is None:
            os.environ.pop("MIGRATION_DATABASE_URL", None)
        else:
            os.environ["MIGRATION_DATABASE_URL"] = old
    admin, runtime = create_engine(urls[0], hide_parameters=True), make_engine(urls[1])
    yield admin, runtime, SafeTestUrl(urls[1])
    runtime.dispose()
    admin.dispose()


@pytest.fixture
def context(databases):
    admin, runtime, url = databases
    with admin.begin() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar_one() == "pantau_test"
        conn.execute(text("TRUNCATE memberships, workspaces, dev_identities CASCADE"))
        conn.execute(text("TRUNCATE login_limits, ai_providers, global_connectors"))
    identities = {}
    with admin.begin() as conn:
        for label in ["owner", "analyst", "viewer", "outsider"]:
            subject = uuid4()
            code = f"TEST_ONLY_{label}_{uuid4().hex}"
            identities[label] = {"subject": str(subject), "code": code}
            conn.execute(
                text("INSERT INTO dev_identities(subject,display_name,access_code_hash) VALUES(:s,:n,:h)"),
                {"s": subject, "n": "TEST_ONLY " + label, "h": code_hash(code)},
            )
    settings = Settings(app_env="test", database_url=url, session_secret="TEST_ONLY_SECRET_" + "x" * 40)
    app = create_app(settings, runtime)
    clients = {label: TestClient(app, headers={"Origin": "http://127.0.0.1:5173"}) for label in identities}
    for label, client in clients.items():
        assert (
            client.post("/v1/dev/session", json={"access_code": identities[label]["code"]}).status_code == 200
        )
    yield app, clients, identities, admin, runtime
    for client in clients.values():
        client.close()


@pytest.fixture
def workspace(context):
    _, clients, identities, _, _ = context
    result = clients["owner"].post("/v1/workspaces", json={"name": "TEST_ONLY A"})
    assert result.status_code == 201, result.text
    workspace_id = result.json()["id"]
    for label in ["analyst", "viewer"]:
        result = clients["owner"].post(
            f"/v1/workspaces/{workspace_id}/members",
            json={
                "subject": identities[label]["subject"],
                "role": label,
            },
        )
        assert result.status_code == 201, result.text
    return workspace_id
