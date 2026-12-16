import json
from datetime import date

import pandas as pd
import pytest

from insightflow.core.profiling import duplicate_summary, missing_summary, profile_column, profile_dataset
from insightflow.core.validation import validate
from insightflow.models import ColumnMeta


@pytest.fixture
def frame():
    return pd.DataFrame({
        "amount": pd.Series([100.0, 250.0, None, -5.0, 100.0], dtype="float64"),
        "city": pd.Series(["Pune", "pune", "Delhi ", "Delhi", "Pune"], dtype="string"),
        "when": pd.to_datetime(["2026-01-01", "2026-02-01", None, "2027-03-01", "2026-01-01"]),
        "pct": pd.Series([10.0, 120.0, 5.0, 5.0, 10.0]),
    })


@pytest.fixture
def columns():
    return [ColumnMeta("amount", "Amount", "currency", 1.0, role="monetary_amount"),
            ColumnMeta("city", "City", "categorical", 0.9),
            ColumnMeta("when", "When", "datetime", 1.0),
            ColumnMeta("pct", "Pct", "percentage", 1.0)]


def test_numeric_profile_matches_pandas(frame):
    p = profile_column(frame["amount"], "currency")
    assert (p["count"], p["missing"], p["missing_pct"]) == (4, 1, 20.0)
    assert p["sum"] == 445 and p["mean"] == pytest.approx(111.25) and p["median"] == 100
    assert p["min"] == -5 and p["max"] == 250 and p["negatives"] == 1


def test_categorical_and_date_profiles(frame):
    c = profile_column(frame["city"], "categorical")
    assert c["distinct"] == 4 and c["top_values"][0] == ["Pune", 2]
    d = profile_column(frame["when"], "datetime")
    assert d["min"].startswith("2026-01-01") and d["span_days"] == 424


def test_missing_and_duplicate_summaries(frame):
    m = missing_summary(frame)
    assert m.to_dict("records") == [{"column": "amount", "missing": 1, "missing_pct": 20.0},
                                    {"column": "when", "missing": 1, "missing_pct": 20.0}]
    d = duplicate_summary(frame, key="city")
    assert d["duplicate_rows"] == 1 and d["example_rows"] == [4] and d["duplicate_keys"] == 1


def test_dataset_profile_is_json_serialisable_and_stored_on_columns(frame, columns):
    profile = profile_dataset(frame, columns)
    json.dumps(profile)
    json.dumps([c.profile for c in columns])
    assert profile["rows"] == 5 and profile["missing_cells"] == 2
    assert columns[0].profile["stats"]["sum"] == 445


def test_validation_rules(frame, columns):
    issues = {(i.rule, i.column): i for i in validate(frame, columns, today=date(2026, 12, 16))}
    assert issues[("duplicate_rows", None)].count == 1
    assert issues[("negative_values", "amount")].examples == [-5.0]
    assert issues[("percentage_out_of_range", "pct")].count == 1
    assert issues[("future_dates", "when")].count == 1
    messy = issues[("inconsistent_text", "city")]
    assert set(messy.suggested_step.split(",")) == {"trim_text", "normalize_case"}


def test_clean_data_has_no_issues():
    frame = pd.DataFrame({"a": [1.0, 2.0], "b": pd.Series(["x", "y"], dtype="string")})
    cols = [ColumnMeta("a", "A", "decimal", 1.0), ColumnMeta("b", "B", "categorical", 1.0)]
    assert validate(frame, cols, today=date(2026, 12, 16)) == []


def test_ambiguous_dates_and_mostly_missing_are_reported():
    frame = pd.DataFrame({"d": pd.to_datetime(["2026-01-02", None, None]), "e": [None, None, None]})
    cols = [ColumnMeta("d", "D", "datetime", 1.0, profile={"detection": {"ambiguous": True}}),
            ColumnMeta("e", "E", "empty", 1.0)]
    rules = {i.rule for i in validate(frame, cols, today=date(2026, 12, 16))}
    assert {"ambiguous_date_order", "mostly_missing", "empty_column"} <= rules
