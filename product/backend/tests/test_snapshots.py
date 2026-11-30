from uuid import uuid4

from sqlalchemy import text
from test_provenance import imports as import_fixture
from test_provenance import ingest, manual

from pantau.worker import run_once

imports = import_fixture


def test_pinned_snapshot_independent_blocks_and_idempotency(imports):
    c = imports
    initial = ingest(c)
    payload = {
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
        "timezone": "Asia/Jakarta",
        "block_types": ["overview", "trend"],
    }
    key = "TEST_ONLY_snapshot_" + uuid4().hex
    client = c["clients"]["owner"]
    url = f"/v1/projects/{c['p']}/snapshots"
    first = client.post(url, json=payload, headers={"Idempotency-Key": key})
    assert first.status_code == 202, first.text
    sid = first.json()["snapshot_id"]
    assert client.post(url, json=payload, headers={"Idempotency-Key": key}).json()["snapshot_id"] == sid
    assert (
        client.post(
            url, json={**payload, "keyword": "different"}, headers={"Idempotency-Key": key}
        ).status_code
        == 409
    )
    assert manual(c, initial["items"][0]).status_code == 201
    assert run_once(c["worker"], c["settings"])
    partial = client.get(f"/v1/snapshots/{sid}")
    assert partial.status_code == 200, partial.text
    assert partial.json()["build_status"] == "building"
    assert run_once(c["worker"], c["settings"])
    result = client.get(f"/v1/snapshots/{sid}").json()
    assert result["build_status"] == "complete"
    assert result["dataset_revision_id"] == initial["dataset_revision"]["id"]
    assert {b["status"] for b in result["blocks"]} == {"ready"}
    assert c["clients"]["outsider"].get(f"/v1/snapshots/{sid}").status_code == 404
    assert (
        c["clients"]["viewer"]
        .post(url, json=payload, headers={"Idempotency-Key": "TEST_ONLY_viewer"})
        .status_code
        == 403
    )
    with c["admin"].connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM snapshot_mentions WHERE snapshot_id=:s"), {"s": sid}
            ).scalar_one()
            == 1
        )


def test_valid_empty_and_range_validation(imports):
    c = imports
    ingest(c)
    client = c["clients"]["owner"]
    url = f"/v1/projects/{c['p']}/snapshots"
    payload = {
        "start_date": "2026-01-02",
        "end_date": "2026-01-02",
        "timezone": "Asia/Jakarta",
        "block_types": ["overview"],
    }
    result = client.post(url, json=payload, headers={"Idempotency-Key": "TEST_ONLY_empty_123"})
    assert result.status_code == 202, result.text
    assert run_once(c["worker"], c["settings"])
    block = client.get(f"/v1/snapshots/{result.json()['snapshot_id']}/blocks/overview")
    assert block.status_code == 200 and block.json()["status"] == "empty"
    invalid = client.post(
        url, json={**payload, "end_date": "2025-01-01"}, headers={"Idempotency-Key": "TEST_ONLY_invalid"}
    )
    assert invalid.status_code == 422


def test_lease_fencing_retry_lineage_and_job_access(imports):
    import pytest

    from pantau.snapshot_worker import process_snapshot
    from pantau.worker import LostLease, claim, retry_or_fail

    c = imports
    ingest(c)
    client = c["clients"]["owner"]
    url = f"/v1/projects/{c['p']}/snapshots"
    payload = {
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
        "timezone": "Asia/Jakarta",
        "block_types": ["overview"],
    }
    result = client.post(url, json=payload, headers={"Idempotency-Key": "TEST_ONLY_fencing"})
    assert result.status_code == 202, result.text
    sid = result.json()["snapshot_id"]
    job = claim(c["worker"], c["settings"])
    assert client.get("/v1/jobs/" + str(job["id"])).json()["snapshot_id"] == sid
    with c["worker"].begin() as conn:
        retry_or_fail(conn, job, "TRANSIENT_DATABASE_ERROR", True)
    with pytest.raises(LostLease):
        process_snapshot(c["worker"], job, c["settings"])
    with c["admin"].begin() as conn:
        conn.execute(
            text("UPDATE jobs SET available_at=now()-interval '1 second' WHERE id=:id"), {"id": job["id"]}
        )
    next_job = claim(c["worker"], c["settings"])
    assert next_job["lease_token"] != job["lease_token"]
    with c["worker"].begin() as conn:
        retry_or_fail(conn, next_job, "TRANSIENT_DATABASE_ERROR", False)
    old = client.get(f"/v1/snapshots/{sid}").json()
    assert old["build_status"] == "failed"
    replacement = client.post(
        url, json={**payload, "supersedes_id": sid}, headers={"Idempotency-Key": "TEST_ONLY_replacement"}
    )
    assert replacement.status_code == 202, replacement.text
    detail = client.get("/v1/snapshots/" + replacement.json()["snapshot_id"]).json()
    assert detail["supersedes_id"] == sid and detail["dataset_revision_id"] == old["dataset_revision_id"]
    assert client.get(f"/v1/snapshots/{sid}").json()["build_status"] == "failed"


