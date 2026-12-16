"""Non-destructive cleaning steps, recipe replay and previews (FR-11, FR-12, BR-11 to BR-13).

Every step is a pure function: it returns a new frame and new column metadata, never
modifying its inputs. The stored original file is untouched; the working data is always
``apply_recipe(typed_original, steps)``.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from insightflow.core.detection import coerce_column
from insightflow.models import CleaningStep, ColumnMeta

NUMERIC_TYPES = ("integer", "decimal", "currency", "percentage")
TEXT_TYPES = ("categorical", "text", "identifier")
CASTABLE = ("integer", "decimal", "categorical", "text", "datetime", "boolean")


class CleaningError(ValueError):
    """A step cannot be applied; the message is written for the end user."""


@dataclass
class StepSummary:
    description: str
    rows_before: int
    rows_after: int
    cells_changed: int = 0
    columns_changed: list[str] = field(default_factory=list)


@dataclass
class StepResult:
    frame: pd.DataFrame
    columns: list[ColumnMeta]
    summary: StepSummary


def _meta(columns: list[ColumnMeta], name: str) -> ColumnMeta:
    for meta in columns:
        if meta.name == name:
            return meta
    raise CleaningError(f"Column '{name}' does not exist.")


def _names(params: dict[str, Any], key: str = "columns") -> list[str]:
    value = params.get(key)
    if value is None and "column" in params:
        value = [params["column"]]
    if not value:
        raise CleaningError("Choose at least one column for this step.")
    return list(value)


def _changed(before: pd.Series, after: pd.Series) -> int:
    both_na = before.isna() & after.isna()
    return int((~both_na & (before.astype("object") != after.astype("object"))).sum())


# --- individual steps ---------------------------------------------------------------------

def _drop_duplicates(df, cols, p):
    subset = p.get("columns")
    for c in subset or []:
        _meta(cols, c)
    out = df.drop_duplicates(subset=subset, keep="first").reset_index(drop=True)
    scope = f" by {', '.join(subset)}" if subset else ""
    return out, cols, f"Remove duplicate rows{scope} (keep the first copy)", 0, []


def _drop_missing(df, cols, p):
    names = _names(p)
    for c in names:
        _meta(cols, c)
    out = df.dropna(subset=names, how=p.get("how", "any")).reset_index(drop=True)
    return out, cols, f"Remove rows with missing {', '.join(names)}", 0, []


def _fill_missing(df, cols, p):
    name = p.get("column") or _names(p)[0]
    meta = _meta(cols, name)
    method = p.get("method", "constant")
    series = df[name]
    if method in ("mean", "median"):
        if meta.detected_type not in NUMERIC_TYPES:
            raise CleaningError(f"{method.title()} can only fill numeric columns.")  # BR-13
        value = getattr(series.astype("float64"), method)()
        if meta.detected_type == "integer":
            value = round(value)
        filled = series.fillna(value)
    elif method == "mode":
        modes = series.dropna().mode()
        if modes.empty:
            raise CleaningError("The column has no values to take the most common value from.")
        value = modes.iat[0]
        filled = series.fillna(value)
    elif method == "constant":
        if "value" not in p:
            raise CleaningError("Enter the value to fill missing cells with.")
        value = p["value"]
        filled = series.fillna(value)
    elif method == "ffill":
        order_by = p.get("order_by")
        if not order_by or _meta(cols, order_by).detected_type != "datetime":
            raise CleaningError("Forward fill needs a date column to order the rows by.")  # BR-13
        order = df[order_by].sort_values(kind="stable").index
        filled = series.loc[order].ffill().reindex(df.index)
        value = "previous value"
    else:
        raise CleaningError(f"Unknown fill method '{method}'.")
    out = df.copy()
    out[name] = filled.astype(series.dtype) if method != "constant" else filled
    shown = value if isinstance(value, str) else (round(value, 4) if isinstance(value, float) else value)
    return out, cols, f"Fill missing {name} with {method} ({shown})", _changed(series, out[name]), [name]


def _cast_type(df, cols, p):
    name, target = p.get("column"), p.get("to")
    meta = _meta(cols, name)
    if target not in CASTABLE:
        raise CleaningError(f"Cannot convert to '{target}'.")
    source = df[name]
    raw = source.map(lambda v: v.isoformat() if hasattr(v, "isoformat") else v)
    converted = coerce_column(raw.astype("object"), target, {"format": p.get("format")})
    lost = int((source.notna() & converted.isna()).sum())
    out = df.copy()
    out[name] = converted
    new_cols = copy.deepcopy(cols)
    new_meta = _meta(new_cols, name)
    new_meta.detected_type = target
    new_meta.type_confidence = 1.0
    new_meta.profile = {**new_meta.profile, "detection": {"format": p.get("format"), "user_set": True}}
    note = f"; {lost:,} values could not be converted and are now missing" if lost else ""
    return out, new_cols, f"Change {name} from {meta.detected_type} to {target}{note}", _changed(source, converted), [name]


def _text_columns(cols, p):
    names = _names(p)
    for name in names:
        if _meta(cols, name).detected_type not in TEXT_TYPES:
            raise CleaningError(f"'{name}' is not a text column.")
    return names


def _trim_text(df, cols, p):
    names = _text_columns(cols, p)
    out = df.copy()
    changed = 0
    for name in names:
        out[name] = df[name].str.strip().str.replace(r"\s+", " ", regex=True)
        changed += _changed(df[name], out[name])
    return out, cols, f"Trim spaces in {', '.join(names)}", changed, names


def _normalize_case(df, cols, p):
    names = _text_columns(cols, p)
    mode = p.get("case", "most_common")
    out = df.copy()
    changed = 0
    for name in names:
        series = df[name]
        if mode == "most_common":
            key = series.str.strip().str.replace(r"\s+", " ", regex=True).str.casefold()
            canonical = series.groupby(key).agg(lambda s: s.value_counts().idxmax())
            out[name] = key.map(canonical).where(series.notna())
        elif mode in ("lower", "upper", "title"):
            out[name] = getattr(series.str, mode)()
        else:
            raise CleaningError(f"Unknown case option '{mode}'.")
        out[name] = out[name].astype(series.dtype)
        changed += _changed(series, out[name])
    label = "the most common spelling" if mode == "most_common" else f"{mode} case"
    return out, cols, f"Make {', '.join(names)} consistent ({label})", changed, names


def _remove_outliers(df, cols, p):
    name = p.get("column")
    if _meta(cols, name).detected_type not in NUMERIC_TYPES:
        raise CleaningError("Outliers can only be removed from numeric columns.")
    k = float(p.get("k", 1.5))
    values = df[name].astype("float64")
    q1, q3 = values.quantile(0.25), values.quantile(0.75)
    low, high = q1 - k * (q3 - q1), q3 + k * (q3 - q1)
    keep = values.isna() | values.between(low, high)
    out = df[keep].reset_index(drop=True)
    return out, cols, f"Remove rows where {name} is outside {low:,.2f} to {high:,.2f} (IQR × {k:g})", 0, [name]


def _rename_column(df, cols, p):
    name, new = p.get("column"), str(p.get("new_name", "")).strip()
    _meta(cols, name)
    if not new:
        raise CleaningError("Enter a new column name.")
    if new in df.columns and new != name:
        raise CleaningError(f"A column named '{new}' already exists.")
    out = df.rename(columns={name: new})
    new_cols = copy.deepcopy(cols)
    target = _meta(new_cols, name)
    target.name, target.label = new, new
    return out, new_cols, f"Rename {name} to {new}", 0, [new]


def _drop_column(df, cols, p):
    names = _names(p)
    for name in names:
        _meta(cols, name)
    out = df.drop(columns=names)
    return out, [m for m in cols if m.name not in names], f"Remove column {', '.join(names)}", 0, names


STEPS: dict[str, Callable] = {
    "drop_duplicates": _drop_duplicates,
    "drop_missing": _drop_missing,
    "fill_missing": _fill_missing,
    "cast_type": _cast_type,
    "trim_text": _trim_text,
    "normalize_case": _normalize_case,
    "remove_outliers": _remove_outliers,
    "rename_column": _rename_column,
    "drop_column": _drop_column,
}


# --- public API ----------------------------------------------------------------------------

def apply_step(frame: pd.DataFrame, columns: list[ColumnMeta], step: CleaningStep) -> StepResult:
    """Apply one step and describe its effect. Inputs are never modified."""
    func = STEPS[step.operation]
    out, new_cols, description, cells, changed_cols = func(frame, columns, dict(step.params))
    summary = StepSummary(description, len(frame), len(out), cells, changed_cols)
    return StepResult(out, new_cols, summary)


def preview_step(frame: pd.DataFrame, columns: list[ColumnMeta], step: CleaningStep,
                 sample: int = 5) -> dict[str, Any]:
    """Run a step on a copy and return its summary plus before/after examples."""
    result = apply_step(frame, columns, step)
    preview: dict[str, Any] = {"summary": result.summary}
    cols = [c for c in result.summary.columns_changed if c in frame.columns and c in result.frame.columns]
    if cols and len(frame) == len(result.frame):
        diff = pd.Series(False, index=frame.index)
        for c in cols:
            diff |= ~(frame[c].isna() & result.frame[c].isna()) & (frame[c].astype("object") != result.frame[c].astype("object"))
        rows = frame.index[diff][:sample]
        preview["before"] = frame.loc[rows, cols]
        preview["after"] = result.frame.loc[rows, cols]
    elif len(result.frame) < len(frame):
        preview["removed_rows"] = len(frame) - len(result.frame)
    return preview


def apply_recipe(frame: pd.DataFrame, columns: list[ColumnMeta],
                 steps: list[CleaningStep]) -> tuple[pd.DataFrame, list[ColumnMeta], list[StepSummary]]:
    """Replay the active steps in order."""
    summaries = []
    for step in steps:
        if not step.is_active:
            continue
        result = apply_step(frame, columns, step)
        frame, columns = result.frame, result.columns
        summaries.append(result.summary)
    return frame, columns, summaries


def recipe_hash(steps: list[CleaningStep]) -> str:
    payload = [{"op": s.operation, "params": s.params, "active": s.is_active} for s in steps]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16]


def suggest_steps(issues: list[Any]) -> list[CleaningStep]:
    """Turn validation issues into suggested steps. Nothing is applied automatically (BR-12)."""
    suggestions: list[CleaningStep] = []
    for issue in issues:
        if issue.suggested_step == "drop_duplicates":
            suggestions.append(CleaningStep("drop_duplicates"))
        elif issue.suggested_step and issue.column:
            wanted = issue.suggested_step.split(",")
            if "trim_text" in wanted:
                suggestions.append(CleaningStep("trim_text", {"columns": [issue.column]}))
            if "normalize_case" in wanted:
                suggestions.append(CleaningStep("normalize_case", {"columns": [issue.column], "case": "most_common"}))
    return suggestions
