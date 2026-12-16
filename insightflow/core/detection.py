"""Column type detection, date-order checks, value coercion and semantic role suggestions.

Detection works on raw values (text from CSV, native values from XLSX) and follows business
rules BR-06 to BR-10. Numeric checks run first, then booleans, dates, identifiers,
categoricals and finally free text. Every result carries a confidence and the details needed
to convert the column (for example the date format), which :func:`coerce_column` uses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import pandas as pd

from insightflow.config import AppConfig, load_config
from insightflow.models import ColumnMeta, Role, RoleSuggestion

SAMPLE_LIMIT = 5000

_CURRENCY_TOKENS = {"₹": "INR", "rs.": "INR", "rs": "INR", "inr": "INR", "$": "USD", "usd": "USD",
                    "€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP"}
_CURRENCY_RE = re.compile(r"^\s*(₹|rs\.?|inr|\$|usd|€|eur|£|gbp)\s*|\s*(₹|rs\.?|inr|\$|usd|€|eur|£|gbp)\s*$",
                          re.IGNORECASE)
_BOOLEAN_PAIRS = [{"yes", "no"}, {"true", "false"}, {"y", "n"}, {"t", "f"}]
_ID_TOKENS = {"id", "code", "no", "num", "number", "ref", "key", "uuid", "sku"}
_CODE_RE = re.compile(r"^(?:[A-Za-z]{1,8}[-_/]?\d{2,}|\d{4,}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$")

DAY_FIRST_FORMATS = ["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d-%m-%Y %H:%M"]
MONTH_FIRST_FORMATS = ["%m/%d/%Y", "%m-%d-%Y", "%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S"]
UNAMBIGUOUS_FORMATS = ["%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                       "%d-%b-%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%y"]
PREFERRED_ORDER = {"DD/MM/YYYY": "day_first", "MM/DD/YYYY": "month_first", "YYYY-MM-DD": "day_first"}


@dataclass
class TypeResult:
    detected_type: str
    confidence: float
    details: dict[str, Any] = field(default_factory=dict)


def _tokens(name: str) -> set[str]:
    return set(re.split(r"[^a-z0-9]+", name.lower())) - {""}


def _non_null(series: pd.Series) -> pd.Series:
    values = series.dropna()
    if values.dtype == object or pd.api.types.is_string_dtype(values):
        stripped = values.map(lambda v: v.strip() if isinstance(v, str) else v)
        values = stripped[stripped.map(lambda v: not (isinstance(v, str) and v == ""))]
    return values


def _sample(values: pd.Series) -> pd.Series:
    return values if len(values) <= SAMPLE_LIMIT else values.sample(SAMPLE_LIMIT, random_state=0)


# --- numbers -----------------------------------------------------------------------------

def parse_numbers(values: pd.Series) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Parse text numbers. Returns (numbers, has_percent, currency_code) aligned to ``values``.

    Handles currency symbols and codes, thousands separators (incl. Indian 1,00,000), spaces,
    a trailing % and accounting negatives such as (1,250).
    """
    text = values.astype(str).str.strip()
    currency = text.str.extract(_CURRENCY_RE, expand=True).bfill(axis=1).iloc[:, 0].str.lower().map(_CURRENCY_TOKENS)
    pct = text.str.endswith("%")
    cleaned = text.str.replace(_CURRENCY_RE, "", regex=True).str.rstrip("%").str.replace(r"[,\s]", "", regex=True)
    negative = cleaned.str.match(r"^\(.*\)$")
    cleaned = cleaned.str.replace(r"^\((.*)\)$", r"\1", regex=True)
    numbers = pd.to_numeric(cleaned, errors="coerce")
    numbers = numbers.where(~negative, -numbers)
    return numbers, pct, currency


# --- dates -------------------------------------------------------------------------------

def _parse_ratio(values: pd.Series, fmt: str) -> float:
    parsed = pd.to_datetime(values, format=fmt, errors="coerce")
    return float(parsed.notna().mean()) if len(values) else 0.0