def test_canonical_identity_timezone_and_filter_semantics():
    import pytest

    from pantau.errors import ApiError
    from pantau.snapshots import SnapshotInput, canonicalize

    project = {"workspace_id": uuid4(), "id": uuid4(), "timezone": "Asia/Jakarta"}
    revision = {"id": uuid4()}
    one, two = uuid4(), uuid4()
    base = {
        "start_date": "2026-01-01",
        "end_date": "2026-01-01",
        "timezone": "Asia/Jakarta",
        "block_types": ["trend", "overview"],
    }
    a = SnapshotInput(**base, brand_ids=[one, two, one])
    b = SnapshotInput(**{**base, "block_types": ["overview", "trend"]}, brand_ids=[two, one])
    x, h, start, end = canonicalize(a, project, revision)
    assert h == canonicalize(b, project, revision)[1]
    assert start.isoformat() == "2025-12-31T17:00:00+00:00" and end.isoformat() == "2026-01-01T17:00:00+00:00"
    assert (
        canonicalize(SnapshotInput(**base, brand_ids=[]), project, revision)[1]
        != canonicalize(SnapshotInput(**base), project, revision)[1]
    )
    assert canonicalize(b, {**project, "workspace_id": uuid4()}, revision)[1] != h
    assert canonicalize(b, project, {"id": uuid4()})[1] != h
    with pytest.raises(ApiError):
        canonicalize(SnapshotInput(**{**base, "timezone": "Europe/London"}), project, revision)
    assert x["brand_ids"] == sorted([str(one), str(two)])


def test_concurrent_blocks_and_terminal_immutability(imports):
    from concurrent.futures import ThreadPoolExecutor

    import pytest
    from sqlalchemy.exc import DBAPIError

    c = imports
    ingest(c)
    payload = {
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
        "timezone": "Asia/Jakarta",
        "block_types": ["overview", "trend", "sources", "sentiment"],
    }
    result = c["clients"]["owner"].post(
        f"/v1/projects/{c['p']}/snapshots", json=payload, headers={"Idempotency-Key": "TEST_ONLY_parallel"}
    )
    assert result.status_code == 202, result.text
    sid = result.json()["snapshot_id"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert all(pool.map(lambda _: run_once(c["worker"], c["settings"]), range(4)))
    assert c["clients"]["owner"].get(f"/v1/snapshots/{sid}").json()["build_status"] == "complete"
    with pytest.raises(DBAPIError), c["admin"].begin() as conn:
        conn.execute(
            text("UPDATE snapshot_blocks SET status='empty',data='{}'::jsonb WHERE snapshot_id=:s"),
            {"s": sid},
        )
    with pytest.raises(DBAPIError), c["admin"].begin() as conn:
        conn.execute(text("UPDATE query_snapshots SET build_status='failed' WHERE id=:s"), {"s": sid})


def test_deadline_partial_failure_retry_and_old_snapshot_immutable(imports):
    from pantau.worker import claim

    c = imports
    ingest(c)
    client = c["clients"]["owner"]
    url = f"/v1/projects/{c['p']}/snapshots"
    payload = {
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
        "timezone": "Asia/Jakarta",
        "block_types": ["overview", "trend"],
    }
    created = client.post(url, json=payload, headers={"Idempotency-Key": "TEST_ONLY_deadline"})
    assert created.status_code == 202
    sid = created.json()["snapshot_id"]
    with c["admin"].begin() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar_one() == "pantau_test"
        conn.execute(text("ALTER TABLE snapshot_blocks DISABLE TRIGGER immutable_terminal_block"))
        conn.execute(
            text(
                "UPDATE snapshot_blocks SET deadline=now()-interval '1 second' "
                "WHERE snapshot_id=:s AND block_type='trend'"
            ),
            {"s": sid},
        )
        conn.execute(text("ALTER TABLE snapshot_blocks ENABLE TRIGGER immutable_terminal_block"))
    assert run_once(c["worker"], c["settings"])
    detail = client.get(f"/v1/snapshots/{sid}").json()
    assert detail["build_status"] == "complete" and detail["partial_failure"] is True
    failed = next(b for b in detail["blocks"] if b["block_type"] == "trend")
    assert failed["status"] == "error" and failed["error_code"] == "DEADLINE_EXCEEDED" and failed["retryable"]
    assert claim(c["worker"], c["settings"]) is None
    retried = client.post(
        url, json={**payload, "supersedes_id": sid}, headers={"Idempotency-Key": "TEST_ONLY_retry_deadline"}
    )
    assert retried.status_code == 202, retried.text
    assert client.get(f"/v1/snapshots/{sid}").json()["blocks"] == detail["blocks"]


def test_snapshot_worker_subprocess_restart_and_fencing(imports):
    import os
    import subprocess
    import sys

    import pytest

    from pantau.snapshot_worker import process_snapshot
    from pantau.worker import LostLease

    c = imports
    ingest(c)
    payload = {
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
        "timezone": "Asia/Jakarta",
        "block_types": ["overview"],
    }
    result = c["clients"]["owner"].post(
        f"/v1/projects/{c['p']}/snapshots",
        json=payload,
        headers={"Idempotency-Key": "TEST_ONLY_worker_restart"},
    )
    assert result.status_code == 202
    sid = result.json()["snapshot_id"]
    script = """
import os,sys
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
from pantau.settings import PRODUCT,Settings
from pantau.database import make_engine
from pantau.worker import claim,run_once
v=dotenv_values(PRODUCT/'.env');u=make_url(v['TEST_WORKER_DATABASE_URL'])
assert (u.host,u.port,u.database)==('127.0.0.1',55432,'pantau_test')
e=make_engine(u);s=Settings(app_env='test',database_url=v['TEST_DATABASE_URL'],session_secret='TEST_ONLY_'+('x'*40))
if sys.argv[1]=='claim':
 assert claim(e,s)
 os._exit(0)
run_once(e,s)
e.dispose()
"""

    def child(mode):
        result = subprocess.run(
            [sys.executable, "-c", script, mode],
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        assert result.returncode == 0, "TEST_ONLY child failed; stderr withheld"

    child("claim")
    with c["admin"].begin() as conn:
        job = dict(
            conn.execute(text("SELECT * FROM jobs WHERE id=:j"), {"j": result.json()["job_ids"][0]})
            .mappings()
            .one()
        )
        assert job["status"] == "running"
        conn.execute(
            text("UPDATE jobs SET lease_until=now()-interval '1 second' WHERE id=:j"), {"j": job["id"]}
        )
    child("recover")
    with c["admin"].begin() as conn:
        assert (
            conn.execute(text("SELECT status FROM jobs WHERE id=:j"), {"j": job["id"]}).scalar_one()
            == "retrying"
        )
        conn.execute(
            text("UPDATE jobs SET available_at=now()-interval '1 second' WHERE id=:j"), {"j": job["id"]}
        )
    with pytest.raises(LostLease):
        process_snapshot(c["worker"], job, c["settings"])
    child("publish")
    child("again")
    final = c["clients"]["owner"].get(f"/v1/snapshots/{sid}").json()
    assert final["build_status"] == "complete" and final["blocks"][0]["status"] == "ready"
    with c["admin"].connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM snapshot_blocks WHERE snapshot_id=:s"), {"s": sid}
            ).scalar_one()
            == 1
        )


