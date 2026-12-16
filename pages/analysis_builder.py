"""Analysis Builder: build any analysis from measures, splits, time, filters and comparisons.

The controls only assemble a ``QuerySpec``; ``run_query`` does every calculation and explains it.
"""

import uuid
from datetime import date

import streamlit as st

from insightflow import workspace
from insightflow.models import Filter, Metric, QuerySpec
from insightflow.core.dashboard import default_agg, pick_measures
from insightflow.core.query import metric_label
from insightflow.services import repository
from insightflow.ui import account
from insightflow.ui.components import date_scope_controls, require_dataset, result_panel, safe_query
from insightflow.ui.theme import empty_state

NUMERIC = ("integer", "decimal", "currency", "percentage")
GROUPABLE = ("categorical", "boolean", "identifier", "text", "integer")
AGG_LABELS = {"sum": "Total", "mean": "Average", "median": "Median", "min": "Minimum", "max": "Maximum",
              "share": "Share of total", "count": "Count of values", "count_distinct": "Unique values",
              "std": "Standard deviation"}
ROWS = "__rows__"
OPS = {
    "text": {"in": "is one of", "not_in": "is not one of", "contains": "contains", "is_null": "is missing",
             "not_null": "is not missing"},
    "number": {"gte": "at least", "lte": "at most", "between": "between", "eq": "equals", "ne": "does not equal",
               "is_null": "is missing", "not_null": "is not missing"},
    "date": {"between": "between", "gte": "on or after", "lte": "on or before", "is_null": "is missing"},
}

dataset = require_dataset("Analysis Builder", "Choose what to measure, how to split it, the period and filters. "
                          "The result explains exactly how it was calculated.")
if dataset is None:
    st.stop()

frame, cols = workspace.working(dataset)
labels = {m.name: m.label for m in cols}
types = {m.name: m.detected_type for m in cols}
date_cols = [m.name for m in cols if m.detected_type == "datetime"]
key = f"ab-{dataset.id}"


def aggs_for(column: str) -> list[str]:
    if column == ROWS:
        return ["count"]
    kind = types[column]
    if kind in NUMERIC:
        return ["sum", "mean", "median", "min", "max", "share", "count_distinct", "std"]
    if kind == "datetime":
        return ["min", "max", "count", "count_distinct"]
    return ["count_distinct", "count"]


def measure_picker(prefix: str, default_column: str = ROWS) -> Metric:
    options = [ROWS] + [m.name for m in cols if m.detected_type != "empty"]
    a, b = st.columns([3, 2])
    column = a.selectbox("Measure", options, index=options.index(default_column) if default_column in options else 0,
                         key=f"{key}-{prefix}-col", format_func=lambda c: "Number of rows" if c == ROWS else labels[c])
    aggs = aggs_for(column)
    meta = next((m for m in cols if m.name == column), None)
    preferred = default_agg(meta) if meta is not None and meta.detected_type in NUMERIC else aggs[0]
    agg = b.selectbox("Calculation", aggs, index=aggs.index(preferred) if preferred in aggs else 0,
                      key=f"{key}-{prefix}-agg-{column}",
                      format_func=lambda x: "Count" if column == ROWS else AGG_LABELS[x])
    return Metric("count") if column == ROWS else Metric(agg, column)


