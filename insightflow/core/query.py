"""The single calculation path of InsightFlow AI.

Every number shown anywhere (dashboard, Analysis Builder, template KPIs, Ask Your Data,
insights, reports) comes from :func:`run_query`. It validates a ``QuerySpec`` against the
column types, applies filters and the date range, aggregates, ranks or compares, and
returns a ``QueryResult`` that explains itself: the calculation method in plain English,
the filters applied, rows used and skipped, the reference date and the resolved range.

No user text is ever evaluated: filters and aggregations are a fixed set of pandas
operations selected by the spec's validated values.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta
from typing import Any

import pandas as pd

from insightflow.core.formatting import format_date, format_range
from insightflow.models import ColumnMeta, Filter, Metric, QueryResult, QuerySpec

NUMERIC_TYPES = ("integer", "decimal", "currency", "percentage")
GROUPABLE_TYPES = ("categorical", "boolean", "identifier", "text", "integer")
TEXT_OPS = ("eq", "ne", "in", "not_in", "contains", "is_null", "not_null")
ORDER_OPS = ("eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte", "between", "is_null", "not_null")
MISSING_GROUP = "(missing)"

AGG_LABELS = {
    "sum": "Total", "mean": "Average", "median": "Median", "min": "Minimum", "max": "Maximum",
    "std": "Std. deviation of", "count": "Count of", "count_distinct": "Unique", "share": "Share of",
}
AGG_WORDS = {
    "sum": "sum", "mean": "average", "median": "median", "min": "minimum", "max": "maximum",
    "std": "standard deviation", "count": "count", "count_distinct": "number of distinct values",
    "share": "share of total",
}
OP_WORDS = {"eq": "is", "ne": "is not", "in": "is one of", "not_in": "is not one of", "gt": ">", "gte": "≥",
            "lt": "<", "lte": "≤", "between": "is between", "contains": "contains",
            "is_null": "is missing", "not_null": "is not missing"}
GRAIN_FREQ = {"day": "D", "week": "W-SUN", "month": "M", "quarter": "Q", "year": "Y"}
PERIOD_WORDS = {
    "last_7_days": "last 7 days", "last_30_days": "last 30 days", "this_month": "this month",
    "last_month": "last month", "this_quarter": "this quarter", "last_quarter": "last quarter",
    "this_year": "this year", "last_year": "last year",
}


class QueryError(ValueError):
    """The spec cannot be calculated on this data; the message is written for the end user."""


# --- metadata helpers ---------------------------------------------------------------------

def _meta_map(columns: list[ColumnMeta]) -> dict[str, ColumnMeta]:
    return {m.name: m for m in columns}


def _require_column(name: str, metas: dict[str, ColumnMeta], frame: pd.DataFrame) -> ColumnMeta:
    if name not in metas or name not in frame.columns:
        raise QueryError(f"Column '{name}' is not in this dataset.")
    return metas[name]


def _label(name: str, metas: dict[str, ColumnMeta]) -> str:
    meta = metas.get(name)
    return meta.label if meta else name


def metric_label(metric: Metric, metas: dict[str, ColumnMeta]) -> str:
    if metric.label:
        return metric.label
    if metric.agg == "count" and metric.column is None:
        return "Rows"
    return f"{AGG_LABELS[metric.agg]} {_inline(_label(metric.column, metas))}"


def _inline(label: str) -> str:
    """'Order amount' -> 'order amount' after a word like 'Total'; keeps 'NPS score', 'ID'."""
    if len(label) > 1 and label[0].isupper() and not label[1].isupper():
        return label[0].lower() + label[1:]
    return label


def measure_kind(metric: Metric, metas: dict[str, ColumnMeta]) -> str:
    """How a metric's values should be displayed."""
    if metric.agg in ("count", "count_distinct"):
        return "count"
    if metric.agg == "share":
        return "percentage"
    meta = metas.get(metric.column)
    if meta is None:
        return "decimal"
    if meta.detected_type == "datetime":
        return "datetime"
    if meta.detected_type == "currency" or meta.role == "monetary_amount":
        return "currency"
    if meta.detected_type == "percentage":
        return "percentage"
    if meta.detected_type == "integer" and metric.agg in ("sum", "min", "max", "median"):
        return "integer"
    return "decimal"