def detect_date_order(values: pd.Series, preferred: str = "DD/MM/YYYY",
                      threshold: float = 0.9) -> dict[str, Any] | None:
    """Find the date format of text values.

    Returns ``{"format", "ratio", "ambiguous", "order"}`` or None when no format reaches
    ``threshold``. ``ambiguous`` is True when day-first and month-first formats both fit every
    value (e.g. all days are 12 or less); the preferred order is then chosen and the user must
    confirm it.
    """
    text = values.astype(str).str.strip()
    if text.empty or not text.str.contains(r"\d", regex=True).all():
        return None
    best: tuple[float, str] | None = None
    for fmt in UNAMBIGUOUS_FORMATS:
        ratio = _parse_ratio(text, fmt)
        if ratio > 0 and ratio >= threshold and (best is None or ratio > best[0]):
            best = (ratio, fmt)
    if best:
        return {"format": best[1], "ratio": best[0], "ambiguous": False, "order": "year_first"}

    day = max(((_parse_ratio(text, f), f) for f in DAY_FIRST_FORMATS), default=(0.0, ""))
    month = max(((_parse_ratio(text, f), f) for f in MONTH_FIRST_FORMATS), default=(0.0, ""))
    if max(day[0], month[0]) < threshold or max(day[0], month[0]) == 0:
        return None
    if day[0] >= threshold and month[0] >= threshold:
        prefer_day = PREFERRED_ORDER.get(preferred, "day_first") == "day_first"
        ratio, fmt = (day if prefer_day else month)
        if day[0] != month[0]:  # one order fits strictly more values: not ambiguous
            ratio, fmt = max(day, month)
            return {"format": fmt, "ratio": ratio, "ambiguous": False,
                    "order": "day_first" if fmt in DAY_FIRST_FORMATS else "month_first"}
        return {"format": fmt, "ratio": ratio, "ambiguous": True,
                "order": "day_first" if prefer_day else "month_first"}
    ratio, fmt = max(day, month)
    return {"format": fmt, "ratio": ratio, "ambiguous": False,
            "order": "day_first" if fmt in DAY_FIRST_FORMATS else "month_first"}


# --- type detection ----------------------------------------------------------------------

def _looks_like_identifier(name: str, values: pd.Series, unique_ratio: float, config: AppConfig) -> bool:
    text = values.astype(str)
    code_share = float(text.str.match(_CODE_RE).mean())
    name_hint = bool(_tokens(name) & _ID_TOKENS) or name.lower().endswith("id")
    if name_hint and code_share >= 0.9:
        return True
    return unique_ratio >= config.identifier_unique_ratio and code_share >= 0.9 and len(values) >= 20


def detect_type(series: pd.Series, name: str = "", config: AppConfig | None = None,
                date_format: str | None = None) -> TypeResult:
    """Detect a column's type from its values (and name, for identifiers)."""
    config = config or load_config()
    values = _non_null(series)
    if values.empty:
        return TypeResult("empty", 1.0)
    sample = _sample(values)
    distinct = int(values.astype(str).nunique())
    unique_ratio = distinct / len(values)

    # Native Excel values.
    if sample.map(lambda v: isinstance(v, bool)).all():
        return TypeResult("boolean", 1.0)
    native_dates = sample.map(lambda v: isinstance(v, (datetime, date, pd.Timestamp))).mean()
    if native_dates >= config.date_parse_ratio:
        return TypeResult("datetime", float(native_dates), {"format": None, "native": True})

    # Numbers (BR-06), before identifiers: numeric IDs are handled below.
    numbers, pct, currency = parse_numbers(sample)
    ratio = float(numbers.notna().mean())
    if ratio >= config.numeric_parse_ratio:
        valid = numbers.dropna()
        if float(pct.mean()) >= config.numeric_parse_ratio:
            return TypeResult("percentage", ratio)
        currency_share = float(currency.notna().mean())
        if currency_share >= 0.5:
            code = currency.dropna().mode().iat[0]
            return TypeResult("currency", ratio, {"currency": code})
        integral = bool((valid == valid.round()).all())
        if integral and _looks_like_identifier(name, sample, unique_ratio, config):
            return TypeResult("identifier", ratio)
        return TypeResult("integer" if integral else "decimal", ratio)

    text = sample.astype(str).str.strip()
    lowered = set(text.str.lower().unique())
    if len(lowered) <= 2 and any(lowered <= pair for pair in _BOOLEAN_PAIRS):  # BR-10
        return TypeResult("boolean", 1.0)

    preferred = date_format or config.default_date_format
    date_info = detect_date_order(text, preferred, config.date_parse_ratio)  # BR-07
    if date_info:
        return TypeResult("datetime", date_info["ratio"], date_info)

    if _looks_like_identifier(name, text, unique_ratio, config):  # BR-08
        return TypeResult("identifier", 0.95)
    if distinct <= config.categorical_max_distinct or unique_ratio < config.categorical_max_distinct_ratio:  # BR-09
        return TypeResult("categorical", round(1 - min(unique_ratio, 0.5), 3))
    return TypeResult("text", 0.7)


