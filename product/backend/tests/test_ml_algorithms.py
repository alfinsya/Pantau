"""Real estimators on TEST_ONLY synthetic relationships, never fabricated metrics."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from threadpoolctl import threadpool_limits

from pantau.ml_algorithms import ALGORITHMS, forecast, infer, train


@pytest.mark.parametrize(
    "kind,name",
    [(kind, name) for kind in ("classification", "regression", "clustering") for name in ALGORITHMS[kind]],
)
def test_estimators_export_and_predict(kind, name):
    rng = np.random.default_rng(42)
    rows = [
        {"x": float(i), "z": float(rng.normal()), "target": "a" if i < 40 else "b", "value": i * 3.0 + 7}
        for i in range(90)
    ]
    config = {
        "features": ["x", "z"],
        "target": "target" if kind == "classification" else "value" if kind == "regression" else None,
        "algorithm": name,
        "seed": 42,
    }
    with threadpool_limits(limits=1):
        result = train(rows, kind, config)
        prediction = infer(result["artifact"], [{"x": 5.0, "z": 0.0}, {"x": 80.0, "z": 0.0}])
    assert len(prediction) == 2 and result["rows_used"] == 90
    if kind == "classification":
        assert 0 <= result["metrics"]["accuracy"] <= 1
        assert sum(map(sum, result["metrics"]["confusion_matrix"])) == result["test_rows"]
        assert prediction[0] in {"a", "b"}
    elif kind == "regression":
        assert result["metrics"]["rmse"] >= 0
        assert all(np.isfinite(prediction))
    else:
        assert len(result["artifact"]["features"]) == 2


def test_cv_tuning_is_train_only_and_parameters_bounded():
    rows = [{"x": i, "target": i * 2 + 5} for i in range(80)]
    with threadpool_limits(limits=1):
        result = train(
            rows,
            "regression",
            {
                "features": ["x"],
                "target": "target",
                "algorithm": "ridge",
                "validation": "cross_validation",
                "tune": True,
            },
        )
    assert result["cross_validation"]["scope"] == "training_partition_only"
    assert result["train_rows"] == 60 and result["test_rows"] == 20
    with pytest.raises(ValueError):
        train(
            rows,
            "regression",
            {
                "features": ["x"],
                "target": "target",
                "algorithm": "random_forest_regressor",
                "hyperparameters": {"n_estimators": 100000},
            },
        )


@pytest.mark.parametrize("name", ALGORITHMS["forecast"])
def test_forecast_temporal_validation_real_intervals(name):
    # Smooth stochastic process, deterministic fixture, 70 genuinely observed days.
    rng = np.random.default_rng(67)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = [
        {
            "published_at": (start + timedelta(days=i)).isoformat(),
            "value": float(100 + i * 0.2 + 5 * np.sin(i * 2 * np.pi / 7) + rng.normal()),
        }
        for i in range(70)
    ]
    result = forecast(rows, {"algorithm": name, "forecast_metric": "value", "horizon": 5, "seed": 42})
    assert result["validation"] == "chronological_80_20"
    assert result["metrics"]["mae"] >= 0 and len(result["predictions"]) == 5
    assert len(result["backtesting"]) == 2
    assert all(
        p["lower"] <= p["upper"] and np.isfinite([p["value"], p["lower"], p["upper"]]).all()
        for p in result["predictions"]
    )