# --- reference dates and ranges -----------------------------------------------------------

def resolve_reference_date(frame: pd.DataFrame, date_column: str, mode: str, today: date | None = None) -> date:
    """``latest_in_data``: the latest date in the whole dataset (default). ``today``: the actual date."""
    if mode == "today":
        return today or date.today()
    latest = frame[date_column].max()
    if pd.isna(latest):
        raise QueryError(f"'{date_column}' has no dates, so a relative period cannot be calculated.")
    return pd.Timestamp(latest).date()


def _quarter_start(d: date) -> date:
    return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)


def resolve_relative_period(period: str, reference: date) -> tuple[date, date]:
    """Inclusive date range for a relative period ending on (or before) ``reference``."""
    if period == "last_7_days":
        return reference - timedelta(days=6), reference
    if period == "last_30_days":
        return reference - timedelta(days=29), reference
    if period == "this_month":
        return reference.replace(day=1), reference
    if period == "last_month":
        end = reference.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    if period == "this_quarter":
        return _quarter_start(reference), reference
    if period == "last_quarter":
        end = _quarter_start(reference) - timedelta(days=1)
        return _quarter_start(end), end
    if period == "this_year":
        return date(reference.year, 1, 1), reference
    if period == "last_year":
        return date(reference.year - 1, 1, 1), date(reference.year - 1, 12, 31)
    raise QueryError(f"Unknown period '{period}'.")


def _is_number(value: Any) -> bool:
    return pd.api.types.is_number(value) and not isinstance(value, bool) and not pd.isna(value)


def previous_range(start: date, end: date) -> tuple[date, date]:
    """The comparable range before [start, end].

    Whole months map to the same number of whole months before; a partial month starting on
    the 1st (month to date) maps to the same days of the previous month; anything else maps
    to the equally long range immediately before.
    """
    if start.day == 1 and (start.year, start.month) == (end.year, end.month) \
            and end.day != monthrange(end.year, end.month)[1]:
        prev_end_of_month = start - timedelta(days=1)
        first = prev_end_of_month.replace(day=1)
        return first, first.replace(day=min(end.day, prev_end_of_month.day))
    if start.day == 1 and end.day == monthrange(end.year, end.month)[1]:
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        first = date(start.year, start.month, 1)
        for _ in range(months):
            first = (first - timedelta(days=1)).replace(day=1)
        last_month_end = start - timedelta(days=1)
        return first, last_month_end
    length = (end - start).days + 1
    return start - timedelta(days=length), start - timedelta(days=1)


# --- filters ------------------------------------------------------------------------------

def _filter_mask(series: pd.Series, flt: Filter, meta: ColumnMeta) -> pd.Series:
    op, value = flt.op, flt.value
    kind = meta.detected_type
    allowed = TEXT_OPS if kind in ("categorical", "text", "identifier", "boolean") else ORDER_OPS
    if op not in allowed:
        raise QueryError(f"'{OP_WORDS[op]}' cannot be used on {meta.label} ({kind}).")
    if op == "is_null":
        return series.isna()
    if op == "not_null":
        return series.notna()

    def cast(v: Any) -> Any:
        if kind == "datetime":
            return pd.Timestamp(v)
        if kind in NUMERIC_TYPES:
            return float(v)
        if kind == "boolean":
            return v if isinstance(v, bool) else str(v).strip().lower() in ("true", "yes", "y", "1")
        return str(v)

    try:
        if op in ("in", "not_in"):
            values = [cast(v) for v in (value if isinstance(value, (list, tuple, set)) else [value])]
            mask = series.isin(values)
            return mask.fillna(False) if op == "in" else (~mask.fillna(False) & series.notna())
        if op == "between":
            low, high = (cast(v) for v in value)
            if kind == "datetime":
                return series.dt.normalize().between(low.normalize(), high.normalize()).fillna(False)
            return series.between(low, high).fillna(False)
        if op == "contains":
            return series.astype("string").str.contains(str(value), case=False, regex=False).fillna(False)
        target = cast(value)
    except (TypeError, ValueError) as exc:
        raise QueryError(f"The filter value {value!r} does not fit {meta.label} ({kind}).") from exc
    comparisons = {"eq": series == target, "ne": series != target, "gt": series > target,
                   "gte": series >= target, "lt": series < target, "lte": series <= target}
    mask = comparisons[op]
    return mask.fillna(False).astype(bool) if hasattr(mask, "fillna") else mask


