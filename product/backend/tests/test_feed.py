"""TEST_ONLY pinned snapshot feed, scope, cursor, and bucket behavior."""

from test_provenance import imports as import_fixture
from test_provenance import ingest, manual

imports = import_fixture


def test_feed_pagination_pins_versions_and_scopes_cursor(imports):
    c = imports
    old = ingest(
        c,
        [
            ["TEST_ONLY_1", "TEST_ONLY first", "2026-01-01T00:00:00Z", "positive", ""],
            ["TEST_ONLY_2", "TEST_ONLY second", "2026-01-01T00:00:00Z", "negative", ""],
            ["TEST_ONLY_3", "TEST_ONLY third", "2026-01-02T00:00:00Z", "", ""],
        ],
    )
    client = c["clients"]["owner"]
    response = client.post(
        f"/v1/projects/{c['p']}/snapshots",
        headers={"Idempotency-Key": "TEST_ONLY_feed_snapshot"},
        json={
            "start_date": "2026-01-01",
            "end_date": "2026-01-03",
            "timezone": "Asia/Jakarta",
            "block_types": ["trend"],
        },
    )
    assert response.status_code == 202
    sid = response.json()["snapshot_id"]
    assert manual(c, old["items"][0], label="neutral").status_code == 201
    url = f"/v1/snapshots/{sid}/mentions"
    page1 = client.get(url, params={"limit": 1})
    assert page1.status_code == 200, page1.text
    assert page1.json()["dataset_revision_id"] == old["dataset_revision"]["id"]
    token = page1.json()["next_cursor"]
    page2 = client.get(url, params={"limit": 1, "cursor": token})
    assert page2.status_code == 200
    page3 = client.get(url, params={"limit": 1, "cursor": page2.json()["next_cursor"]})
    ids = [p.json()["items"][0]["mention_id"] for p in (page1, page2, page3)]
    assert len(set(ids)) == 3 and page3.json()["next_cursor"] is None
    assert {p.json()["items"][0]["label"] for p in (page1, page2, page3)} == {
        "positive",
        "negative",
        "unknown",
    }
    assert client.get(url, params={"cursor": token, "bucket_start": "2026-01-01"}).status_code == 422
    assert client.get(url, params={"cursor": token + "x"}).status_code == 422
    other = client.post(
        f"/v1/projects/{c['p']}/snapshots",
        headers={"Idempotency-Key": "TEST_ONLY_feed_other"},
        json={
            "start_date": "2026-01-01",
            "end_date": "2026-01-03",
            "timezone": "Asia/Jakarta",
            "block_types": ["overview"],
        },
    )
    assert other.status_code == 202
    assert (
        client.get(
            f"/v1/snapshots/{other.json()['snapshot_id']}/mentions", params={"cursor": token}
        ).status_code
        == 422
    )
    assert client.get(url, params={"bucket_start": "2025-12-31"}).status_code == 422
    assert len(client.get(url, params={"bucket_start": "2026-01-01"}).json()["items"]) == 2
    assert c["clients"]["outsider"].get(url).status_code == 404
    assert c["clients"]["viewer"].get(url).status_code == 200
    saved = c["clients"]["viewer"].get(f"/v1/projects/{c['p']}/snapshots")
    assert saved.status_code == 200 and sid in {item["id"] for item in saved.json()}
    assert c["clients"]["outsider"].get(f"/v1/projects/{c['p']}/snapshots").status_code == 404
