"""Version-pinned preparation and EDA, computed only from authorized records."""

import json
from uuid import UUID

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from scipy.stats import gaussian_kde
from sqlalchemy import Connection, text

from pantau.accounts import audit
from pantau.auth import connection
from pantau.datasets_v2 import dataset, revision, scope, write_revision
from pantau.errors import ApiError
from pantau.preparation import apply_steps
from pantau.schemas import Input

router = APIRouter(prefix="/v1/projects/{project_id}/datasets/{dataset_id}")


def load_rows(conn, rid):
    return list(
        conn.execute(
            text("SELECT data FROM analytical_records WHERE revision_id=:r ORDER BY row_number LIMIT 50001"),
            {"r": rid},
        ).scalars()
    )


class Step(Input):
    operation: str = Field(max_length=40)
    column: str | None = Field(None, max_length=100)
    value: str | float | bool | None = None
    options: dict = Field(default_factory=dict)


class Pipeline(Input):
    revision_id: UUID
    steps: list[Step] = Field(min_length=1, max_length=30)
    secondary_dataset_id: UUID | None = None
    secondary_revision_id: UUID | None = None


@router.post("/prepare/preview")
@router.post("/prepare/apply", status_code=201)
def prepare(
    project_id: UUID,
    dataset_id: UUID,
    body: Pipeline,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    _, d = dataset(conn, request, project_id, dataset_id)
    scope(conn, request, project_id, True)
    r = revision(conn, dataset_id, body.revision_id)
    if any(step.operation == "sentiment" for step in body.steps):
        raise ApiError(
            409,
            "SENTIMENT_BACKGROUND_REQUIRED",
            "Gunakan Sentiment Analysis untuk inference melalui worker, bukan request preview sinkron.",
        )
    secondary, secondary_ref = None, None
    if body.secondary_dataset_id:
        _, other = dataset(conn, request, project_id, body.secondary_dataset_id)
        s = revision(conn, other["id"], body.secondary_revision_id)
        secondary = load_rows(conn, s["id"])
        secondary_ref = {
            "dataset_id": str(other["id"]),
            "revision_id": str(s["id"]),
            "checksum": s["checksum"],
        }
        if other["is_synthetic"] != d["is_synthetic"]:
            raise ApiError(
                422, "MIXED_PROVENANCE", "Pisahkan data sintetis dan data asli sebelum join/merge."
            )
    raw = load_rows(conn, r["id"])
    result, history = apply_steps(raw, [s.model_dump() for s in body.steps], secondary)
    if d["is_synthetic"]:
        # Derived aggregates keep explicit synthetic provenance, including every record.
        for row in result:
            row.update(
                {
                    k: raw[0].get(k)
                    for k in ("source_type", "generation_timestamp", "seed_version", "provenance")
                }
            )
            row["is_synthetic"] = True
    transformation = {
        "engine": "pantau-preparation-v1",
        "parent_revision": str(r["id"]),
        "parent_checksum": r["checksum"],
        "steps": history,
        "secondary": secondary_ref,
    }
    if request.url.path.endswith("/preview"):
        return {
            "revision_id": r["id"],
            "input_rows": len(raw),
            "output_rows": len(result),
            "before": raw[:10],
            "after": result[:10],
            "history": history,
            "persisted": False,
        }
    written = write_revision(conn, d, result, transformation)
    audit(
        conn,
        request.state.identity["subject"],
        "dataset_transformed",
        {"dataset_id": str(dataset_id), "revision_id": str(written["revision_id"]), "steps": len(history)},
    )
    return written


@router.get("/eda")
def eda(
    project_id: UUID,
    dataset_id: UUID,
    request: Request,
    revision_id: UUID | None = None,
    column: str | None = Query(None, max_length=100),
    x: str | None = Query(None, max_length=100),
    y: str | None = Query(None, max_length=100),
    conn: Connection = Depends(connection, scope="function"),
):
    p, d = dataset(conn, request, project_id, dataset_id)
    r = revision(conn, dataset_id, revision_id)
    frame = pd.DataFrame(load_rows(conn, r["id"]))
    profile, numeric = [], {}
    for name in frame.columns:
        series = frame[name]
        missing = series.isna() | series.map(lambda v: isinstance(v, str) and not v.strip())
        numbers = pd.to_numeric(series.where(~missing), errors="coerce")
        numbers = numbers.where(np.isfinite(numbers))
        nonmissing = int((~missing).sum())
        number_count = int(numbers.notna().sum())
        kind = "number" if number_count == nonmissing and nonmissing else "categorical"
        if kind == "number":
            numeric[name] = numbers
        canon = series.map(lambda v: json.dumps(v, sort_keys=True, default=str))
        modes = canon[~missing].value_counts()
        profile.append(
            {
                "column": name,
                "type": kind,
                "missing": int(missing.sum()),
                "non_missing": nonmissing,
                "numeric_count": number_count,
                "unique": int(canon[~missing].nunique()),
                "mode": json.loads(modes.index[0]) if len(modes) else None,
                "mode_count": int(modes.iloc[0]) if len(modes) else 0,
            }
        )
    selected = column or (next(iter(numeric)) if numeric else str(frame.columns[0]))
    if selected not in frame or (x and x not in frame) or (y and y not in frame):
        raise ApiError(422, "INVALID_COLUMN", "Kolom tidak tersedia.")
    stats, histogram, density, box, outliers = None, [], [], None, []
    if selected in numeric:
        values = numeric[selected].dropna().to_numpy(dtype=float)
        if len(values):
            q1, median, q3 = np.quantile(values, [0.25, 0.5, 0.75])
            low, high = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
            inliers = values[(values >= low) & (values <= high)]
            stats = {
                "mean": float(np.mean(values)),
                "median": float(median),
                "minimum": float(values.min()),
                "maximum": float(values.max()),
                "standard_deviation": float(np.std(values, ddof=1)) if len(values) > 1 else None,
                "q1": float(q1),
                "q3": float(q3),
                "outlier_count": int(((values < low) | (values > high)).sum()),
                "outlier_method": "Tukey_1.5_IQR",
                "numeric_count": len(values),
            }
            counts, edges = np.histogram(values, bins=min(30, max(1, int(np.sqrt(len(values))))))
            histogram = [
                {"lower": float(a), "upper": float(b), "count": int(n)}
                for a, b, n in zip(edges[:-1], edges[1:], counts, strict=True)
            ]
            box = (
                [float(inliers.min()), float(q1), float(median), float(q3), float(inliers.max())]
                if len(inliers)
                else None
            )
            outliers = [float(v) for v in values[(values < low) | (values > high)][:200]]
            if len(values) > 2 and np.std(values) > 0:
                grid = np.linspace(values.min(), values.max(), 100)
                kde = gaussian_kde(values)
                density = [[float(a), float(b)] for a, b in zip(grid, kde(grid), strict=True)]
    numeric_names = list(numeric)[:20]
    correlations = []
    if numeric_names:
        nframe = pd.DataFrame({k: numeric[k] for k in numeric_names})
        corr = nframe.corr(min_periods=3)
        for i, a in enumerate(numeric_names):
            for j, b in enumerate(numeric_names):
                v = corr.loc[a, b]
                correlations.append([i, j, float(v) if pd.notna(v) else None])
    categorical = (
        frame[selected].map(lambda v: json.dumps(v, sort_keys=True, default=str)).value_counts().head(30)
    )
    scatter = []
    if x in numeric and y in numeric:
        pair = pd.DataFrame({"x": numeric[x], "y": numeric[y]}).dropna()
        scatter = pair.iloc[
            np.linspace(0, max(0, len(pair) - 1), min(1000, len(pair)), dtype=int)
        ].values.tolist()
    return {
        "revision_id": r["id"],
        "checksum": r["checksum"],
        "is_synthetic": d["is_synthetic"],
        "row_count": len(frame),
        "timezone": p["timezone"],
        "columns": profile,
        "selected_column": selected,
        "statistics": stats,
        "histogram": histogram,
        "density": density,
        "boxplot": box,
        "outliers": outliers,
        "correlation_columns": numeric_names,
        "correlations": correlations,
        "categories": [{"name": str(json.loads(k)), "value": int(v)} for k, v in categorical.items()],
        "scatter": scatter,
        "scatter_sampling": "evenly_spaced_max_1000_in_row_order",
        "completeness": 1 - sum(c["missing"] for c in profile) / (len(frame) * len(frame.columns)),
    }


@router.get("/geography")
def geography(
    project_id: UUID,
    dataset_id: UUID,
    request: Request,
    revision_id: UUID | None = None,
    conn: Connection = Depends(connection, scope="function"),
    filters: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
):
    p, d = dataset(conn, request, project_id, dataset_id)
    r = revision(conn, dataset_id, revision_id)
    raw = load_rows(conn, r["id"])
    from pantau.record_filters import filter_records

    raw = filter_records(raw, r["columns"], p["timezone"], filters, date_from, date_to)
    points, regions, located = {}, {}, 0
    for row in raw:
        label = (
            row.get("sentiment")
            if str(row.get("sentiment")) in {"positive", "negative", "neutral"}
            else "unknown"
        )
        region = row.get("province") or row.get("region")
        if isinstance(region, str) and region.strip():
            entry = regions.setdefault(
                region[:100],
                {"name": region[:100], "total": 0, "positive": 0, "negative": 0, "neutral": 0, "unknown": 0},
            )
            entry["total"] += 1
            entry[label] += 1
        try:
            lat, lon = float(row["latitude"]), float(row["longitude"])
            if not np.isfinite([lat, lon]).all() or not -90 <= lat <= 90 or not -180 <= lon <= 180:
                continue
        except (ValueError, TypeError, KeyError):
            continue
        located += 1
        key = (round(lat, 3), round(lon, 3))
        entry = points.setdefault(
            key,
            {
                "latitude": key[0],
                "longitude": key[1],
                "total": 0,
                "positive": 0,
                "negative": 0,
                "neutral": 0,
                "unknown": 0,
            },
        )
        entry["total"] += 1
        entry[label] += 1
    return {
        "revision_id": r["id"],
        "is_synthetic": d["is_synthetic"],
        "total": len(raw),
        "located": located,
        "unlocated": len(raw) - located,
        "coordinate_precision": "0.001_degree_aggregate",
        "points": list(points.values())[:5000],
        "regions": list(regions.values()),
        "points_truncated": len(points) > 5000,
        "geocoding_performed": False,
    }
