"""Deterministic, bounded dataframe operations. No user SQL, eval or Python execution."""

import ast
import json
import operator

import numpy as np
import pandas as pd

from pantau.errors import ApiError

PROTECTED = {"is_synthetic", "source_type", "generation_timestamp", "seed_version", "provenance"}
OPERATIONS = {
    "sentiment",
    "remove_duplicates",
    "drop_missing",
    "fill_missing",
    "replace",
    "rename_column",
    "cast",
    "filter",
    "sort",
    "drop_column",
    "calculate",
    "encode",
    "normalize",
    "standardize",
    "outlier",
    "date",
    "text",
    "aggregate",
    "join",
    "merge",
}


def json_rows(frame):
    # JSON round trip normalizes numpy scalars, timestamps and NaNs; never pickle/eval.
    return json.loads(frame.to_json(orient="records", date_format="iso", double_precision=15))


def expression(node, frame):
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
    if isinstance(node, ast.Expression):
        return expression(node.body, frame)
    if isinstance(node, ast.Name) and node.id in frame:
        return pd.to_numeric(frame[node.id], errors="raise")
    if isinstance(node, ast.Constant) and type(node.value) in (int, float) and abs(node.value) < 1e100:
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in ops:
        return ops[type(node.op)](expression(node.left, frame), expression(node.right, frame))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -expression(node.operand, frame)
    raise ValueError("INVALID_EXPRESSION")


