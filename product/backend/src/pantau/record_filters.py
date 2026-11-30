"""Validated scalar/date filtering shared by bounded record-based visualizations."""

import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from pantau.errors import ApiError


def date_bounds(columns, zone, date_from=None, date_to=None):
    try:
        start = (
            datetime.combine(date.fromisoformat(date_from), datetime.min.time(), ZoneInfo(zone))
            if date_from
            else None
        )
        end = (
            datetime.combine(
                date.fromisoformat(date_to) + timedelta(days=1), datetime.min.time(), ZoneInfo(zone)
            )
            if date_to
            else None
        )
        if (start and end and start >= end) or ((start or end) and "published_at" not in columns):
            raise ValueError
        return start, end
    except (ValueError, TypeError, OverflowError):
        raise ApiError(
            422,
            "INVALID_RECORD_FILTER",
            "Rentang tanggal YYYY-MM-DD harus valid dan kolom published_at tersedia.",
        ) from None


def filter_records(rows, columns, zone, filters=None, date_from=None, date_to=None):
    try:
        if filters and len(filters) > 3000:
            raise ValueError
        criteria = json.loads(filters) if filters else {}
        if (
            not isinstance(criteria, dict)
            or len(criteria) > 5
            or any(
                key not in columns or not isinstance(value, str) or len(value) > 200
                for key, value in criteria.items()
            )
        ):
            raise ValueError
    except (ValueError, TypeError):
        raise ApiError(
            422,
            "INVALID_RECORD_FILTER",
            "Kolom filter dan rentang tanggal YYYY-MM-DD harus valid pada revisi terpin.",
        ) from None
    start, end = date_bounds(columns, zone, date_from, date_to)
    result = []
    for row in rows:
        if any(
            (str(row.get(key)) in {"positive", "negative", "neutral"})
            if key == "sentiment" and value == "unknown"
            else str(row.get(key, "")) != value
            for key, value in criteria.items()
        ):
            continue
        if start or end:
            value = row.get("published_at")
            if not value:
                continue
            try:
                stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            except ValueError:
                continue
            if not stamp.tzinfo or (start and stamp < start) or (end and stamp >= end):
                continue
        result.append(row)
    return result
