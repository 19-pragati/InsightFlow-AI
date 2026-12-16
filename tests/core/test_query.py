"""Accuracy tests for run_query: every expected value is computed independently with plain
pandas (or by hand) and compared with the engine's result."""

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from insightflow.core.cleaning import apply_recipe
from insightflow.core.detection import coerce, detect_columns, suggest_roles
from insightflow.core.ingestion import read_file
from insightflow.core.query import (
    QueryError,
    apply_filters,
    previous_range,
    resolve_reference_date,
    resolve_relative_period,
    run_query,
)
from insightflow.models import CleaningStep, ColumnMeta, Filter, Metric, QuerySpec

SAMPLES = Path(__file__).resolve().parents[2] / "data/samples"


# --- small hand-checked fixture ----------------------------------------------------------

@pytest.fixture
def small():
    frame = pd.DataFrame({
        "order_id": pd.Series([f"O{i}" for i in range(1, 9)], dtype="string"),
        "city": pd.Series(["Pune", "Pune", "Delhi", "Delhi", "Delhi", "Goa", None, "Pune"], dtype="string"),
        "amount": [100.0, 200.0, 50.0, None, 150.0, 400.0, 25.0, 75.0],
        "qty": pd.Series([1, 2, 1, 3, 1, 4, 1, 1], dtype="Int64"),
        "when": pd.to_datetime(["2026-01-05", "2026-01-20", "2026-02-03", "2026-02-28",
                                "2026-03-10", "2026-03-31", "2026-03-15", None]),
    })
    cols = [ColumnMeta("order_id", "Order ID", "identifier", 1.0),
            ColumnMeta("city", "City", "categorical", 1.0),
            ColumnMeta("amount", "Amount", "currency", 1.0, role="monetary_amount"),
            ColumnMeta("qty", "Qty", "integer", 1.0),
            ColumnMeta("when", "When", "datetime", 1.0)]
    return frame, cols


def q(frame, cols, **kwargs):
    metrics = kwargs.pop("metrics", [Metric("sum", "amount")])
    return run_query(frame, QuerySpec(metrics=metrics, **kwargs), cols, today=date(2026, 4, 10))


def test_single_value_aggregations(small):
    frame, cols = small
    result = q(frame, cols, metrics=[Metric("sum", "amount"), Metric("mean", "amount"), Metric("median", "amount"),
                                     Metric("min", "amount"), Metric("max", "amount"), Metric("count"),
                                     Metric("count", "amount"), Metric("count_distinct", "city")])
    row = result.data.iloc[0]
    assert row["Total amount"] == 1000.0
    assert row["Average amount"] == pytest.approx(1000 / 7)
    assert row["Median amount"] == 100.0
    assert (row["Minimum amount"], row["Maximum amount"]) == (25.0, 400.0)
    assert row["Rows"] == 8 and row["Count of amount"] == 7 and row["Unique city"] == 3
    assert result.rows_used == 8 and result.rows_excluded == 1
    assert "1 with missing Amount skipped" in result.method


def test_group_by_includes_missing_group_and_sorts(small):
    frame, cols = small
    result = q(frame, cols, group_by=["city"])
    assert result.data.to_dict("records") == [
        {"city": "Goa", "Total amount": 400.0}, {"city": "Pune", "Total amount": 375.0},
        {"city": "Delhi", "Total amount": 200.0}, {"city": "(missing)", "Total amount": 25.0}]
    assert result.dimensions == ["city"] and result.measures == ["Total amount"]


def test_ranking_with_limit_reports_top_n_of_total(small):
    frame, cols = small
    result = q(frame, cols, group_by=["city"], sort_by="amount", sort_desc=False, limit=2)
    assert result.data["city"].tolist() == ["(missing)", "Delhi"]
    assert "top 2 of 4" in result.method and "low to high" in result.method


