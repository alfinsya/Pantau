"""TEST_ONLY: comparative calendar semantics, persisted provenance and authorization."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from pantau.social_analytics import author_ranking, group_metrics, metrics, summarize


def social_data(context, workspace):
    client = context[1]["owner"]
    created = client.post(
        "/v1/projects",
        json={"workspace_id": workspace, "name": "TEST_ONLY social", "timezone": "Asia/Jakarta"},
    )
    assert created.status_code == 201, created.text
    base = f"/v1/projects/{created.json()['id']}"
    rows = [
        {"published_at": "2026-10-06T12:00:00+07:00", "sentiment": "negative", "engagement": 10},
        {"published_at": "2026-10-07T12:00:00+07:00", "sentiment": "positive", "engagement": 5},
        {"published_at": "2026-10-07T17:00:00Z", "sentiment": "positive", "engagement": 0},
        {"published_at": "2026-10-08T16:59:59Z", "sentiment": "negative", "engagement": 20},
        {"published_at": "2026-10-08T17:00:00Z", "sentiment": "neutral", "engagement": None},
        {"published_at": "2026-10-09T17:00:00Z", "sentiment": "positive", "engagement": 99},
        {"published_at": None, "sentiment": None, "engagement": 50},
        {"published_at": "2026-10-08T10:00:00+07:00", "sentiment": "pending", "engagement": -2},
    ]
    for index, row in enumerate(rows):
        row.update(
            platform="YouTube" if index in {1, 4} else "TikTok",
            topic="layanan",
            entity="Brand B" if index == 3 else "Brand A",
            text="Brand #Pantau #Pantau layanan layanan",
        )
    rows[2]["text"] += ' <img src=x onerror="window.pwned=1">'
    rows[7].update(topic="", entity=[])
    imported = client.post(
        base + "/datasets/import",
        files={"file": ("test-only-social.json", json.dumps(rows).encode())},
    )
    assert imported.status_code == 201, imported.text
    data = imported.json()
    return client, base, data, base + f"/datasets/{data['dataset_id']}/social-analytics"


def test_social_calendar_offsets_missing_values_and_actual_share(context, workspace):
    client, _, data, endpoint = social_data(context, workspace)
    result = client.get(
        endpoint,
        params={
            "revision_id": data["revision_id"],
            "date_from": "2026-10-08",
            "date_to": "2026-10-09",
            "keywords": "brand,layanan,brand",
        },
    )
    assert result.status_code == 200, result.text
    out = result.json()
    assert out["revision_id"] == data["revision_id"] and len(out["checksum"]) == 64
    assert out["period"] == {
        "current_from": "2026-10-08",
        "current_to": "2026-10-09",
        "previous_from": "2026-10-06",
        "previous_to": "2026-10-07",
        "days_each": 2,
        "timezone": "Asia/Jakarta",
        "end_semantics": "inclusive_local_dates",
    }
    assert out["counts"] == {
        "total": 4,
        "positive": 1,
        "negative": 1,
        "neutral": 1,
        "unknown": 1,
        "engagement": 20,
        "engagement_observed_rows": 2,
        "net_sentiment_score": 0,
    }
    assert out["comparison"]["previous"]["total"] == 2
    assert out["comparison"]["mention_growth_percent"] == 100
    assert out["comparison"]["nss_change_percentage_points"] == 0
    assert out["undated_records"] == 1
    assert [row["total"] for row in out["trend"]] == [3, 1]
    assert out["hashtags"] == [{"name": "#pantau", "records": 4}]
    assert out["keywords"]["brand"]["total"] == 4 and out["requested_keywords"] == ["brand", "layanan"]
    entity = out["groups"]["entity"]
    assert entity["labelled_records"] == 3 and entity["missing_or_unsupported_label_records"] == 1
    assert entity["items"][0]["share_percent"] == pytest.approx(200 / 3)
    assert out["top_positive"][0]["row_number"] == 3
    assert "<img" in out["top_positive"][0]["text"]  # React must render this as plaintext.
    assert out["top_positive"][0]["engagement"] == 0


def test_social_category_filters_preserve_previous_period_and_row_identity(context, workspace):
    client, _, _, endpoint = social_data(context, workspace)
    params = {
        "date_from": "2026-10-08",
        "date_to": "2026-10-09",
        "filters": json.dumps({"platform": "TikTok"}),
    }
    result = client.get(endpoint, params=params)
    assert result.status_code == 200, result.text
    out = result.json()
    assert out["counts"]["total"] == 3 and out["comparison"]["previous"]["total"] == 1
    assert out["comparison"]["mention_growth_percent"] == 200
    assert out["comparison"]["nss_change_percentage_points"] == 100
    assert out["applied_filters"] == {"platform": "TikTok"}
    assert out["top_positive"][0]["row_number"] == 3
    assert out["top_negative"][0]["row_number"] == 4
    unknown = client.get(endpoint, params=params | {"filters": '{"sentiment":"unknown"}'}).json()
    assert unknown["counts"]["total"] == 1 and unknown["counts"]["unknown"] == 1
    assert unknown["counts"]["net_sentiment_score"] is None
    assert unknown["counts"]["engagement"] is None
    assert unknown["comparison"]["mention_growth_percent"] is None


def test_social_revision_is_read_only_pinned_and_scope_checked(context, workspace):
    client, base, data, endpoint = social_data(context, workspace)
    admin = context[3]

    def fingerprint():
        with admin.connect() as conn:
            return conn.execute(
                text("""SELECT r.id,r.checksum,r.row_count,
                (SELECT jsonb_agg(data ORDER BY row_number) FROM analytical_records WHERE revision_id=r.id)
                FROM analytical_revisions r WHERE dataset_id=:d ORDER BY version"""),
                {"d": data["dataset_id"]},
            ).all()

    initial = fingerprint()
    assert context[1]["viewer"].get(endpoint).status_code == 200
    assert context[1]["outsider"].get(endpoint).status_code == 404
    with TestClient(context[0]) as anonymous:
        assert anonymous.get(endpoint).status_code == 401
    assert fingerprint() == initial
    transformed = client.post(
        base + f"/datasets/{data['dataset_id']}/prepare/apply",
        json={
            "revision_id": data["revision_id"],
            "steps": [{"operation": "filter", "column": "platform", "value": "TikTok"}],
        },
    )
    assert transformed.status_code == 201, transformed.text
    latest = client.get(endpoint, params={"date_from": "2026-10-08", "date_to": "2026-10-09"}).json()
    pinned = client.get(
        endpoint,
        params={"revision_id": data["revision_id"], "date_from": "2026-10-08", "date_to": "2026-10-09"},
    ).json()
    assert pinned["counts"]["total"] == 4 and latest["counts"]["total"] == 3
    assert latest["revision_id"] != pinned["revision_id"]
    state = fingerprint()
    assert len(state) == 2
    assert (
        client.get(endpoint, params={"revision_id": "00000000-0000-0000-0000-000000000001"}).status_code
        == 404
    )
    assert fingerprint() == state
    assert (
        client.put(
            base + "/access", json={"expected_version": 0, "restricted": True, "members": []}
        ).status_code
        == 200
    )
    assert context[1]["viewer"].get(endpoint).status_code == 404
    assert client.get(endpoint).status_code == 200


@pytest.mark.parametrize(
    "params",
    [
        {"date_from": "2026-10-09", "date_to": "2026-10-08"},
        {"date_from": "2026-02-30"},
        {"date_to": "20261009"},
        {"date_to": "9999-12-31"},
        {"date_from": "0001-01-01", "date_to": "0001-01-01"},
        {"date_from": "2024-01-01", "date_to": "2026-10-09"},
        {"filters": '{"not_a_column":"value"}'},
        {"filters": "[]"},
        {"window_days": 0},
        {"window_days": 91},
        {"keywords": ",".join(str(i) for i in range(21))},
        {"keywords": "x" * 101},
    ],
)
def test_social_invalid_requests_fail_without_500(context, workspace, params):
    client, _, _, endpoint = social_data(context, workspace)
    assert client.get(endpoint, params=params).status_code == 422


def test_social_no_dates_unknown_denominator_and_missing_coverage():
    rows = [
        {"text": "alpha alpha #Pantau", "sentiment": "pending", "engagement": None},
        {"text": "beta #Pantau", "sentiment": None, "engagement": True},
    ]
    result = summarize(rows, ["text", "sentiment", "engagement"], "Asia/Jakarta")
    assert result["comparison"] is None and result["period"] is None
    assert result["counts"]["total"] == 2 and result["counts"]["net_sentiment_score"] is None
    assert result["counts"]["engagement"] is None
    assert result["groups"] == {} and result["trend"] == []
    assert result["words"] == [
        {"name": "pantau", "records": 2},
        {"name": "alpha", "records": 1},
        {"name": "beta", "records": 1},
    ]
    # Explicit dates never include undated records.
    dated = summarize(rows, ["published_at"], "Asia/Jakarta", date_from="2026-10-01")
    assert dated["counts"]["total"] == 0
    empty = summarize(rows, ["published_at"], "Asia/Jakarta", date_to="2026-10-01")
    assert empty["comparison"]["mention_growth_percent"] is None
    assert metrics([{"engagement": "0"}])["engagement"] == 0
    assert metrics([{"engagement": "NaN"}, {"engagement": -3}])["engagement"] is None


def test_social_group_truncation_keeps_full_denominator_and_deterministic_order():
    rows = [{"entity": f"brand-{i:03d}"} for i in range(102)]
    rows += [{"entity": []}, {"entity": ""}, {"entity": None}]
    result = group_metrics(rows, "entity")
    assert result["truncated"] and result["group_count"] == 102
    assert result["labelled_records"] == 102 and result["missing_or_unsupported_label_records"] == 3
    assert len(result["items"]) == 100
    assert result["items"][0]["name"] == "brand-000"
    assert result["items"][0]["share_percent"] == pytest.approx(100 / 102)


def test_entity_sentiment_is_never_copied_from_post_label():
    rows = [
        {"entity": "Brand A", "sentiment": "positive"},
        {
            "entity": "Brand A",
            "sentiment": "negative",
            "entity_sentiment": {"Brand A": {"label": "neutral"}, "Brand B": {"label": "positive"}},
        },
        {"entity": "Brand A", "sentiment": "positive", "entity_sentiment": {"Brand A": "negative"}},
        {"entity": ["Brand A", "Brand B"], "sentiment": "negative"},
    ]
    result = group_metrics(rows, "entity")
    assert result["items"][0]["total"] == 3
    assert result["items"][0]["neutral"] == 1 and result["items"][0]["unknown"] == 2
    assert result["items"][0]["positive"] == result["items"][0]["negative"] == 0
    assert result["sentiment_scope"] == "explicit_entity_assessments_only"
    assert result["missing_or_unsupported_label_records"] == 1


def test_author_rankings_preserve_source_and_platform_namespace():
    rows = [
        {"platform": "TikTok", "author": "source-label", "sentiment": "positive"},
        {"platform": "YouTube", "author": "source-label", "sentiment": "negative"},
        {"platform": "TikTok", "author_id": "source-label", "sentiment": "neutral"},
        {"platform": "TikTok", "author": "source-label", "engagement": 0},
        {"platform": "TikTok", "author": [], "author_id": "fallback"},
        {"platform": "TikTok", "author": None},
    ]
    result = author_ranking(rows)
    assert result["labelled_records"] == 5 and result["missing_or_unsupported_label_records"] == 1
    assert result["group_count"] == 4
    assert result["items"][0]["author"] == "source-label"
    assert result["items"][0]["platform"] == "TikTok" and result["items"][0]["total"] == 2
    assert result["items"][0]["engagement"] == 0
    assert len([item for item in result["items"] if item["author"] == "source-label"]) == 3
    assert author_ranking([{}])["items"] == []
