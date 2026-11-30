"""TEST_ONLY production-mode smoke over verified HTTPS and isolated Compose volumes."""

import hashlib
import json
import os
import secrets
import subprocess
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / ".local/rc-evidence/production-test-only"
PROJECT = "pantau-v2-testonly"
ENV = os.environ | {"PANTAU_DOMAIN": "pantau.test"}
COMPOSE = ["docker", "compose", "-p", PROJECT, "-f", str(ROOT / "deployment/compose.yaml"),
           "-f", str(ROOT / "deployment/compose.test.yaml")]


def command(arguments, *, data=None, timeout=180, allow_failure=False):
    result = subprocess.run(arguments, input=data, capture_output=True, env=ENV, timeout=timeout)
    if result.returncode and not allow_failure:
        # Subprocess stdout/stderr may contain credential-bearing configuration. Never echo.
        raise RuntimeError("Isolated runtime command failed: " + " ".join(arguments[:4]) + "; private output withheld.")
    return result.stdout


def container_python(service, script):
    return command(COMPOSE + ["exec", "-T", service, "python", "-"], data=script.encode()).decode().strip()


def runtime_metadata():
    import ast

    images = {}
    for service in ("api", "worker", "web"):
        identifier = command(COMPOSE + ["ps", "-q", service]).decode().strip()
        images[service] = command(["docker", "inspect", "--format", "{{.Image}}", identifier]).decode().strip()
    head = command(COMPOSE + ["exec", "-T", "db", "psql", "-U", "postgres", "-d", "pantau",
                             "-Atc", "SELECT version_num FROM public.alembic_version"]).decode().strip()
    tree = ast.parse((ROOT / "backend/src/pantau/main.py").read_text(encoding="utf8"))
    expected = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "SCHEMA_HEAD" for target in node.targets))
    assert head == expected, "Runtime schema/image differs from the current source head."
    script = """
import hashlib
from pathlib import Path
root=Path('/app/product/backend/src')
entries=[p.relative_to(root).as_posix()+':'+hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob('*.py'))]
assert entries
print(hashlib.sha256('\\n'.join(entries).encode()).hexdigest())
"""
    entries = [p.relative_to(ROOT / "backend/src").as_posix() + ":" + hashlib.sha256(p.read_bytes()).hexdigest()
               for p in sorted((ROOT / "backend/src").rglob("*.py"))]
    source_hash = hashlib.sha256("\n".join(entries).encode()).hexdigest()
    assert source_hash == container_python("api", script), "API application source differs from current source."
    return {"images": images, "schema_head": head, "backend_application_source_sha256": source_hash}