def apply_filters(frame: pd.DataFrame, filters: list[Filter], columns: list[ColumnMeta]) -> pd.DataFrame:
    metas = _meta_map(columns)
    mask = pd.Series(True, index=frame.index)
    for flt in filters:
        meta = _require_column(flt.column, metas, frame)
        mask &= _filter_mask(frame[flt.column], flt, meta).astype(bool)
    return frame[mask]


def _value_text(value: Any, kind: str, date_format: str) -> str:
    if isinstance(value, (list, tuple, set)):
        return ", ".join(_value_text(v, kind, date_format) for v in value)
    if kind == "datetime":
        return format_date(value, date_format)
    return str(value)


def describe_filters(filters: list[Filter], metas: dict[str, ColumnMeta], date_format: str) -> str:
    parts = []
    for flt in filters:
        meta = metas.get(flt.column)
        kind = meta.detected_type if meta else "text"
        label = _label(flt.column, metas)
        if flt.op in ("is_null", "not_null"):
            parts.append(f"{label} {OP_WORDS[flt.op]}")
        elif flt.op == "between":
            low, high = flt.value
            parts.append(f"{label} is between {_value_text(low, kind, date_format)} and {_value_text(high, kind, date_format)}")
        else:
            parts.append(f"{label} {OP_WORDS[flt.op]} {_value_text(flt.value, kind, date_format)}")
    return "; ".join(parts)


# --- validation ---------------------------------------------------------------------------

def validate_spec(spec: QuerySpec, frame: pd.DataFrame, columns: list[ColumnMeta]) -> None:
    metas = _meta_map(columns)
    for metric in spec.metrics:
        if metric.column is None:
            if metric.role is not None:
                raise QueryError(f"No column is confirmed as {metric.role.replace('_', ' ')}.")
            if metric.agg not in ("count", "share"):
                raise QueryError(f"{AGG_WORDS[metric.agg].capitalize()} needs a column.")
            continue
        meta = _require_column(metric.column, metas, frame)
        kind = meta.detected_type
        if metric.agg in ("sum", "mean", "median", "std") and kind not in NUMERIC_TYPES:
            why = " Identifiers are labels, not quantities." if kind == "identifier" else ""
            raise QueryError(f"Cannot calculate the {AGG_WORDS[metric.agg]} of {meta.label} ({kind}).{why}")
        if metric.agg in ("min", "max") and kind not in (*NUMERIC_TYPES, "datetime"):
            raise QueryError(f"Cannot find the {AGG_WORDS[metric.agg]} of {meta.label} ({kind}).")
        if metric.agg == "share" and kind not in NUMERIC_TYPES:
            raise QueryError(f"A share of total needs a numeric column; {meta.label} is {kind}.")
    if any(m.agg == "share" for m in spec.metrics) and not (spec.group_by or spec.time_grain):
        raise QueryError("A share of total needs something to split by (a group or a time grain).")
    for name in spec.group_by:
        meta = _require_column(name, metas, frame)
        if meta.detected_type == "datetime":
            raise QueryError(f"Use a time grain (day, week, month...) to group by the date {meta.label}.")
        if meta.detected_type not in GROUPABLE_TYPES:
            raise QueryError(f"{meta.label} ({meta.detected_type}) has too many distinct values to group by.")
    if spec.date_column:
        meta = _require_column(spec.date_column, metas, frame)
        if meta.detected_type != "datetime":
            raise QueryError(f"{meta.label} is not a date column.")
    for flt in spec.filters:
        _require_column(flt.column, metas, frame)
    if spec.compare:
        ctype = spec.compare.get("type")
        if ctype == "segments":
            meta = _require_column(spec.compare.get("column", ""), metas, frame)
            if meta.detected_type not in GROUPABLE_TYPES:
                raise QueryError(f"Cannot compare segments of {meta.label} ({meta.detected_type}).")
            if len(spec.compare.get("values", [])) < 2:
                raise QueryError("Choose at least two values to compare.")
        elif ctype == "previous_period":
            if not (spec.date_range or spec.relative_period):
                raise QueryError("Comparing with the previous period needs a date range.")
        else:
            raise QueryError(f"Unknown comparison '{ctype}'.")
        if spec.group_by or spec.time_grain:
            raise QueryError("A comparison cannot also be grouped; remove the grouping or the comparison.")