def filter_rows() -> list[Filter]:
    if f"{key}-filters" not in st.session_state:
        st.session_state[f"{key}-filters"] = []
    store = st.session_state[f"{key}-filters"]
    filters: list[Filter] = []
    for row in list(store):
        rid = row["id"]
        c1, c2, c3, c4 = st.columns([3, 2.2, 3.5, 0.9], vertical_alignment="bottom")
        column = c1.selectbox("Column", [m.name for m in cols], format_func=labels.get, key=f"{rid}-col")
        kind = types[column]
        family = "number" if kind in NUMERIC else "date" if kind == "datetime" else "text"
        op = c2.selectbox("Condition", list(OPS[family]), format_func=OPS[family].get, key=f"{rid}-op-{family}")
        value = None
        if op not in ("is_null", "not_null"):
            if family == "text":
                distinct = frame[column].dropna().astype(str).unique()
                if op == "contains" or len(distinct) > 500:
                    value = c3.text_input("Value", key=f"{rid}-txt")
                else:
                    value = c3.multiselect("Values", sorted(distinct), key=f"{rid}-vals")
            elif family == "number":
                if op == "between":
                    lo, hi = c3.columns(2)
                    value = [lo.number_input("From", key=f"{rid}-lo", value=0.0),
                             hi.number_input("To", key=f"{rid}-hi", value=0.0)]
                else:
                    value = c3.number_input("Value", key=f"{rid}-num", value=0.0)
            else:
                values = frame[column].dropna()
                lo, hi = (values.min().date(), values.max().date()) if len(values) else (date.today(), date.today())
                if op == "between":
                    picked = c3.date_input("Dates", value=(lo, hi), key=f"{rid}-dates")
                    value = [d.isoformat() for d in picked] if isinstance(picked, tuple) and len(picked) == 2 else None
                else:
                    value = c3.date_input("Date", value=lo, key=f"{rid}-date").isoformat()
        if c4.button("", icon=":material/close:", key=f"{rid}-rm", help="Remove this filter"):
            store.remove(row)
            st.rerun()
        if op in ("is_null", "not_null") or (value not in (None, "", [])):
            filters.append(Filter(column, op, value))
    if len(store) < 4 and st.button("Add filter", icon=":material/add:", key=f"{key}-add-filter"):
        store.append({"id": f"{key}-flt-{uuid.uuid4().hex[:6]}"})
        st.rerun()
    return filters


controls, output = st.columns([5, 7], gap="large")
with controls:
    with st.container(border=True, key="card-ab-measure"):
        st.subheader("Measure")
        best = pick_measures(cols, frame, limit=1)
        metrics = [measure_picker("m1", best[0].name if best else ROWS)]
        if st.checkbox("Add a second measure", key=f"{key}-second"):
            metrics.append(measure_picker("m2"))

    with st.container(border=True, key="card-ab-split"):
        st.subheader("Split and time")
        groupable = [m.name for m in cols if m.detected_type in GROUPABLE]
        group_by = st.multiselect("Split by", groupable, format_func=labels.get, max_selections=2, key=f"{key}-group",
                                  help="Up to two columns, for example Category, or Category and City.")
        date_column = None
        time_grain = None
        if date_cols:
            over_time = st.toggle("Show over time", key=f"{key}-time")
            if over_time:
                t1, t2 = st.columns(2)
                date_column = t1.selectbox("Date column", date_cols, format_func=labels.get, key=f"{key}-datecol")
                time_grain = t2.selectbox("Every", ["day", "week", "month", "quarter", "year"], index=2,
                                          key=f"{key}-grain", format_func=str.capitalize)
        sort_desc, limit = True, None
        if group_by:
            s1, s2 = st.columns(2)
            order = s1.selectbox("Order", ["Highest first", "Lowest first"], key=f"{key}-order")
            sort_desc = order == "Highest first"
            top = s2.number_input("Show top (0 = all)", min_value=0, max_value=1000, value=0, step=1, key=f"{key}-top")
            limit = int(top) or None

    with st.container(border=True, key="card-ab-period"):
        st.subheader("Period and filters")
        scope_column = date_column or (date_cols[0] if date_cols else None)
        if len(date_cols) > 1 and not date_column:
            scope_column = st.selectbox("Date column for the period", date_cols, format_func=labels.get,
                                        key=f"{key}-scopecol")
        scope = date_scope_controls(frame, cols, scope_column, key=key, stacked=True)
        filters = filter_rows()

    with st.container(border=True, key="card-ab-compare"):
        st.subheader("Compare")
        compare = None
        if group_by or time_grain:
            st.caption("Comparisons work on a single value. Remove the split and time options to compare.")
        else:
            mode = st.radio("Compare", ["No comparison", "With the previous period", "Two or more values of a column"],
                            key=f"{key}-cmp", label_visibility="collapsed")
            if mode == "With the previous period":
                if scope["date_range"] or scope["relative_period"]:
                    compare = {"type": "previous_period"}
                else:
                    st.caption("Choose a period above first.")
            elif mode == "Two or more values of a column":
                cc = [m.name for m in cols if m.detected_type in ("categorical", "boolean")]
                if cc:
                    column = st.selectbox("Column", cc, format_func=labels.get, key=f"{key}-cmpcol")
                    values = st.multiselect("Values", sorted(frame[column].dropna().astype(str).unique()),
                                            max_selections=4, key=f"{key}-cmpvals")
                    if len(values) >= 2:
                        compare = {"type": "segments", "column": column, "values": values}
                    else:
                        st.caption("Pick at least two values.")
                else:
                    st.caption("This dataset has no category columns to compare.")

