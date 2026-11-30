"""TEST_ONLY: isolated PostgreSQL CSV imports, crash/retry/fencing and permissions."""

import csv
import io
import os
import subprocess
import sys
from uuid import UUID, uuid4

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from pantau.csv_validation import parse_csv
from pantau.database import make_engine, set_context
from pantau.errors import ApiError
from pantau.settings import PRODUCT, Settings
from pantau.worker import LostLease, TransientImportError, claim, process, run_once


def csv_bytes(rows=None, columns=None):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(columns or ["external_id", "text", "published_at", "sentiment", "canonical_url"])
    writer.writerows(
        rows
        if rows is not None
        else [["TEST_ONLY_id", "TEST_ONLY teks", "2026-01-01T07:00:00+07:00", "positive", ""]]
    )
    return stream.getvalue().encode()


@pytest.fixture
def imports(context, workspace):
    app, clients, identities, admin, runtime = context
    p = (
        clients["owner"]
        .post("/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY Import"})
        .json()["id"]
    )
    source = clients["owner"].post(
        f"/v1/projects/{p}/sources", json={"name": "TEST_ONLY CSV", "provider": "TEST_ONLY owner"}
    )
    assert source.status_code == 201
    values = dotenv_values(PRODUCT / ".env")
    url = make_url(values["TEST_WORKER_DATABASE_URL"])
    assert url.host == "127.0.0.1" and url.port == 55432 and url.database == "pantau_test"
    worker = make_engine(url)
    settings = Settings(
        app_env="test",
        database_url=values["TEST_DATABASE_URL"],
        session_secret="TEST_ONLY_SECRET_" + "x" * 40,
        worker_lease_seconds=10,
    )
    yield {
        "app": app,
        "clients": clients,
        "identities": identities,
        "admin": admin,
        "runtime": runtime,
        "worker": worker,
        "settings": settings,
        "p": p,
        "s": source.json()["id"],
        "w": workspace,
    }
    worker.dispose()


def upload(c, data=None, key=None, preview=False, role="owner", **fields):
    return c["clients"][role].post(
        f"/v1/projects/{c['p']}/imports" + ("/preview" if preview else ""),
        files={"file": ("../../TEST_ONLY.csv", csv_bytes() if data is None else data, "text/csv")},
        data={"source_id": c["s"], "schema_version": "1", **fields},
        headers={"Idempotency-Key": key or "TEST_ONLY_" + uuid4().hex},
    )


def counts(c):
    with c["admin"].connect() as conn:
        return {
            table: conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
            for table in ["mentions", "mention_versions", "import_publications", "import_payloads"]
        }


@pytest.mark.parametrize(
    "data,code",
    [
        (b"text,published_at\na,b\n", "MISSING_COLUMNS"),
        (b"text;text;external_id\n", "INVALID_COLUMNS"),
        (b"text,published_at,external_id,external_id\n", "INVALID_COLUMNS"),
        (b"text,published_at,external_id\n\xff", "INVALID_ENCODING"),
        (b"text,published_at,external_id\n\x00", "INVALID_CSV"),
        (b'text,published_at,external_id\n"unterminated', "MALFORMED_CSV"),
    ],
)
def test_structural_validation(data, code):
    with pytest.raises(ApiError) as exc:
        parse_csv(data, None)
    assert exc.value.code == code


@pytest.mark.parametrize(
    "row,code",
    [
        (["TEST_ONLY", "", "2026-01-01T00:00:00Z", "", ""], "TEXT_REQUIRED"),
        (["", "TEST_ONLY", "2026-01-01T00:00:00Z", "", ""], "IDENTITY_REQUIRED"),
        (["TEST_ONLY", "TEST_ONLY", "yesterday", "", ""], "INVALID_TIMESTAMP"),
        (["TEST_ONLY", "TEST_ONLY", "2026-01-01T00:00:00", "", ""], "TIMEZONE_REQUIRED"),
        (["TEST_ONLY", "TEST_ONLY", "2026-01-01T00:00:00Z", "happy", ""], "INVALID_SENTIMENT"),
        (["TEST_ONLY", "TEST_ONLY", "2026-01-01T00:00:00Z", "", "javascript:alert(1)"], "UNSAFE_URL"),
        (["TEST_ONLY", "TEST_ONLY", "2026-01-01T00:00:00Z", "", "http://127.0.0.1/x"], "UNSAFE_URL"),
        (
            ["TEST_ONLY", "TEST_ONLY", "2026-01-01T00:00:00Z", "", "https://user:pass@example.org"],
            "UNSAFE_URL",
        ),
        (["TEST_ONLY", "TEST_ONLY"], "ROW_WIDTH"),
    ],
)
def test_row_issues(row, code):
    parsed = parse_csv(csv_bytes([row]), None)
    assert not parsed.rows
    assert parsed.issues[0]["code"] == code
    assert "TEST_ONLY" not in parsed.issues[0]["message"]