def test_filters(small):
    frame, cols = small
    assert q(frame, cols, filters=[Filter("city", "eq", "Pune")]).data.iat[0, 0] == 375.0
    assert q(frame, cols, filters=[Filter("city", "in", ["Pune", "Goa"])]).data.iat[0, 0] == 775.0
    assert q(frame, cols, filters=[Filter("city", "not_in", ["Pune"])]).data.iat[0, 0] == 600.0  # missing city excluded
    assert q(frame, cols, filters=[Filter("amount", "gte", 150)]).data.iat[0, 0] == 750.0
    assert q(frame, cols, filters=[Filter("amount", "between", [50, 100])]).data.iat[0, 0] == 225.0
    assert q(frame, cols, filters=[Filter("city", "is_null")]).data.iat[0, 0] == 25.0
    assert q(frame, cols, filters=[Filter("city", "contains", "el")]).data.iat[0, 0] == 200.0
    result = q(frame, cols, filters=[Filter("when", "between", ["2026-02-01", "2026-02-28"])])
    assert result.data.iat[0, 0] == 50.0 and "When is between 01/02/2026 and 28/02/2026" in result.filters_text


def test_filter_ops_are_checked_against_types(small):
    frame, cols = small
    with pytest.raises(QueryError, match="cannot be used on City"):
        q(frame, cols, filters=[Filter("city", "gt", "A")])
    with pytest.raises(QueryError, match="does not fit Amount"):
        q(frame, cols, filters=[Filter("amount", "gt", "lots")])


def test_invalid_specs_are_refused_with_reasons(small):
    frame, cols = small
    with pytest.raises(QueryError, match="Identifiers are labels"):
        q(frame, cols, metrics=[Metric("sum", "order_id")])
    with pytest.raises(QueryError, match="average of City"):
        q(frame, cols, metrics=[Metric("mean", "city")])
    with pytest.raises(QueryError, match="time grain"):
        q(frame, cols, group_by=["when"])
    with pytest.raises(QueryError, match="too many distinct values"):
        q(frame, cols, group_by=["amount"])
    with pytest.raises(QueryError, match="not in this dataset"):
        q(frame, cols, metrics=[Metric("sum", "revenue")])
    with pytest.raises(QueryError, match="No column is confirmed"):
        q(frame, cols, metrics=[Metric("sum", role="monetary_amount")])
    with pytest.raises(QueryError, match="needs something to split by"):
        q(frame, cols, metrics=[Metric("share", "amount")])


def test_share_of_total(small):
    frame, cols = small
    data = q(frame, cols, metrics=[Metric("share", "amount")], group_by=["city"]).data
    assert data["Share of amount"].sum() == pytest.approx(100)
    assert data.set_index("city").loc["Goa", "Share of amount"] == pytest.approx(40)


def test_monthly_trend_fills_empty_months_and_skips_missing_dates(small):
    frame, cols = small
    result = q(frame, cols, date_column="when", time_grain="month",
               date_range=(date(2026, 1, 1), date(2026, 4, 30)))
    assert result.data["period"].dt.strftime("%Y-%m").tolist() == ["2026-01", "2026-02", "2026-03", "2026-04"]
    assert result.data["Total amount"].tolist() == [300.0, 50.0, 575.0, 0.0]
    assert any("no When" in w for w in result.warnings)  # the row without a date


@pytest.mark.parametrize("period, ref, expected", [
    ("last_7_days", date(2026, 3, 31), (date(2026, 3, 25), date(2026, 3, 31))),
    ("last_30_days", date(2026, 3, 31), (date(2026, 3, 2), date(2026, 3, 31))),
    ("this_month", date(2026, 3, 31), (date(2026, 3, 1), date(2026, 3, 31))),
    ("last_month", date(2026, 3, 15), (date(2026, 2, 1), date(2026, 2, 28))),
    ("this_quarter", date(2026, 5, 20), (date(2026, 4, 1), date(2026, 5, 20))),
    ("last_quarter", date(2026, 1, 10), (date(2025, 10, 1), date(2025, 12, 31))),
    ("this_year", date(2026, 3, 31), (date(2026, 1, 1), date(2026, 3, 31))),
    ("last_year", date(2026, 3, 31), (date(2025, 1, 1), date(2025, 12, 31))),
])
def test_relative_periods(period, ref, expected):
    assert resolve_relative_period(period, ref) == expected