# --- aggregation --------------------------------------------------------------------------

def _aggregate_series(values: pd.Series, agg: str) -> Any:
    if agg == "count":
        return int(values.notna().sum())
    if agg == "count_distinct":
        return int(values.nunique(dropna=True))
    numbers = values.astype("float64") if not pd.api.types.is_datetime64_any_dtype(values) else values
    if agg in ("sum", "share"):
        return float(numbers.sum(min_count=1)) if numbers.notna().any() else float("nan")
    return getattr(numbers, agg)()


def _metric_values(frame: pd.DataFrame, metric: Metric) -> pd.Series:
    if metric.column is None:
        return pd.Series(1, index=frame.index)
    return frame[metric.column]


def _aggregate_frame(frame: pd.DataFrame, keys: list[str], spec: QuerySpec, labels: list[str]) -> pd.DataFrame:
    if not keys:
        row = {label: _aggregate_series(_metric_values(frame, m), m.agg) for m, label in zip(spec.metrics, labels)}
        return pd.DataFrame([row])
    grouped = frame.groupby(keys, dropna=False, sort=False, observed=True)
    pieces = {}
    for metric, label in zip(spec.metrics, labels):
        values = _metric_values(frame, metric)
        pieces[label] = values.groupby([frame[k] for k in keys], dropna=False, sort=False).agg(
            lambda s, agg=metric.agg: _aggregate_series(s, agg))
    out = pd.DataFrame(pieces).reset_index()
    out.columns = [*keys, *labels]
    del grouped
    for metric, label in zip(spec.metrics, labels):
        if metric.agg == "share":
            total = out[label].sum()
            out[label] = 100 * out[label] / total if total else float("nan")
    return out


def _complete_periods(out: pd.DataFrame, spec: QuerySpec, labels: list[str], start: date | None,
                      end: date | None) -> pd.DataFrame:
    """For a trend with no other grouping, include empty periods: 0 for counts and sums."""
    if out.empty:
        return out
    freq = GRAIN_FREQ[spec.time_grain]
    first = pd.Timestamp(start) if start else out["period"].min()
    last = pd.Timestamp(end) if end else out["period"].max()
    full = pd.period_range(first, last, freq=freq).to_timestamp(how="start")
    out = out.set_index("period").reindex(full)
    for metric, label in zip(spec.metrics, labels):
        if metric.agg in ("count", "count_distinct", "sum", "share"):
            out[label] = out[label].fillna(0)
    return out.rename_axis("period").reset_index()


# --- method text --------------------------------------------------------------------------

