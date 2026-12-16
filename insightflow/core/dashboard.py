"""Automatic dashboard planning for any dataset (the General Purpose experience).

The planner only *chooses* what to show from the actual columns and their types or
meanings; every number is then calculated by ``run_query``. Nothing is assumed: no
revenue, customer or date column is required. Industry templates (milestone 7) add their
own KPIs on top of the same mechanism.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

import pandas as pd

from insightflow.models import ColumnMeta, Filter, Metric, QuerySpec

NUMERIC = ("integer", "decimal", "currency", "percentage")
SUM_ROLES = {"monetary_amount", "quantity"}
MEAN_ROLES = {"score", "percentage", "duration"}
MEASURE_PRIORITY = ["monetary_amount", "quantity", "score", "duration", "percentage", None]
DIMENSION_ROLE_PRIORITY = ["category", "location", "status", None, "person_name"]


@dataclass
class KpiPlan:
    title: str
    spec: QuerySpec


@dataclass
class ChartPlan:
    title: str
    spec: QuerySpec


@dataclass
class DashboardPlan:
    date_column: str | None
    kpis: list[KpiPlan]
    charts: list[ChartPlan]
    measures: list[str]
    dimensions: list[str]


def _stats(meta: ColumnMeta) -> dict:
    return meta.profile.get("stats", {})


def pick_date_column(columns: list[ColumnMeta], frame: pd.DataFrame) -> str | None:
    dates = [m for m in columns if m.detected_type == "datetime" and frame[m.name].notna().any()]
    if not dates:
        return None
    dates.sort(key=lambda m: (m.role != "event_date", -int(frame[m.name].notna().sum())))
    return dates[0].name


PRIMARY_WORDS = {"revenue", "sales", "amount", "total", "value", "income", "spend", "salary", "payroll", "gmv"}
RATE_WORDS = {"price", "rate", "fee", "unit", "per", "avg", "average", "ratio", "pct", "percent"}


def _words(meta: ColumnMeta) -> set[str]:
    import re

    return set(re.split(r"[^a-z0-9]+", f"{meta.name} {meta.label}".lower())) - {""}


def is_rate_like(meta: ColumnMeta) -> bool:
    """Unit prices, fees and rates are averaged, never summed."""
    words = _words(meta)
    return bool(words & RATE_WORDS) and not (words & PRIMARY_WORDS)


def pick_measures(columns: list[ColumnMeta], frame: pd.DataFrame, limit: int = 3) -> list[ColumnMeta]:
    measures = [m for m in columns if m.detected_type in NUMERIC and frame[m.name].notna().any()]

    def rank(m: ColumnMeta) -> tuple:
        role = m.role if m.role in MEASURE_PRIORITY else None
        primary = bool(_words(m) & PRIMARY_WORDS)
        return (MEASURE_PRIORITY.index(role), not primary, is_rate_like(m), -int(frame[m.name].notna().sum()))

    return sorted(measures, key=rank)[:limit]


def pick_dimensions(columns: list[ColumnMeta], frame: pd.DataFrame, limit: int = 3) -> list[ColumnMeta]:
    dims = []
    for m in columns:
        if m.detected_type not in ("categorical", "boolean"):
            continue
        distinct = frame[m.name].nunique(dropna=True)
        if 2 <= distinct <= 20:
            dims.append((m, distinct))

    def rank(item: tuple[ColumnMeta, int]) -> tuple:
        m, distinct = item
        role = m.role if m.role in DIMENSION_ROLE_PRIORITY else None
        return (DIMENSION_ROLE_PRIORITY.index(role), float(frame[m.name].isna().mean()), distinct)

    return [m for m, _ in sorted(dims, key=rank)[:limit]]


def default_agg(meta: ColumnMeta) -> str:
    if is_rate_like(meta):
        return "mean"
    if meta.role in SUM_ROLES or meta.detected_type == "currency":
        return "sum"
    if meta.role in MEAN_ROLES or meta.detected_type in ("percentage", "decimal"):
        return "mean"
    return "sum"


def pick_entity(columns: list[ColumnMeta], frame: pd.DataFrame) -> ColumnMeta | None:
    """An identifier that repeats (e.g. customer ID across orders) is worth a distinct count."""
    for m in columns:
        if m.detected_type == "identifier":
            values = frame[m.name].dropna()
            if len(values) and values.nunique() / len(values) < 0.9:
                return m
    return None


def time_grain_for(frame: pd.DataFrame, date_column: str) -> str:
    values = frame[date_column].dropna()
    if values.empty:
        return "month"
    span = (values.max() - values.min()).days
    if span <= 45:
        return "day"
    if span <= 190:
        return "week"
    if span <= 1100:
        return "month"
    return "quarter"


def plan_dashboard(columns: list[ColumnMeta], frame: pd.DataFrame) -> DashboardPlan:
    date_column = pick_date_column(columns, frame)
    measures = pick_measures(columns, frame)
    dims = pick_dimensions(columns, frame)
    entity = pick_entity(columns, frame)
    labels = {m.name: m.label for m in columns}

    kpis = [KpiPlan("Records", QuerySpec([Metric("count", label="Records")]))]
    for meta in measures[:2]:
        agg = default_agg(meta)
        word = "Total" if agg == "sum" else "Average"
        title = f"{word} {meta.label[0].lower() + meta.label[1:] if meta.label[1:2].islower() else meta.label}"
        kpis.append(KpiPlan(title, QuerySpec([Metric(agg, meta.name, label=title)])))
    if entity is not None:
        label = entity.label[0].lower() + entity.label[1:] if entity.label[1:2].islower() else entity.label
        title = f"Unique {label}s" if label.endswith("ID") else f"Unique {label}"
        kpis.append(KpiPlan(title, QuerySpec([Metric("count_distinct", entity.name, label=title)])))
    elif len(measures) > 2:
        meta = measures[2]
        agg = default_agg(meta)
        label = meta.label[0].lower() + meta.label[1:] if meta.label[1:2].islower() else meta.label
        title = f"{'Total' if agg == 'sum' else 'Average'} {label}"
        kpis.append(KpiPlan(title, QuerySpec([Metric(agg, meta.name, label=title)])))

    primary = Metric(default_agg(measures[0]), measures[0].name) if measures else Metric("count")
    charts: list[ChartPlan] = []
    if date_column:
        grain = time_grain_for(frame, date_column)
        charts.append(ChartPlan("Trend", QuerySpec([primary], date_column=date_column, time_grain=grain)))
    for meta in dims:
        charts.append(ChartPlan(f"By {labels[meta.name]}", QuerySpec([primary], group_by=[meta.name])))
    if len(measures) > 1 and dims:
        second = Metric(default_agg(measures[1]), measures[1].name)
        charts.append(ChartPlan(f"{labels[measures[1].name]} by {labels[dims[0].name]}",
                                QuerySpec([second], group_by=[dims[0].name])))
    status = next((m for m in dims if m.role == "status" or m.detected_type == "boolean"), None)
    if status is not None and frame[status.name].nunique() <= 6:
        charts.append(ChartPlan(f"Share by {labels[status.name]}",
                                QuerySpec([Metric("count", label="Records")], group_by=[status.name])))
    return DashboardPlan(date_column, kpis[:4], charts[:6], [m.name for m in measures], [m.name for m in dims])


def scoped(spec: QuerySpec, filters: list[Filter], date_column: str | None,
           date_range: tuple[date, date] | None = None, relative_period: str | None = None,
           reference_mode: str = "latest_in_data") -> QuerySpec:
    """Apply the dashboard-wide filters and date scope to a planned spec."""
    changes: dict = {"filters": [*spec.filters, *filters]}
    if date_column and (date_range or relative_period):
        changes.update(date_column=date_column, date_range=date_range, relative_period=relative_period,
                       reference_mode=reference_mode)
    return replace(spec, **changes)