spec = result = None
with output:
    with st.container(border=True, key="card-ab-result"):
        try:
            spec = QuerySpec(
                metrics=metrics, group_by=group_by, filters=filters,
                date_column=(date_column or scope_column) if (time_grain or scope["date_range"] or scope["relative_period"]) else None,
                date_range=scope["date_range"], relative_period=scope["relative_period"],
                reference_mode=scope["reference_mode"], time_grain=time_grain,
                sort_by=metric_label(metrics[0], {m.name: m for m in cols}) if group_by else None, sort_desc=sort_desc, limit=limit,
                compare=compare,
            )
        except ValueError as exc:
            spec = None
            st.warning(str(exc))
        result = safe_query(frame, spec, cols) if spec else None
        if result is None:
            empty_state("Adjust the options", "This combination cannot be calculated. The message above explains why.")
        elif result.rows_used == 0:
            empty_state("No rows match", "No rows fall within this period and these filters. Widen the period or "
                        "remove a filter.")
        else:
            result_panel(result, cols, key=f"{key}-result", height=420)
    if spec is not None and result is not None and result.rows_used:
        if account.can_save() and dataset.saved:
            with st.container(border=True, key="card-ab-save"):
                s1, s2 = st.columns([3, 1], vertical_alignment="bottom")
                analysis_name = s1.text_input("Analysis name", value=result.measures[0] if result.measures else "Analysis",
                                              max_chars=200, key=f"{key}-save-name")
                if s2.button("Save analysis", icon=":material/bookmark_add:", width="stretch", key=f"{key}-save"):
                    try:
                        repository.save_analysis(account.client(), dataset_id=dataset.id,
                                                 workspace_id=account.current_workspace()["id"], name=analysis_name,
                                                 source="builder", query_spec=spec.to_dict())
                        st.session_state[f"{key}-flash"] = f"Saved “{analysis_name.strip()}”."
                        st.rerun()
                    except repository.RepositoryError as exc:
                        st.error(str(exc))
        elif account.can_save():
            st.caption("Save this dataset to your workspace (Datasets page) to keep analyses.")
        else:
            st.caption("Sign in with accounts enabled to save analyses. Use Download CSV in View data to keep a result.")

if account.can_save() and dataset.saved:
    st.write("")
    st.subheader("Saved analyses")
    if flash := st.session_state.pop(f"{key}-flash", None):
        st.success(flash, icon=":material/check_circle:")
    try:
        saved_items = repository.list_analyses(account.client(), dataset.id)
    except repository.RepositoryError as exc:
        saved_items = []
        st.error(str(exc))
    if not saved_items:
        st.caption("Analyses you save for this dataset appear here.")
    for item in saved_items:
        with st.expander(item["name"]):
            try:
                saved_spec = QuerySpec.from_dict(item["query_spec"])
            except (TypeError, ValueError):
                st.warning("This analysis was saved with settings that are no longer valid.")
                saved_spec = None
            saved_result = safe_query(frame, saved_spec, cols) if saved_spec else None
            if saved_result is not None:
                result_panel(saved_result, cols, key=f"saved-{item['id']}", height=340)
            if st.button("Delete analysis", key=f"del-an-{item['id']}", icon=":material/delete:"):
                try:
                    repository.delete_analysis(account.client(), item["id"])
                    st.session_state[f"{key}-flash"] = f"Deleted “{item['name']}”."
                    st.rerun()
                except repository.RepositoryError as exc:
                    st.error(str(exc))