def _method_text(spec: QuerySpec, metas: dict[str, ColumnMeta], labels: list[str], groups_total: int | None,
                 reference: date | None, resolved: tuple[date, date] | None, date_format: str,
                 in_scope: int, total: int, skipped: dict[str, int]) -> str:
    parts = []
    metric_words = []
    for metric in spec.metrics:
        if metric.column is None:
            metric_words.append("count of rows" if metric.agg == "count" else "share of rows")
        else:
            metric_words.append(f"{AGG_WORDS[metric.agg]} of {_label(metric.column, metas)}")
    parts.append(", ".join(metric_words).capitalize())
    if spec.group_by:
        parts.append("by " + ", ".join(_label(g, metas) for g in spec.group_by))
    if spec.time_grain:
        parts.append(f"per {spec.time_grain} of {_label(spec.date_column, metas)}")
    text = " ".join(parts)
    if spec.compare and spec.compare.get("type") == "segments":
        text += f", compared across {_label(spec.compare['column'], metas)}"
    if spec.compare and spec.compare.get("type") == "previous_period":
        text += ", compared with the previous period"
    if spec.sort_by and (spec.group_by or spec.time_grain):
        text += f", sorted {'high to low' if spec.sort_desc else 'low to high'}"
    if spec.limit and groups_total is not None:
        text += f", top {min(spec.limit, groups_total)} of {groups_total}"
    if resolved:
        dates = format_range(resolved[0], resolved[1], date_format)
        if spec.relative_period:
            source = "the latest date in the data" if spec.reference_mode == "latest_in_data" else "today's date"
            text += (f"; {PERIOD_WORDS[spec.relative_period]} = {dates} "
                     f"(reference date {format_date(reference, date_format)}: {source})")
        else:
            text += f"; dates {dates}"
    text += f". {in_scope:,} of {total:,} rows used"
    if skipped:
        text += "; " + "; ".join(f"{n:,} with missing {_label(c, metas)} skipped" for c, n in skipped.items())
    return text + "."


# --- main entry point ---------------------------------------------------------------------

def run_query(frame: pd.DataFrame, spec: QuerySpec, columns: list[ColumnMeta], today: date | None = None,
              date_format: str = "DD/MM/YYYY") -> QueryResult:
    """Validate and run ``spec`` on a typed frame. See the module docstring."""
    validate_spec(spec, frame, columns)
    metas = _meta_map(columns)
    total_rows = len(frame)
    labels = [metric_label(m, metas) for m in spec.metrics]
    if len(set(labels)) != len(labels):
        raise QueryError("Two metrics have the same name; give one of them a different label.")
    kinds = {label: measure_kind(m, metas) for m, label in zip(spec.metrics, labels)}
    warnings: list[str] = []

    scoped = apply_filters(frame, spec.filters, columns)
    filters_text = describe_filters(spec.filters, metas, date_format)

    reference: date | None = None
    resolved: tuple[date, date] | None = None
    if spec.relative_period:
        reference = resolve_reference_date(frame, spec.date_column, spec.reference_mode, today)
        resolved = resolve_relative_period(spec.relative_period, reference)
    elif spec.date_range:
        resolved = (spec.date_range[0], spec.date_range[1])
    if resolved:
        dates = scoped[spec.date_column].dt.normalize()
        in_range = dates.between(pd.Timestamp(resolved[0]), pd.Timestamp(resolved[1]))
        missing_dates = int(scoped[spec.date_column].isna().sum())
        scoped = scoped[in_range.fillna(False)]
        if missing_dates:
            warnings.append(f"{missing_dates:,} rows have no {_label(spec.date_column, metas)} and are outside every date range.")
        if scoped.empty:
            warnings.append(f"No rows fall in {format_range(resolved[0], resolved[1], date_format)}.")

    if spec.time_grain:
        missing_dates = int(scoped[spec.date_column].isna().sum())
        if missing_dates and not resolved:
            warnings.append(f"{missing_dates:,} rows with no {_label(spec.date_column, metas)} are left out of the trend.")
        scoped = scoped[scoped[spec.date_column].notna()]

    skipped = {m.column: int(scoped[m.column].isna().sum()) for m in spec.metrics
               if m.column is not None and m.agg not in ("count_distinct",) and scoped[m.column].isna().any()}

    groups_total: int | None = None
    dimensions: list[str] = []
    if spec.compare:
        data = _compare(scoped, frame, spec, labels, metas, resolved, date_format, warnings)
        dimensions = ["segment"]
    else:
        work = scoped.copy()
        keys = []
        if spec.time_grain:
            work["period"] = work[spec.date_column].dt.to_period(GRAIN_FREQ[spec.time_grain]).dt.start_time
            keys.append("period")
        for g in spec.group_by:
            if work[g].isna().any():
                work[g] = work[g].astype("object").where(work[g].notna(), MISSING_GROUP)
            keys.append(g)
        data = _aggregate_frame(work, keys, spec, labels)
        if spec.time_grain and not spec.group_by:
            data = _complete_periods(data, spec, labels, resolved[0] if resolved else None,
                                     resolved[1] if resolved else None)
        dimensions = keys
        if keys:
            groups_total = len(data)
            if spec.sort_by:
                sort_col = spec.sort_by if spec.sort_by in data.columns else (
                    labels[[m.column for m in spec.metrics].index(spec.sort_by)]
                    if spec.sort_by in [m.column for m in spec.metrics] else None)
                if sort_col is None:
                    raise QueryError(f"Cannot sort by '{spec.sort_by}': it is not part of the result.")
                data = data.sort_values(sort_col, ascending=not spec.sort_desc, kind="stable", na_position="last")
            elif spec.time_grain:
                data = data.sort_values("period", kind="stable")
            elif spec.group_by:
                data = data.sort_values(labels[0], ascending=False, kind="stable", na_position="last")
            if spec.limit:
                data = data.head(spec.limit)
            data = data.reset_index(drop=True)

    method = _method_text(spec, metas, labels, groups_total, reference, resolved, date_format,
                          len(scoped), total_rows, skipped)
    if spec.filters:
        method = f"{method} Filters: {filters_text}."
    return QueryResult(
        data=data, method=method, filters_text=filters_text, rows_used=len(scoped),
        rows_excluded=max(skipped.values(), default=0), spec=spec, reference_date=reference,
        resolved_range=resolved, warnings=warnings, dimensions=dimensions, measures=labels,
        measure_kinds=kinds,
    )


