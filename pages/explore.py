"""Explore: filter, sort and search the working data, and drill into any column."""

import pandas as pd
import streamlit as st

from insightflow import workspace
from insightflow.core.charts import distribution_figure
from insightflow.core.formatting import CURRENCY_SYMBOLS, format_date, format_value
from insightflow.core.profiling import profile_column
from insightflow.core.query import apply_filters
from insightflow.ui.components import category_filters, currency_for, date_format, require_dataset
from insightflow.ui.theme import kpi_card

dataset = require_dataset("Explore", "Browse the cleaned data, narrow it down with filters, and look closely at any column.")
if dataset is None:
    st.stop()

frame, cols = workspace.working(dataset)
labels = {m.name: m.label for m in cols}
currency = currency_for()

with st.container(border=True, key="card-explore-filters"):
    search_col, cols_col = st.columns([2, 3])
    search = search_col.text_input("Search text columns", placeholder="Type to search…", key="explore-search")
    picked = cols_col.multiselect("Columns to show", [m.name for m in cols], format_func=labels.get,
                                  placeholder="All columns", key=f"explore-cols-{dataset.id}")
    shown = picked or [m.name for m in cols]
    filters = category_filters(frame, cols, key=f"explore-{dataset.id}", limit=3)

view = apply_filters(frame, filters, cols)
if search:
    text_cols = [m.name for m in cols if m.detected_type in ("categorical", "text", "identifier")]
    mask = pd.Series(False, index=view.index)
    for name in text_cols:
        mask |= view[name].astype("string").str.contains(search, case=False, regex=False).fillna(False)
    view = view[mask]

st.caption(f"Showing {len(view):,} of {len(frame):,} rows.")
column_config = {}
for meta in cols:
    if meta.detected_type == "currency" or (meta.role == "monetary_amount" and meta.detected_type in ("integer", "decimal")):
        column_config[meta.name] = st.column_config.NumberColumn(meta.label, format=f"{CURRENCY_SYMBOLS.get(currency, '')}%.2f")
    elif meta.detected_type == "percentage":
        column_config[meta.name] = st.column_config.NumberColumn(meta.label, format="%.1f%%")
    elif meta.detected_type == "datetime":
        fmt = {"DD/MM/YYYY": "DD/MM/YYYY", "MM/DD/YYYY": "MM/DD/YYYY", "YYYY-MM-DD": "YYYY-MM-DD"}[date_format()]
        column_config[meta.name] = st.column_config.DatetimeColumn(meta.label, format=fmt)
    else:
        column_config[meta.name] = st.column_config.Column(meta.label)
st.dataframe(view[shown], width="stretch", hide_index=True, height=420,
             column_config=column_config)
st.download_button("Download these rows (CSV)", view[shown].to_csv(index=False).encode("utf-8"),
                   file_name=f"{dataset.name}.csv", mime="text/csv", icon=":material/download:",
                   disabled=view.empty)

st.write("")
st.subheader("Column details")
column = st.selectbox("Column", [m.name for m in cols], format_func=labels.get, key=f"explore-col-{dataset.id}")
meta = next(m for m in cols if m.name == column)
profile = profile_column(view[column], meta.detected_type)
kind = "currency" if meta.detected_type == "currency" else meta.detected_type

stat_cols = st.columns(4)
with stat_cols[0]:
    kpi_card("Values", f"{profile['count']:,}", foot=f"{profile['missing']:,} missing ({profile['missing_pct']}%)")
with stat_cols[1]:
    kpi_card("Distinct", f"{profile['distinct']:,}", foot=f"{profile['distinct_pct']}% of values")
if meta.detected_type in ("integer", "decimal", "currency", "percentage") and profile["count"]:
    with stat_cols[2]:
        kpi_card("Average", format_value(profile["mean"], kind, currency),
                 foot=f"Median {format_value(profile['median'], kind, currency)}")
    with stat_cols[3]:
        kpi_card("Range", f"{format_value(profile['min'], kind, currency)} to {format_value(profile['max'], kind, currency)}",
                 foot=f"Total {format_value(profile['sum'], kind, currency)}")
elif meta.detected_type == "datetime" and profile["count"]:
    with stat_cols[2]:
        kpi_card("Earliest", format_date(profile["min"], date_format()))
    with stat_cols[3]:
        kpi_card("Latest", format_date(profile["max"], date_format()), foot=f"{profile['span_days']:,} days")
elif profile.get("top_values"):
    top_value, top_count = profile["top_values"][0]
    with stat_cols[2]:
        kpi_card("Most common", top_value, foot=f"{top_count:,} rows")
    with stat_cols[3]:
        kpi_card("Longest value", f"{profile.get('max_length', 0)} characters")

mostly_unique = meta.detected_type in ("identifier", "text") and profile["distinct_pct"] > 50
fig = None if mostly_unique else distribution_figure(view[column], meta.detected_type, "", currency)
if mostly_unique:
    st.caption("Most values in this column are unique, so a distribution chart would not tell you much.")
elif fig is None:
    st.caption("No values to chart for this column with the current filters.")
else:
    fig.update_layout(title=None, margin=dict(t=8))
    st.plotly_chart(fig, width="stretch", theme=None, config={"displaylogo": False}, key="explore-dist")