# --- coercion ----------------------------------------------------------------------------

_TRUE = {"yes", "true", "y", "t", "1"}


def coerce_column(series: pd.Series, detected_type: str, details: dict[str, Any] | None = None) -> pd.Series:
    """Convert raw values to the dtype for ``detected_type``. Unparseable values become missing."""
    details = details or {}
    blank = series.map(lambda v: (isinstance(v, str) and v.strip() == "") or (not isinstance(v, str) and _is_missing(v)))
    raw = series.where(~blank)
    if detected_type in ("integer", "decimal", "currency", "percentage"):
        numbers, _, _ = parse_numbers(raw.dropna())
        out = pd.Series(float("nan"), index=series.index, dtype="float64")
        out.loc[numbers.index] = numbers.astype("float64")
        if detected_type == "integer" and out.dropna().eq(out.dropna().round()).all():
            return out.astype("Int64")
        return out
    if detected_type == "datetime":
        fmt = details.get("format")
        if fmt:
            return pd.to_datetime(raw.astype("string").str.strip(), format=fmt, errors="coerce")
        return pd.to_datetime(raw, errors="coerce")
    if detected_type == "boolean":
        mapped = raw.map(lambda v: None if _is_missing(v)
                         else (v if isinstance(v, bool) else str(v).strip().lower() in _TRUE))
        return mapped.astype("boolean")
    if detected_type == "empty":
        return raw.astype("string")
    return raw.map(lambda v: v if isinstance(v, str) else (None if _is_missing(v) else str(v))).astype("string")


def _is_missing(value: Any) -> bool:
    try:
        return value is None or bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


_UPPER_TOKENS = {"id": "ID", "sku": "SKU", "gst": "GST", "uuid": "UUID", "url": "URL", "nps": "NPS", "kpi": "KPI"}


def display_label(label: str) -> str:
    """Readable label: 'order_amount' -> 'Order amount', 'customer_id' -> 'Customer ID'.

    Headers that already contain spaces or capitals are kept as the file has them.
    """
    if " " in label.strip() or label != label.lower():
        return label.strip()
    words = [w for w in re.split(r"[_\-]+", label) if w]
    if not words:
        return label
    words = [_UPPER_TOKENS.get(w, w) for w in words]
    words[0] = words[0] if words[0].isupper() else words[0].capitalize()
    return " ".join(words)


def detect_columns(frame: pd.DataFrame, labels: dict[str, str] | None = None,
                   config: AppConfig | None = None, date_format: str | None = None) -> list[ColumnMeta]:
    """Detect every column and return ColumnMeta with detection details in ``profile``."""
    config = config or load_config()
    labels = labels or {}
    metas = []
    for column in frame.columns:
        result = detect_type(frame[column], column, config, date_format)
        metas.append(ColumnMeta(
            name=column, label=display_label(labels.get(column, column)),
            detected_type=result.detected_type, type_confidence=round(result.confidence, 3),
            profile={"detection": result.details},
        ))
    return metas


