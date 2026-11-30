"""TEST_ONLY isolated M06 aggregation against the M05 pinned manifest."""

from test_provenance import imports as import_fixture
from test_provenance import ingest, manual

from pantau.analytics import aggregate_snapshot

imports = import_fixture


def test_aggregates_use_pinned_labels_and_local_day(imports):
    c = imports
    revision = ingest(
        c,
        [
            ["TEST_ONLY_1", "TEST_ONLY one", "2026-01-01T16:59:59Z", "positive", ""],
            ["TEST_ONLY_2", "TEST_ONLY two", "2026-01-01T17:00:00Z", "negative", ""],
            ["TEST_ONLY_3", "TEST_ONLY three", "2026-01-02T00:00:00Z", "", ""],
        ],
    )
    payload = {
        "start_date": "2026-01-01",
        "end_date": "2026-01-03",
        "timezone": "Asia/Jakarta",
        "block_types": ["overview"],
    }
    client = c["clients"]["owner"]
    response = client.post(
        f"/v1/projects/{c['p']}/snapshots", json=payload, headers={"Idempotency-Key": "TEST_ONLY_m06_pinned"}
    )
    assert response.status_code == 202, response.text
    sid = response.json()["snapshot_id"]
    snapshot = client.get(f"/v1/snapshots/{sid}").json()
    assert manual(c, revision["items"][0], label="neutral").status_code == 201
    with c["worker"].connect() as conn:
        overview = aggregate_snapshot(conn, sid, snapshot["canonical_filters"], "overview")
        trend = aggregate_snapshot(conn, sid, snapshot["canonical_filters"], "trend")
        sentiment = aggregate_snapshot(conn, sid, snapshot["canonical_filters"], "sentiment")
        sources = aggregate_snapshot(conn, sid, snapshot["canonical_filters"], "sources")
    assert (
        overview["total"],
        overview["positive"],
        overview["negative"],
        overview["neutral"],
        overview["unknown"],
    ) == (3, 1, 1, 0, 1)
    assert [b["total"] for b in trend["buckets"]] == [1, 2, 0]
    assert sentiment["opinionated"] == 2 and sentiment["positive_share"] == 0.5
    assert sum(s["count"] for s in sources["sources"]) == 3
    assert overview["reach"] is None


def test_worker_publishes_reconciled_blocks(imports):
    from pantau.worker import run_once

    c = imports
    ingest(
        c,
        [
            ["TEST_ONLY_1", "TEST_ONLY one", "2026-01-01T00:00:00Z", "positive", ""],
            ["TEST_ONLY_2", "TEST_ONLY two", "2026-01-01T00:00:00Z", "", ""],
        ],
    )
    client = c["clients"]["owner"]
    response = client.post(
        f"/v1/projects/{c['p']}/snapshots",
        headers={"Idempotency-Key": "TEST_ONLY_m06_blocks"},
        json={
            "start_date": "2026-01-01",
            "end_date": "2026-01-01",
            "timezone": "Asia/Jakarta",
            "block_types": ["overview", "trend", "sentiment", "sources"],
        },
    )
    assert response.status_code == 202, response.text
    sid = response.json()["snapshot_id"]
    for _ in range(4):
        assert run_once(c["worker"], c["settings"])
    for kind in ["overview", "trend", "sentiment", "sources"]:
        block = client.get(f"/v1/snapshots/{sid}/blocks/{kind}")
        assert block.status_code == 200, block.text
        assert block.json()["status"] == "ready" and block.json()["data"]["kind"] == kind
    overview = client.get(f"/v1/snapshots/{sid}/blocks/overview").json()["data"]
    assert overview["total"] == 2 and overview["unknown"] == 1 and overview["positive"] == 1


def test_unknown_and_neutral_do_not_form_opinionated_denominator(imports):
    c = imports
    ingest(c, [["TEST_ONLY_1", "TEST_ONLY text", "2026-01-01T00:00:00Z", "", ""]])
    client = c["clients"]["owner"]
    response = client.post(
        f"/v1/projects/{c['p']}/snapshots",
        headers={"Idempotency-Key": "TEST_ONLY_m06_unknown"},
        json={
            "start_date": "2026-01-01",
            "end_date": "2026-01-01",
            "timezone": "Asia/Jakarta",
            "block_types": ["sentiment"],
        },
    )
    assert response.status_code == 202
    sid = response.json()["snapshot_id"]
    filters = client.get(f"/v1/snapshots/{sid}").json()["canonical_filters"]
    with c["worker"].connect() as conn:
        result = aggregate_snapshot(conn, sid, filters, "sentiment")
    assert result["unknown"] == 1 and result["neutral"] == 0 and result["opinionated"] == 0
    assert result["positive_share"] is None and result["negative_share"] is None


