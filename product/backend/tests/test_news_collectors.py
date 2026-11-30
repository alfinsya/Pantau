"""Deterministic collector parsing and authorization; network proof is run separately."""

import json

import httpx
import pytest

from pantau.news_collectors import CollectorError, search_news


def test_google_news_is_blocked_without_making_a_request():
    def forbidden(_request):
        raise AssertionError("Policy blocked source must not make network calls")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
        with pytest.raises(CollectorError) as exc:
            search_news("google_news", "IndiHome", client=client)
    assert exc.value.code == "SOURCE_POLICY_BLOCKED"


def test_gdelt_local_cooldown_and_rate_limit_backoff(monkeypatch):
    from pantau import news_collectors

    monkeypatch.setattr(news_collectors, "_gdelt_next", 0.0)
    monkeypatch.setattr(news_collectors.time, "monotonic", lambda: 100.0)
    news_collectors._reserve_gdelt()
    with pytest.raises(CollectorError) as exc:
        news_collectors._reserve_gdelt()
    assert exc.value.code == "RATE_LIMITED"
    news_collectors._backoff_gdelt()
    assert news_collectors._gdelt_next == 160.0


def test_gdelt_observed_timestamp_is_not_claimed_as_publication_time():
    payload = {
        "articles": [
            {
                "title": "IndiHome update",
                "url": "https://example.org/a",
                "seendate": "20261126T020000Z",
                "domain": "example.org",
            }
        ]
    }
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))) as client:
        result = search_news("gdelt", "IndiHome", client=client)
    assert len(result) == 1 and result[0].published_at is None
    assert result[0].source_observed_at == "2026-11-26T02:00:00+00:00"
    assert result[0].url_kind == "article"


def test_hacker_news_public_comment_is_normalized_and_evidence_url_is_safe():
    payload = {
        "hits": [
            {
                "objectID": "12345",
                "created_at": "2026-01-01T00:00:00Z",
                "comment_text": "IndiHome &amp; telkom <b>layanan</b><script>secret()</script>",
            },
            {"objectID": "54321", "created_at": "2026-01-01T00:00:00Z", "comment_text": "Lainnya"},
            {"objectID": "not-a-number", "created_at": "2026-01-01T00:00:00Z", "comment_text": "IndiHome"},
        ]
    }
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload))) as client:
        result = search_news("hacker_news", "IndiHome", client=client)
    assert len(result) == 2
    assert result[0].relevance == "confirmed" and result[0].text_basis == "comment"
    assert result[0].content_type == "comment" and "secret()" not in result[0].title
    assert result[0].url == "https://news.ycombinator.com/item?id=12345"
    assert result[1].relevance == "candidate"


@pytest.mark.parametrize(
    "response,code",
    [
        (httpx.Response(429), "RATE_LIMITED"),
        (httpx.Response(503), "SOURCE_UNAVAILABLE"),
        (httpx.Response(200, content=b"not xml"), "INVALID_SOURCE_RESPONSE"),
    ],
)
def test_source_failures_are_not_empty_success(response, code):
    with httpx.Client(transport=httpx.MockTransport(lambda req: response)) as client:
        with pytest.raises(CollectorError) as exc:
            search_news("gdelt", "IndiHome", client=client)
    assert exc.value.code == code


def test_invalid_gdelt_json_and_oversized_response_fail_explicitly():
    with httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"bad"))
    ) as client:
        with pytest.raises(CollectorError) as exc:
            search_news("gdelt", "IndiHome", client=client)
        assert exc.value.code == "INVALID_SOURCE_RESPONSE"
    with httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"x" * 2_000_001))
    ) as client:
        with pytest.raises(CollectorError) as exc:
            search_news("gdelt", "IndiHome", client=client)
        assert exc.value.code == "RESPONSE_TOO_LARGE"


def test_news_search_requires_project_access_and_preserves_partial_failure(context, workspace, monkeypatch):
    from pantau.news_collectors import NewsCandidate

    _, clients, _, _, _ = context
    project = (
        clients["owner"]
        .post("/v1/projects", json={"workspace_id": workspace, "name": "TEST_ONLY News"})
        .json()["id"]
    )

    def fake_search(source, *args):
        if source == "gdelt":
            raise CollectorError("RATE_LIMITED")
        return [
            NewsCandidate(
                "google_news",
                "TEST_ONLY brand",
                "2026-01-01T00:00:00+00:00",
                "TEST_ONLY",
                "https://example.org/a",
                "aggregator",
                ["brand"],
                "confirmed",
            )
        ]

    monkeypatch.setattr("pantau.news_search.search_news", fake_search)
    body = {"keyword": "brand", "sources": ["google_news", "gdelt"]}
    assert clients["outsider"].post(f"/v1/projects/{project}/news-search", json=body).status_code == 404
    result = clients["owner"].post(f"/v1/projects/{project}/news-search", json=body)
    assert result.status_code == 200, result.text
    data = result.json()
    assert not data["persisted"] and not data["scheduled"]
    assert [x["status"] for x in data["sources"]] == ["completed", "rate_limited"]
    assert len(data["sources"][0]["results"]) == 1
    assert "TEST_ONLY brand" not in json.dumps(data["sources"][1])
    assert data["insights"][0]["matched_text_count"] == 1
    assert data["insights"][0]["analyzed_count"] == 0
    assert data["insights"][0]["evidence"][0]["url"] == "https://example.org/a"


def test_insights_count_only_confirmed_and_successful_model_outputs():
    from pantau.news_search import preview_insights

    data = [
        {
            "source": "google_news",
            "status": "completed",
            "results": [
                {
                    "relevance": "confirmed",
                    "published_at": "2026-01-01T00:00:00+00:00",
                    "title": "A",
                    "url": "https://example.org/a",
                    "sentiment_status": "ready",
                    "sentiment": {"label": "negative"},
                },
                {
                    "relevance": "confirmed",
                    "published_at": "2026-01-02T00:00:00+00:00",
                    "title": "B",
                    "url": "https://example.org/b",
                    "sentiment_status": "unavailable",
                },
                {
                    "relevance": "candidate",
                    "published_at": None,
                    "title": "C",
                    "url": "https://example.org/c",
                },
            ],
        },
        {"source": "gdelt", "status": "failed", "results": []},
    ]
    result = preview_insights(data)
    assert len(result) == 1
    assert result[0]["matched_text_count"] == 2 and result[0]["candidate_count"] == 1
    assert result[0]["analyzed_count"] == 1 and result[0]["sentiment_counts"]["negative"] == 1
    assert result[0]["earliest_published_at"].startswith("2026-01-01")


def test_missing_model_is_unavailable_not_a_guessed_sentiment(tmp_path, monkeypatch):
    from pantau import news_sentiment

    monkeypatch.setattr(news_sentiment, "MODEL_DIR", tmp_path)
    news_sentiment._load_model.cache_clear()
    try:
        with pytest.raises(news_sentiment.SentimentUnavailable) as exc:
            news_sentiment.analyze_headline("TEST_ONLY headline")
        assert str(exc.value) == "MODEL_NOT_AVAILABLE"
    finally:
        news_sentiment._load_model.cache_clear()