def coerce(frame: pd.DataFrame, columns: list[ColumnMeta]) -> pd.DataFrame:
    """Return a typed copy of ``frame`` using each column's detected (or user-set) type."""
    typed = {}
    for meta in columns:
        if meta.name in frame.columns:
            typed[meta.name] = coerce_column(frame[meta.name], meta.detected_type,
                                             meta.profile.get("detection", {}))
    return pd.DataFrame(typed, index=frame.index)


# --- semantic roles ----------------------------------------------------------------------

NUMERIC = ("integer", "decimal", "currency")
GENERIC_ROLES: tuple[Role, ...] = (
    Role("event_date", "Date", ("date", "day", "time", "timestamp", "at", "on", "created", "submitted", "month"), ("datetime",)),
    Role("monetary_amount", "Monetary amount", ("amount", "revenue", "sales", "price", "cost", "fee", "salary", "pay",
         "payment", "total", "value", "income", "expense", "spend", "profit"), ("currency", "decimal", "integer"), True),
    Role("quantity", "Quantity", ("quantity", "qty", "units", "count", "volume", "items"), ("integer", "decimal"), True),
    Role("percentage", "Percentage", ("percent", "pct", "rate", "discount", "share", "ratio", "margin"),
         ("percentage", "decimal"), True),
    Role("duration", "Duration", ("hours", "minutes", "duration", "days", "time", "wait", "tenure"), ("integer", "decimal"), True),
    Role("score", "Score or rating", ("score", "rating", "satisfaction", "nps", "stars", "grade"), ("integer", "decimal"), True),
    Role("record_id", "Record ID", ("id", "code", "ref", "number", "no"), ("identifier",), True),
    Role("location", "Location", ("city", "state", "region", "country", "location", "branch", "store", "zone", "area"),
         ("categorical",), True),
    Role("status", "Status", ("status", "state", "stage", "outcome", "result"), ("categorical", "boolean"), True),
    Role("person_name", "Person name", ("name",), ("text", "categorical"), True),
    Role("category", "Category", ("category", "type", "segment", "group", "department", "channel", "class", "band",
         "method", "product", "designation", "tier"), ("categorical", "boolean"), True),
)


def suggest_roles(columns: list[ColumnMeta], catalogue: tuple[Role, ...] = GENERIC_ROLES) -> list[RoleSuggestion]:
    """Suggest at most one role per column from name tokens and type compatibility.

    Confidence combines how strongly the name matches (exact token 1.0, partial 0.6) with
    the type fit. Roles with ``multiple=False`` go to the single best column only.
    Suggestions are never applied automatically: the user confirms them (BR-12, FR-09).
    """
    candidates: list[RoleSuggestion] = []
    for meta in columns:
        tokens = _tokens(meta.name) | _tokens(meta.label)
        joined = meta.name.lower()
        for role in catalogue:
            if meta.detected_type not in role.types:
                continue
            exact = [s for s in role.synonyms if s in tokens]
            partial = [s for s in role.synonyms if len(s) >= 4 and s in joined and s not in exact]
            if not exact and not partial:
                continue
            name_score = 1.0 if exact else 0.6
            type_fit = 1.0 if meta.detected_type == role.types[0] else 0.85
            confidence = round(name_score * type_fit * min(1.0, meta.type_confidence + 0.05), 3)
            word = (exact or partial)[0]
            reason = f"name contains '{word}'; values look like {meta.detected_type}"
            candidates.append(RoleSuggestion(meta.name, role.id, confidence, reason))

    role_by_id = {r.id: r for r in catalogue}
    chosen: dict[str, RoleSuggestion] = {}
    taken_single: set[str] = set()
    for suggestion in sorted(candidates, key=lambda s: (-s.confidence, catalogue_index(catalogue, s.role))):
        if suggestion.column in chosen:
            continue
        if not role_by_id[suggestion.role].multiple:
            if suggestion.role in taken_single:
                continue
            taken_single.add(suggestion.role)
        chosen[suggestion.column] = suggestion
    return [chosen[m.name] for m in columns if m.name in chosen]


def catalogue_index(catalogue: tuple[Role, ...], role_id: str) -> int:
    return next(i for i, r in enumerate(catalogue) if r.id == role_id)
