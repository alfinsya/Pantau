"""Bounded chart data from pinned authorized revisions. No frontend analytical fixtures."""

import copy
import json
import re
import threading
import time
from collections import OrderedDict
from functools import wraps
from uuid import UUID

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import Connection

from pantau.auth import connection
from pantau.data_studio import load_rows
from pantau.datasets_v2 import dataset, revision
from pantau.errors import ApiError
from pantau.preparation import json_rows
from pantau.schemas import Input

router = APIRouter(prefix="/v1/projects/{project_id}/datasets/{dataset_id}")
_chart_slots = threading.BoundedSemaphore(2)
_cache_lock = threading.Lock()
_chart_cache = OrderedDict()


def bounded_chart(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if not _chart_slots.acquire(blocking=False):
            raise ApiError(
                429, "ANALYTICS_BUSY", "Dua perhitungan grafik sedang berjalan; coba kembali.", True
            )
        try:
            return function(*args, **kwargs)
        finally:
            _chart_slots.release()

    return wrapped


CHART_TYPES = {
    "kpi",
    "bar",
    "horizontal_bar",
    "grouped_bar",
    "stacked_bar",
    "line",
    "area",
    "pie",
    "donut",
    "scatter",
    "bubble",
    "histogram",
    "boxplot",
    "heatmap",
    "calendar_heatmap",
    "radar",
    "gauge",
    "funnel",
    "sankey",
    "treemap",
    "sunburst",
    "wordcloud",
    "network",
    "waterfall",
    "candlestick",
    "geographic",
    "choropleth",
    "geographic_heatmap",
    "marker_map",
    "table",
    "pivot",
}


class ChartQuery(Input):
    revision_id: UUID
    dimension: str = Field(max_length=100)
    metric: str | None = Field(None, max_length=100)
    grouping: str | None = Field(None, max_length=100)
    aggregation: str = "count"
    filter_column: str | None = Field(None, max_length=100)
    filter_value: str | None = Field(None, max_length=200)
    descending: bool = True
    date_from: str | None = Field(None, max_length=40)
    date_to: str | None = Field(None, max_length=40)
    filters: dict[str, str] = Field(default_factory=dict, max_length=5)


@router.post("/chart-data")
@bounded_chart
def chart_data(
    project_id: UUID,
    dataset_id: UUID,
    body: ChartQuery,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    p, d = dataset(conn, request, project_id, dataset_id)
    r = revision(conn, dataset_id, body.revision_id)
    cache_key = (str(project_id), str(dataset_id), r["checksum"], body.model_dump_json())
    with _cache_lock:
        cached = _chart_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 120:
            _chart_cache.move_to_end(cache_key)
            return copy.deepcopy(cached[1])
    fields = [body.dimension, body.metric, body.grouping, body.filter_column]
    if any(c and c not in r["columns"] for c in fields) or body.aggregation not in {
        "count",
        "sum",
        "mean",
        "min",
        "max",
        "median",
        "unique",
    }:
        raise ApiError(422, "INVALID_CHART_QUERY", "Kolom atau agregasi tidak tersedia.")
    frame = pd.DataFrame(load_rows(conn, r["id"]))
    if any(key not in r["columns"] or len(value) > 200 for key, value in body.filters.items()):
        raise ApiError(422, "INVALID_CHART_FILTER", "Kolom/nilai filter grafik tidak valid.")
    for key, value in body.filters.items():
        frame = frame.loc[
            ~frame[key].isin(["positive", "negative", "neutral"])
            if key == "sentiment" and value == "unknown"
            else frame[key].astype(str) == value
        ].copy()
    if body.filter_column and body.filter_value is not None:
        frame = frame.loc[frame[body.filter_column].astype(str) == body.filter_value].copy()
    if body.date_from or body.date_to:
        if "published_at" not in frame:
            raise ApiError(422, "DATE_COLUMN_REQUIRED", "Filter tanggal memerlukan published_at.")
        try:
            if any(
                value and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
                for value in (body.date_from, body.date_to)
            ) or (body.date_from and body.date_to and body.date_from > body.date_to):
                raise ValueError
            dates = pd.to_datetime(frame["published_at"], utc=True, errors="raise")
            if body.date_from:
                frame = frame.loc[dates >= pd.Timestamp(body.date_from, tz=p["timezone"])].copy()
            if body.date_to:
                frame = frame.loc[
                    dates < pd.Timestamp(body.date_to, tz=p["timezone"]) + pd.DateOffset(days=1)
                ].copy()
        except (ValueError, TypeError):
            raise ApiError(
                422,
                "INVALID_DATE_RANGE",
                "Gunakan tanggal YYYY-MM-DD; batas akhir inklusif dalam timezone proyek.",
            ) from None
    dimension = body.dimension
    preview_frame = frame.copy(deep=False)
    frame[dimension] = frame[dimension].map(
        lambda x: (
            "(kosong)"
            if x is None
            else json.dumps(x, sort_keys=True, ensure_ascii=False)
            if isinstance(x, (dict, list))
            else str(x)
        )
    )
    keys = [dimension] + ([body.grouping] if body.grouping and body.grouping != dimension else [])
    numeric = (
        pd.to_numeric(frame[body.metric], errors="coerce").replace([np.inf, -np.inf], np.nan)
        if body.metric
        else None
    )
    if body.aggregation == "count":
        grouped = frame.groupby(keys, dropna=False).size().reset_index(name="_metric")
    else:
        if not body.metric or body.metric in keys:
            raise ApiError(422, "METRIC_REQUIRED", "Agregasi memerlukan kolom metric terpisah dari dimensi.")
        if body.aggregation == "unique":
            frame["_value"] = frame[body.metric].astype(str)
            grouped = frame.groupby(keys, dropna=False)["_value"].nunique().reset_index(name="_metric")
        else:
            if not numeric.notna().any():
                raise ApiError(422, "NUMERIC_REQUIRED", "Metric tidak memiliki nilai numerik valid.")
            frame["_value"] = numeric
            grouped = (
                frame.groupby(keys, dropna=False)["_value"].agg(body.aggregation).reset_index(name="_metric")
            )
    groups_total = len(grouped)
    if body.aggregation == "count":
        marginal = frame.groupby(dimension, dropna=False).size().reset_index(name="_metric")
    elif body.aggregation == "unique":
        marginal = frame.groupby(dimension, dropna=False)["_value"].nunique().reset_index(name="_metric")
    else:
        marginal = (
            frame.groupby(dimension, dropna=False)["_value"].agg(body.aggregation).reset_index(name="_metric")
        )
    marginal = marginal.sort_values("_metric", ascending=not body.descending, kind="stable").head(200)
    grouped = grouped.sort_values("_metric", ascending=not body.descending, kind="stable").head(200)
    groups = [
        {
            "name": str(v[dimension]),
            "group": str(v[body.grouping]) if body.grouping and body.grouping != dimension else "",
            "value": None if pd.isna(v["_metric"]) else float(v["_metric"]),
        }
        for v in grouped.to_dict("records")
    ]
    histogram, boxes, points, ohlc = [], [], [], []
    if numeric is not None and numeric.notna().any():
        values = numeric.dropna().to_numpy(dtype=float)
        counts, edges = np.histogram(values, bins=min(30, max(1, int(np.sqrt(len(values))))))
        histogram = [
            {"name": f"{a:.4g}–{b:.4g}", "value": int(n)}
            for a, b, n in zip(edges[:-1], edges[1:], counts, strict=True)
        ]
        q1, median, q3 = np.quantile(values, [0.25, 0.5, 0.75])
        inliers = values[(values >= q1 - 1.5 * (q3 - q1)) & (values <= q3 + 1.5 * (q3 - q1))]
        boxes = (
            [float(inliers.min()), float(q1), float(median), float(q3), float(inliers.max())]
            if len(inliers)
            else []
        )
        xnumeric = pd.to_numeric(frame[dimension], errors="coerce")
        pairs = pd.DataFrame({"x": xnumeric, "y": numeric}).replace([np.inf, -np.inf], np.nan).dropna()
        points = pairs.iloc[
            np.linspace(0, max(0, len(pairs) - 1), min(1000, len(pairs)), dtype=int)
        ].values.tolist()
        if dimension == "published_at":
            try:
                series = (
                    pd.DataFrame(
                        {"date": pd.to_datetime(frame[dimension], utc=True, errors="raise"), "value": numeric}
                    )
                    .dropna()
                    .sort_values("date")
                )
                series["day"] = series["date"].dt.tz_convert(p["timezone"]).dt.strftime("%Y-%m-%d")
                candles = series.groupby("day")["value"].agg(["first", "last", "min", "max"])
                ohlc = [
                    {
                        "date": day,
                        "values": [
                            float(row["first"]),
                            float(row["last"]),
                            float(row["min"]),
                            float(row["max"]),
                        ],
                    }
                    for day, row in candles.tail(200).iterrows()
                ]
            except (ValueError, TypeError):
                ohlc = []
    words = {}
    if dimension in {"text", "content", "title", "description"}:
        stop = {
            "dan",
            "yang",
            "untuk",
            "dari",
            "pada",
            "dengan",
            "the",
            "and",
            "for",
            "that",
            "this",
            "atau",
            "adalah",
        }
        for value in frame[dimension].dropna():
            for word in re.findall(r"[^\W\d_]{3,30}", str(value).casefold()):
                if word not in stop:
                    words[word] = words.get(word, 0) + 1
    result = {
        "revision_id": r["id"],
        "checksum": r["checksum"],
        "is_synthetic": d["is_synthetic"],
        "timezone": p["timezone"],
        "filtered_rows": len(frame),
        "aggregation": body.aggregation,
        "dimension": dimension,
        "metric": body.metric,
        "grouping": body.grouping,
        "groups": groups,
        "dimension_groups": [
            {"name": str(v[dimension]), "value": None if pd.isna(v["_metric"]) else float(v["_metric"])}
            for v in marginal.to_dict("records")
        ],
        "group_count": groups_total,
        "groups_truncated": groups_total > 200,
        "histogram": histogram,
        "boxplot": boxes,
        "points": points,
        "ohlc": ohlc,
        "words": [{"name": w, "value": n} for w, n in sorted(words.items(), key=lambda v: -v[1])[:150]],
        "preview": json_rows(preview_frame.head(100)),
        "columns": r["columns"],
    }
    if len(json.dumps(result, default=str).encode()) <= 2_000_000:
        with _cache_lock:
            _chart_cache[cache_key] = (time.monotonic(), copy.deepcopy(result))
            _chart_cache.move_to_end(cache_key)
            while len(_chart_cache) > 16:
                _chart_cache.popitem(last=False)
    return result