def main():
    EVIDENCE.mkdir(exist_ok=True, parents=True)
    print("TEST_ONLY: validating loopback Compose configuration.", flush=True)
    configuration = json.loads(command(COMPOSE + ["config", "--format", "json"]))
    assert configuration["name"] == PROJECT
    for service in configuration["services"].values():
        for port in service.get("ports", []):
            assert port.get("host_ip") == "127.0.0.1", "Refusing public bindings in TEST_ONLY."
    command([str(ROOT / "backend/.venv/Scripts/python.exe"), str(ROOT / "deployment/prepare_secrets.py")])
    command(COMPOSE + ["up", "-d", "--no-build"], timeout=300)
    print("TEST_ONLY: services started; waiting for health checks.", flush=True)
    deadline = time.monotonic() + 120
    while True:
        status = [json.loads(line) for line in command(COMPOSE + ["ps", "--format", "json"]).decode().splitlines() if line.strip()]
        healthy = {r["Service"] for r in status if r.get("Health") == "healthy"}
        if {"db", "api", "worker"} <= healthy:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("Production-mode services did not become healthy.")
        time.sleep(2)
    ca = command(COMPOSE + ["exec", "-T", "web", "cat", "/data/caddy/pki/authorities/local/root.crt"])
    cert = EVIDENCE / "test-only-root-ca.crt"
    cert.write_bytes(ca)
    print("TEST_ONLY: local public CA obtained; creating isolated accounts.", flush=True)
    admin_password, user_password = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    suffix = secrets.token_hex(3)
    admin_username, user_username = "runtime-admin-" + suffix, "runtime-user-" + suffix
    account_script = '''
import json
from sqlalchemy import create_engine,text
from pantau.accounts import NewAccount,create_account
from pantau.settings import migration_url
engine=create_engine(migration_url(),hide_parameters=True)
with engine.begin() as conn:
 for username,role,password in SPECS:
  exists=conn.execute(text("SELECT 1 FROM accounts WHERE username=:u"),{"u":username}).first()
  if exists: raise RuntimeError("TEST_ONLY accounts already exist; use a fresh isolated test project.")
  create_account(conn,NewAccount(username=username,email=username+"@example.test",name="TEST_ONLY "+role,password=password,application_role=role))
print("TEST_ONLY accounts created; values withheld.")
'''
    specs = [[admin_username, "ADMIN", admin_password], [user_username, "USER", user_password]]
    # Operator is a one-shot container with migration secrets; API never receives these secrets.
    command(COMPOSE + ["run", "--rm", "--no-deps", "-T", "migrate", "python", "-"],
            data=("SPECS=" + repr(specs) + "\n" + account_script).encode())
    print("TEST_ONLY: checking verified HTTPS and account access.", flush=True)
    headers = {"Host": "pantau.test", "Origin": "https://pantau.test"}
    extensions = {"sni_hostname": "pantau.test"}
    results = runtime_metadata()
    import ssl
    tls = ssl.create_default_context(cafile=str(cert))
    with httpx.Client(base_url="https://127.0.0.1", verify=tls, headers=headers, trust_env=False, timeout=30) as client:
        def request(method, path, **kwargs):
            return client.request(method, path, extensions=extensions, **kwargs)
        response = request("GET", "/health/ready")
        assert response.status_code == 200
        results["https_certificate_verified"] = True
        for name in ("strict-transport-security", "content-security-policy", "x-content-type-options"):
            assert response.headers.get(name)
        assert request("GET", "/v1/public/runtime").json()["development_access"] is False
        assert request("POST", "/v1/dev/session", json={"access_code": "TEST_ONLY_DENIED_ACCESS_2026"}).status_code == 404
        assert request("GET", "/v1/workspaces").status_code == 401
        response = request("POST", "/v1/auth/login", json={"identifier": admin_username, "password": admin_password})
        assert response.status_code == 200
        cookie = response.headers["set-cookie"].lower()
        assert "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie
        results["secure_account_cookie"] = True
        assert request("GET", "/v1/workspaces").status_code == 403
        # Only TEST_ONLY credentials, used in-memory and never printed or persisted.
        changed = secrets.token_urlsafe(32)
        response = request("POST", "/v1/auth/change-password", json={"current_password": admin_password, "new_password": changed})
        assert response.status_code == 200
        assert request("POST", "/v1/auth/login", json={"identifier": admin_username, "password": changed}).status_code == 200
        assert request("GET", "/v1/admin/users").status_code == 200
        response = request("POST", "/v1/workspaces", json={"name": "TEST_ONLY production runtime"})
        assert response.status_code == 201
        workspace = response.json()["id"]
        assert request("GET", "/v1/admin/system").status_code == 200
        print("TEST_ONLY: exercising persisted import, training worker, dashboard and PDF.", flush=True)
        response = request("POST", "/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY production analytics"})
        assert response.status_code == 201
        base = "/v1/projects/" + response.json()["id"]
        from datetime import datetime, timedelta, timezone
        start = datetime(2026, 10, 1, tzinfo=timezone.utc)
        rows = [{"published_at": (start + timedelta(days=index)).isoformat(), "value": index,
                 "sentiment": "negative" if index % 2 else "positive", "platform": "TEST_ONLY"}
                for index in range(30)]
        imported = request("POST", base + "/datasets/import", files={"file": ("test-only.json", json.dumps(rows).encode(), "application/json")})
        assert imported.status_code == 201
        source = imported.json()
        social_path = base + "/datasets/" + source["dataset_id"] + "/social-analytics"
        social_response = request("GET", social_path, params={
            "revision_id": source["revision_id"], "date_from": "2026-10-24", "date_to": "2026-10-30",
        })
        assert social_response.status_code == 200
        social = social_response.json()
        assert social["revision_id"] == source["revision_id"]
        assert social["counts"]["total"] == social["comparison"]["previous"]["total"] == 7
        assert social["counts"]["positive"] == 3 and social["counts"]["negative"] == 4
        assert social["counts"]["engagement"] is None
        assert social["groups"]["platform"]["items"][0]["share_percent"] == 100
        results["social_analytics"] = {"status": "PASS", "period_records": 7,
            "previous_period_records": 7, "revision_pinned": True, "missing_engagement_null": True,
            "method_version": social["method_version"]}
        response = request("POST", base + "/ml-runs", json={"dataset_id": source["dataset_id"], "revision_id": source["revision_id"], "kind": "forecast", "algorithm": "moving_average", "horizon": 3})
        assert response.status_code == 202
        run_id = response.json()["id"]
        deadline = time.monotonic() + 120
        while True:
            run = request("GET", base + "/ml-runs/" + run_id).json()
            if run["status"] in {"succeeded", "failed", "cancelled"}:
                break
            assert time.monotonic() < deadline, "TEST_ONLY worker did not finish training."
            time.sleep(1)
        assert run["status"] == "succeeded", "TEST_ONLY training failed; inspect private worker diagnostics."
        assert len(run["result"]["predictions"]) == 3 and run["result"]["metrics"]["mae"] == 0
        board = request("POST", base + "/dashboards", json={"title": "TEST_ONLY runtime report", "dataset_id": source["dataset_id"], "revision_id": source["revision_id"], "widgets": ["kpi", "trend", "forecasts"], "forecast_run_ids": [run_id]})
        assert board.status_code == 201
        report = request("GET", base + "/dashboards/" + board.json()["id"] + "/export?format=pdf")
        assert report.status_code == 200 and report.content.startswith(b"%PDF")
        (EVIDENCE / "production-dashboard-test-only.pdf").write_bytes(report.content)
        results["persisted_analytics_worker_pdf"] = {"rows": 30, "forecast_points": 3, "forecast_mae": 0, "pdf_bytes": len(report.content)}
        assert request("DELETE", "/v1/session").status_code == 204
        assert request("POST", "/v1/auth/login", json={"identifier": user_username, "password": user_password}).status_code == 200
        changed_user = secrets.token_urlsafe(32)
        assert request("POST", "/v1/auth/change-password", json={"current_password": user_password, "new_password": changed_user}).status_code == 200
        assert request("POST", "/v1/auth/login", json={"identifier": user_username, "password": changed_user}).status_code == 200
        assert request("GET", "/v1/admin/users").status_code == 403
        assert request("GET", "/v1/workspaces").json() == []
        assert request("GET", "/v1/projects?workspace_id=" + workspace).status_code == 404
        assert request("GET", social_path).status_code == 404
        results["auth_dev_disabled_admin_user"] = True
    print("TEST_ONLY: checking production browser and responsive layout.", flush=True)
    browser_result = command(["node", str(ROOT / "deployment/verify_browser.mjs")], data=json.dumps({"base_url": "https://pantau.test", "username": admin_username, "password": changed, "evidence_path": str(EVIDENCE), "social_path": "/app/v2/sentiment?workspace=" + workspace + "&project=" + base.rsplit("/", 1)[1] + "&dataset=" + source["dataset_id"]}).encode(), timeout=180, allow_failure=True)
    results["browser"] = json.loads(browser_result)
    if results["browser"]["status"] != "PASS":
        stage = results["browser"].get("stage", "unknown")
        raise RuntimeError("TEST_ONLY browser check failed at stage: " + stage)
    # Quiesce only this isolated stack so every application-table fingerprint is stable.
    command(COMPOSE + ["stop", "web", "api", "worker"], timeout=120)
    # Backup bytes remain private and are never included in the JSON report.
    backup = command(COMPOSE + ["exec", "-T", "db", "pg_dump", "-U", "postgres", "-d", "pantau", "-Fc"])
    (EVIDENCE / "test-only-runtime.dump").write_bytes(backup)
    recovery_database = "pantau_recovery_testonly_" + suffix
    command(COMPOSE + ["exec", "-T", "db", "createdb", "-U", "postgres", recovery_database])
    command(COMPOSE + ["exec", "-T", "db", "pg_restore", "-U", "postgres", "-d", recovery_database, "--exit-on-error"], data=backup)
    tables_sql = "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
    tables = command(COMPOSE + ["exec", "-T", "db", "psql", "-U", "postgres", "-d", "pantau", "-Atc", tables_sql]).decode().splitlines()
    import re
    assert tables and all(re.fullmatch(r"[a-z_]+", table) for table in tables)
    digest_sql = " UNION ALL ".join("SELECT '" + table + "',count(*),md5(coalesce(string_agg(md5(row_to_json(t)::text),'' ORDER BY md5(row_to_json(t)::text)),'')) FROM " + table + " t" for table in tables)
    original = command(COMPOSE + ["exec", "-T", "db", "psql", "-U", "postgres", "-d", "pantau", "-Atc", digest_sql])
    restored = command(COMPOSE + ["exec", "-T", "db", "psql", "-U", "postgres", "-d", recovery_database, "-Atc", digest_sql])
    assert original == restored
    command(COMPOSE + ["up", "-d", "--no-build"], timeout=300)
    deadline = time.monotonic() + 120
    while True:
        status = [json.loads(line) for line in command(COMPOSE + ["ps", "--format", "json"]).decode().splitlines() if line.strip()]
        if {"db", "api", "worker"} <= {row["Service"] for row in status if row.get("Health") == "healthy"}:
            break
        assert time.monotonic() < deadline, "Services did not recover after backup verification."
        time.sleep(2)
    results.update({"status": "PASS", "scope": "TEST_ONLY production-mode Compose; not public deployment",
                    "project": PROJECT, "backup_restore_all_table_digests": True, "verified_table_count": len(tables),
                    "backup_bytes": len(backup), "backup_sha256": hashlib.sha256(backup).hexdigest(),
                    "workspace_created": workspace, "live_external_integrations": "NOT_TESTED"})
    (ROOT.parent / "docs/phase-v2/production-runtime-verification.json").write_text(json.dumps(results, indent=2), encoding="utf8")
    print("TEST_ONLY HTTPS/auth/runtime and backup/restore checks PASS. No public deployment.")


if __name__ == "__main__":
    main()