def test_reference_date_modes(small):
    frame, cols = small
    assert resolve_reference_date(frame, "when", "latest_in_data") == date(2026, 3, 31)
    assert resolve_reference_date(frame, "when", "today", today=date(2026, 4, 10)) == date(2026, 4, 10)

    latest = q(frame, cols, date_column="when", relative_period="last_month")
    assert latest.reference_date == date(2026, 3, 31)
    assert latest.resolved_range == (date(2026, 2, 1), date(2026, 2, 28))
    assert latest.data.iat[0, 0] == 50.0
    assert "reference date 31/03/2026: the latest date in the data" in latest.method

    today = q(frame, cols, date_column="when", relative_period="last_month", reference_mode="today")
    assert today.reference_date == date(2026, 4, 10)
    assert today.resolved_range == (date(2026, 3, 1), date(2026, 3, 31))
    assert today.data.iat[0, 0] == 575.0
    assert "reference date 10/04/2026: today's date" in today.method


def test_empty_date_range_warns_instead_of_failing(small):
    frame, cols = small
    result = q(frame, cols, date_column="when", date_range=(date(2030, 1, 1), date(2030, 1, 31)))
    assert result.rows_used == 0 and pd.isna(result.data.iat[0, 0])
    assert any("No rows fall in" in w for w in result.warnings)


@pytest.mark.parametrize("start, end, expected", [
    (date(2026, 3, 1), date(2026, 3, 31), (date(2026, 2, 1), date(2026, 2, 28))),
    (date(2026, 1, 1), date(2026, 3, 31), (date(2025, 10, 1), date(2025, 12, 31))),
    (date(2026, 12, 1), date(2026, 12, 17), (date(2026, 11, 1), date(2026, 11, 17))),
    (date(2026, 3, 1), date(2026, 3, 30), (date(2026, 2, 1), date(2026, 2, 28))),
    (date(2026, 3, 10), date(2026, 3, 16), (date(2026, 3, 3), date(2026, 3, 9))),
])
def test_previous_range(start, end, expected):
    assert previous_range(start, end) == expected


def test_compare_previous_period(small):
    frame, cols = small
    result = q(frame, cols, date_column="when", date_range=(date(2026, 3, 1), date(2026, 3, 31)),
               metrics=[Metric("sum", "amount"), Metric("count")], compare={"type": "previous_period"})
    data = result.data.set_index("segment")
    assert data["Total amount"].tolist() == [50.0, 575.0, 525.0, 1050.0]
    assert data["Rows"].tolist()[:3] == [2, 3, 1]
    assert data.index[0].startswith("Previous period (01/02/2026 to 28/02/2026)")


def test_compare_segments(small):
    frame, cols = small
    data = q(frame, cols, compare={"type": "segments", "column": "city", "values": ["Delhi", "Pune"]}).data
    assert data["Total amount"].tolist() == [200.0, 375.0, 175.0, 87.5]


def test_compare_refuses_grouping(small):
    frame, cols = small
    with pytest.raises(QueryError, match="cannot also be grouped"):
        q(frame, cols, group_by=["city"], compare={"type": "segments", "column": "city", "values": ["A", "B"]})


def test_inputs_are_not_modified(small):
    frame, cols = small
    before = frame.copy()
    q(frame, cols, group_by=["city"], date_column="when", time_grain="month")
    pd.testing.assert_frame_equal(frame, before)


def test_spec_json_round_trip_gives_identical_result(small):
    frame, cols = small
    spec = QuerySpec([Metric("sum", "amount")], group_by=["city"], date_column="when",
                     relative_period="this_year", reference_mode="today", limit=2, sort_by="amount")
    again = QuerySpec.from_dict(spec.to_dict())
    pd.testing.assert_frame_equal(run_query(frame, spec, cols, today=date(2026, 4, 10)).data,
                                  run_query(frame, again, cols, today=date(2026, 4, 10)).data)