def test_timezone_dst_and_formula_are_not_executed():
    data = csv_bytes([["TEST_ONLY", '=HYPERLINK("javascript:alert(1)")', "2026-01-01T07:00:00", "", ""]])
    parsed = parse_csv(data, "Asia/Jakarta")
    assert parsed.rows[0]["published_at"] == "2026-01-01T00:00:00+00:00"
    assert parsed.rows[0]["text"].startswith("=HYPERLINK")
    for value in ["2026-11-01T01:30:00", "2026-03-08T02:30:00"]:
        parsed = parse_csv(csv_bytes([["TEST_ONLY", "TEST_ONLY", value, "", ""]]), "America/New_York")
        assert parsed.issues[0]["code"] == "AMBIGUOUS_TIMESTAMP"


def test_preview_does_not_publish_and_success_cleans_payload(imports):
    c = imports
    result = upload(c, preview=True)
    assert result.status_code == 200, result.text
    assert result.json()["valid_count"] == 1
    assert counts(c) == {"mentions": 0, "mention_versions": 0, "import_publications": 0, "import_payloads": 0}
    result = upload(c)
    assert result.status_code == 202
    job = claim(c["worker"], c["settings"])
    process(c["worker"], job, c["settings"])
    assert counts(c) == {"mentions": 1, "mention_versions": 1, "import_publications": 1, "import_payloads": 0}
    status = c["clients"]["viewer"].get("/v1/jobs/" + result.json()["job_id"]).json()
    assert status["status"] == "succeeded" and status["accepted_count"] == 1
    with c["admin"].connect() as conn:
        assert (
            conn.execute(text("SELECT (published_at AT TIME ZONE 'UTC')::text FROM mention_versions"))
            .scalar_one()
            .startswith("2026-01-01 00:00")
        )


def test_202_is_sent_only_after_job_and_input_transaction_commits(imports):
    c = imports
    observed = []
    path = f"/v1/projects/{c['p']}/imports"

    async def wire(scope, receive, send):
        async def inspect(message):
            if (
                scope.get("path") == path
                and message["type"] == "http.response.start"
                and message["status"] == 202
            ):
                with c["admin"].connect() as conn:
                    observed.append(conn.execute(text("SELECT count(*) FROM jobs")).scalar_one())
            await send(message)

        await c["app"](scope, receive, inspect)

    with TestClient(
        wire, headers={"Origin": "http://127.0.0.1:5173"}, cookies=c["clients"]["owner"].cookies
    ) as client:
        result = client.post(
            path,
            files={"file": ("TEST_ONLY.csv", csv_bytes(), "text/csv")},
            data={"source_id": c["s"], "schema_version": "1"},
            headers={"Idempotency-Key": "TEST_ONLY_wire_commit"},
        )
    assert result.status_code == 202
    assert observed == [1]


def test_idempotency_versions_duplicates_and_source_scope(imports):
    c = imports
    first = upload(c, key="TEST_ONLY_replay")
    assert first.status_code == 202
    assert upload(c, key="TEST_ONLY_replay").json() == first.json()
    changed = csv_bytes([["TEST_ONLY_id", "TEST_ONLY revised", "2026-01-01T07:00:00+07:00", "negative", ""]])
    assert upload(c, changed, key="TEST_ONLY_replay").status_code == 409
    assert run_once(c["worker"], c["settings"])
    upload(c)
    run_once(c["worker"], c["settings"])
    assert counts(c)["mentions"] == 1 and counts(c)["mention_versions"] == 1
    upload(c, changed)
    run_once(c["worker"], c["settings"])
    assert counts(c)["mentions"] == 1 and counts(c)["mention_versions"] == 2
    source = c["clients"]["owner"].post(
        f"/v1/projects/{c['p']}/sources", json={"name": "TEST_ONLY second", "provider": "TEST_ONLY"}
    )
    assert source.status_code == 201
    upload(c, source_id=source.json()["id"])
    run_once(c["worker"], c["settings"])
    assert counts(c)["mentions"] == 2
    with pytest.raises(DBAPIError), c["admin"].begin() as conn:
        conn.execute(text("UPDATE mention_versions SET text='TEST_ONLY change'"))


