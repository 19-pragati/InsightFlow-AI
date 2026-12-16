"""Data validation rules (FR-13, BR-04).

Rules only report problems; they never change data. Each issue says how many rows it
affects and, where possible, which cleaning step would address it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd

from insightflow.models import ColumnMeta

NON_NEGATIVE_ROLES = {"monetary_amount", "quantity", "duration", "percentage", "score"}
NON_NEGATIVE_TYPES = {"currency", "percentage"}


@dataclass
class Issue:
    column: str | None
    rule: str
    severity: str  # "warning" or "info"
    count: int
    message: str
    examples: list[Any] = field(default_factory=list)
    suggested_step: str | None = None


def _examples(values: pd.Series, n: int = 3) -> list[Any]:
    return [v.isoformat() if hasattr(v, "isoformat") else (v.item() if hasattr(v, "item") else v)
            for v in values.head(n).tolist()]


def validate(frame: pd.DataFrame, columns: list[ColumnMeta], today: date | None = None) -> list[Issue]:
    """Check a typed frame. ``today`` is injectable for tests."""
    today = today or date.today()
    issues: list[Issue] = []

    dup_count = int(frame.duplicated().sum())
    if dup_count:
        issues.append(Issue(None, "duplicate_rows", "warning", dup_count,
                            f"{dup_count:,} rows are exact copies of another row.",
                            suggested_step="drop_duplicates"))

    for meta in columns:
        series = frame[meta.name]
        present = series.dropna()
        if present.empty:
            issues.append(Issue(meta.name, "empty_column", "info", len(series), "This column has no values."))
            continue

        missing_share = series.isna().mean()
        if missing_share > 0.5:
            issues.append(Issue(meta.name, "mostly_missing", "warning", int(series.isna().sum()),
                                f"{missing_share:.0%} of values are missing."))

        numeric = meta.detected_type in ("integer", "decimal", "currency", "percentage")
        if numeric and (meta.detected_type in NON_NEGATIVE_TYPES or meta.role in NON_NEGATIVE_ROLES):
            negatives = present[present.astype("float64") < 0]
            if len(negatives):
                issues.append(Issue(meta.name, "negative_values", "warning", len(negatives),
                                    f"{len(negatives):,} negative values in a column that is usually not negative.",
                                    _examples(negatives)))

        if meta.detected_type == "percentage":
            out_of_range = present[(present.astype("float64") < 0) | (present.astype("float64") > 100)]
            if len(out_of_range):
                issues.append(Issue(meta.name, "percentage_out_of_range", "warning", len(out_of_range),
                                    f"{len(out_of_range):,} percentages are outside 0 to 100.",
                                    _examples(out_of_range)))

        if meta.detected_type == "datetime":
            future = present[present.dt.date > today]
            if len(future):
                issues.append(Issue(meta.name, "future_dates", "warning", len(future),
                                    f"{len(future):,} dates are after today ({today.isoformat()}).",
                                    _examples(future)))
            if meta.profile.get("detection", {}).get("ambiguous"):
                issues.append(Issue(meta.name, "ambiguous_date_order", "warning", len(present),
                                    "Every date fits both day-first and month-first order. Confirm the order "
                                    "before this column is used."))

        if meta.detected_type == "categorical":
            text = present.astype(str)
            normalised = text.str.strip().str.replace(r"\s+", " ", regex=True).str.casefold()
            variants = text.groupby(normalised).nunique()
            messy_keys = variants[variants > 1].index
            if len(messy_keys):
                affected = text[normalised.isin(messy_keys)]
                minority = affected[affected != affected.groupby(normalised[normalised.isin(messy_keys)])
                                    .transform(lambda s: s.mode().iat[0])]
                has_space = bool((text != text.str.strip().str.replace(r"\s+", " ", regex=True)).any())
                trimmed = text.str.strip().str.replace(r"\s+", " ", regex=True)
                has_case = bool((trimmed.groupby(normalised).nunique() > 1).any())
                steps = [s for s, needed in (("trim_text", has_space), ("normalize_case", has_case)) if needed]
                issues.append(Issue(meta.name, "inconsistent_text", "warning", len(minority),
                                    f"{len(messy_keys)} values appear with different spacing or capitalisation "
                                    f"(e.g. {', '.join(repr(v) for v in sorted(set(affected))[:3])}).",
                                    sorted(set(minority))[:3],
                                    suggested_step=",".join(steps)))
    return issues
