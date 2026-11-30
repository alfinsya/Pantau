"""TEST_ONLY M08 draft; creates and removes proposed schema only in guarded test DB."""

from uuid import uuid4

import pytest
from sqlalchemy import text
from test_provenance import imports as import_fixture
from test_provenance import ingest

from pantau.worker import run_once

imports = import_fixture


@pytest.fixture
def report_schema(imports):
    c = imports
    with c["admin"].connect() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar_one() == "pantau_test"
        assert (
            conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == "0012_scheduled_insights"
        )
    for client in c["clients"].values():
        for method in ("post", "put"):
            original = getattr(client, method)

            def with_key(url, _original=original, **kwargs):
                if "/reports" in str(url):
                    headers = dict(kwargs.pop("headers", {}))
                    headers.setdefault("Idempotency-Key", "TEST_ONLY_" + uuid4().hex)
                    kwargs["headers"] = headers
                return _original(url, **kwargs)

            setattr(client, method, with_key)
    yield c


def test_report_create_reopen_history_conflict_and_isolation(report_schema):
    c = report_schema
    ingest(c)
    client = c["clients"]["owner"]
    snapshot = client.post(
        f"/v1/projects/{c['p']}/snapshots",
        headers={"Idempotency-Key": "TEST_ONLY_report_snapshot"},
        json={
            "start_date": "2026-01-01",
            "end_date": "2026-01-02",
            "timezone": "Asia/Jakarta",
            "block_types": ["overview"],
        },
    )
    assert snapshot.status_code == 202
    sid = snapshot.json()["snapshot_id"]
    assert run_once(c["worker"], c["settings"])
    url = f"/v1/projects/{c['p']}/reports"
    created = client.post(url, json={"title": "TEST_ONLY laporan", "snapshot_id": sid, "blocks": []})
    assert created.status_code == 201, created.text
    report = created.json()
    rid = report["id"]
    replay_key = {"Idempotency-Key": "TEST_ONLY_replay_report"}
    replay_body = {"title": "TEST_ONLY replay", "snapshot_id": sid, "blocks": []}
    first = client.post(url, json=replay_body, headers=replay_key)
    assert first.status_code == 201
    assert client.post(url, json=replay_body, headers=replay_key).json()["id"] == first.json()["id"]
    assert (
        client.post(url, json={**replay_body, "title": "TEST_ONLY changed"}, headers=replay_key).status_code
        == 409
    )
    assert client.post(url, json={**replay_body, "blocks": ["overview", "overview"]}).status_code == 422
    other_project = client.post(
        "/v1/projects", json={"workspace_id": c["w"], "name": "TEST_ONLY other"}
    ).json()["id"]
    assert client.post(f"/v1/projects/{other_project}/reports", json=replay_body).status_code == 404
    assert report["revision"] == 1 and report["blocks"] == []
    update_key = {"Idempotency-Key": "TEST_ONLY_update_replay"}
    update_body = {
        "title": "TEST_ONLY revisi",
        "snapshot_id": sid,
        "blocks": ["overview", "mentions"],
        "expected_revision": 1,
    }
    updated = client.put(
        f"/v1/reports/{rid}",
        json=update_body,
        headers=update_key,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["revision"] == 2
    assert client.put(f"/v1/reports/{rid}", json=update_body, headers=update_key).json()["revision"] == 2
    assert (
        client.put(f"/v1/reports/{rid}", json={**update_body, "expected_revision": True}).status_code == 422
    )
    assert (
        client.put(f"/v1/reports/{rid}", json={**update_body, "blocks": []}, headers=update_key).status_code
        == 409
    )
    assert rid in [r["id"] for r in client.get(f"/v1/projects/{c['p']}/reports").json()]
    assert [x["revision"] for x in client.get(f"/v1/reports/{rid}/revisions").json()] == [2, 1]
    assert client.get(f"/v1/reports/{rid}", params={"revision": 1}).json()["blocks"] == []
    assert (
        client.put(
            f"/v1/reports/{rid}",
            json={"title": "TEST_ONLY stale", "snapshot_id": sid, "blocks": [], "expected_revision": 1},
        ).status_code
        == 409
    )
    assert c["clients"]["outsider"].get(f"/v1/reports/{rid}").status_code == 404
    assert c["clients"]["outsider"].get(f"/v1/projects/{c['p']}/reports").status_code == 404
    assert c["clients"]["viewer"].get(f"/v1/reports/{rid}").status_code == 200
    assert (
        c["clients"]["analyst"].post(url, json={**replay_body, "title": "TEST_ONLY analyst"}).status_code
        == 201
    )
    from pantau.database import set_context

    with c["runtime"].begin() as conn:
        set_context(conn, c["identities"]["outsider"]["subject"], c["w"], "viewer")
        for table in ("reports", "report_revisions", "report_operations"):
            assert (
                conn.execute(
                    text(f"SELECT count(*) FROM {table} WHERE workspace_id=:w"), {"w": c["w"]}
                ).scalar_one()
                == 0
            )
    assert (
        c["clients"]["viewer"]
        .put(
            f"/v1/reports/{rid}",
            json={"title": "TEST_ONLY forbidden", "snapshot_id": sid, "blocks": [], "expected_revision": 2},
        )
        .status_code
        == 403
    )
    assert (
        client.put(
            f"/v1/reports/{rid}",
            json={
                "title": "TEST_ONLY missing",
                "snapshot_id": sid,
                "blocks": ["trend"],
                "expected_revision": 2,
            },
        ).status_code
        == 409
    )

    from concurrent.futures import ThreadPoolExecutor

    def concurrent_create(_):
        return client.post(
            url,
            json={**replay_body, "title": "TEST_ONLY parallel create"},
            headers={"Idempotency-Key": "TEST_ONLY_parallel_create"},
        ).json()["id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert len(set(pool.map(concurrent_create, range(2)))) == 1

    def concurrent_update(number):
        return client.put(
            f"/v1/reports/{rid}",
            json={
                "title": f"TEST_ONLY parallel {number}",
                "snapshot_id": sid,
                "blocks": [],
                "expected_revision": 2,
            },
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(concurrent_update, range(2))) == [200, 409]
    assert client.get(f"/v1/reports/{rid}").json()["revision"] == 3


def test_report_revisions_are_immutable_and_cannot_be_appended_unpublished(report_schema):
    from sqlalchemy.exc import DBAPIError

    from pantau.database import set_context

    c = report_schema
    ingest(c)
    client = c["clients"]["owner"]
    response = client.post(
        f"/v1/projects/{c['p']}/snapshots",
        headers={"Idempotency-Key": "TEST_ONLY_report_seal"},
        json={
            "start_date": "2026-01-01",
            "end_date": "2026-01-02",
            "timezone": "Asia/Jakarta",
            "block_types": ["overview"],
        },
    )
    sid = response.json()["snapshot_id"]
    assert run_once(c["worker"], c["settings"])
    created = client.post(
        f"/v1/projects/{c['p']}/reports", json={"title": "TEST_ONLY seal", "snapshot_id": sid, "blocks": []}
    )
    assert created.status_code == 201
    rid = created.json()["id"]
    with pytest.raises(DBAPIError), c["admin"].begin() as conn:
        conn.execute(
            text("UPDATE report_revisions SET title='TEST_ONLY tamper' WHERE report_id=:id"), {"id": rid}
        )
    with pytest.raises(DBAPIError), c["runtime"].begin() as conn:
        set_context(conn, c["identities"]["owner"]["subject"], c["w"], "owner")
        conn.execute(
            text("""INSERT INTO report_revisions(workspace_id,project_id,report_id,revision,title,
            snapshot_id,blocks,actor) VALUES(:w,:p,:id,2,'TEST_ONLY uncommitted',:s,'[]'::jsonb,:actor)"""),
            {"w": c["w"], "p": c["p"], "id": rid, "s": sid, "actor": c["identities"]["owner"]["subject"]},
        )
    assert client.get(f"/v1/reports/{rid}").json()["revision"] == 1


def test_csv_export_is_snapshot_bound_safe_and_authorized(report_schema):
    import csv
    import io

    from pypdf import PdfReader

    c = report_schema
    ingest(c, [["TEST_ONLY_formula", "=TEST_ONLY formula", "2026-01-01T00:00:00Z", "positive", ""]])
    client = c["clients"]["owner"]
    response = client.post(
        f"/v1/projects/{c['p']}/snapshots",
        headers={"Idempotency-Key": "TEST_ONLY_export_snapshot"},
        json={
            "start_date": "2026-01-01",
            "end_date": "2026-01-02",
            "timezone": "Asia/Jakarta",
            "block_types": ["overview"],
        },
    )
    assert response.status_code == 202
    sid = response.json()["snapshot_id"]
    assert run_once(c["worker"], c["settings"])
    created = client.post(
        f"/v1/projects/{c['p']}/reports",
        json={
            "title": "=TEST_ONLY title",
            "snapshot_id": sid,
            "blocks": ["overview", "mentions", "coverage"],
        },
    )
    assert created.status_code == 201, created.text
    rid = created.json()["id"]
    export = client.get(f"/v1/reports/{rid}/export.csv")
    assert export.status_code == 200 and export.content.startswith(b"\xef\xbb\xbf")
    assert export.headers["cache-control"] == "no-store"
    rows = list(csv.reader(io.StringIO(export.content.decode("utf-8-sig"))))
    assert ["provenance", "judul", "'=TEST_ONLY title"] in rows
    assert ["provenance", "snapshot_id", sid] in rows
    assert ["mention_1", "text", "'=TEST_ONLY formula"] in rows
    assert any(row[:2] == ["overview", "status"] and row[2] == "ready" for row in rows)
    pdf = client.get(f"/v1/reports/{rid}/export.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    assert pdf.headers["cache-control"] == "no-store"
    pdf_text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf.content)).pages)
    assert "=TEST_ONLY title" in pdf_text and "=TEST_ONLY formula" in pdf_text and sid in pdf_text
    ingest(c, [["TEST_ONLY_later", "TEST_ONLY newer", "2026-01-01T00:00:00Z", "negative", ""]])
    assert client.get(f"/v1/reports/{rid}/export.csv").content == export.content
    changed = client.put(
        f"/v1/reports/{rid}",
        json={
            "title": "TEST_ONLY next",
            "snapshot_id": sid,
            "blocks": [],
            "expected_revision": 1,
        },
    )
    assert changed.status_code == 200
    assert client.get(f"/v1/reports/{rid}/export.csv", params={"revision": 1}).content == export.content
    old_pdf = client.get(f"/v1/reports/{rid}/export.pdf", params={"revision": 1})
    assert old_pdf.status_code == 200
    assert "=TEST_ONLY formula" in "\n".join(
        page.extract_text() for page in PdfReader(io.BytesIO(old_pdf.content)).pages
    )
    assert c["clients"]["viewer"].get(f"/v1/reports/{rid}/export.csv").status_code == 200
    assert c["clients"]["outsider"].get(f"/v1/reports/{rid}/export.csv").status_code == 404
    assert c["clients"]["viewer"].get(f"/v1/reports/{rid}/export.pdf").status_code == 200
    assert c["clients"]["outsider"].get(f"/v1/reports/{rid}/export.pdf").status_code == 404


