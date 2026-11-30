"""TEST_ONLY official-contract templates, normalization and robots enforcement; no live calls."""

import json
from datetime import date
from types import SimpleNamespace

import pytest

from pantau.connector_templates import TemplateParameters, build
from pantau.connectors import credential_cipher, fetch_source, scrub_response
from pantau.errors import ApiError


@pytest.mark.parametrize(
    "kind",
    [
        "youtube",
        "x",
        "instagram",
        "facebook",
        "threads",
        "tiktok",
        "google_news",
        "rss",
        "rest",
        "website",
        "postgresql",
        "mysql",
        "mongodb",
        "bigquery",
    ],
)
def test_templates_are_parameterized_without_credentials_or_network(kind):
    result = build(
        kind,
        TemplateParameters(
            keyword="TEST_ONLY",
            account_id="123456",
            url="https://example.test/public",
            host="database.example.test",
            database="test",
            table="test",
            start_date=date(2026, 10, 1),
            end_date=date(2026, 10, 20),
        ),
    )
    assert result["kind"] == kind and result["live_verified"] is False
    assert "credentials" not in result and "api_key" not in result["configuration"]
    assert "access_token" not in result["configuration"].get("parameters", {})
    if kind == "website":
        assert result["configuration"]["collection_permission_confirmed"] is False


def test_tiktok_post_cursor_and_epoch_mapping(context, monkeypatch):
    settings = context[0].state.settings
    config = build(
        "tiktok",
        TemplateParameters(keyword="TEST_ONLY", start_date=date(2026, 10, 1), end_date=date(2026, 10, 20)),
    )["configuration"]
    record = {
        "kind": "tiktok",
        "configuration": config,
        "encrypted_credentials": credential_cipher(settings)
        .encrypt(json.dumps({"token": "TEST_ONLY_NEVER_LIVE_TOKEN"}).encode())
        .decode(),
    }
    calls = []

    def fixture(method, url, hosts, **kwargs):
        calls.append(kwargs)
        return json.dumps(
            {
                "data": {
                    "videos": [
                        {"id": 9007199254740993, "video_description": "TEST_ONLY", "create_time": 1790812800}
                    ],
                    "cursor": 100,
                    "search_id": "test-search",
                    "has_more": True,
                }
            }
        ).encode(), 200

    monkeypatch.setattr("pantau.connectors.request_public", fixture)
    rows, cursor = fetch_source(record, settings, {"cursor": 50, "search_id": "test-search"})
    assert calls[0]["body"]["cursor"] == 50 and "cursor" not in calls[0]["params"]
    assert rows[0]["published_at"].endswith("+00:00") and rows[0]["platform"] == "TikTok"
    assert cursor == {"cursor": 100, "search_id": "test-search"}
    assert config["body"].get("cursor") is None
    assert "TEST_ONLY_NEVER_LIVE_TOKEN" not in json.dumps(rows)
    cleaned = scrub_response(
        {"TEST_ONLY_NEVER_LIVE_TOKEN": "secret echo", "echo": "TEST_ONLY_NEVER_LIVE_TOKEN"},
        {"token": "TEST_ONLY_NEVER_LIVE_TOKEN"},
    )
    assert "TEST_ONLY_NEVER_LIVE_TOKEN" not in json.dumps(cleaned)


def test_website_permission_robots_and_plain_text(monkeypatch):
    from pantau import website_collector as collector

    settings = SimpleNamespace(pantau_source_allowed_hosts="example.test")
    collector._states.clear()
    calls = []

    def fetch(method, url, hosts, **kwargs):
        calls.append(url)
        if url.endswith("/robots.txt"):
            return b"User-agent: *\nDisallow: /private/*\nAllow: /public\n", 200
        return (
            b"<html><title>TEST_ONLY title</title><script>secret-script</script>"
            b"<form>private-form</form><article><p>TEST_ONLY public article.</p>"
            b'<time datetime="2026-10-01T10:00:00+07:00"></time></article></html>',
            200,
        )

    monkeypatch.setattr(collector.time, "sleep", lambda seconds: None)
    config = {"url": "https://example.test/public/article", "collection_permission_confirmed": False}
    with pytest.raises(ApiError, match="permission|izin"):
        collector.collect_page(config, settings, fetch)
    assert calls == []
    config["collection_permission_confirmed"] = True
    rows = collector.collect_page(config, settings, fetch)
    assert len(rows) == 1 and rows[0]["robots_checked"]
    assert "secret-script" not in rows[0]["text"] and "private-form" not in rows[0]["text"]
    assert rows[0]["published_at"] == "2026-10-01T10:00:00+07:00"
    with pytest.raises(ApiError) as denied:
        collector.collect_page(config | {"url": "https://example.test/private/profile"}, settings, fetch)
    assert denied.value.code == "ROBOTS_DENIED"
    assert not any("private" in url for url in calls)