# --- accuracy on the demo datasets against independent pandas ---------------------------

@pytest.fixture(scope="module")
def retail():
    loaded = read_file((SAMPLES / "retail_orders.csv").read_bytes(), "retail_orders.csv")
    metas = detect_columns(loaded.data, loaded.labels)
    for sug in suggest_roles(metas):
        next(m for m in metas if m.name == sug.column).role = sug.role
    typed = coerce(loaded.data, metas)
    clean, metas, _ = apply_recipe(typed, metas, [CleaningStep("drop_duplicates"),
                                                  CleaningStep("normalize_case", {"columns": ["category"]})])
    raw = pd.read_csv(SAMPLES / "retail_orders.csv").drop_duplicates()
    raw["category"] = raw["category"].str.title().str.replace("& Kitchen", "& Kitchen")
    raw["order_date"] = pd.to_datetime(raw["order_date"], format="%d/%m/%Y")
    return clean, metas, raw


def test_retail_total_and_counts_match_pandas(retail):
    clean, metas, raw = retail
    result = run_query(clean, QuerySpec([Metric("sum", "order_amount"), Metric("count"),
                                         Metric("count_distinct", "customer_id")]), metas)
    row = result.data.iloc[0]
    assert row["Total order amount"] == pytest.approx(raw["order_amount"].sum())
    assert row["Rows"] == len(raw) == 4800
    assert row["Unique customer ID"] == raw["customer_id"].nunique()


def test_retail_revenue_by_category_matches_pandas(retail):
    clean, metas, raw = retail
    result = run_query(clean, QuerySpec([Metric("sum", "order_amount")], group_by=["category"]), metas)
    expected = raw.groupby("category")["order_amount"].sum()
    got = result.data.set_index("category")["Total order amount"]
    assert set(got.index) == set(expected.index)
    for category, value in expected.items():
        assert got[category] == pytest.approx(value)


def test_retail_monthly_trend_matches_pandas(retail):
    clean, metas, raw = retail
    result = run_query(clean, QuerySpec([Metric("mean", "order_amount")], date_column="order_date",
                                        time_grain="month"), metas)
    expected = raw.groupby(raw["order_date"].dt.to_period("M"))["order_amount"].mean()
    got = result.data.set_index(result.data["period"].dt.to_period("M"))["Average order amount"]
    pd.testing.assert_series_equal(got, expected, check_names=False)


def test_retail_last_quarter_both_reference_modes(retail):
    clean, metas, raw = retail
    for mode, today, start, end in [("latest_in_data", None, "2026-07-01", "2026-09-30"),
                                    ("today", date(2027, 2, 5), "2026-10-01", "2026-12-31")]:
        result = run_query(clean, QuerySpec([Metric("sum", "order_amount")], date_column="order_date",
                                            relative_period="last_quarter", reference_mode=mode), metas, today=today)
        mask = raw["order_date"].between(start, end)
        assert result.data.iat[0, 0] == pytest.approx(raw.loc[mask, "order_amount"].sum())
        assert result.resolved_range == (date.fromisoformat(start), date.fromisoformat(end))
        assert result.rows_used == int(mask.sum())


def test_retail_top_cities_with_filter_match_pandas(retail):
    clean, metas, raw = retail
    result = run_query(clean, QuerySpec([Metric("sum", "order_amount")], group_by=["customer_city"],
                                        filters=[Filter("order_status", "eq", "Completed")],
                                        sort_by="order_amount", limit=3), metas)
    expected = (raw[raw["order_status"] == "Completed"].groupby("customer_city")["order_amount"]
                .sum().sort_values(ascending=False).head(3))
    assert result.data["customer_city"].tolist() == expected.index.tolist()
    assert result.data["Total order amount"].tolist() == pytest.approx(expected.tolist())
    assert "Filters: Order status is Completed" in result.method


def test_apply_filters_is_public_and_type_safe(retail):
    clean, metas, _ = retail
    assert len(apply_filters(clean, [Filter("quantity", "gt", 3)], metas)) == int((clean["quantity"] > 3).sum())
