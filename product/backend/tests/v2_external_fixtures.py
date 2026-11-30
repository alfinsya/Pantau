"""TEST_ONLY protocol fixtures installed by guarded browser processes, never shipped in src."""

import json
from datetime import datetime, timedelta, timezone

SESSION_SECRET = "TEST_ONLY_BROWSER_RUNTIME_" + "x" * 64


def install():
    import pantau.ai_gateway as gateway
    import pantau.connectors as connectors

    original_fetch = connectors.request_public
    original_complete = gateway.complete

    def fetch(method, url, hosts, **kwargs):
        if url != "https://www.googleapis.com/pantau-test-fixture":
            return original_fetch(method, url, hosts, **kwargs)
        start = datetime(2026, 9, 1, tzinfo=timezone.utc)
        rows = [
            {
                "external_id": f"TEST_ONLY_{i:03d}",
                "text": f"TEST_ONLY public protocol fixture {i}",
                "x": i,
                "value": i * 3 + 7,
                "engagement": i * 11,
                "published_at": (start + timedelta(days=i)).isoformat(),
                "platform": "TEST_ONLY",
                "sentiment": "positive" if i % 2 else "negative",
                "sentiment_basis": "TEST_ONLY_fixture_assigned",
                "test_only": True,
            }
            for i in range(60)
        ]
        return json.dumps({"items": rows}).encode(), 200

    def complete(request, provider, prompt):
        if provider["model_id"] != "TEST_ONLY_Analyst_Protocol":
            return original_complete(request, provider, prompt)
        output = {
            "plan": ["Periksa schema dan kualitas data", "Gunakan metrik yang dihitung backend"],
            "findings": [{"metric_ref": "counts.total"}],
            "recommendations": ["Ini pengujian provider terkontrol, bukan integrasi live"],
            "widgets": ["kpi", "sentiment", "trend"],
        }
        if '"question": "TEST_ONLY preparation preview"' in prompt:
            output["preparation_steps"] = [{"operation": "remove_duplicates"}]
        return {
            "text": json.dumps(output),
            "model": provider["model_id"],
            "latency_ms": 1,
            "usage": {"total_tokens": 30},
        }

    connectors.request_public = fetch
    gateway.complete = complete
