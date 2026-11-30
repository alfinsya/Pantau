"""Actual estimator training, train-only preprocessing and portable ONNX inference."""

import base64
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ALGORITHMS = {
    "classification": [
        "logistic_regression",
        "decision_tree",
        "random_forest",
        "svm",
        "knn",
        "gradient_boosting",
    ],
    "regression": [
        "linear_regression",
        "ridge",
        "lasso",
        "random_forest_regressor",
        "gradient_boosting_regressor",
    ],
    "clustering": ["kmeans", "dbscan", "hierarchical"],
    "forecast": ["moving_average", "exponential_smoothing", "arima", "sarima"],
}


def estimator(kind, name, parameters, seed):
    from sklearn.cluster import DBSCAN, AgglomerativeClustering, KMeans
    from sklearn.ensemble import (
        GradientBoostingClassifier,
        GradientBoostingRegressor,
        RandomForestClassifier,
        RandomForestRegressor,
    )
    from sklearn.linear_model import Lasso, LinearRegression, LogisticRegression, Ridge
    from sklearn.neighbors import KNeighborsClassifier
    from sklearn.svm import SVC
    from sklearn.tree import DecisionTreeClassifier

    p = dict(parameters)
    # Explicit hyperparameter allowlist and bounds prevents n_jobs/resource escape.
    allowed = {
        "n_estimators": (int, 10, 100),
        "max_depth": (int, 1, 15),
        "min_samples_leaf": (int, 1, 100),
        "C": (float, 0.001, 100),
        "alpha": (float, 0.0001, 100),
        "n_neighbors": (int, 1, 30),
        "learning_rate": (float, 0.001, 1),
        "n_clusters": (int, 2, 10),
        "eps": (float, 0.01, 10),
        "min_samples": (int, 2, 100),
    }
    for k, v in p.items():
        if k not in allowed or not isinstance(v, (int, float)) or isinstance(v, bool) or not np.isfinite(v):
            raise ValueError("INVALID_HYPERPARAMETER")
        typ, low, high = allowed[k]
        if not low <= v <= high or (typ is int and int(v) != v):
            raise ValueError("INVALID_HYPERPARAMETER")
        p[k] = typ(v)
    constructors = {
        "logistic_regression": lambda: LogisticRegression(max_iter=500, random_state=seed, **p),
        "decision_tree": lambda: DecisionTreeClassifier(random_state=seed, **({"max_depth": 8} | p)),
        "random_forest": lambda: RandomForestClassifier(
            random_state=seed, n_jobs=1, **({"n_estimators": 50, "max_depth": 8} | p)
        ),
        "svm": lambda: SVC(probability=True, random_state=seed, max_iter=2000, **p),
        "knn": lambda: KNeighborsClassifier(n_jobs=1, **p),
        "gradient_boosting": lambda: GradientBoostingClassifier(
            random_state=seed, **({"n_estimators": 50, "max_depth": 3} | p)
        ),
        "linear_regression": lambda: LinearRegression(n_jobs=1, **p),
        "ridge": lambda: Ridge(**p),
        "lasso": lambda: Lasso(max_iter=2000, random_state=seed, **p),
        "random_forest_regressor": lambda: RandomForestRegressor(
            random_state=seed, n_jobs=1, **({"n_estimators": 50, "max_depth": 8} | p)
        ),
        "gradient_boosting_regressor": lambda: GradientBoostingRegressor(
            random_state=seed, **({"n_estimators": 50, "max_depth": 3} | p)
        ),
        "kmeans": lambda: KMeans(random_state=seed, n_init=10, **({"n_clusters": 3} | p)),
        "dbscan": lambda: DBSCAN(n_jobs=1, **p),
        "hierarchical": lambda: AgglomerativeClustering(**({"n_clusters": 3} | p)),
    }
    if name not in ALGORITHMS[kind]:
        raise ValueError("INVALID_ALGORITHM")
    try:
        return constructors[name]()
    except TypeError:
        raise ValueError("INVALID_HYPERPARAMETER") from None


