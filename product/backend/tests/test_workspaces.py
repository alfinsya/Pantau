"""TEST_ONLY API and actual PostgreSQL RLS; no SQLite substitutes."""

from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from pantau.database import set_context

pytestmark = pytest.mark.integration


def test_workspace_isolation_and_roles(context, workspace):
    _, clients, _, _, _ = context
    for role in ["owner", "analyst", "viewer"]:
        result = clients[role].get("/v1/workspaces")
        assert result.status_code == 200
        assert [(x["id"], x["role"]) for x in result.json()] == [(workspace, role)]
    assert clients["outsider"].get("/v1/workspaces").json() == []
    assert clients["outsider"].get(f"/v1/workspaces/{workspace}/members").status_code == 404
    assert clients["owner"].get(f"/v1/workspaces/{workspace}/members").status_code == 200
    for role in ["analyst", "viewer"]:
        assert clients[role].get(f"/v1/workspaces/{workspace}/members").status_code == 403


def test_no_client_role_trust_and_no_cross_tenant_writes(context, workspace):
    _, clients, identities, _, _ = context
    body = {"subject": identities["outsider"]["subject"], "role": "owner"}
    for label in ["analyst", "viewer", "outsider"]:
        response = clients[label].post(
            f"/v1/workspaces/{workspace}/members",
            json=body,
            headers={"X-Role": "owner", "X-Workspace-ID": workspace},
        )
        assert response.status_code == (404 if label == "outsider" else 403)
    response = clients["owner"].post("/v1/workspaces", json={"name": "TEST_ONLY", "role": "owner"})
    assert response.status_code == 422


def test_last_owner_duplicate_and_permission_refresh(context, workspace):
    _, clients, identities, _, _ = context
    owner = identities["owner"]["subject"]
    assert (
        clients["owner"]
        .put(f"/v1/workspaces/{workspace}/members/{owner}", json={"role": "viewer"})
        .status_code
        == 409
    )
    response = clients["owner"].post(
        f"/v1/workspaces/{workspace}/members",
        json={
            "subject": owner,
            "role": "owner",
        },
    )
    assert response.status_code == 409
    viewer = identities["viewer"]["subject"]
    assert (
        clients["owner"]
        .put(f"/v1/workspaces/{workspace}/members/{viewer}", json={"role": "owner"})
        .status_code
        == 200
    )
    assert clients["viewer"].get(f"/v1/workspaces/{workspace}/members").status_code == 200
    assert (
        clients["viewer"]
        .put(f"/v1/workspaces/{workspace}/members/{owner}", json={"role": "analyst"})
        .status_code
        == 200
    )
    assert clients["owner"].get(f"/v1/workspaces/{workspace}/members").status_code == 403


def test_rls_direct_queries_and_pool_context_reset(context, workspace):
    _, _, identities, _, runtime = context
    with runtime.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM workspaces")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM memberships")).scalar_one() == 0
        set_context(conn, UUID(identities["owner"]["subject"]))
        assert conn.execute(text("SELECT count(*) FROM workspaces")).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM memberships")).scalar_one() == 1
    with runtime.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM workspaces")).scalar_one() == 0
        set_context(conn, UUID(identities["outsider"]["subject"]))
        assert conn.execute(text("SELECT count(*) FROM workspaces")).scalar_one() == 0
    with runtime.begin() as conn:
        set_context(conn, UUID(identities["viewer"]["subject"]), UUID(workspace), "viewer")
        result = conn.execute(
            text("UPDATE memberships SET role='owner' WHERE workspace_id=:w"), {"w": workspace}
        )
        assert result.rowcount == 0
    with pytest.raises(DBAPIError), runtime.begin() as conn:
        set_context(conn, UUID(identities["viewer"]["subject"]), UUID(workspace), "viewer")
        conn.execute(
            text("INSERT INTO memberships(workspace_id,subject,role) VALUES(:w,:s,'owner')"),
            {"w": workspace, "s": identities["outsider"]["subject"]},
        )


def test_readiness_checks_real_runtime_role(context):
    _, clients, _, _, runtime = context
    assert clients["owner"].get("/health/ready").status_code == 200
    with runtime.connect() as conn:
        flags = conn.execute(
            text(
                "SELECT rolsuper,rolbypassrls,rolcreatedb,rolcreaterole FROM pg_roles "
                "WHERE rolname=current_user"
            )
        ).one()
        assert not any(flags)
    assert clients["owner"].post("/v1/workspaces", json={"name": "   "}).status_code == 422


def test_concurrent_owner_demotion_keeps_an_owner(context, workspace):
    from concurrent.futures import ThreadPoolExecutor

    _, clients, identities, admin, _ = context
    other = identities["viewer"]["subject"]
    assert (
        clients["owner"]
        .put(f"/v1/workspaces/{workspace}/members/{other}", json={"role": "owner"})
        .status_code
        == 200
    )

    def demote(label):
        subject = identities[label]["subject"]
        return (
            clients[label]
            .put(f"/v1/workspaces/{workspace}/members/{subject}", json={"role": "analyst"})
            .status_code
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(demote, ["owner", "viewer"]))
    assert sorted(results) == [200, 409]
    with admin.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM memberships WHERE workspace_id=:w AND role='owner'"),
                {"w": workspace},
            ).scalar_one()
            == 1
        )


def test_privileged_database_credentials_fail_closed(context):
    from fastapi.testclient import TestClient

    from pantau.main import create_app
    from pantau.settings import Settings

    _, _, identities, admin, _ = context
    settings = Settings(app_env="test", database_url="TEST_ONLY_UNUSED", session_secret="x" * 40)
    with TestClient(create_app(settings, admin), headers={"Origin": "http://127.0.0.1:5173"}) as client:
        response = client.post("/v1/dev/session", json={"access_code": identities["owner"]["code"]})
        assert response.status_code == 503
        assert response.json()["code"] == "UNSAFE_DATABASE_ROLE"
