"""Shared data contract used by the engine, templates, question parser, services and UI.

These are plain dataclasses. A ``QuerySpec`` is the only way to ask the engine for a
calculation, and it round-trips to JSON so saved analyses can be replayed exactly.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

import pandas as pd

DETECTED_TYPES = (
    "integer", "decimal", "currency", "percentage", "datetime",
    "boolean", "categorical", "identifier", "text", "empty",
)
FILTER_OPS = (
    "eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte",
    "between", "contains", "is_null", "not_null",
)
AGGREGATIONS = (
    "count", "count_distinct", "sum", "mean", "median", "min", "max", "std", "share",
)
TIME_GRAINS = ("day", "week", "month", "quarter", "year")
REFERENCE_MODES = ("latest_in_data", "today")
RELATIVE_PERIODS = (
    "last_7_days", "last_30_days", "this_month", "last_month",
    "this_quarter", "last_quarter", "this_year", "last_year",
)
CLEANING_OPERATIONS = (
    "drop_duplicates", "drop_missing", "fill_missing", "cast_type",
    "trim_text", "normalize_case", "remove_outliers", "rename_column", "drop_column",
)


def _require(value: Any, allowed: tuple[str, ...], name: str) -> None:
    if value not in allowed:
        raise ValueError(f"{name} must be one of {allowed}, got {value!r}")


@dataclass
class ColumnMeta:
    name: str
    label: str
    detected_type: str
    type_confidence: float
    role: str | None = None
    role_confidence: float | None = None
    role_confirmed: bool = False
    profile: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require(self.detected_type, DETECTED_TYPES, "detected_type")
        if self.role_confirmed and not self.role:
            raise ValueError("a confirmed column must have a role")


@dataclass(frozen=True)
class Role:
    """A semantic meaning a column can have, e.g. ``monetary_amount`` or ``customer_id``.

    ``synonyms`` are matched against column-name tokens; ``types`` lists the detected types
    the role accepts. ``multiple`` allows several columns to share the role (e.g. category).
    """

    id: str
    label: str
    synonyms: tuple[str, ...]
    types: tuple[str, ...]
    multiple: bool = False

    def __post_init__(self) -> None:
        for t in self.types:
            _require(t, DETECTED_TYPES, "role type")


@dataclass
class RoleSuggestion:
    column: str
    role: str
    confidence: float
    reason: str


@dataclass
class CleaningStep:
    operation: str
    params: dict[str, Any] = field(default_factory=dict)
    is_active: bool = True

    def __post_init__(self) -> None:
        _require(self.operation, CLEANING_OPERATIONS, "operation")


@dataclass
class Filter:
    column: str
    op: str
    value: Any = None

    def __post_init__(self) -> None:
        _require(self.op, FILTER_OPS, "op")


@dataclass
class Metric:
    agg: str
    column: str | None = None
    role: str | None = None  # templates refer to roles; resolved to a column before running
    label: str | None = None

    def __post_init__(self) -> None:
        _require(self.agg, AGGREGATIONS, "agg")
        if self.agg != "count" and self.column is None and self.role is None:
            raise ValueError(f"aggregation {self.agg!r} needs a column or a role")


@dataclass
class QuerySpec:
    metrics: list[Metric]
    group_by: list[str] = field(default_factory=list)
    filters: list[Filter] = field(default_factory=list)
    date_column: str | None = None
    date_range: tuple[date, date] | None = None
    relative_period: str | None = None
    reference_mode: str = "latest_in_data"
    time_grain: str | None = None
    sort_by: str | None = None
    sort_desc: bool = True
    limit: int | None = None
    compare: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if not self.metrics:
            raise ValueError("a QuerySpec needs at least one metric")
        _require(self.reference_mode, REFERENCE_MODES, "reference_mode")
        if self.time_grain is not None:
            _require(self.time_grain, TIME_GRAINS, "time_grain")
        if self.relative_period is not None:
            _require(self.relative_period, RELATIVE_PERIODS, "relative_period")
            if self.date_range is not None:
                raise ValueError("use either date_range or relative_period, not both")
        if (self.date_range or self.relative_period or self.time_grain) and not self.date_column:
            raise ValueError("date filters and time grains need a date_column")
        if self.date_range is not None and self.date_range[0] > self.date_range[1]:
            raise ValueError("date_range start is after its end")
        if self.limit is not None and self.limit < 1:
            raise ValueError("limit must be at least 1")

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.date_range is not None:
            data["date_range"] = [d.isoformat() for d in self.date_range]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QuerySpec:
        data = dict(data)
        data["metrics"] = [Metric(**m) for m in data.get("metrics", [])]
        data["filters"] = [Filter(**f) for f in data.get("filters", [])]
        if data.get("date_range") is not None:
            start, end = data["date_range"]
            data["date_range"] = (date.fromisoformat(start), date.fromisoformat(end))
        return cls(**data)


@dataclass
class QueryResult:
    data: pd.DataFrame
    method: str
    filters_text: str
    rows_used: int
    rows_excluded: int
    spec: QuerySpec
    reference_date: date | None = None
    resolved_range: tuple[date, date] | None = None
    warnings: list[str] = field(default_factory=list)
    dimensions: list[str] = field(default_factory=list)  # grouping columns in ``data`` (incl. "period")
    measures: list[str] = field(default_factory=list)    # metric columns in ``data``, in spec order
    measure_kinds: dict[str, str] = field(default_factory=dict)  # measure -> display kind (currency, count, ...)


@dataclass
class ChartSpec:
    kind: str  # line, bar, histogram, box, scatter, heatmap, pie
    x: str | None = None
    y: str | None = None
    color: str | None = None
    title: str = ""


@dataclass
class Insight:
    rule: str
    title: str
    detail: str
    evidence: dict[str, Any]
    magnitude: float