def train(rows, kind, config):
    if kind == "forecast":
        return forecast(rows, config)
    from skl2onnx import to_onnx
    from sklearn.feature_selection import mutual_info_classif, mutual_info_regression
    from sklearn.metrics import (
        accuracy_score,
        confusion_matrix,
        davies_bouldin_score,
        f1_score,
        mean_absolute_error,
        mean_squared_error,
        precision_score,
        r2_score,
        recall_score,
        roc_auc_score,
        silhouette_score,
    )
    from sklearn.model_selection import (
        GridSearchCV,
        KFold,
        StratifiedKFold,
        TimeSeriesSplit,
        cross_val_score,
        train_test_split,
    )
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    features, target = config["features"], config.get("target")
    name = config["algorithm"]
    seed = config.get("seed", 42)
    frame = pd.DataFrame(rows)
    X = frame[features].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    valid = X.notna().all(axis=1)
    if target and kind in {"classification", "regression"}:
        valid &= frame[target].notna() & (frame[target].astype(str) != "")
        if kind == "regression":
            frame[target] = pd.to_numeric(frame[target], errors="coerce")
            valid &= frame[target].notna() & np.isfinite(frame[target])
    X = X.loc[valid].to_numpy(dtype=np.float32)
    if len(X) < 20:
        raise ValueError("INSUFFICIENT_NUMERIC_ROWS")
    if name in {"svm", "hierarchical", "dbscan"} and len(X) > 5000:
        raise ValueError("ALGORITHM_ROW_LIMIT_5000")
    model = estimator(kind, name, config.get("hyperparameters", {}), seed)
    if kind == "clustering":
        scaler = StandardScaler().fit(X)
        scaled = scaler.transform(X)
        labels = model.fit_predict(scaled)
        unique = set(labels) - {-1}
        use = labels != -1
        valid_clusters = 1 < len(unique) < int(use.sum())
        metrics = {
            "silhouette": float(
                silhouette_score(
                    scaled[use], labels[use], sample_size=min(5000, int(use.sum())), random_state=seed
                )
            )
            if valid_clusters
            else None,
            "davies_bouldin": float(davies_bouldin_score(scaled[use], labels[use]))
            if valid_clusters
            else None,
        }
        centers = [scaled[labels == k].mean(axis=0).tolist() for k in sorted(unique)]
        artifact = {
            "format": "cluster-centroids-v1",
            "features": features,
            "mean": scaler.mean_.tolist(),
            "scale": scaler.scale_.tolist(),
            "centers": centers,
            "labels": sorted(int(k) for k in unique),
            "prediction_method": "nearest_fitted_centroid",
        }
        if name == "dbscan":
            artifact.update(
                {
                    "format": "dbscan-core-v1",
                    "cores": model.components_.tolist(),
                    "core_labels": labels[model.core_sample_indices_].tolist(),
                    "eps": model.eps,
                    "prediction_method": "nearest_core_within_eps_else_noise",
                }
            )
        return {
            "algorithm": name,
            "seed": seed,
            "rows_used": len(X),
            "rows_excluded": len(frame) - len(X),
            "metrics": metrics,
            "cluster_counts": dict(Counter(map(str, labels))),
            "artifact": artifact,
            "limitations": [
                "Clustering is unsupervised; validity indices are not classification accuracy.",
                "Hierarchical new-record assignment uses the nearest fitted cluster centroid.",
            ],
        }
    y = (
        frame.loc[valid, target].astype(str).to_numpy()
        if kind == "classification"
        else frame.loc[valid, target].to_numpy(dtype=float)
    )
    if kind == "classification" and (len(set(y)) < 2 or min(Counter(y).values()) < 4):
        raise ValueError("INSUFFICIENT_CLASSES")
    if kind == "classification" and len(set(y)) > 50:
        raise ValueError("CLASS_LIMIT_50")
    indices = np.arange(len(X))
    fraction = config.get("test_fraction", 0.25)
    chronological = config.get("validation") == "chronological"
    if chronological:
        dates = pd.to_datetime(
            frame.loc[valid, config.get("date_column", "published_at")], errors="raise", utc=True
        )
        indices = np.argsort(dates.to_numpy(), kind="stable")
        split = int(len(indices) * (1 - fraction))
        train_idx, test_idx = indices[:split], indices[split:]
    else:
        train_idx, test_idx = train_test_split(
            indices, test_size=fraction, random_state=seed, stratify=y if kind == "classification" else None
        )
    if kind == "classification" and len(set(y[train_idx])) < 2:
        raise ValueError("INSUFFICIENT_CLASSES")
    pipe = Pipeline([("scale", StandardScaler()), ("model", model)])
    folds = config.get("folds", 3)
    if chronological:
        cv = TimeSeriesSplit(n_splits=folds)
    elif kind == "classification":
        if min(Counter(y[train_idx]).values()) < folds:
            raise ValueError("INSUFFICIENT_CLASS_FOLDS")
        cv = StratifiedKFold(folds, shuffle=True, random_state=seed)
    else:
        cv = KFold(folds, shuffle=True, random_state=seed)
    cv_scores = None
    if config.get("tune"):
        parameter = (
            "model__C"
            if name in {"logistic_regression", "svm"}
            else "model__alpha"
            if name in {"ridge", "lasso"}
            else "model__max_depth"
            if "forest" in name or "boosting" in name or name == "decision_tree"
            else None
        )
        if not parameter:
            raise ValueError("TUNING_NOT_SUPPORTED")
        values = [0.1, 1.0, 10.0] if parameter.endswith(("C", "alpha")) else [3, 6, 9]
        search = GridSearchCV(
            pipe,
            {parameter: values},
            cv=cv,
            n_jobs=1,
            scoring="f1_weighted" if kind == "classification" else "neg_root_mean_squared_error",
            error_score="raise",
        )
        search.fit(X[train_idx], y[train_idx])
        pipe = search.best_estimator_
        cv_scores = {
            "best_parameters": search.best_params_,
            "best_score": float(search.best_score_),
            "folds": folds,
            "scope": "training_partition_only",
        }
    else:
        pipe.fit(X[train_idx], y[train_idx])
        if config.get("validation") == "cross_validation":
            scores = cross_val_score(
                pipe,
                X[train_idx],
                y[train_idx],
                cv=cv,
                n_jobs=1,
                scoring="f1_weighted" if kind == "classification" else "neg_root_mean_squared_error",
                error_score="raise",
            )
            cv_scores = {
                "scores": scores.tolist(),
                "mean": float(scores.mean()),
                "folds": folds,
                "scope": "training_partition_only",
            }
    prediction = pipe.predict(X[test_idx])
    if kind == "classification":
        classes = pipe.classes_.tolist()
        metrics = {
            "accuracy": float(accuracy_score(y[test_idx], prediction)),
            "precision_weighted": float(
                precision_score(y[test_idx], prediction, average="weighted", zero_division=0)
            ),
            "recall_weighted": float(
                recall_score(y[test_idx], prediction, average="weighted", zero_division=0)
            ),
            "f1_weighted": float(f1_score(y[test_idx], prediction, average="weighted", zero_division=0)),
            "confusion_matrix": confusion_matrix(y[test_idx], prediction, labels=classes).tolist(),
            "classes": classes,
            "roc_auc": None,
        }
        if len(set(y[test_idx])) == len(classes):
            probabilities = pipe.predict_proba(X[test_idx])
            metrics["roc_auc"] = float(
                roc_auc_score(
                    y[test_idx],
                    probabilities[:, 1] if len(classes) == 2 else probabilities,
                    multi_class="ovr",
                    labels=classes,
                )
            )
        importance = mutual_info_classif(X[train_idx], y[train_idx], random_state=seed)
    else:
        metrics = {
            "mae": float(mean_absolute_error(y[test_idx], prediction)),
            "mse": float(mean_squared_error(y[test_idx], prediction)),
            "rmse": float(np.sqrt(mean_squared_error(y[test_idx], prediction))),
            "r2": float(r2_score(y[test_idx], prediction)),
        }
        importance = mutual_info_regression(X[train_idx], y[train_idx], random_state=seed)
    artifact_bytes = to_onnx(
        pipe,
        X[train_idx][:1],
        target_opset=18,
        options={id(pipe.named_steps["model"]): {"zipmap": False}} if kind == "classification" else None,
    ).SerializeToString()
    if len(artifact_bytes) > 5_000_000:
        raise ValueError("MODEL_ARTIFACT_LIMIT")
    return {
        "algorithm": name,
        "seed": seed,
        "rows_used": len(X),
        "rows_excluded": len(frame) - len(X),
        "train_rows": len(train_idx),
        "test_rows": len(test_idx),
        "validation": "chronological_holdout"
        if chronological
        else "stratified_holdout"
        if kind == "classification"
        else "random_holdout",
        "metrics": metrics,
        "cross_validation": cv_scores,
        "feature_scores": dict(zip(features, importance.tolist(), strict=True)),
        "artifact": {
            "format": "onnx-v1",
            "features": features,
            "model_base64": base64.b64encode(artifact_bytes).decode(),
        },
        "evaluation_preview": [
            {
                "actual": str(a) if kind == "classification" else float(a),
                "predicted": str(b) if kind == "classification" else float(b),
            }
            for a, b in zip(y[test_idx][:100], prediction[:100], strict=True)
        ],
        "limitations": [
            "Held-out performance on this revision does not establish external validity.",
            (
                "Preprocessing and feature scoring use only the training partition; tuning never "
                "uses held-out targets."
            ),
        ],
    }


