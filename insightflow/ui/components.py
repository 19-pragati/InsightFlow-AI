"""Reusable Streamlit building blocks shared by the pages."""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import streamlit as st

from insightflow import workspace
from insightflow.config import AppConfig
from insightflow.core.charts import build_figure, compatible_kinds, recommend_chart
from insightflow.core.formatting import format_date, format_range, format_value
from insightflow.core.query import QueryError, run_query
from insightflow.models import ChartSpec, ColumnMeta, Filter, QueryResult, QuerySpec
from insightflow.ui import state
from insightflow.ui.theme import empty_state, kpi_card, method_note, page_header

KIND_LABELS = {"line": "Line", "bar": "Bar", "column": "Column", "area": "Area", "donut": "Donut",
               "heatmap": "Heatmap", "grouped_bar": "Grouped bar", "table": "Table", "kpi": "Value"}
PERIOD_OPTIONS = {
    "All dates": None, "Last 7 days": "last_7_days", "Last 30 days": "last_30_days", "This month": "this_month",
    "Last month": "last_month", "This quarter": "this_quarter", "Last quarter": "last_quarter",
    "This year": "this_year", "Last year": "last_year", "Custom range": "custom",
}
REFERENCE_OPTIONS = {"Latest date in data": "latest_in_data", "Today": "today"}


def config() -> AppConfig:
    return st.session_state[state.APP_CONFIG]


def currency_for(dataset: workspace.SessionDataset | None = None) -> str:
    workspace_currency = st.session_state.get("display_currency") or config().default_currency
    return workspace_currency


def date_format() -> str:
    return st.session_state.get("display_date_format") or config().default_date_format


def not_built_notice(milestone: str, summary: str) -> None:
    """State plainly that a page is not functional yet, and when it will be."""
    empty_state("Not built yet", f"{summary} This page is planned for milestone {milestone}; nothing here works yet.")


def require_dataset(title: str, description: str) -> workspace.SessionDataset | None:
    """Page header plus an empty state that sends the user to Datasets when nothing is open."""
    page_header(title, description)
    dataset = workspace.active(st.session_state)
    if dataset is None:
        empty_state("Open a dataset first",
                    "Upload a CSV or Excel file, or open one of the sample datasets, on the Datasets page.")
        st.page_link("pages/datasets.py", label="Go to Datasets", icon=":material/folder_open:")
        return None
    return dataset


def safe_query(frame: pd.DataFrame, spec: QuerySpec, columns: list[ColumnMeta]) -> QueryResult | None:
    try:
        return run_query(frame, spec, columns, date_format=date_format())
    except QueryError as exc:
        st.warning(str(exc), icon=":material/info:")
        return None


def display_table(result: QueryResult, columns: list[ColumnMeta]) -> pd.DataFrame:
    """Result data with readable headers and formatted values (for display and download)."""
    labels = {m.name: m.label for m in columns}
    out = result.data.copy()
    currency = currency_for()
    if "period" in out.columns:
        out["period"] = [format_date(v, date_format()) for v in out["period"]]
    for measure in result.measures:
        kind = result.measure_kinds.get(measure, "decimal")
        if "segment" in out.columns:
            out[measure] = [
                (f"{v:+.1f}%" if seg == "Change (%)" and v is not None and not pd.isna(v) else format_value(v, kind, currency))
                for seg, v in zip(out["segment"], out[measure])
            ]
        else:
            out[measure] = [format_value(v, kind, currency) for v in out[measure]]
    out = out.rename(columns={**labels, "period": "Period", "segment": "Segment"})
    return out