def test_partial_and_zero_accepted_counts_issues(imports):
    c = imports
    rows = [["TEST_ONLY_id", "TEST_ONLY", "2026-01-01T00:00:00Z", "", ""]] * 2
    rows += [["TEST_ONLY_bad", "", "bad", "", ""]]
    result = upload(c, csv_bytes(rows))
    run_once(c["worker"], c["settings"])
    status = c["clients"]["owner"].get("/v1/jobs/" + result.json()["job_id"]).json()
    assert (status["accepted_count"], status["duplicate_count"], status["rejected_count"]) == (1, 1, 1)
    issues = (
        c["clients"]["viewer"].get(f"/v1/projects/{c['p']}/imports/{result.json()['batch_id']}/issues").json()
    )
    assert len(issues) == 2 and issues[0]["row_number"] == 3
    result = upload(c, csv_bytes([rows[-1]]))
    run_once(c["worker"], c["settings"])
    status = c["clients"]["owner"].get("/v1/jobs/" + result.json()["job_id"]).json()
    assert status["status"] == "failed" and status["error_code"] == "NO_ACCEPTED_ROWS"
    assert counts(c)["import_publications"] == 1


def test_limits_timezone_and_invalid_schema(imports):
    c = imports
    assert upload(c, b"text\n", preview=True).status_code == 422
    assert upload(c, schema_version="99").status_code == 422
    data = csv_bytes([["TEST_ONLY", "TEST_ONLY", "2026-01-01T07:00:00", "", ""]])
    assert upload(c, data, preview=True).json()["requires_timezone"]
    assert upload(c, data).status_code == 422
    assert upload(c, data, import_timezone="Asia/Jakarta").status_code == 202
    c["app"].state.settings.import_max_bytes = 1024
    assert upload(c, b"x" * 1025).status_code == 413
    assert upload(c, b"x" * (10 * 1024 * 1024 + 65537)).status_code == 413
    c["app"].state.settings.import_max_rows = 1
    assert (
        upload(c, csv_bytes([["TEST_ONLY", "TEST_ONLY", "2026-01-01T00:00:00Z", "", ""]] * 2)).status_code
        == 422
    )


def test_import_permissions_isolation_and_runtime_no_publish(imports):
    c = imports
    assert upload(c, role="viewer").status_code == 403
    assert upload(c, role="outsider").status_code == 404
    assert upload(c, role="analyst").status_code == 202
    result = upload(c)
    job_id, batch_id = result.json()["job_id"], result.json()["batch_id"]
    for path in [
        f"/v1/jobs/{job_id}",
        f"/v1/projects/{c['p']}/imports",
        f"/v1/projects/{c['p']}/imports/{batch_id}/issues",
    ]:
        assert c["clients"]["outsider"].get(path).status_code == 404
        assert c["clients"]["viewer"].get(path).status_code == 200
    assert upload(c, source_id=str(uuid4())).status_code == 404
    with c["runtime"].begin() as conn:
        set_context(conn, UUID(c["identities"]["outsider"]["subject"]))
        for table in [
            "jobs",
            "import_batches",
            "row_issues",
            "mentions",
            "mention_versions",
            "source_connections",
            "import_publications",
        ]:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
    with pytest.raises(DBAPIError), c["runtime"].begin() as conn:
        conn.execute(text("UPDATE jobs SET status='succeeded'"))
    c["clients"]["owner"].delete("/v1/session")
    assert upload(c).status_code == 401


def test_worker_credential_is_rejected_as_api_runtime(imports):
    c = imports
    c["app"].state.engine = c["worker"]
    try:
        response = c["clients"]["owner"].get("/v1/workspaces")
        assert response.status_code == 503
        assert response.json()["code"] == "UNSAFE_DATABASE_ROLE"
    finally:
        c["app"].state.engine = c["runtime"]


def make_available(c):
    with c["admin"].begin() as conn:
        conn.execute(text("UPDATE jobs SET available_at=now()-interval '1 second' WHERE status='retrying'"))


def test_transient_retry_bounded_and_no_duplicate_publication(imports):
    c = imports
    upload(c)

    def transient(*_):
        raise TransientImportError("TEST_ONLY unlogged error")

    for attempt in range(4):
        run_once(c["worker"], c["settings"], transient)
        make_available(c)
    with c["admin"].connect() as conn:
        row = conn.execute(text("SELECT status,attempts,error_code FROM jobs")).one()
        assert tuple(row) == ("failed", 4, "TRANSIENT_DATABASE_ERROR")
    assert counts(c)["mentions"] == 0
    upload(c)
    run_once(c["worker"], c["settings"], transient)
    make_available(c)
    run_once(c["worker"], c["settings"])
    assert counts(c)["mentions"] == 1
    assert not run_once(c["worker"], c["settings"])
    assert counts(c)["import_publications"] == 1