def _compare(scoped: pd.DataFrame, frame: pd.DataFrame, spec: QuerySpec, labels: list[str],
             metas: dict[str, ColumnMeta], resolved: tuple[date, date] | None, date_format: str,
             warnings: list[str]) -> pd.DataFrame:
    """Two or more segments, or the range against the previous equal-length range."""
    rows = []
    if spec.compare["type"] == "segments":
        column = spec.compare["column"]
        for value in spec.compare["values"]:
            part = scoped[scoped[column].astype("string") == str(value)]
            if part.empty:
                warnings.append(f"No rows where {_label(column, metas)} is {value}.")
            row = {"segment": str(value)}
            row.update({label: _aggregate_series(_metric_values(part, m), m.agg)
                        for m, label in zip(spec.metrics, labels)})
            rows.append(row)
    else:
        prev_start, prev_end = previous_range(*resolved)
        base = apply_filters(frame, spec.filters, list(metas.values()))
        dates = base[spec.date_column].dt.normalize()
        previous = base[dates.between(pd.Timestamp(prev_start), pd.Timestamp(prev_end)).fillna(False)]
        for name, part, (start, end) in (("Previous period", previous, (prev_start, prev_end)),
                                         ("Selected period", scoped, resolved)):
            row = {"segment": f"{name} ({format_range(start, end, date_format)})"}
            row.update({label: _aggregate_series(_metric_values(part, m), m.agg)
                        for m, label in zip(spec.metrics, labels)})
            rows.append(row)
        if previous.empty:
            warnings.append("The previous period has no rows, so the change cannot be calculated.")
    data = pd.DataFrame(rows)
    if len(data) == 2:
        change = {"segment": "Change"}
        pct = {"segment": "Change (%)"}
        for label in labels:
            first, second = data[label].iloc[0], data[label].iloc[1]
            numeric = _is_number(first) and _is_number(second)
            change[label] = second - first if numeric else None
            pct[label] = (100 * (second - first) / abs(first)) if numeric and first else None
        data = pd.concat([data, pd.DataFrame([change, pct])], ignore_index=True)
        if any(pct[label] is None for label in labels):
            warnings.append("The percentage change is not shown where the first value is zero or missing.")
    return data