def test_pdf_rejects_unsupported_characters_instead_of_corrupting_them():
    from pantau.errors import ApiError
    from pantau.pdf_reports import render_report_pdf

    with pytest.raises(ApiError) as exc:
        render_report_pdf("bagian,kolom,nilai\r\nprovenance,judul,\U0001f600\r\n".encode())
    assert exc.value.code == "PDF_UNSUPPORTED_CHARACTER"


def test_pdf_empty_report_and_bounded_mentions():
    import io

    from pypdf import PdfReader

    from pantau.errors import ApiError
    from pantau.pdf_reports import render_report_pdf

    empty = b"bagian,kolom,nilai\r\nprovenance,judul,TEST_ONLY empty\r\n"
    pdf = render_report_pdf(empty)
    assert "TEST_ONLY empty" in PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    oversized = empty + b"".join(f"mention_{i},text,TEST_ONLY\r\n".encode() for i in range(201))
    with pytest.raises(ApiError) as exc:
        render_report_pdf(oversized)
    assert exc.value.code == "EXPORT_TOO_LARGE"


def test_pdf_preserves_literal_apostrophe_before_formula():
    import io

    from pypdf import PdfReader

    from pantau.pdf_reports import render_report_pdf

    body = b"bagian,kolom,nilai\r\nprovenance,judul,'=TEST_ONLY\r\n"
    text = PdfReader(io.BytesIO(render_report_pdf(body))).pages[0].extract_text()
    assert "'=TEST_ONLY" in text


def test_concurrent_pdf_exports_do_not_mix_report_contents():
    import io
    from concurrent.futures import ThreadPoolExecutor

    from pypdf import PdfReader

    from pantau.pdf_reports import render_report_pdf

    def render(index):
        title = f"TEST_ONLY_REPORT_{index}"
        body = f"bagian,kolom,nilai\r\nprovenance,judul,{title}\r\n".encode()
        return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(render_report_pdf(body))).pages)

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(render, range(8)))
    for index, result in enumerate(results):
        assert f"TEST_ONLY_REPORT_{index}" in result
        assert all(f"TEST_ONLY_REPORT_{other}" not in result for other in range(8) if other != index)


@pytest.mark.parametrize("value", ["=1+1", "  +cmd", "\t@x", "\n-4", "\v=1"])
def test_csv_neutralizes_spreadsheet_formula_prefixes(value):
    from pantau.reports import csv_safe

    assert csv_safe(value) == "'" + value
