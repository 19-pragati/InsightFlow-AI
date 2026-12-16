import json
from datetime import date

import pytest

from insightflow.models import CleaningStep, ColumnMeta, Filter, Metric, QuerySpec


def make_spec(**kwargs):
    base = dict(metrics=[Metric(agg="sum", column="amount")])
    base.update(kwargs)
    return QuerySpec(**base)


def test_query_spec_round_trips_through_json():
    spec = make_spec(
        group_by=["region"],
        filters=[Filter("city", "in", ["Pune", "Mumbai"])],
        date_column="order_date",
        date_range=(date(2026, 1, 1), date(2026, 3, 31)),
        time_grain="month",
        sort_by="amount",
        limit=5,
    )
    restored = QuerySpec.from_dict(json.loads(json.dumps(spec.to_dict())))
    assert restored == spec


def test_relative_period_and_reference_mode_round_trip():
    spec = make_spec(date_column="order_date", relative_period="last_month", reference_mode="today")
    assert QuerySpec.from_dict(spec.to_dict()) == spec


def test_default_reference_mode_is_latest_in_data():
    assert make_spec().reference_mode == "latest_in_data"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"metrics": []},
        {"reference_mode": "yesterday"},
        {"time_grain": "fortnight", "date_column": "d"},
        {"time_grain": "month"},  # needs a date column
        {"relative_period": "last_month"},  # needs a date column
        {"date_column": "d", "relative_period": "last_month",
         "date_range": (date(2026, 1, 1), date(2026, 1, 31))},
        {"date_column": "d", "date_range": (date(2026, 2, 1), date(2026, 1, 1))},
        {"limit": 0},
    ],
)
def test_invalid_query_specs_are_rejected(kwargs):
    with pytest.raises(ValueError):
        make_spec(**kwargs)


def test_metric_needs_column_or_role_except_count():
    Metric(agg="count")
    Metric(agg="sum", role="amount")
    with pytest.raises(ValueError):
        Metric(agg="sum")
    with pytest.raises(ValueError):
        Metric(agg="total", column="x")


def test_filter_cleaning_and_column_enums():
    with pytest.raises(ValueError):
        Filter("x", "like", "a")
    with pytest.raises(ValueError):
        CleaningStep("delete_everything")
    with pytest.raises(ValueError):
        ColumnMeta("x", "X", "money", 0.9)
    with pytest.raises(ValueError):
        ColumnMeta("x", "X", "currency", 0.9, role=None, role_confirmed=True)