def test_failure_before_publication_rolls_back_mentions_then_retries_once(imports):
    c = imports
    upload(c)

    def interrupt(conn, cursor, statement, parameters, context, executemany):
        if "INSERT INTO import_publications" in statement:
            raise TransientImportError("TEST_ONLY before commit")

    event.listen(c["worker"], "before_cursor_execute", interrupt)
    try:
        run_once(c["worker"], c["settings"])
    finally:
        event.remove(c["worker"], "before_cursor_execute", interrupt)
    assert counts(c)["mentions"] == counts(c)["mention_versions"] == counts(c)["import_publications"] == 0
    make_available(c)
    run_once(c["worker"], c["settings"])
    assert counts(c)["mentions"] == counts(c)["import_publications"] == 1


def test_permission_revocation_before_processing_and_owner_only_sources(imports):
    c = imports
    response = c["clients"]["analyst"].post(
        f"/v1/projects/{c['p']}/sources", json={"name": "TEST_ONLY forbidden", "provider": "TEST_ONLY"}
    )
    assert response.status_code == 403
    queued = upload(c, role="analyst").json()
    actor = c["identities"]["analyst"]["subject"]
    response = c["clients"]["owner"].put(f"/v1/workspaces/{c['w']}/members/{actor}", json={"role": "viewer"})
    assert response.status_code == 200
    run_once(c["worker"], c["settings"])
    status = c["clients"]["owner"].get("/v1/jobs/" + queued["job_id"]).json()
    assert status["status"] == "failed" and status["error_code"] == "PERMISSION_REVOKED"
    assert counts(c)["mentions"] == 0 and counts(c)["import_payloads"] == 1


def test_lease_expiring_during_publication_rolls_back_all_writes(imports):
    c = imports
    upload(c)
    job = claim(c["worker"], c["settings"])

    def expire(conn, cursor, statement, parameters, context, executemany):
        if "UPDATE jobs SET status=" in statement and "progress=100" in statement:
            conn.exec_driver_sql("UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second'")

    event.listen(c["worker"], "before_cursor_execute", expire)
    try:
        with pytest.raises(LostLease):
            process(c["worker"], job, c["settings"])
    finally:
        event.remove(c["worker"], "before_cursor_execute", expire)
    assert counts(c)["mentions"] == counts(c)["import_publications"] == 0


def test_restart_expired_lease_fences_old_worker_and_ttl_cleanup(imports):
    c = imports
    upload(c)
    old = claim(c["worker"], c["settings"])
    with c["admin"].begin() as conn:
        conn.execute(text("UPDATE jobs SET lease_until=now()-interval '1 second'"))
    assert claim(c["worker"], c["settings"]) is None
    make_available(c)
    new = claim(c["worker"], c["settings"])
    assert old["lease_token"] != new["lease_token"] and new["attempts"] == 2
    with pytest.raises(LostLease):
        process(c["worker"], old, c["settings"])
    assert counts(c)["mentions"] == 0
    process(c["worker"], new, c["settings"])
    assert counts(c)["import_publications"] == 1
    upload(c)
    with c["admin"].begin() as conn:
        conn.execute(text("UPDATE import_payloads SET expires_at=now()-interval '1 second'"))
    assert claim(c["worker"], c["settings"]) is None
    assert counts(c)["import_payloads"] == 0
    with c["admin"].connect() as conn:
        assert (
            conn.execute(text("SELECT count(*) FROM jobs WHERE error_code='UPLOAD_EXPIRED'")).scalar_one()
            == 1
        )


def test_durable_input_survives_worker_process_exit_and_new_process_recovers(imports):
    c = imports
    upload(c)
    script = """
import os,sys
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
from pantau.settings import PRODUCT,Settings
from pantau.database import make_engine
from pantau.worker import claim,run_once
values=dotenv_values(PRODUCT/'.env')
url=make_url(values['TEST_WORKER_DATABASE_URL'])
assert url.host=='127.0.0.1' and url.port==55432 and url.database=='pantau_test'
settings=Settings(app_env='test',database_url=values['TEST_DATABASE_URL'],session_secret='TEST_ONLY_'+('x'*40))
engine=make_engine(url)
if sys.argv[1]=='claim':
    assert claim(engine,settings)
    os._exit(0)
run_once(engine,settings)
engine.dispose()
"""

    def child(mode):
        result = subprocess.run(
            [sys.executable, "-c", script, mode],
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        assert result.returncode == 0, "Worker TEST_ONLY subprocess gagal; raw stderr tidak dicetak."

    child("claim")
    assert counts(c)["mentions"] == 0 and counts(c)["import_payloads"] == 1
    with c["admin"].begin() as conn:
        conn.execute(text("UPDATE jobs SET lease_until=now()-interval '1 second' WHERE status='running'"))
    child("recover")
    make_available(c)
    child("publish")
    child("again")
    assert counts(c)["mentions"] == counts(c)["mention_versions"] == counts(c)["import_publications"] == 1
    assert counts(c)["import_payloads"] == 0