def forecast_parameters(name, parameters):
    p = dict(parameters)
    allowed = {
        "moving_average": {"window"},
        "exponential_smoothing": {"smoothing_level"},
        "arima": {"order"},
        "sarima": {"order", "seasonal_order"},
    }[name]
    if set(p) - allowed:
        raise ValueError("INVALID_FORECAST_PARAMETER")
    if name == "moving_average":
        value = p.get("window", 7)
        if type(value) is not int or not 2 <= value <= 30:
            raise ValueError("INVALID_FORECAST_WINDOW")
        p["window"] = value
    elif name == "exponential_smoothing":
        value = p.get("smoothing_level")
        if value is not None and (type(value) not in (float, int) or not 0 < value < 1):
            raise ValueError("INVALID_SMOOTHING_LEVEL")
    else:
        order = p.get("order", [1, 1, 1])
        if (
            not isinstance(order, list)
            or len(order) != 3
            or any(type(v) is not int or not 0 <= v <= 3 for v in order)
            or order[1] > 2
            or order[0] + order[2] > 4
        ):
            raise ValueError("INVALID_ARIMA_ORDER")
        p["order"] = order
        if name == "sarima":
            order = p.get("seasonal_order", [1, 0, 0, 7])
            if (
                not isinstance(order, list)
                or len(order) != 4
                or any(type(v) is not int or not 0 <= v <= 1 for v in order[:3])
                or type(order[3]) is not int
                or not 2 <= order[3] <= 30
            ):
                raise ValueError("INVALID_SEASONAL_ORDER")
            p["seasonal_order"] = order
    return p