def test_inactive_source_and_multibrand_are_unavailable(imports):
    from sqlalchemy import text
    from test_provenance import brand

    from pantau.worker import run_once

    c = imports
    b1 = brand(c, "TEST_ONLY one")
    b2 = brand(c, "TEST_ONLY two")
    ingest(c, [["TEST_ONLY_1", "TEST_ONLY one TEST_ONLY two", "2026-01-01T00:00:00Z", "positive", ""]])
    client = c["clients"]["owner"]
    url = f"/v1/projects/{c['p']}/snapshots"
    payload = {
        "start_date": "2026-01-01",
        "end_date": "2026-01-01",
        "timezone": "Asia/Jakarta",
        "block_types": ["overview"],
    }
    multi = client.post(
        url,
        json={**payload, "brand_ids": [b1["id"], b2["id"]]},
        headers={"Idempotency-Key": "TEST_ONLY_m06_multi"},
    )
    assert multi.status_code == 422
    assert multi.json()["code"] == "MULTIBRAND_UNSUPPORTED"
    with c["admin"].begin() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar_one() == "pantau_test"
        conn.execute(text("UPDATE source_connections SET status='inactive' WHERE id=:id"), {"id": c["s"]})
    inactive = client.post(url, json=payload, headers={"Idempotency-Key": "TEST_ONLY_m06_inactive"})
    assert inactive.status_code == 202
    assert run_once(c["worker"], c["settings"])
    block = client.get(f"/v1/snapshots/{inactive.json()['snapshot_id']}/blocks/overview").json()
    assert (
        block["status"] == "unavailable" and "SOURCE_INACTIVE" in block["warnings"] and block["data"] is None
    )


def test_local_boundaries_handle_dst_and_exclusive_end():
    from datetime import timedelta
    from uuid import uuid4

    from pantau.snapshots import SnapshotInput, canonicalize

    project = {"workspace_id": uuid4(), "id": uuid4(), "timezone": "America/New_York"}
    revision = {"id": uuid4()}
    for day, hours in [("2026-03-08", 23), ("2026-11-01", 25)]:
        body = SnapshotInput(start_date=day, end_date=day, timezone="America/New_York", block_types=["trend"])
        filters, _, start, end = canonicalize(body, project, revision)
        assert end - start == timedelta(hours=hours)
        assert filters["start_date"] == filters["end_date"] == day


def test_m05_and_m06_query_identities_are_separate():
    from uuid import uuid4

    from pantau.snapshots import SnapshotInput, canonicalize

    p = {"workspace_id": uuid4(), "id": uuid4(), "timezone": "Asia/Jakarta"}
    r = {"id": uuid4()}
    b = SnapshotInput(
        start_date="2026-01-01", end_date="2026-01-01", timezone="Asia/Jakarta", block_types=["overview"]
    )
    old = canonicalize(b, p, r, "m05-contract-v1")[1]
    assert old != canonicalize(b, p, r, "m06-analytics-v1")[1]
    assert old == canonicalize(b, p, r, "m05-contract-v1")[1]


def test_invalid_payloads_are_rejected_before_publication():
    import pytest
    from pydantic import ValidationError

    from pantau.snapshots import OverviewPayload, SentimentPayload, TrendBucket

    with pytest.raises(ValidationError):
        OverviewPayload(
            kind="overview",
            schema_version=1,
            total=2,
            positive=1,
            negative=0,
            neutral=0,
            unknown=0,
            reach=None,
            reach_reason="NOT_CALCULATED",
        )
    with pytest.raises(ValidationError):
        SentimentPayload(
            kind="sentiment",
            schema_version=1,
            positive=0,
            negative=0,
            neutral=0,
            unknown=1,
            opinionated=0,
            positive_share=0,
            negative_share=0,
        )
    with pytest.raises(ValidationError):
        TrendBucket(date="2026-01-01", total=0, positive=1, negative=0, neutral=0, unknown=0)


