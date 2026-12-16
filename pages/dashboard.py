"""Dashboard: KPIs and recommended charts built from the columns the active dataset actually has.

Every value comes from ``run_query``. KPIs show the change against the previous period when a
date period is selected, and every chart shows how it was calculated.
"""

from dataclasses import replace

import pandas as pd
import streamlit as st

from insightflow import workspace
from insightflow.core.dashboard import plan_dashboard, scoped
from insightflow.core.formatting import format_date, format_range, format_value
from insightflow.core.query import QueryError, run_query
from insightflow.ui.components import (
    category_filters,
    currency_for,
    date_format,
    date_scope_controls,
    require_dataset,
    result_panel,
    today,
)
from insightflow.ui.theme import empty_state, kpi_card

dataset = require_dataset("Dashboard", "Key numbers and charts chosen from the columns in your data. "
                          "Change the period or filters and everything updates together.")
if dataset is None:
    st.stop()

frame, cols = workspace.working(dataset)
for meta, profile in zip(cols, (workspace.profile(dataset)["column_profiles"][m.name] for m in cols)):
    meta.profile = {**meta.profile, "stats": profile}
plan = plan_dashboard(cols, frame)
currency = currency_for()

open_issues = workspace.issues(dataset, today())
if open_issues:
    with st.container(border=True, key="card-quality-banner"):
        text_col, link_col = st.columns([5, 1.4], vertical_alignment="center")
        names = ", ".join(sorted({i.rule.replace("_", " ") for i in open_issues}))
        text_col.markdown(f":material/warning: **{len(open_issues)} data quality issue(s) may affect these numbers** "
                          f"({names}). Review and fix them before relying on the results.")
        with link_col:
            if st.button("Review on Prepare", key="dash-to-prepare", width="stretch"):
                st.switch_page("pages/prepare.py")

with st.container(border=True, key="card-dash-filters"):
    scope = date_scope_controls(frame, cols, plan.date_column, key=f"dash-{dataset.id}")
    filters = category_filters(frame, cols, key=f"dash-{dataset.id}", limit=3)

has_period = bool(scope["date_range"] or scope["relative_period"])
methods: list[str] = []
range_line = None

# --- KPI row --------------------------------------------------------------------------------
kpi_cols = st.columns(len(plan.kpis)) if plan.kpis else []
for column, kpi in zip(kpi_cols, plan.kpis):
    spec = scoped(kpi.spec, filters, plan.date_column, **scope)
    try:
        result = run_query(frame, spec, cols, date_format=date_format())
    except QueryError as exc:
        with column:
            kpi_card(kpi.title, "—", foot=str(exc))
        continue
    measure = result.measures[0]
    kind = result.measure_kinds[measure]
    value = result.data[measure].iloc[0]
    delta = direction = None
    if has_period:
        try:
            compared = run_query(frame, replace(spec, compare={"type": "previous_period"}), cols,
                                 date_format=date_format())
            pct = compared.data.set_index("segment")[measure].get("Change (%)")
            if pct is not None and not pd.isna(pct):
                delta = f"{pct:+.1f}% vs previous period"
                direction = "up" if pct > 0 else "down" if pct < 0 else None
            else:
                delta = "No previous period to compare"
        except QueryError:
            delta = None
    if result.resolved_range and range_line is None:
        range_line = format_range(*result.resolved_range, date_format())
        if result.reference_date:
            source = "latest date in the data" if spec.reference_mode == "latest_in_data" else "today"
            range_line += f", measured from {format_date(result.reference_date, date_format())} ({source})"
    with column:
        compact = kind == "currency" or (not pd.isna(value) and abs(float(value)) >= 1_000_000)
        short, exact = format_value(value, kind, currency, compact=compact), format_value(value, kind, currency)
        foot = f"{exact} from {result.rows_used:,} rows" if short != exact else f"From {result.rows_used:,} rows"
        kpi_card(kpi.title, short, delta, direction, foot=foot)
    methods.append(f"**{kpi.title}**: {result.method}")

if range_line:
    st.caption(f"Period: {range_line}.")
if methods:
    with st.expander("How these numbers are calculated"):
        st.markdown("\n\n".join(methods))

# --- Charts ---------------------------------------------------------------------------------
if not plan.charts:
    empty_state("Not enough to chart yet", "This dataset has no date, numeric or category columns that can be "
                "charted. Check the column types on the Prepare page.")
else:
    st.write("")
    for start in range(0, len(plan.charts), 2):
        row = st.columns(2, gap="medium")
        for column, chart in zip(row, plan.charts[start:start + 2]):
            spec = scoped(chart.spec, filters, plan.date_column, **scope)
            with column, st.container(border=True, key=f"card-chart-{start}-{chart.title}"):
                try:
                    result = run_query(frame, spec, cols, date_format=date_format())
                except QueryError as exc:
                    st.warning(str(exc))
                    continue
                if result.rows_used == 0:
                    st.markdown(f"**{chart.title}**")
                    st.caption("No rows match the current period and filters.")
                    continue
                result_panel(result, cols, key=f"dash-{dataset.id}-{start}-{chart.title}", height=320)

st.caption("Automatic insights and industry templates are added in later milestones.")