def result_panel(result: QueryResult, columns: list[ColumnMeta], key: str, title: str | None = None,
                 height: int = 340, show_method: bool = True, allow_switch: bool = True) -> None:
    """Chart (with type switcher), the calculation method, warnings, and a data view with CSV download."""
    chart = recommend_chart(result, columns, config())
    kinds = compatible_kinds(result)
    st.markdown(f"**{title or chart.title}**")
    if allow_switch and len(kinds) > 1:
        choice = st.segmented_control("Chart type", options=kinds, default=chart.kind,
                                      format_func=lambda k: KIND_LABELS.get(k, k), key=f"{key}-kind",
                                      label_visibility="collapsed")
        if choice:
            chart = ChartSpec(choice, chart.x, chart.y, chart.color, chart.title)
    for warning in result.warnings:
        st.caption(f":material/warning: {warning}")
    if chart.kind == "kpi":
        measure = result.measures[0]
        value = result.data[measure].iloc[0]
        kpi_card(measure, format_value(value, result.measure_kinds.get(measure, "decimal"), currency_for()),
                 foot=f"From {result.rows_used:,} rows")
    elif chart.kind == "table":
        st.dataframe(display_table(result, columns), hide_index=True, width="stretch")
    else:
        fig, notes = build_figure(result, ChartSpec(chart.kind, chart.x, chart.y, chart.color, ""), columns,
                                  currency_for(), date_format(), height=height, config=config())
        fig.update_layout(title=None, margin=dict(t=28 if chart.color or chart.kind == "donut" else 8))
        st.plotly_chart(fig, width="stretch", key=f"{key}-fig", theme=None,
                        config={"displaylogo": False, "modeBarButtonsToRemove": ["select2d", "lasso2d"]})
        for note in notes:
            st.caption(note)
    if show_method:
        extra = None
        if result.resolved_range:
            extra = f"Date range: {format_range(*result.resolved_range, date_format())}"
            if result.reference_date:
                source = "latest date in the data" if result.spec.reference_mode == "latest_in_data" else "today"
                extra += f", measured from {format_date(result.reference_date, date_format())} ({source})"
        method_note(result.method, extra)
    if chart.kind != "table":
        with st.expander("View data"):
            table = display_table(result, columns)
            st.dataframe(table, hide_index=True, width="stretch")
            st.download_button("Download CSV", result.data.to_csv(index=False).encode("utf-8"),
                               file_name=f"{key}.csv", mime="text/csv", key=f"{key}-csv",
                               icon=":material/download:")


def date_scope_controls(frame: pd.DataFrame, columns: list[ColumnMeta], date_column: str | None,
                        key: str, stacked: bool = False) -> dict[str, Any]:
    """Date preset + reference-date mode (+ custom range). Returns kwargs for ``dashboard.scoped``."""
    scope: dict[str, Any] = {"date_range": None, "relative_period": None, "reference_mode": "latest_in_data"}
    if not date_column:
        st.caption("No date column, so date filters are not available.")
        return scope
    label = next(m.label for m in columns if m.name == date_column)
    left, mid = (st.container(), st.container()) if stacked else st.columns([1, 1])
    with left:
        preset = st.selectbox(f"Period ({label})", list(PERIOD_OPTIONS), key=f"{key}-period")
    period = PERIOD_OPTIONS[preset]
    if period == "custom":
        values = frame[date_column].dropna()
        lo, hi = values.min().date(), values.max().date()
        with mid:
            picked = st.date_input("Custom range", value=(lo, hi), min_value=lo, max_value=hi,
                                   format=date_format().replace("YYYY", "YYYY"), key=f"{key}-range")
        if isinstance(picked, tuple) and len(picked) == 2:
            scope["date_range"] = (picked[0], picked[1])
    elif period:
        with mid:
            default_mode = st.session_state.get("default_reference_mode") or config().default_reference_mode
            default_label = next((k for k, v in REFERENCE_OPTIONS.items() if v == default_mode), "Latest date in data")
            ref_label = st.segmented_control("Measure from", list(REFERENCE_OPTIONS), default=default_label,
                                             key=f"{key}-ref", help="Relative periods such as 'Last month' are "
                                             "counted back from the latest date in the dataset (default) or from today.")
        scope["relative_period"] = period
        scope["reference_mode"] = REFERENCE_OPTIONS.get(ref_label or default_label, "latest_in_data")
    return scope


def category_filters(frame: pd.DataFrame, columns: list[ColumnMeta], key: str, limit: int = 2) -> list[Filter]:
    """Multi-select filters for the most useful categorical columns."""
    from insightflow.core.dashboard import pick_dimensions

    candidates = pick_dimensions(columns, frame, limit=limit)
    filters: list[Filter] = []
    if not candidates:
        return filters
    chosen_cols = st.columns(limit)
    for i, meta in enumerate(candidates[:limit]):
        options = sorted(frame[meta.name].dropna().astype(str).unique())
        with chosen_cols[i]:
            picked = st.multiselect(meta.label, options, key=f"{key}-f-{meta.name}", placeholder="All")
        if picked:
            filters.append(Filter(meta.name, "in", picked))
    return filters


def describe_dataset(dataset: workspace.SessionDataset) -> str:
    frame, cols = workspace.working(dataset)
    return f"{len(frame):,} rows, {len(cols)} columns"


def today() -> date:
    return date.today()
