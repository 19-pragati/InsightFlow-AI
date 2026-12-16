"""Application limits, thresholds and defaults.

Pure Python: no Streamlit import. ``app.py`` passes the optional ``[app]`` table from
Streamlit secrets to :func:`load_config`; everything else uses these defaults.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields, replace
from typing import Any

REFERENCE_MODES = ("latest_in_data", "today")
DATE_FORMATS = ("DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD")
SUPPORTED_FILE_TYPES = ("csv", "xlsx")
CURRENCIES = ("INR", "USD", "EUR", "GBP", "AED", "SGD", "JPY")


class ConfigError(ValueError):
    """Raised when a configuration override is missing, mistyped or out of range."""


@dataclass(frozen=True)
class AppConfig:
    # Upload limits (approved: 10 MB, 100,000 rows, 100 columns at launch).
    max_upload_mb: int = 10
    max_rows: int = 100_000
    max_columns: int = 100

    # Display and interpretation defaults.
    default_currency: str = "INR"
    default_date_format: str = "DD/MM/YYYY"
    default_reference_mode: str = "latest_in_data"

    # Type detection thresholds (business rules BR-06 to BR-10).
    numeric_parse_ratio: float = 0.95
    date_parse_ratio: float = 0.90
    identifier_unique_ratio: float = 0.95
    categorical_max_distinct: int = 50
    categorical_max_distinct_ratio: float = 0.05

    # Insight thresholds (BR-05, BR-17 to BR-19).
    min_rows_for_rate: int = 5
    insight_min_share: float = 0.30
    insight_min_period_change: float = 0.10
    insight_min_abs_correlation: float = 0.5
    insight_min_rows_for_correlation: int = 30
    insight_min_trend_periods: int = 6
    max_dashboard_insights: int = 8

    # Chart rules (BR-14 to BR-16).
    max_bar_categories: int = 20
    bar_top_n_when_many: int = 15
    max_pie_slices: int = 6

    # Ask Your Data.
    max_question_chars: int = 300
    fuzzy_match_cutoff: float = 0.8

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


def _check(config: AppConfig) -> AppConfig:
    if not 1 <= config.max_upload_mb <= 50:
        raise ConfigError("max_upload_mb must be between 1 and 50")
    if not 1 <= config.max_rows <= 1_000_000:
        raise ConfigError("max_rows must be between 1 and 1,000,000")
    if not 1 <= config.max_columns <= 500:
        raise ConfigError("max_columns must be between 1 and 500")
    if config.default_reference_mode not in REFERENCE_MODES:
        raise ConfigError(f"default_reference_mode must be one of {REFERENCE_MODES}")
    if config.default_date_format not in DATE_FORMATS:
        raise ConfigError(f"default_date_format must be one of {DATE_FORMATS}")
    if not (len(config.default_currency) == 3 and config.default_currency.isalpha()
            and config.default_currency.isupper()):
        raise ConfigError("default_currency must be a 3-letter ISO 4217 code such as INR")
    for name in ("numeric_parse_ratio", "date_parse_ratio", "identifier_unique_ratio",
                 "categorical_max_distinct_ratio", "insight_min_share",
                 "insight_min_period_change", "insight_min_abs_correlation",
                 "fuzzy_match_cutoff"):
        value = getattr(config, name)
        if not 0 < value <= 1:
            raise ConfigError(f"{name} must be greater than 0 and at most 1")
    return config


def load_config(overrides: Mapping[str, Any] | None = None) -> AppConfig:
    """Return the defaults, with any overrides applied and validated.

    Unknown keys are rejected so that a typo in secrets does not silently fall back
    to a default. Values must already have the right type (TOML preserves types).
    """
    config = AppConfig()
    if not overrides:
        return _check(config)

    known = {f.name: f for f in fields(AppConfig)}
    unknown = sorted(set(overrides) - set(known))
    if unknown:
        raise ConfigError(f"Unknown config keys: {', '.join(unknown)}")

    changes: dict[str, Any] = {}
    for key, value in overrides.items():
        expected = type(getattr(config, key))
        if expected is float and isinstance(value, int) and not isinstance(value, bool):
            value = float(value)
        if isinstance(value, bool) or not isinstance(value, expected):
            raise ConfigError(f"{key} must be of type {expected.__name__}")
        changes[key] = value
    return _check(replace(config, **changes))
