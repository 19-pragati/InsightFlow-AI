"""Dataset and column statistics, missing-value and duplicate summaries.

Profiling runs on the typed frame produced by ``detection.coerce`` so that numbers and
dates are summarised as numbers and dates. All results are plain dicts / DataFrames that
serialise to JSON (for ``dataset_columns.profile``).
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from insightflow.models import ColumnMeta

NUMERIC_TYPES = ("integer", "decimal", "currency", "percentage")
TOP_N = 5


def _num(value: Any) -> float | int | None:
    if value is None or pd.isna(value):
        return None
    as_float = float(value)
    return int(as_float) if as_float.is_integer() else round(as_float, 6)


def profile_column(series: pd.Series, detected_type: str) -> dict[str, Any]:
    total = len(series)
    missing = int(series.isna().sum())
    present = series.dropna()
    distinct = int(present.nunique())
    profile: dict[str, Any] = {
        "count": total - missing,
        "missing": missing,
        "missing_pct": round(100 * missing / total, 2) if total else 0.0,
        "distinct": distinct,
        "distinct_pct": round(100 * distinct / len(present), 2) if len(present) else 0.0,
    }
    if detected_type in NUMERIC_TYPES and not present.empty:
        values = present.astype("float64")
        profile.update({
            "sum": _num(values.sum()), "mean": _num(values.mean()), "median": _num(values.median()),
            "std": _num(values.std()) if len(values) > 1 else None,
            "min": _num(values.min()), "p25": _num(values.quantile(0.25)),
            "p75": _num(values.quantile(0.75)), "max": _num(values.max()),
            "zeros": int((values == 0).sum()), "negatives": int((values < 0).sum()),
        })
    elif detected_type == "datetime" and not present.empty:
        profile.update({
            "min": present.min().isoformat(), "max": present.max().isoformat(),
            "span_days": int((present.max() - present.min()).days),
        })
    if detected_type not in NUMERIC_TYPES and detected_type != "datetime" and not present.empty:
        counts = present.astype(str).value_counts().head(TOP_N)
        profile["top_values"] = [[str(k), int(v)] for k, v in counts.items()]
        lengths = present.astype(str).str.len()
        profile["max_length"] = int(lengths.max())
    return profile


def missing_summary(frame: pd.DataFrame) -> pd.DataFrame:
    """Missing values per column, most missing first (only columns with any missing)."""
    missing = frame.isna().sum()
    out = pd.DataFrame({
        "column": missing.index,
        "missing": missing.values.astype(int),
        "missing_pct": (100 * missing.values / max(len(frame), 1)).round(2),
    })
    return out[out["missing"] > 0].sort_values(["missing", "column"], ascending=[False, True]).reset_index(drop=True)


def duplicate_summary(frame: pd.DataFrame, key: str | None = None) -> dict[str, Any]:
    """Count fully duplicated rows (extra copies) and, optionally, repeated key values."""
    dup_mask = frame.duplicated(keep="first")
    result: dict[str, Any] = {
        "duplicate_rows": int(dup_mask.sum()),
        "duplicate_pct": round(float(100 * dup_mask.mean()), 2) if len(frame) else 0.0,
        "example_rows": [int(i) for i in frame.index[dup_mask][:5]],
    }
    if key is not None:
        values = frame[key].dropna()
        result["key"] = key
        result["duplicate_keys"] = int(values.duplicated(keep="first").sum())
    return result


def profile_dataset(frame: pd.DataFrame, columns: list[ColumnMeta]) -> dict[str, Any]:
    """Whole-dataset summary plus a profile for each column (also stored on each ColumnMeta)."""
    rows, cols = frame.shape
    missing_cells = int(frame.isna().sum().sum())
    column_profiles = {}
    for meta in columns:
        stats = profile_column(frame[meta.name], meta.detected_type)
        meta.profile = {**meta.profile, "stats": stats}
        column_profiles[meta.name] = stats
    return {
        "rows": rows,
        "columns": cols,
        "memory_bytes": int(frame.memory_usage(deep=True).sum()),
        "missing_cells": missing_cells,
        "missing_pct": round(100 * missing_cells / (rows * cols), 2) if rows and cols else 0.0,
        "duplicates": duplicate_summary(frame),
        "type_counts": pd.Series([m.detected_type for m in columns]).value_counts().to_dict(),
        "column_profiles": column_profiles,
    }