def forecast(rows, config):
    from sklearn.metrics import mean_absolute_error, mean_squared_error
    from statsmodels.tsa.holtwinters import SimpleExpSmoothing
    from statsmodels.tsa.statespace.sarimax import SARIMAX

    name, seed = config["algorithm"], config.get("seed", 42)
    parameters = forecast_parameters(name, config.get("hyperparameters", {}))
    zone = ZoneInfo(config.get("timezone", "UTC"))
    date_column = config.get("date_column", "published_at")
    daily = {}
    for row in rows:
        if any(str(row.get(key, "")) != value for key, value in config.get("forecast_filter", {}).items()):
            continue
        if not row.get(date_column):
            continue
        stamp = datetime.fromisoformat(str(row[date_column]).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("AMBIGUOUS_TIMESTAMP")
        day = stamp.astimezone(zone).date().isoformat()
        value = float(row[config["forecast_metric"]]) if config.get("forecast_metric") else 1
        if not np.isfinite(value):
            raise ValueError("NONFINITE_TARGET")
        daily[day] = daily.get(day, 0) + value
    if len(daily) < 14:
        raise ValueError("INSUFFICIENT_DAILY_HISTORY")
    first, last = datetime.fromisoformat(min(daily)), datetime.fromisoformat(max(daily))
    days = (last - first).days + 1
    if days > 3650:
        raise ValueError("HISTORY_LIMIT")
    dates = [(first + timedelta(days=i)).date().isoformat() for i in range(days)]
    y = np.asarray([daily.get(d, 0) for d in dates], dtype=float)
    if name == "sarima" and len(y) < 42:
        raise ValueError("SARIMA_REQUIRES_42_DAYS")
    horizon = config.get("horizon", 7)

    def fit(values, n):
        if name == "moving_average":
            window = parameters["window"]
            if len(values) <= window:
                raise ValueError("FORECAST_WINDOW_EXCEEDS_TRAINING_HISTORY")
            avg = float(np.mean(values[-window:]))
            return (
                np.repeat(avg, n),
                None,
                values[window:]
                - np.asarray([np.mean(values[i - window : i]) for i in range(window, len(values))]),
            )
        if name == "exponential_smoothing":
            alpha = parameters.get("smoothing_level")
            model = SimpleExpSmoothing(values, initialization_method="estimated").fit(
                smoothing_level=alpha, optimized=alpha is None
            )
            return np.asarray(model.forecast(n)), None, np.asarray(model.resid)
        model = SARIMAX(
            values,
            order=tuple(parameters["order"]),
            seasonal_order=tuple(parameters["seasonal_order"]) if name == "sarima" else (0, 0, 0, 0),
            enforce_stationarity=True,
            enforce_invertibility=True,
        ).fit(disp=False, maxiter=100)
        if not model.mle_retvals.get("converged", False):
            raise ValueError("FORECAST_NOT_CONVERGED")
        prediction = model.get_forecast(n)
        return (
            np.asarray(prediction.predicted_mean),
            np.asarray(prediction.conf_int(alpha=0.05)),
            np.asarray(model.resid),
        )

    split = max(7, int(len(y) * 0.8))
    held, _, _ = fit(y[:split], len(y) - split)
    metrics = {
        "mae": float(mean_absolute_error(y[split:], held)),
        "rmse": float(np.sqrt(mean_squared_error(y[split:], held))),
        "wape": float(np.abs(y[split:] - held).sum() / np.abs(y[split:]).sum())
        if np.abs(y[split:]).sum()
        else None,
    }
    predictions, intervals, residuals = fit(y, horizon)
    method = (
        "state_space_gaussian_95_percent"
        if intervals is not None
        else "iid_centered_residual_bootstrap_95_percent"
    )
    if intervals is None:
        residuals = residuals[np.isfinite(residuals)]
        residuals = residuals - residuals.mean()
        rng = np.random.default_rng(seed)
        simulations = predictions[None, :] + rng.choice(residuals, (2000, horizon), replace=True)
        intervals = np.quantile(simulations, [0.025, 0.975], axis=0).T
    backtesting = []
    for cut in [int(len(y) * 0.6), int(len(y) * 0.7)]:
        minimum = 28 if name == "sarima" else parameters.get("window", 9) + 1
        if cut >= minimum:
            n = min(7, len(y) - cut)
            estimate, _, _ = fit(y[:cut], n)
            backtesting.append(
                {
                    "training_days": cut,
                    "test_days": n,
                    "mae": float(mean_absolute_error(y[cut : cut + n], estimate)),
                    "rmse": float(np.sqrt(mean_squared_error(y[cut : cut + n], estimate))),
                }
            )
    return {
        "algorithm": name,
        "seed": seed,
        "validation": "chronological_80_20",
        "metrics": metrics,
        "backtesting": backtesting,
        "history": [{"date": d, "value": float(v)} for d, v in zip(dates, y, strict=True)],
        "predictions": [
            {
                "date": (last + timedelta(days=i + 1)).date().isoformat(),
                "value": float(v),
                "lower": float(intervals[i, 0]),
                "upper": float(intervals[i, 1]),
            }
            for i, v in enumerate(predictions)
        ],
        "interval_method": method,
        "artifact": {
            "format": "forecast-specification-v1",
            "algorithm": name,
            "seed": seed,
            "parameters": parameters,
            "training_series": y.tolist(),
        },
        "limitations": [
            "Forecasts selected daily sums/counts, never election outcomes.",
            "Calendar gaps are treated as zero; confirm source coverage before interpretation.",
            (
                "Intervals assume stable dynamics; residual bootstrap additionally assumes iid "
                "residuals and excludes parameter uncertainty."
            ),
        ],
    }


def infer(artifact, records):
    X = np.asarray([[row[f] for f in artifact["features"]] for row in records], dtype=np.float32)
    if not np.isfinite(X).all():
        raise ValueError("INVALID_FEATURES")
    if artifact.get("format") == "onnx-v1":
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(
            base64.b64decode(artifact["model_base64"]),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        return session.run(None, {session.get_inputs()[0].name: X})[0].reshape(-1).tolist()
    scaled = (X - np.asarray(artifact["mean"])) / np.asarray(artifact["scale"])
    if artifact.get("format") == "dbscan-core-v1":
        cores = np.asarray(artifact["cores"])
        if not len(cores):
            return [-1] * len(X)
        result = []
        for start in range(0, len(scaled), 32):
            distances = np.linalg.norm(scaled[start : start + 32, None, :] - cores[None, :, :], axis=2)
            index = np.argmin(distances, axis=1)
            result.extend(
                artifact["core_labels"][int(i)] if distances[k, i] <= artifact["eps"] else -1
                for k, i in enumerate(index)
            )
        return result
    centers = np.asarray(artifact["centers"])
    if not len(centers):
        return [-1] * len(X)
    index = np.argmin(np.linalg.norm(scaled[:, None, :] - centers[None, :, :], axis=2), axis=1)
    return [artifact["labels"][int(i)] for i in index]