def test_small_test_only_performance_sample(imports):
    from time import perf_counter

    from pantau.worker import run_once

    c = imports
    client = c["clients"]["owner"]
    for n in (25, 250):
        rows = [
            [f"TEST_ONLY_perf_{n}_{i}", "TEST_ONLY performance", "2026-01-01T00:00:00Z", "positive", ""]
            for i in range(n)
        ]
        t0 = perf_counter()
        ingest(c, rows)
        imported = perf_counter()
        response = client.post(
            f"/v1/projects/{c['p']}/snapshots",
            headers={"Idempotency-Key": f"TEST_ONLY_perf_{n}"},
            json={
                "start_date": "2026-01-01",
                "end_date": "2026-01-01",
                "timezone": "Asia/Jakarta",
                "block_types": ["trend"],
            },
        )
        assert response.status_code == 202
        created = perf_counter()
        assert run_once(c["worker"], c["settings"])
        finished = perf_counter()
        result = client.get(f"/v1/snapshots/{response.json()['snapshot_id']}/blocks/trend").json()
        assert result["status"] == "ready" and sum(x["total"] for x in result["data"]["buckets"]) == (
            25 if n == 25 else 275
        )
        print(
            f"TEST_ONLY_PERF rows_added={n} import_s={imported - t0:.3f} "
            f"snapshot_s={created - imported:.3f} worker_s={finished - created:.3f}"
        )


def test_dst_snapshot_membership_respects_utc_half_open_interval(imports):
    from pantau.worker import run_once

    c = imports
    client = c["clients"]["owner"]
    project = client.get(f"/v1/projects/{c['p']}").json()
    response = client.put(
        f"/v1/projects/{c['p']}",
        json={
            "name": project["name"],
            "timezone": "America/New_York",
            "expected_version": project["version"],
        },
    )
    assert response.status_code == 200
    ingest(
        c,
        [
            ["TEST_ONLY_before", "TEST_ONLY before", "2026-03-08T04:59:59Z", "positive", ""],
            ["TEST_ONLY_start", "TEST_ONLY start", "2026-03-08T05:00:00Z", "positive", ""],
            ["TEST_ONLY_last", "TEST_ONLY last", "2026-03-09T03:59:59Z", "negative", ""],
            ["TEST_ONLY_end", "TEST_ONLY end", "2026-03-09T04:00:00Z", "neutral", ""],
        ],
    )
    result = client.post(
        f"/v1/projects/{c['p']}/snapshots",
        headers={"Idempotency-Key": "TEST_ONLY_dst_boundary"},
        json={
            "start_date": "2026-03-08",
            "end_date": "2026-03-08",
            "timezone": "America/New_York",
            "block_types": ["trend"],
        },
    )
    assert result.status_code == 202, result.text
    assert run_once(c["worker"], c["settings"])
    data = client.get(f"/v1/snapshots/{result.json()['snapshot_id']}/blocks/trend").json()["data"]
    assert len(data["buckets"]) == 1 and data["buckets"][0]["total"] == 2
    assert data["buckets"][0]["positive"] == 1 and data["buckets"][0]["negative"] == 1


def test_legacy_metric_snapshot_and_retry_keep_old_semantics(imports, monkeypatch):
    from sqlalchemy import text

    from pantau import snapshots
    from pantau.worker import run_once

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
    monkeypatch.setattr(snapshots, "METRIC_VERSION", "m05-contract-v1")
    old = client.post(url, json=payload, headers={"Idempotency-Key": "TEST_ONLY_legacy_metric"})
    assert old.status_code == 202
    sid = old.json()["snapshot_id"]
    with c["admin"].begin() as conn:
        assert conn.execute(text("SELECT current_database()")).scalar_one() == "pantau_test"
        conn.execute(text("ALTER TABLE snapshot_blocks DISABLE TRIGGER immutable_terminal_block"))
        conn.execute(
            text("UPDATE snapshot_blocks SET deadline=now()-interval '1 second' WHERE snapshot_id=:s"),
            {"s": sid},
        )
        conn.execute(text("ALTER TABLE snapshot_blocks ENABLE TRIGGER immutable_terminal_block"))
    assert not run_once(c["worker"], c["settings"])
    assert client.get(f"/v1/snapshots/{sid}").json()["build_status"] == "failed"
    monkeypatch.setattr(snapshots, "METRIC_VERSION", "m06-analytics-v1")
    retry = client.post(
        url, json={**payload, "supersedes_id": sid}, headers={"Idempotency-Key": "TEST_ONLY_legacy_retry"}
    )
    assert retry.status_code == 202, retry.text
    new = retry.json()["snapshot_id"]
    assert run_once(c["worker"], c["settings"])
    detail = client.get(f"/v1/snapshots/{new}").json()
    block = client.get(f"/v1/snapshots/{new}/blocks/overview").json()
    assert detail["metric_version"] == "m05-contract-v1" and detail["supersedes_id"] == sid
    assert block["status"] == "unavailable" and "METRIC_NOT_IMPLEMENTED_M05" in block["warnings"]