def apply_steps(rows, steps, secondary=None):
    if not 1 <= len(steps) <= 30:
        raise ApiError(422, "INVALID_PIPELINE", "Pipeline memerlukan 1–30 langkah.")
    frame = pd.DataFrame(rows)
    history = []
    try:
        for step in steps:
            operation = step.get("operation")
            column = step.get("column")
            value = step.get("value")
            options = step.get("options") or {}
            before = len(frame)
            if operation == "sentiment":
                from pantau.sentiment_models import apply_sentiment

                if column not in frame:
                    raise ValueError("INVALID_COLUMN")
                result, details = apply_sentiment(json_rows(frame), column, options)
                frame = pd.DataFrame(result)
                history.append(
                    {
                        **step,
                        "options": {**options, **details},
                        "input_rows": before,
                        "output_rows": len(frame),
                    }
                )
                continue
            if operation not in OPERATIONS:
                raise ValueError("INVALID_OPERATION")
            if operation not in {"remove_duplicates", "calculate", "join", "merge"} and column not in frame:
                raise ValueError("INVALID_COLUMN")
            if column in PROTECTED:
                raise ValueError("PROTECTED_COLUMN")
            if operation == "remove_duplicates":
                keys = options.get("columns")
                if keys and (not isinstance(keys, list) or any(c not in frame for c in keys)):
                    raise ValueError("INVALID_COLUMN")
                # Nested JSON values are supported without changing stored records.
                canon = frame.apply(lambda col: col.map(lambda x: json.dumps(x, sort_keys=True, default=str)))
                frame = frame.loc[~canon.duplicated(subset=keys)].copy()
            elif operation == "drop_missing":
                frame = frame.loc[frame[column].notna() & (frame[column] != "")].copy()
            elif operation == "fill_missing":
                method = options.get("method", "constant")
                mask = frame[column].isna() | (frame[column] == "")
                replacement = value
                if method in {"mean", "median"}:
                    nums = pd.to_numeric(frame[column], errors="coerce")
                    replacement = nums.mean() if method == "mean" else nums.median()
                elif method == "mode":
                    modes = frame.loc[~mask, column].mode()
                    if modes.empty:
                        raise ValueError("NO_NON_MISSING_VALUES")
                    replacement = modes.iloc[0]
                elif method != "constant":
                    raise ValueError("INVALID_METHOD")
                frame[column] = frame[column].astype(object)
                frame.loc[mask, column] = replacement
            elif operation == "replace":
                old = options.get("old")
                frame[column] = frame[column].map(lambda x: value if x == old else x)
            elif operation == "rename_column":
                if (
                    not isinstance(value, str)
                    or not value
                    or len(value) > 100
                    or value in frame
                    or value in PROTECTED
                ):
                    raise ValueError("INVALID_RENAME")
                frame = frame.rename(columns={column: value})
            elif operation == "cast":
                kind = str(value)
                if kind in {"number", "integer"}:
                    numbers = pd.to_numeric(frame[column].replace("", None), errors="raise")
                    if kind == "integer" and ((numbers.dropna() % 1) != 0).any():
                        raise ValueError("FRACTIONAL_INTEGER")
                    frame[column] = numbers
                elif kind == "string":
                    frame[column] = frame[column].map(lambda x: None if pd.isna(x) else str(x))
                elif kind == "boolean":
                    mapping = {"true": True, "false": False, "1": True, "0": False}
                    if any(str(x).lower() not in mapping for x in frame[column].dropna()):
                        raise ValueError("INVALID_BOOLEAN")
                    frame[column] = frame[column].map(lambda x: mapping.get(str(x).lower()))
                else:
                    raise ValueError("INVALID_TYPE")
            elif operation == "filter":
                op = options.get("operator", "equals")
                series = frame[column]
                if op == "equals":
                    mask = series.astype(str) == str(value)
                elif op == "contains":
                    mask = series.astype(str).str.contains(str(value), regex=False, case=False)
                elif op in {"gt", "gte", "lt", "lte"}:
                    numeric = pd.to_numeric(series, errors="coerce")
                    mask = {"gt": operator.gt, "gte": operator.ge, "lt": operator.lt, "lte": operator.le}[op](
                        numeric, float(value)
                    )
                else:
                    raise ValueError("INVALID_FILTER")
                frame = frame.loc[mask].copy()
            elif operation == "sort":
                key = (
                    pd.to_numeric(frame[column], errors="coerce")
                    if options.get("numeric")
                    else frame[column].astype(str)
                )
                frame = frame.loc[
                    key.sort_values(ascending=not options.get("descending", False), kind="stable").index
                ]
            elif operation == "drop_column":
                frame = frame.drop(columns=[column])
            elif operation == "calculate":
                if not column or len(column) > 100 or column in frame or column in PROTECTED:
                    raise ValueError("INVALID_OUTPUT_COLUMN")
                source = str(value)
                if len(source) > 500:
                    raise ValueError("EXPRESSION_LIMIT")
                tree = ast.parse(source, mode="eval")
                if len(list(ast.walk(tree))) > 100:
                    raise ValueError("EXPRESSION_LIMIT")
                frame[column] = expression(tree, frame)
                if not np.isfinite(pd.to_numeric(frame[column], errors="raise")).all():
                    raise ValueError("NONFINITE_RESULT")
            elif operation == "encode":
                values = frame[column].astype(str)
                cats = sorted(values.unique())
                if len(cats) > 50:
                    raise ValueError("CATEGORY_LIMIT")
                if options.get("method", "ordinal") == "onehot":
                    encoded = pd.get_dummies(values, prefix=column, dtype=int)
                    if any(c in frame for c in encoded.columns):
                        raise ValueError("COLUMN_COLLISION")
                    frame = pd.concat([frame.drop(columns=[column]), encoded], axis=1)
                else:
                    frame[column] = values.map({v: i for i, v in enumerate(cats)})
                options = {**options, "categories": cats}
            elif operation in {"normalize", "standardize", "outlier"}:
                nums = pd.to_numeric(frame[column], errors="raise")
                if operation == "normalize":
                    low, high = nums.min(), nums.max()
                    frame[column] = (nums - low) / (high - low) if high > low else nums * 0
                    options = {**options, "minimum": float(low), "maximum": float(high)}
                elif operation == "standardize":
                    mean, std = nums.mean(), nums.std(ddof=0)
                    frame[column] = (nums - mean) / std if std > 0 else nums * 0
                    options = {**options, "mean": float(mean), "std_population": float(std)}
                else:
                    q1, q3 = nums.quantile(0.25), nums.quantile(0.75)
                    low, high = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
                    frame = (
                        frame.loc[nums.between(low, high) | nums.isna()].copy()
                        if options.get("method") == "remove"
                        else frame
                    )
                    if options.get("method", "clip") == "clip":
                        frame[column] = nums.clip(low, high)
                    options = {**options, "lower_fence": float(low), "upper_fence": float(high)}
            elif operation == "date":
                dates = pd.to_datetime(frame[column], errors="raise", utc=True)
                method = options.get("method", "iso")
                if method in {"year", "month", "day", "hour", "dayofweek"}:
                    frame[column] = getattr(dates.dt, method)
                elif method == "iso":
                    frame[column] = dates.map(lambda x: x.isoformat() if pd.notna(x) else None)
                else:
                    raise ValueError("INVALID_DATE_METHOD")
            elif operation == "text":
                method = options.get("method", "strip")
                if method not in {"strip", "lower", "upper"}:
                    raise ValueError("INVALID_TEXT_METHOD")
                frame[column] = frame[column].map(
                    lambda x: getattr(str(x), method)() if x is not None else None
                )
            elif operation == "aggregate":
                metric, method = options.get("metric"), options.get("method", "count")
                if method == "count":
                    frame = frame.groupby(column, dropna=False).size().reset_index(name="count")
                elif (
                    method in {"sum", "mean", "min", "max", "median"} and metric in frame and metric != column
                ):
                    frame[metric] = pd.to_numeric(frame[metric], errors="raise")
                    frame = frame.groupby(column, dropna=False)[metric].agg(method).reset_index()
                else:
                    raise ValueError("INVALID_AGGREGATION")
            elif operation in {"join", "merge"}:
                if secondary is None:
                    raise ValueError("SECONDARY_REQUIRED")
                right = pd.DataFrame(secondary)
                if operation == "merge":
                    frame = pd.concat([frame, right], ignore_index=True)
                else:
                    key = options.get("key", column)
                    how = options.get("how", "left")
                    if how not in {"left", "inner", "outer"} or key not in frame or key not in right:
                        raise ValueError("INVALID_JOIN")
                    # Bound fan-out before allocation, including many-to-many joins.
                    counts = (
                        frame.groupby(key, dropna=False)
                        .size()
                        .to_frame("left")
                        .join(right.groupby(key, dropna=False).size().to_frame("right"), how="outer")
                        .fillna(1)
                    )
                    if (counts["left"] * counts["right"]).sum() > 50000:
                        raise ValueError("JOIN_ROW_LIMIT")
                    right = right.drop(columns=[c for c in PROTECTED if c in right and c != key])
                    frame = frame.merge(right, on=key, how=how, suffixes=("", "_right"))
            if len(frame) > 50000 or len(frame.columns) > 100 or frame.empty:
                raise ValueError("RESULT_LIMIT")
            history.append({**step, "options": options, "input_rows": before, "output_rows": len(frame)})
    except (ValueError, TypeError, KeyError, SyntaxError, OverflowError, RecursionError):
        raise ApiError(
            422,
            "TRANSFORMATION_INVALID",
            "Langkah tidak valid, tipe tidak cocok, atau hasil melampaui batas; raw data tetap utuh.",
        ) from None
    return json_rows(frame), history
