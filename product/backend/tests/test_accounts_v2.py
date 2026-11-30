"""TEST_ONLY account lifecycle and authorization using real PostgreSQL RLS."""

from fastapi.testclient import TestClient
from sqlalchemy import text

from pantau.accounts import NewAccount, create_account

PASSWORD = "TEST_ONLY_Strong_Password_2026!"
NEW = "TEST_ONLY_Changed_Password_2026!"


def add(admin, name, role):
    with admin.begin() as conn:
        subject = create_account(
            conn,
            NewAccount(
                username=name,
                email=name + "@example.test",
                name=name,
                password=PASSWORD,
                application_role=role,
            ),
        )
    return str(subject)


def login(client, name, password=PASSWORD):
    return client.post("/v1/auth/login", json={"identifier": name, "password": password})


def test_bootstrap_change_password_revoke_and_admin_scope(context):
    app, _, _, admin, _ = context
    subject = add(admin, "test_admin", "ADMIN")
    add(admin, "test_user", "USER")
    a = TestClient(app, headers={"Origin": "http://127.0.0.1:5173"})
    u = TestClient(app, headers={"Origin": "http://127.0.0.1:5173"})
    assert login(a, "test_admin").status_code == 200
    assert a.get("/v1/workspaces").status_code == 403
    old = dict(a.cookies)
    assert (
        a.post(
            "/v1/auth/change-password", json={"current_password": PASSWORD, "new_password": NEW}
        ).status_code
        == 200
    )
    assert login(a, "test_admin", NEW).status_code == 200
    info = a.get("/v1/session").json()
    assert (
        info["application_role"] == "ADMIN"
        and info["auth_mode"] == "account"
        and not info["must_change_password"]
    )
    assert a.get("/v1/admin/users").status_code == 200
    assert (
        a.put("/v1/admin/users/" + subject, json={"active": False, "application_role": "USER"}).status_code
        == 409
    )
    assert a.get("/v1/admin/activity").status_code == 200
    assert login(u, "test_user@example.test").status_code == 200
    assert (
        u.post(
            "/v1/auth/change-password", json={"current_password": PASSWORD, "new_password": NEW}
        ).status_code
        == 200
    )
    assert login(u, "test_user", NEW).status_code == 200
    assert u.get("/v1/admin/users").status_code == 403
    assert u.get("/v1/admin/activity").status_code == 403
    assert u.get("/v1/workspaces").json() == []
    # Password change revokes previously captured cookies.
    a.cookies.clear()
    a.cookies.update(old)
    assert a.get("/v1/session").status_code == 401
    a.cookies.clear()
    assert login(a, "test_admin", NEW).status_code == 200
    cookie = dict(a.cookies)
    assert a.delete("/v1/session").status_code == 204
    a.cookies.update(cookie)
    assert a.get("/v1/session").status_code == 401


def test_account_login_limit_and_secret_redaction(context):
    app, _, _, admin, _ = context
    add(admin, "test_limited", "USER")
    c = TestClient(app, headers={"Origin": "http://127.0.0.1:5173"})
    for _ in range(8):
        r = login(c, "test_limited", "WRONG_TEST_ONLY")
        assert r.status_code == 401 and PASSWORD not in r.text
    assert login(c, "test_limited").status_code == 429
    assert c.post("/v1/auth/forgot-password", json={"email": "test@example.test"}).status_code == 503
    with admin.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM login_limits WHERE failures=8")).scalar_one() == 2
