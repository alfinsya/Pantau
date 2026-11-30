"""M06 aggregation from immutable snapshot membership; no live data fallback."""

from collections import Counter
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text

LABELS = ("positive", "negative", "neutral", "unknown")


def aggregate_snapshot(conn, snapshot_id, filters, block_type):
    """Calculate one block; all rows reference versions pinned by the snapshot.

    Multi-brand grouping needs separate association semantics and is deliberately unavailable.
    """
    brands = filters["brand_ids"]
    if brands is not None and len(brands) > 1:
        return None
    rows = conn.execute(
        text("""SELECT v.published_at,a.label,m.source_id FROM snapshot_mentions m
            JOIN mention_versions v ON v.id=m.mention_version_id
            JOIN sentiment_assessments a ON a.id=m.assessment_id
            WHERE m.snapshot_id=:snapshot"""),
        {"snapshot": snapshot_id},
    ).mappings()
    counts = Counter()
    source_counts = Counter()
    days = {}
    zone = ZoneInfo(filters["timezone"])
    for row in rows:
        label = row["label"]
        if label not in LABELS:
            raise ValueError("INVALID_ASSESSMENT_LABEL")
        counts[label] += 1
        source_counts[str(row["source_id"])] += 1
        day = row["published_at"].astimezone(zone).date().isoformat()
        days.setdefault(day, Counter())[label] += 1
    total = sum(counts.values())
    values = {label: counts[label] for label in LABELS}
    if block_type == "overview":
        return {
            "kind": "overview",
            "schema_version": 1,
            "total": total,
            **values,
            "reach": None,
            "reach_reason": "NOT_CALCULATED",
        }
    if block_type == "sentiment":
        opinionated = counts["positive"] + counts["negative"]
        return {
            "kind": "sentiment",
            "schema_version": 1,
            **values,
            "opinionated": opinionated,
            "positive_share": counts["positive"] / opinionated if opinionated else None,
            "negative_share": counts["negative"] / opinionated if opinionated else None,
        }
    if block_type == "sources":
        return {
            "kind": "sources",
            "schema_version": 1,
            "sources": [
                {"source_id": source, "count": count} for source, count in sorted(source_counts.items())
            ],
        }
    if block_type == "trend":
        day = date.fromisoformat(filters["start_date"])
        end = date.fromisoformat(filters["end_date"])
        buckets = []
        while day <= end:
            key = day.isoformat()
            count = days.get(key, Counter())
            buckets.append(
                {"date": key, "total": sum(count.values()), **{label: count[label] for label in LABELS}}
            )
            day += timedelta(days=1)
        return {"kind": "trend", "schema_version": 1, "timezone": filters["timezone"], "buckets": buckets}
    raise ValueError("INVALID_BLOCK_TYPE")
