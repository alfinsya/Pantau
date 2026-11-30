"""Bounded ML jobs with actual held-out evaluation and JSON model artifacts."""

import base64
import csv
import hashlib
import io
import json
from collections import Counter
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import numpy as np
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import Connection, text

from pantau.auth import connection
from pantau.datasets_v2 import dataset, revision, scope
from pantau.errors import ApiError
from pantau.schemas import Input

router = APIRouter(prefix="/v1/projects/{project_id}")


def finished_model(conn, project_id, run_id):
    row = (
        conn.execute(
            text("SELECT * FROM analytical_runs WHERE id=:id AND project_id=:p"),
            {"id": run_id, "p": project_id},
        )
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Eksperimen tidak ditemukan pada proyek ini.")
    if row["status"] != "succeeded":
        raise ApiError(409, "MODEL_NOT_AVAILABLE", "Eksperimen belum selesai.")
    return row


@router.get("/ml-runs/{run_id}/artifact")
def download_artifact(
    project_id: UUID, run_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    scope(conn, request, project_id)
    row = finished_model(conn, project_id, run_id)
    artifact = row["result"].get("artifact")
    if not artifact:
        raise ApiError(
            409, "ARTIFACT_UNAVAILABLE", "Eksperimen historis ini tidak menyimpan artifact portabel."
        )
    from pantau.accounts import audit

    audit(conn, request.state.identity["subject"], "model_artifact_downloaded", {"run_id": str(run_id)})
    # JSON envelope preserves feature order and provenance alongside portable model bytes.
    payload = {
        "run_id": str(run_id),
        "revision_id": str(row["revision_id"]),
        "kind": row["kind"],
        "is_synthetic_training": row["result"]["is_synthetic"],
        "configuration": {k: v for k, v in row["config"].items() if k != "actor_subject"},
        "artifact": artifact,
    }
    if artifact.get("model_base64"):
        payload["onnx_sha256"] = hashlib.sha256(base64.b64decode(artifact["model_base64"])).hexdigest()
    return Response(
        json.dumps(payload, ensure_ascii=False, allow_nan=False),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="pantau-model-{run_id}.json"'},
    )


@router.get("/ml-runs/{run_id}/export")
def export_predictions(
    project_id: UUID, run_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    scope(conn, request, project_id)
    row = finished_model(conn, project_id, run_id)
    result = row["result"]
    rows = result.get("predictions")
    preview = rows is None
    if preview:
        rows = result.get("evaluation_preview")
    if not rows:
        raise ApiError(
            409,
            "PREDICTIONS_UNAVAILABLE",
            "Gunakan inference data baru untuk model ini; tidak ada prediksi tersimpan.",
        )
    fields = list(rows[0]) + ["run_id", "revision_id", "is_synthetic_training", "evaluation_preview_only"]
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for item in rows:
        output = item | {
            "run_id": str(run_id),
            "revision_id": str(row["revision_id"]),
            "is_synthetic_training": result["is_synthetic"],
            "evaluation_preview_only": preview,
        }
        writer.writerow(
            {
                k: "'" + str(v) if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                for k, v in output.items()
            }
        )
    filename_kind = "evaluation-preview" if preview else "forecast"
    return Response(
        stream.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="pantau-{filename_kind}-{run_id}.csv"'},
    )


class Compare(Input):
    run_ids: list[UUID] = Field(min_length=2, max_length=10)


@router.post("/ml-runs/compare")
def compare_models(
    project_id: UUID,
    body: Compare,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    scope(conn, request, project_id)
    if len(set(body.run_ids)) != len(body.run_ids):
        raise ApiError(422, "DUPLICATE_RUN", "Pilih eksperimen yang berbeda.")
    rows = [finished_model(conn, project_id, identifier) for identifier in body.run_ids]
    signatures = {
        (
            str(row["revision_id"]),
            row["kind"],
            row["result"].get("seed", 42),
            row["result"].get("validation"),
            row["config"].get("test_fraction", 0.25),
            tuple(row["config"].get("features") or []),
            row["config"].get("target"),
            row["config"].get("forecast_metric"),
            json.dumps(row["config"].get("forecast_filter", {}), sort_keys=True),
            row["config"].get("date_column", "published_at"),
        )
        for row in rows
    }
    return {
        "comparable_protocol": len(signatures) == 1,
        "limitation": "Bandingkan hanya eksperimen dengan revisi, fitur, target, seed, dan protokol "
        "evaluasi sama. Performa bukan jaminan di luar dataset.",
        "items": [
            {
                "run_id": row["id"],
                "revision_id": row["revision_id"],
                "kind": row["kind"],
                "algorithm": row["result"]["algorithm"],
                "metrics": row["result"]["metrics"],
                "validation": row["result"].get("validation"),
                "is_synthetic": row["result"]["is_synthetic"],
            }
            for row in rows
        ],
    }


class Predict(Input):
    records: list[dict[str, float]] = Field(min_length=1, max_length=1000)


@router.post("/ml-runs/{run_id}/predict")
def predict(
    project_id: UUID,
    run_id: UUID,
    body: Predict,
    request: Request,
    conn: Connection = Depends(connection, scope="function"),
):
    scope(conn, request, project_id)
    row = (
        conn.execute(
            text("SELECT * FROM analytical_runs WHERE id=:id AND project_id=:p"),
            {"id": run_id, "p": project_id},
        )
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Model tidak ditemukan pada proyek ini.")
    if row["status"] != "succeeded" or row["kind"] == "forecast":
        raise ApiError(409, "MODEL_NOT_AVAILABLE", "Pilih model tabular yang selesai dilatih.")
    artifact = row["result"]["artifact"]
    if artifact.get("format") in {"onnx-v1", "cluster-centroids-v1", "dbscan-core-v1"}:
        from pantau.ml_algorithms import infer

        try:
            values = infer(artifact, body.records)
        except (KeyError, ValueError, TypeError):
            raise ApiError(
                422, "INVALID_FEATURES", "Fitur wajib numerik, finite, dan sesuai model."
            ) from None
        return {
            "run_id": run_id,
            "revision_id": row["revision_id"],
            "is_synthetic_training": row["result"]["is_synthetic"],
            "predictions": values,
        }
    try:
        X = np.asarray([[record[f] for f in artifact["features"]] for record in body.records])
        if not np.isfinite(X).all():
            raise ValueError
    except (KeyError, ValueError):
        raise ApiError(
            422, "INVALID_FEATURES", "Setiap record wajib memiliki fitur numerik model yang valid."
        ) from None
    scaled = (X - np.asarray(artifact["mean"])) / np.asarray(artifact["scale"])
    if row["kind"] == "clustering":
        centers = np.asarray(artifact["centers"])
        output = np.argmin(np.sum((scaled[:, None, :] - centers[None, :, :]) ** 2, axis=2), axis=1).tolist()
    elif row["kind"] == "regression":
        output = (scaled @ np.asarray(artifact["coefficients"]) + artifact["intercept"]).tolist()
    else:
        scores = scaled @ np.asarray(artifact["coefficients"]).T + np.asarray(artifact["intercept"])
        indices = (scores[:, 0] > 0).astype(int) if scores.shape[1] == 1 else np.argmax(scores, axis=1)
        output = [artifact["classes"][int(i)] for i in indices]
    return {
        "run_id": run_id,
        "revision_id": row["revision_id"],
        "is_synthetic_training": row["result"]["is_synthetic"],
        "predictions": output,
    }


class Run(Input):
    dataset_id: UUID
    revision_id: UUID
    kind: str
    features: list[str] = Field(default_factory=list, max_length=20)
    target: str | None = Field(None, max_length=100)
    horizon: int = Field(7, ge=1, le=30)
    algorithm: str | None = Field(None, max_length=50)
    hyperparameters: dict = Field(default_factory=dict)
    validation: str = "holdout"
    test_fraction: float = Field(0.25, ge=0.1, le=0.4)
    folds: int = Field(3, ge=2, le=5)
    tune: bool = False
    seed: int = Field(42, ge=0, le=2147483647)
    date_column: str = Field("published_at", max_length=100)
    forecast_metric: str | None = Field(None, max_length=100)
    forecast_filter: dict[str, str] = Field(default_factory=dict, max_length=5)


@router.post("/ml-runs", status_code=202)
def queue(
    project_id: UUID, body: Run, request: Request, conn: Connection = Depends(connection, scope="function")
):
    p, d = dataset(conn, request, project_id, body.dataset_id)
    scope(conn, request, project_id, True)
    r = revision(conn, d["id"], body.revision_id)
    validate_run(body, r)
    return enqueue_run(conn, p, body, r, request.state.identity["subject"])


def validate_run(body, r):
    if body.kind not in {"forecast", "classification", "regression", "clustering"}:
        raise ApiError(422, "INVALID_TASK", "Task tidak didukung.")
    if any(key not in r["columns"] or len(value) > 200 for key, value in body.forecast_filter.items()) or (
        body.kind != "forecast" and body.forecast_filter
    ):
        raise ApiError(
            422, "INVALID_FORECAST_FILTER", "Filter forecast harus memakai kolom pada revisi sumber."
        )
    if body.kind == "forecast" and (
        body.date_column not in r["columns"]
        or (body.forecast_metric and body.forecast_metric not in r["columns"])
    ):
        raise ApiError(422, "INVALID_FORECAST_COLUMNS", "Pilih kolom tanggal dan metric pada revisi sumber.")
    if (
        body.kind == "forecast"
        and (body.forecast_filter or body.forecast_metric or body.date_column != "published_at")
        and not body.algorithm
    ):
        body.algorithm = "exponential_smoothing"
    from pantau.ml_algorithms import ALGORITHMS

    if body.algorithm and body.algorithm not in ALGORITHMS[body.kind]:
        raise ApiError(422, "INVALID_ALGORITHM", "Algoritma tidak sesuai task.")
    if body.validation not in {"holdout", "cross_validation", "chronological"}:
        raise ApiError(422, "INVALID_VALIDATION", "Validation tidak didukung.")
    if not body.algorithm and (body.hyperparameters or body.tune or body.validation != "holdout"):
        body.algorithm = {
            "classification": "logistic_regression",
            "regression": "ridge",
            "clustering": "kmeans",
            "forecast": "exponential_smoothing",
        }[body.kind]
    if body.kind in {"forecast", "clustering"} and (body.tune or body.validation == "cross_validation"):
        raise ApiError(
            422,
            "UNSUPPORTED_VALIDATION",
            "Tuning/CV tersedia untuk supervised learning; forecasting memakai chronological "
            "holdout dan backtest.",
        )
    if body.kind == "forecast" and body.algorithm:
        from pantau.ml_algorithms import forecast_parameters

        try:
            forecast_parameters(body.algorithm, body.hyperparameters)
        except ValueError:
            raise ApiError(
                422,
                "INVALID_FORECAST_PARAMETERS",
                "Parameter forecast tidak sesuai algoritma atau melewati batas.",
            ) from None
    if len(json.dumps(body.hyperparameters)) > 2000 or len(set(body.features)) != len(body.features):
        raise ApiError(422, "INVALID_PARAMETERS", "Hyperparameter terlalu besar atau fitur duplikat.")
    if body.kind != "forecast" and (
        not body.features or any(c not in r["columns"] for c in body.features) or body.target in body.features
    ):
        raise ApiError(
            422, "INVALID_FEATURES", "Pilih fitur yang tersedia; target tidak boleh menjadi fitur."
        )
    if body.kind in {"classification", "regression"} and body.target not in r["columns"]:
        raise ApiError(422, "INVALID_TARGET", "Target tidak tersedia.")


def enqueue_run(conn, p, body, r, actor_subject, origin=None):
    project_id = p["id"]
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:p,0))"), {"p": "ml-queue:" + str(project_id)}
    )
    outstanding = conn.execute(
        text("SELECT count(*) FROM analytical_runs WHERE project_id=:p AND status IN ('queued','running')"),
        {"p": project_id},
    ).scalar_one()
    if outstanding >= 3:
        raise ApiError(429, "TRAINING_QUEUE_FULL", "Tunggu job proyek yang sedang berjalan selesai.")
    rid = uuid4()
    from pantau.accounts import audit

    audit(
        conn,
        actor_subject,
        "training_queued",
        {"run_id": str(rid), "revision_id": str(r["id"]), "kind": body.kind},
    )
    conn.execute(
        text(
            (
                "INSERT INTO analytical_runs(id,workspace_id,project_id,revision_id,kind,sta"
                "tus,config) VALUES(:id,:w,:p,:r,:k,'queued',CAST(:c AS jsonb))"
            )
        ),
        {
            "id": rid,
            "w": p["workspace_id"],
            "p": project_id,
            "r": r["id"],
            "k": body.kind,
            "c": json.dumps(
                body.model_dump(mode="json")
                | {"timezone": p["timezone"], "actor_subject": str(actor_subject)}
                | (origin or {})
            ),
        },
    )
    return {"id": rid, "status": "queued"}


@router.get("/ml-runs")
def runs(project_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")):
    scope(conn, request, project_id)
    values = [
        dict(r)
        for r in conn.execute(
            text("SELECT * FROM analytical_runs WHERE project_id=:p ORDER BY created_at DESC LIMIT 50"),
            {"p": project_id},
        ).mappings()
    ]
    for value in values:
        if value.get("result") and value["result"].get("artifact"):
            value["result"]["artifact"] = {
                k: v
                for k, v in value["result"]["artifact"].items()
                if k not in {"model_base64", "training_series", "cores"}
            }
    return values


@router.get("/ml-runs/{run_id}")
def run_detail(
    project_id: UUID, run_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    scope(conn, request, project_id)
    row = (
        conn.execute(
            text("SELECT * FROM analytical_runs WHERE id=:id AND project_id=:p"),
            {"id": run_id, "p": project_id},
        )
        .mappings()
        .first()
    )
    if not row:
        raise ApiError(404, "NOT_FOUND", "Eksperimen tidak ditemukan pada proyek ini.")
    value = dict(row)
    if value.get("result") and value["result"].get("artifact"):
        value["result"]["artifact"] = {
            key: item
            for key, item in value["result"]["artifact"].items()
            if key not in {"model_base64", "training_series", "cores"}
        }
    return value


def calculate(rows, kind, config):
    if config.get("algorithm"):
        from pantau.ml_algorithms import train

        return train(rows, kind, config)
    from sklearn.cluster import KMeans
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.metrics import (
        accuracy_score,
        f1_score,
        mean_absolute_error,
        mean_squared_error,
        r2_score,
        silhouette_score,
    )
    from sklearn.model_selection import train_test_split
    from sklearn.preprocessing import StandardScaler
    from statsmodels.tsa.holtwinters import SimpleExpSmoothing

    if kind == "forecast":
        days = Counter(
            datetime.fromisoformat(row["published_at"]).date().isoformat()
            for row in rows
            if row.get("published_at")
        )
        if len(days) < 14:
            raise ValueError("INSUFFICIENT_DAILY_HISTORY")
        first = datetime.fromisoformat(min(days))
        last = datetime.fromisoformat(max(days))
        dates = [(first + timedelta(days=i)).date().isoformat() for i in range((last - first).days + 1)]
        if len(dates) > 3650:
            raise ValueError("HISTORY_LIMIT")
        y = np.array([days[d] for d in dates], dtype=float)
        split = max(7, int(len(y) * 0.8))
        test = y[split:]
        fitted = SimpleExpSmoothing(y[:split], initialization_method="estimated").fit()
        held = fitted.forecast(len(test))
        final = SimpleExpSmoothing(y, initialization_method="estimated").fit()
        predictions = final.forecast(config.get("horizon", 7))
        return {
            "algorithm": "simple_exponential_smoothing",
            "validation": "chronological_80_20",
            "seed": 42,
            "metrics": {
                "mae": float(mean_absolute_error(test, held)),
                "rmse": float(np.sqrt(mean_squared_error(test, held))),
            },
            "history": [{"date": d, "value": int(v)} for d, v in zip(dates, y, strict=True)],
            "predictions": [
                {"date": (last + timedelta(days=i + 1)).date().isoformat(), "value": float(v)}
                for i, v in enumerate(predictions)
            ],
            "artifact": {
                "format": "json-parameters-v1",
                "smoothing_level": float(final.params["smoothing_level"]),
                "level": float(final.level[-1]),
            },
            "limitations": [
                "Forecasts mention volume, not candidate outcomes.",
                "No calibrated prediction interval.",
                "Synthetic source remains synthetic.",
            ],
        }
    features = config["features"]
    target = config.get("target")
    clean = []
    for row in rows:
        try:
            x = [float(row[c]) for c in features]
            if not all(np.isfinite(v) for v in x) or (target and row.get(target) is None):
                continue
            clean.append((x, row.get(target)))
        except (KeyError, TypeError, ValueError):
            continue
    if len(clean) < 20:
        raise ValueError("INSUFFICIENT_NUMERIC_ROWS")
    X = np.asarray([row[0] for row in clean])
    scaler = StandardScaler()
    if kind == "clustering":
        scaled = scaler.fit_transform(X)
        if len(np.unique(scaled, axis=0)) < 3:
            raise ValueError("INSUFFICIENT_UNIQUE_ROWS")
        model = KMeans(n_clusters=3, random_state=42, n_init=10).fit(scaled)
        return {
            "algorithm": "kmeans",
            "seed": 42,
            "rows_used": len(clean),
            "metrics": {
                "silhouette": float(
                    silhouette_score(
                        scaled, model.labels_, sample_size=min(len(clean), 5000), random_state=42
                    )
                )
            },
            "artifact": {
                "features": features,
                "mean": scaler.mean_.tolist(),
                "scale": scaler.scale_.tolist(),
                "centers": model.cluster_centers_.tolist(),
            },
        }
    y = (
        np.asarray([str(row[1]) for row in clean])
        if kind == "classification"
        else np.asarray([float(row[1]) for row in clean])
    )
    if kind == "classification" and (len(set(y)) < 2 or min(Counter(y).values()) < 3):
        raise ValueError("INSUFFICIENT_CLASSES")
    train, test = train_test_split(
        np.arange(len(X)), test_size=0.25, random_state=42, stratify=y if kind == "classification" else None
    )
    Xtrain = scaler.fit_transform(X[train])
    Xtest = scaler.transform(X[test])
    model = LogisticRegression(max_iter=300, random_state=42) if kind == "classification" else Ridge(alpha=1)
    model.fit(Xtrain, y[train])
    prediction = model.predict(Xtest)
    metrics = (
        {
            "accuracy": float(accuracy_score(y[test], prediction)),
            "f1_weighted": float(f1_score(y[test], prediction, average="weighted")),
        }
        if kind == "classification"
        else {
            "mae": float(mean_absolute_error(y[test], prediction)),
            "rmse": float(np.sqrt(mean_squared_error(y[test], prediction))),
            "r2": float(r2_score(y[test], prediction)),
        }
    )
    artifact = {
        "features": features,
        "mean": scaler.mean_.tolist(),
        "scale": scaler.scale_.tolist(),
        "coefficients": model.coef_.tolist(),
        "intercept": np.asarray(model.intercept_).tolist(),
    }
    if kind == "classification":
        artifact["classes"] = model.classes_.tolist()
    return {
        "algorithm": "logistic_regression" if kind == "classification" else "ridge",
        "validation": "stratified_holdout_25_percent"
        if kind == "classification"
        else "random_holdout_25_percent",
        "seed": 42,
        "rows_used": len(clean),
        "train_rows": len(train),
        "test_rows": len(test),
        "metrics": metrics,
        "artifact": artifact,
        "limitations": [
            "Model is evaluated only on the selected dataset; metrics do not establish real-world validity."
        ],
    }


def run_once(engine, settings=None):
    with engine.begin() as conn:
        row = (
            conn.execute(
                text("""SELECT * FROM analytical_runs WHERE status='queued' OR
            (status='running' AND started_at<now()-interval '10 minutes') ORDER BY created_at FOR 
UPDATE SKIP LOCKED LIMIT 1""")
            )
            .mappings()
            .first()
        )
        if not row:
            return False
        job = dict(row)
        lease = conn.execute(
            text(
                (
                    "UPDATE analytical_runs SET status='running',started_at=clock_timestamp(),er"
                    "ror_code=NULL WHERE id=:id RETURNING started_at"
                )
            ),
            {"id": job["id"]},
        ).scalar_one()
    try:
        with engine.connect() as conn:
            from pantau.job_permissions import assert_job_actor

            assert_job_actor(
                conn, job["config"].get("actor_subject"), job["workspace_id"], settings, job["project_id"]
            )
            rows = list(
                conn.execute(
                    text(
                        "SELECT data FROM analytical_records WHERE revision_id=:r "
                        "ORDER BY row_number LIMIT 50001"
                    ),
                    {"r": job["revision_id"]},
                ).scalars()
            )
            source = (
                conn.execute(
                    text(
                        (
                            "SELECT d.is_synthetic,r.checksum FROM analytical_revisions r JOIN analytica"
                            "l_datasets d ON d.id=r.dataset_id WHERE r.id=:r"
                        )
                    ),
                    {"r": job["revision_id"]},
                )
                .mappings()
                .one()
            )
        if len(rows) > 50000:
            raise ValueError("ROW_LIMIT")
        from pantau.ml_process import isolated_calculate

        result = isolated_calculate(rows, job, engine)
        result.update(
            {
                "revision_id": str(job["revision_id"]),
                "checksum": source["checksum"],
                "is_synthetic": source["is_synthetic"],
            }
        )
        encoded = json.dumps(result, allow_nan=False)
        with engine.begin() as conn:
            assert_job_actor(
                conn, job["config"].get("actor_subject"), job["workspace_id"], settings, job["project_id"]
            )
            if not conn.execute(
                text(
                    "SELECT 1 FROM projects p JOIN analytical_datasets d ON d.project_id=p.id"
                    " JOIN analytical_revisions r ON r.dataset_id=d.id WHERE r.id=:r AND "
                    "p.archived_at IS NULL AND d.archived_at IS NULL"
                ),
                {"r": job["revision_id"]},
            ).first():
                raise ApiError(
                    409, "TRAINING_SOURCE_ARCHIVED", "Sumber training diarsipkan sebelum hasil diterbitkan."
                )
            conn.execute(
                text(
                    (
                        "UPDATE analytical_runs SET status='succeeded',result=CAST(:r AS jsonb),fini"
                        "shed_at=now() WHERE id=:id AND status='running' AND started_at=:lease"
                    )
                ),
                {"id": job["id"], "r": encoded, "lease": lease},
            )
    except Exception as exc:
        codes = {
            "INSUFFICIENT_DAILY_HISTORY",
            "HISTORY_LIMIT",
            "ROW_LIMIT",
            "INSUFFICIENT_NUMERIC_ROWS",
            "INSUFFICIENT_CLASSES",
            "INSUFFICIENT_UNIQUE_ROWS",
            "INVALID_HYPERPARAMETER",
            "INVALID_ALGORITHM",
            "ALGORITHM_ROW_LIMIT_5000",
            "INSUFFICIENT_CLASS_FOLDS",
            "TUNING_NOT_SUPPORTED",
            "MODEL_ARTIFACT_LIMIT",
            "TRAINING_TIMEOUT",
            "TRAINING_MEMORY_LIMIT",
            "TRAINING_CANCELLED",
            "TRAINING_INPUT_LIMIT",
            "TRAINING_PROCESS_FAILED",
            "SARIMA_REQUIRES_42_DAYS",
            "FORECAST_NOT_CONVERGED",
            "NONFINITE_TARGET",
            "AMBIGUOUS_TIMESTAMP",
        }
        code = (
            exc.code
            if isinstance(exc, ApiError)
            else str(exc)
            if isinstance(exc, ValueError) and str(exc) in codes
            else "TRAINING_FAILED"
        )
        with engine.begin() as conn:
            conn.execute(
                text(
                    (
                        "UPDATE analytical_runs SET status='failed',error_code=:e,finished_at=now() "
                        "WHERE id=:id AND status='running' AND started_at=:lease"
                    )
                ),
                {"id": job["id"], "e": code, "lease": lease},
            )
    return True


@router.post("/ml-runs/{run_id}/cancel")
def cancel_run(
    project_id: UUID, run_id: UUID, request: Request, conn: Connection = Depends(connection, scope="function")
):
    scope(conn, request, project_id, True)
    if not conn.execute(
        text(
            (
                "UPDATE analytical_runs SET status='cancelled',finished_at=now() WHERE id=:id AND"
                " project_id=:p AND status IN ('queued','running') RETURNING id"
            )
        ),
        {"id": run_id, "p": project_id},
    ).first():
        raise ApiError(409, "JOB_NOT_CANCELLABLE", "Training tidak tersedia atau telah selesai.")
    return {"cancelled": True}