def test_snapshot_transient_retries_are_bounded_and_error_visible(imports):
    from pantau.worker import claim, retry_or_fail

    c = imports
    ingest(c)
    payload = {
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
        "timezone": "Asia/Jakarta",
        "block_types": ["overview"],
    }
    response = c["clients"]["owner"].post(
        f"/v1/projects/{c['p']}/snapshots",
        json=payload,
        headers={"Idempotency-Key": "TEST_ONLY_bounded_failure"},
    )
    assert response.status_code == 202
    sid = response.json()["snapshot_id"]
    for attempt in range(1, 5):
        job = claim(c["worker"], c["settings"])
        assert job["attempts"] == attempt
        with c["worker"].begin() as conn:
            retry_or_fail(conn, job, "TRANSIENT_DATABASE_ERROR", True)
        with c["admin"].begin() as conn:
            conn.execute(
                text("UPDATE jobs SET available_at=now()-interval '1 second' WHERE id=:j"), {"j": job["id"]}
            )
    block = c["clients"]["owner"].get(f"/v1/snapshots/{sid}/blocks/overview").json()
    assert (
        block["status"] == "error"
        and block["error_code"] == "TRANSIENT_DATABASE_ERROR"
        and block["retryable"]
    )
    assert c["clients"]["owner"].get(f"/v1/snapshots/{sid}").json()["build_status"] == "failed"
    assert claim(c["worker"], c["settings"]) is None


def test_snapshot_filter_scope_and_source_coverage(imports):
    c = imports
    ingest(c)
    client = c["clients"]["owner"]
    url = f"/v1/projects/{c['p']}/snapshots"
    base = {
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
        "timezone": "Asia/Jakarta",
        "block_types": ["overview"],
    }
    wrong = client.post(
        url,
        json={**base, "source_ids": [str(uuid4())]},
        headers={"Idempotency-Key": "TEST_ONLY_wrong_source"},
    )
    assert wrong.status_code == 404
    no_source = client.post(
        url, json={**base, "source_ids": []}, headers={"Idempotency-Key": "TEST_ONLY_empty_source"}
    )
    assert no_source.status_code == 202
    assert run_once(c["worker"], c["settings"])
    block = client.get(f"/v1/snapshots/{no_source.json()['snapshot_id']}/blocks/overview").json()
    assert block["status"] == "empty" and block["data"]["count"] == 0
