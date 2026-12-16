from datetime import date

import pandas as pd
import pytest

from insightflow import workspace
from insightflow.core.charts import nice_ticks
from insightflow.core.dashboard import default_agg, is_rate_like, plan_dashboard, scoped
from insightflow.core.query import run_query
from insightflow.models import ColumnMeta, Filter, Metric, QuerySpec


def plan_for(key):
    ds = workspace.load_demo(key)
    frame, cols = workspace.working(ds)
    return plan_dashboard(cols, frame), frame, cols


def test_retail_plan_uses_order_amount_and_averages_prices():
    plan, frame, cols = plan_for("retail")
    titles = [k.title for k in plan.kpis]
    assert titles == ["Records", "Total order amount", "Average unit price", "Unique customer IDs"]
    assert plan.date_column == "order_date"
    assert plan.charts[0].spec.time_grain == "month"
    for chart in plan.charts:  # every planned chart runs
        run_query(frame, chart.spec, cols)


def test_generic_survey_plan_assumes_no_industry_columns():
    plan, frame, cols = plan_for("survey")
    titles = " ".join(k.title for k in plan.kpis).lower()
    assert not any(word in titles for word in ("revenue", "customer", "order", "amount"))
    assert "Average satisfaction score" in [k.title for k in plan.kpis]
    for kpi in plan.kpis:
        run_query(frame, kpi.spec, cols)


def test_plan_without_dates_or_numbers_still_works():
    frame = pd.DataFrame({"colour": pd.Series(["red", "blue", "red", "green"], dtype="string")})
    cols = [ColumnMeta("colour", "Colour", "categorical", 1.0)]
    plan = plan_dashboard(cols, frame)
    assert plan.date_column is None and [k.title for k in plan.kpis] == ["Records"]
    assert plan.charts and plan.charts[0].spec.metrics[0].agg == "count"


@pytest.mark.parametrize("name, label, expected", [
    ("unit_price", "Unit price", True), ("shipping_fee", "Shipping fee", True), ("interest_rate", "Rate", True),
    ("order_amount", "Order amount", False), ("total_price", "Total price", False), ("quantity", "Quantity", False),
])
def test_rate_like_columns(name, label, expected):
    meta = ColumnMeta(name, label, "currency", 1.0)
    assert is_rate_like(meta) is expected
    assert default_agg(meta) == ("mean" if expected else "sum")


def test_scoped_adds_filters_and_dates_without_mutating():
    base = QuerySpec([Metric("count")])
    spec = scoped(base, [Filter("city", "eq", "Pune")], "day", relative_period="last_month", reference_mode="today")
    assert spec.filters == [Filter("city", "eq", "Pune")] and spec.relative_period == "last_month"
    assert spec.reference_mode == "today" and base.filters == [] and base.date_column is None
    unchanged = scoped(base, [], None, date_range=(date(2026, 1, 1), date(2026, 1, 31)))
    assert unchanged.date_column is None and unchanged.date_range is None


def test_nice_ticks():
    assert nice_ticks(0, 100) == [0, 20, 40, 60, 80, 100]
    assert nice_ticks(0, 1_370_000)[:3] == [0, 500000, 1000000]
    assert nice_ticks(5, 5)[0] <= 5 and nice_ticks(5, 5)[-1] >= 10
