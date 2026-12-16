from datetime import date

import pandas as pd
import pytest

from insightflow.core.charts import (
    PALETTE,
    build_figure,
    compatible_kinds,
    distribution_figure,
    recommend_chart,
)
from insightflow.core.formatting import (
    format_compact,
    format_currency,
    format_date,
    format_number,
    format_percent,
    format_range,
    format_value,
)
from insightflow.core.query import run_query
from insightflow.models import ChartSpec, ColumnMeta, Metric, QuerySpec


@pytest.mark.parametrize("value, indian, expected", [
    (1234567, True, "12,34,567"), (1234567, False, "1,234,567"), (999, True, "999"),
    (100000, True, "1,00,000"), (-1234567.891, True, "-12,34,567.89"), (0.5, False, "0.50"),
])
def test_format_number(value, indian, expected):
    assert format_number(value, None if expected.count(".") == 0 or value != 0.5 else 2, indian=indian) == expected


def test_format_currency_and_compact():
    assert format_currency(1234567, "INR") == "₹12,34,567"
    assert format_currency(1234567, "USD") == "$1,234,567"
    assert format_currency(49.5, "INR") == "₹49.50"
    assert format_currency(-250, "EUR") == "-€250"
    assert format_compact(12_40_000, "INR") == "₹12.4 L"
    assert format_compact(3_10_00_000, "INR") == "₹3.1 Cr"
    assert format_compact(4_200_000, "USD") == "$4.2M"
    assert format_compact(18_300) == "18.3K" and format_compact(512) == "512"


def test_format_percent_date_and_missing():
    assert format_percent(12.5) == "12.5%" and format_percent(40.0) == "40%"
    assert format_date(date(2026, 3, 9)) == "09/03/2026"
    assert format_date(pd.Timestamp("2026-03-09"), "MM/DD/YYYY") == "03/09/2026"
    assert format_range(date(2026, 1, 1), date(2026, 1, 31)) == "01/01/2026 to 31/01/2026"
    assert format_value(None, "currency") == "—" and format_value(float("nan"), "count") == "—"
    assert format_value(1500, "currency", "INR", compact=True) == "₹1.5 K"


@pytest.fixture
def data():
    frame = pd.DataFrame({
        "region": pd.Series(["N", "S", "E", "N", "S", "W"], dtype="string"),
        "tier": pd.Series(["A", "B", "A", "B", "A", "B"], dtype="string"),
        "sales": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
        "day": pd.to_datetime(["2026-01-01", "2026-01-15", "2026-02-01", "2026-02-15", "2026-03-01", "2026-03-15"]),
    })
    cols = [ColumnMeta("region", "Region", "categorical", 1.0), ColumnMeta("tier", "Tier", "categorical", 1.0),
            ColumnMeta("sales", "Sales", "currency", 1.0), ColumnMeta("day", "Day", "datetime", 1.0)]
    return frame, cols


def chart_for(frame, cols, **kwargs):
    metrics = kwargs.pop("metrics", [Metric("sum", "sales")])
    result = run_query(frame, QuerySpec(metrics, **kwargs), cols)
    return result, recommend_chart(result, cols)


def test_recommendation_rules(data):
    frame, cols = data
    assert chart_for(frame, cols)[1].kind == "kpi"
    assert chart_for(frame, cols, date_column="day", time_grain="month")[1].kind == "line"           # BR-14
    assert chart_for(frame, cols, group_by=["region"])[1].kind == "bar"                               # BR-14
    assert chart_for(frame, cols, metrics=[Metric("share", "sales")], group_by=["region"])[1].kind == "donut"  # BR-16
    assert chart_for(frame, cols, group_by=["region", "tier"])[1].kind == "heatmap"                   # BR-15
    result, chart = chart_for(frame, cols, compare={"type": "segments", "column": "region", "values": ["N", "S"]})
    assert chart.kind == "bar" and chart.title == "Total sales: N vs S"


def plotted_total(fig, kind):
    import numpy as np

    total = 0.0
    for trace in fig.data:
        if kind == "heatmap":
            total += float(np.nansum(np.array(trace.z, dtype="float64")))
        elif kind == "donut":
            total += float(sum(trace.values))
        elif getattr(trace, "orientation", None) == "h":
            total += float(sum(trace.x))
        else:
            total += float(np.nansum(np.array(trace.y, dtype="float64")))
    return total


def test_every_compatible_kind_builds_and_matches_the_result(data):
    frame, cols = data
    for kwargs in [dict(group_by=["region"]), dict(date_column="day", time_grain="month"),
                   dict(date_column="day", time_grain="month", group_by=["tier"]), dict(group_by=["region", "tier"])]:
        result, chart = chart_for(frame, cols, **kwargs)
        for kind in compatible_kinds(result):
            fig, _ = build_figure(result, ChartSpec(kind, chart.x, chart.y, chart.color, chart.title), cols)
            if kind == "table":
                assert fig is None
                continue
            plotted = plotted_total(fig, kind)
            assert plotted == pytest.approx(result.data[chart.y].sum()), (kwargs, kind)


def test_series_colours_follow_the_fixed_palette_order(data):
    frame, cols = data
    result, chart = chart_for(frame, cols, date_column="day", time_grain="month", group_by=["tier"])
    fig, _ = build_figure(result, chart, cols)
    assert [t.line.color for t in fig.data] == PALETTE[: len(fig.data)]
    assert fig.layout.showlegend is True  # >= 2 series: legend shown


def test_no_secondary_axis_ever(data):
    frame, cols = data
    result, chart = chart_for(frame, cols, metrics=[Metric("sum", "sales"), Metric("count")],
                              date_column="day", time_grain="month")
    fig, _ = build_figure(result, chart, cols)
    layout = fig.to_plotly_json()["layout"]
    assert not [k for k in layout if k.startswith("yaxis") and k != "yaxis"]
    assert all(getattr(t, "yaxis", None) in (None, "y") for t in fig.data)


def test_many_categories_fold_into_other():
    frame = pd.DataFrame({"cat": pd.Series([f"C{i:02d}" for i in range(30)], dtype="string"),
                          "v": [float(i + 1) for i in range(30)]})
    cols = [ColumnMeta("cat", "Cat", "categorical", 1.0), ColumnMeta("v", "V", "decimal", 1.0)]
    result = run_query(frame, QuerySpec([Metric("sum", "v")], group_by=["cat"]), cols)
    fig, notes = build_figure(result, recommend_chart(result, cols), cols)
    assert len(fig.data[0].y) == 16 and any("Other" in n for n in notes)
    assert sum(fig.data[0].x) == pytest.approx(sum(range(1, 31)))  # nothing lost


def test_distribution_figures():
    assert distribution_figure(pd.Series([1.0, 2.0, 2.0, 5.0]), "decimal", "x") is not None
    assert distribution_figure(pd.Series(["a", "b", "a"]), "categorical", "x") is not None
    assert distribution_figure(pd.to_datetime(pd.Series(["2026-01-01", "2026-02-01"])), "datetime", "x") is not None
    assert distribution_figure(pd.Series([None, None], dtype="float64"), "decimal", "x") is None
