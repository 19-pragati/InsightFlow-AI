"""Display formatting for numbers, currency, percentages and dates.

Formatting never changes a stored or calculated value; it only decides how it is shown.
INR uses Indian digit grouping (12,34,567) and lakh/crore abbreviations; other currencies
use international grouping and K/M/B.
"""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

import pandas as pd

CURRENCY_SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "AED": "AED ", "SGD": "S$"}
DATE_PATTERNS = {"DD/MM/YYYY": "%d/%m/%Y", "MM/DD/YYYY": "%m/%d/%Y", "YYYY-MM-DD": "%Y-%m-%d"}
MISSING = "—"


def _is_missing(value: Any) -> bool:
    try:
        return value is None or bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def group_digits(integer_part: int, indian: bool) -> str:
    digits = str(abs(integer_part))
    if not indian or len(digits) <= 3:
        grouped = f"{abs(integer_part):,}"
    else:
        head, tail = digits[:-3], digits[-3:]
        pairs = []
        while len(head) > 2:
            pairs.insert(0, head[-2:])
            head = head[:-2]
        if head:
            pairs.insert(0, head)
        grouped = ",".join(pairs + [tail])
    return ("-" if integer_part < 0 else "") + grouped


def format_number(value: Any, decimals: int | None = None, indian: bool = False) -> str:
    if _is_missing(value):
        return MISSING
    number = float(value)
    if math.isinf(number):
        return "∞" if number > 0 else "-∞"
    if decimals is None:
        decimals = 0 if number.is_integer() else 2
    rounded = round(number, decimals)
    integer_part = int(rounded) if rounded >= 0 else -int(-rounded)
    text = group_digits(integer_part, indian)
    if rounded < 0 and integer_part == 0:
        text = "-0"
    if decimals > 0:
        fraction = f"{abs(rounded):.{decimals}f}".split(".")[1]
        text = f"{text}.{fraction}"
    return text


def format_currency(value: Any, currency: str = "INR", decimals: int | None = None) -> str:
    if _is_missing(value):
        return MISSING
    symbol = CURRENCY_SYMBOLS.get(currency, f"{currency} ")
    number = float(value)
    if decimals is None:
        decimals = 0 if abs(number) >= 1000 or number.is_integer() else 2
    body = format_number(abs(number), decimals, indian=currency == "INR")
    return f"-{symbol}{body}" if number < 0 else f"{symbol}{body}"


def format_compact(value: Any, currency: str | None = None) -> str:
    """Short form for KPI cards: ₹12.4 L, ₹3.1 Cr, $4.2M, 18.3K."""
    if _is_missing(value):
        return MISSING
    number = float(value)
    sign = "-" if number < 0 else ""
    magnitude = abs(number)
    symbol = CURRENCY_SYMBOLS.get(currency, f"{currency} ") if currency else ""
    if currency == "INR":
        steps = [(1e7, "Cr"), (1e5, "L"), (1e3, "K")]
    else:
        steps = [(1e9, "B"), (1e6, "M"), (1e3, "K")]
    for size, suffix in steps:
        if magnitude >= size:
            scaled = magnitude / size
            digits = 1 if scaled < 100 else 0
            text = f"{scaled:.{digits}f}".rstrip("0").rstrip(".")
            joiner = " " if currency == "INR" else ""
            return f"{sign}{symbol}{text}{joiner}{suffix}"
    if currency:
        return format_currency(number, currency)
    return format_number(number, 0 if magnitude >= 100 or number.is_integer() else 2)


def format_percent(value: Any, decimals: int = 1) -> str:
    """Values are percent numbers (12.5 means 12.5%)."""
    if _is_missing(value):
        return MISSING
    text = f"{float(value):.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text}%"


def format_date(value: Any, date_format: str = "DD/MM/YYYY") -> str:
    if _is_missing(value):
        return MISSING
    if isinstance(value, str):
        value = pd.Timestamp(value)
    pattern = DATE_PATTERNS.get(date_format, "%d/%m/%Y")
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.strftime(pattern)
    return str(value)


def format_range(start: Any, end: Any, date_format: str = "DD/MM/YYYY") -> str:
    return f"{format_date(start, date_format)} to {format_date(end, date_format)}"


def format_value(value: Any, kind: str, currency: str = "INR", compact: bool = False) -> str:
    """Format by display kind: currency, percentage, count, integer, decimal, datetime, text."""
    if _is_missing(value):
        return MISSING
    if kind == "currency":
        return format_compact(value, currency) if compact else format_currency(value, currency)
    if kind == "percentage":
        return format_percent(value)
    if kind in ("count", "integer"):
        return format_compact(value) if compact else format_number(value, 0)
    if kind == "decimal":
        return format_compact(value) if compact else format_number(value, 2)
    if kind == "datetime":
        return format_date(value)
    return str(value)
