"""Prepare: profile the data, confirm column types and meanings, review quality, clean with previews."""

import copy

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from insightflow import workspace
from insightflow.core.charts import PALETTE
from insightflow.core.cleaning import CASTABLE, CleaningError, apply_recipe, preview_step, suggest_steps
from insightflow.core.detection import GENERIC_ROLES
from insightflow.core.formatting import format_date, format_number
from insightflow.models import DETECTED_TYPES, CleaningStep
from insightflow.ui import account
from insightflow.ui.components import date_format, require_dataset, today
from insightflow.ui.theme import empty_state, kpi_card, pill

TYPE_LABELS = {"integer": "Whole number", "decimal": "Decimal", "currency": "Currency", "percentage": "Percentage",
               "datetime": "Date", "boolean": "Yes / no", "categorical": "Category", "identifier": "ID",
               "text": "Free text", "empty": "Empty"}
ROLE_LABELS = {r.id: r.label for r in GENERIC_ROLES}
OP_LABELS = {"drop_duplicates": "Remove duplicate rows", "drop_missing": "Remove rows with missing values",
             "fill_missing": "Fill missing values", "cast_type": "Change a column's type",
             "trim_text": "Trim extra spaces", "normalize_case": "Make spelling consistent",
             "remove_outliers": "Remove outliers", "rename_column": "Rename a column",
             "drop_column": "Remove columns"}
NUMERIC = ("integer", "decimal", "currency", "percentage")
TEXTUAL = ("categorical", "text", "identifier")

dataset = require_dataset("Prepare", "Check what InsightFlow detected, confirm what each column means, and clean "
                          "the data. Your original file is never changed.")
if dataset is None:
    st.stop()

account.show_sync_error()
frame, cols = workspace.working(dataset)
stats = workspace.profile(dataset)
overview_tab, columns_tab, quality_tab, clean_tab = st.tabs(["Overview", "Columns", "Data quality", "Clean"])

# --- Overview -------------------------------------------------------------------------------
with overview_tab:
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        kpi_card("Rows", format_number(stats["rows"], 0), foot=f"{dataset.rows:,} in the original file")
    with k2:
        kpi_card("Columns", format_number(stats["columns"], 0))
    with k3:
        kpi_card("Missing cells", f"{stats['missing_pct']}%", foot=f"{stats['missing_cells']:,} cells")
    with k4:
        kpi_card("Duplicate rows", format_number(stats["duplicates"]["duplicate_rows"], 0),
                 foot=f"{stats['duplicates']['duplicate_pct']}% of rows")
    st.write("")
    profiles = stats["column_profiles"]
    rows = []
    for meta in cols:
        p = profiles[meta.name]
        if p.get("top_values"):
            example = ", ".join(v for v, _ in p["top_values"][:3])
        elif meta.detected_type == "datetime" and "min" in p:
            example = f"{format_date(p['min'], date_format())} to {format_date(p['max'], date_format())}"
        elif "min" in p:
            example = f"{format_number(p['min'])} to {format_number(p['max'])}"
        else:
            example = ""
        rows.append({"Column": meta.label, "Type": TYPE_LABELS[meta.detected_type],
                     "Meaning": ROLE_LABELS.get(meta.role, "") + (" (confirmed)" if meta.role_confirmed else ""),
                     "Missing": p["missing_pct"] / 100, "Distinct values": p["distinct"], "Examples or range": example})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=36 * (len(rows) + 1) + 4,
                 column_config={"Missing": st.column_config.ProgressColumn("Missing", format="percent",
                                                                            min_value=0, max_value=1)})
    for note in dataset.notes:
        st.caption(note)

# --- Columns ----------------------------------------------------------------------------------
with columns_tab:
    st.markdown("Types and meanings decide which calculations are allowed. Suggested meanings are only used for "
                "industry KPIs once you **confirm** them.")
    editor_source = pd.DataFrame([{
        "column": m.name, "Column": m.label, "Type": TYPE_LABELS[m.detected_type],
        "Confidence": float(m.type_confidence),
        "Meaning": ROLE_LABELS.get(m.role, ""), "Confirmed": bool(m.role_confirmed),
        "Why": m.profile.get("role_reason", "") if m.role else "",
    } for m in dataset.columns])
    edited = st.data_editor(
        editor_source, hide_index=True, width="stretch", key=f"col-editor-{dataset.id}",
        disabled=["Column", "Confidence", "Why"],
        column_order=["Column", "Type", "Confidence", "Meaning", "Confirmed", "Why"],
        column_config={
            "Type": st.column_config.SelectboxColumn("Type", options=[TYPE_LABELS[t] for t in DETECTED_TYPES],
                                                     required=True),
            "Confidence": st.column_config.ProgressColumn("Confidence", format="percent", min_value=0, max_value=1),
            "Meaning": st.column_config.SelectboxColumn("Meaning", options=[""] + list(ROLE_LABELS.values())),
            "Confirmed": st.column_config.CheckboxColumn("Confirmed"),
            "Why": st.column_config.TextColumn("Why it was suggested"),
        },
    )
    changed = edited[(edited[["Type", "Meaning", "Confirmed"]] != editor_source[["Type", "Meaning", "Confirmed"]]).any(axis=1)]
    if len(changed):
        st.info(f"{len(changed)} column(s) changed. Save to apply.", icon=":material/edit:")
    if st.button("Save column settings", type="primary", disabled=changed.empty, icon=":material/save:"):
        type_by_label = {v: k for k, v in TYPE_LABELS.items()}
        role_by_label = {v: k for k, v in ROLE_LABELS.items()}
        messages = []
        for _, row in changed.iterrows():
            meta = next(m for m in dataset.columns if m.name == row["column"])
            new_type = type_by_label[row["Type"]]
            if new_type != meta.detected_type:
                lost = workspace.set_column_type(dataset, meta.name, new_type, date_format())
                messages.append(f"{meta.label}: now {row['Type'].lower()}" +
                                (f"; {lost:,} values could not be converted and are treated as missing" if lost else ""))
            role = role_by_label.get(row["Meaning"]) if row["Meaning"] else None
            workspace.set_role(dataset, meta.name, role, bool(row["Confirmed"]) and role is not None)
        account.sync_columns(dataset)
        st.session_state["prepare_flash"] = "Saved. " + " ".join(messages)
        st.session_state.pop(f"col-editor-{dataset.id}", None)  # drop stale editor deltas
        st.rerun()
    if flash := st.session_state.pop("prepare_flash", None):
        st.success(flash, icon=":material/check_circle:")

    ambiguous = [m for m in dataset.columns if m.detected_type == "datetime"
                 and m.profile.get("detection", {}).get("ambiguous")]
    if ambiguous:
        st.subheader("Confirm date order")
        for meta in ambiguous:
            sample = ", ".join(dataset.raw[meta.name].dropna().astype(str).head(3))
            st.markdown(f"Every date in **{meta.label}** fits both orders (for example {sample}).")
            order = st.radio("Order", ["Day first (DD/MM/YYYY)", "Month first (MM/DD/YYYY)"], horizontal=True,
                             key=f"order-{dataset.id}-{meta.name}", label_visibility="collapsed")
            if st.button("Confirm order", key=f"confirm-order-{meta.name}"):
                workspace.set_date_order(dataset, meta.name, "day_first" if order.startswith("Day") else "month_first")
                account.sync_columns(dataset)
                st.session_state["prepare_flash"] = f"Date order for {meta.label} confirmed."
                st.rerun()

# --- Data quality -----------------------------------------------------------------------------
with quality_tab:
    found = workspace.issues(dataset, today())
    if not found:
        empty_state("No issues found", "No duplicates, inconsistent text, impossible values or ambiguous dates "
                    "were detected in the current working data.")
    else:
        st.markdown(f"{len(found)} issue(s) in the current working data. Suggested fixes are on the **Clean** tab.")
        for issue in found:
            with st.container(border=True, key=f"card-issue-{issue.rule}-{issue.column}"):
                label = issue.column and next((m.label for m in cols if m.name == issue.column), issue.column)
                tone = "warn" if issue.severity == "warning" else "neutral"
                title = f"{label}: " if label else ""
                st.markdown(f"{pill(issue.severity.capitalize(), tone)} &nbsp;**{title}{issue.message}**",
                            unsafe_allow_html=True)
                details = f"Affects {issue.count:,} rows."
                if issue.examples:
                    details += " Examples: " + ", ".join(str(e) for e in issue.examples) + "."
                st.caption(details)
    missing = (frame.isna().mean() * 100).round(2)
    missing = missing[missing > 0].sort_values()
    if len(missing):
        st.subheader("Missing values by column")
        labels = {m.name: m.label for m in cols}
        fig = go.Figure(go.Bar(x=missing.values, y=[labels.get(c, c) for c in missing.index], orientation="h",
                               marker_color=PALETTE[0], text=[f"{v:g}%" for v in missing.values], textposition="outside",
                               cliponaxis=False, hovertemplate="%{y}<br><b>%{x:.2f}% missing</b><extra></extra>"))
        fig.update_layout(template="insightflow", height=max(200, 34 * len(missing) + 60), showlegend=False,
                          margin=dict(t=8))
        fig.update_xaxes(ticksuffix="%", showgrid=True, gridcolor="#EEF0F4")
        fig.update_yaxes(gridcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch", theme=None, config={"displayModeBar": False})

# --- Clean ------------------------------------------------------------------------------------
PREVIEW_KEY = "clean_preview"


def describe(step: CleaningStep) -> str:
    p = step.params
    target = ", ".join(p.get("columns", [])) or p.get("column", "")
    extra = ""
    if step.operation == "fill_missing":
        extra = f" with {p.get('method')}" + (f" ({p.get('value')})" if p.get("method") == "constant" else "")
    elif step.operation == "cast_type":
        extra = f" to {TYPE_LABELS.get(p.get('to'), p.get('to'))}"
    elif step.operation == "rename_column":
        extra = f" to {p.get('new_name')}"
    return f"{OP_LABELS[step.operation]}" + (f": {target}" if target else "") + extra


def show_preview(step: CleaningStep) -> None:
    try:
        result = preview_step(frame, cols, step)
    except CleaningError as exc:
        st.session_state[PREVIEW_KEY] = None
        st.error(str(exc))
        return
    st.session_state[PREVIEW_KEY] = {"dataset": dataset.id, "step": step, "preview": result}


with clean_tab:
    recipe_col, builder_col = st.columns([5, 6], gap="large")

    with builder_col:
        suggestions = suggest_steps(workspace.issues(dataset, today()))
        with st.container(border=True, key="card-suggested"):
            st.subheader("Suggested fixes")
            if not suggestions:
                st.caption("Nothing to suggest. Use a custom step below if you want to change something.")
            for i, step in enumerate(suggestions):
                left, right = st.columns([4, 1.2], vertical_alignment="center")
                left.markdown(describe(step))
                if right.button("Preview", key=f"sug-{i}", width="stretch"):
                    show_preview(step)

        with st.container(border=True, key="card-custom-step"):
            st.subheader("Custom step")
            op = st.selectbox("What do you want to do?", list(OP_LABELS), format_func=OP_LABELS.get, key="op")
            names = [m.name for m in cols]
            label_of = {m.name: m.label for m in cols}
            type_of = {m.name: m.detected_type for m in cols}
            params: dict = {}
            if op == "drop_duplicates":
                subset = st.multiselect("Only compare these columns (optional)", names, format_func=label_of.get)
                if subset:
                    params["columns"] = subset
            elif op in ("drop_missing", "drop_column"):
                params["columns"] = st.multiselect("Columns", names, format_func=label_of.get)
            elif op == "fill_missing":
                column = st.selectbox("Column", names, format_func=label_of.get)
                methods = ["mean", "median", "mode", "constant", "ffill"] if type_of[column] in NUMERIC else ["mode", "constant", "ffill"]
                method_labels = {"mean": "Average", "median": "Median", "mode": "Most common value",
                                 "constant": "A value I choose", "ffill": "Previous value in date order"}
                method = st.selectbox("Fill with", methods, format_func=method_labels.get)
                params = {"column": column, "method": method}
                if method == "constant":
                    params["value"] = (st.number_input("Value", value=0.0) if type_of[column] in NUMERIC
                                       else st.text_input("Value", value="Unknown"))
                if method == "ffill":
                    dates = [m.name for m in cols if m.detected_type == "datetime"]
                    params["order_by"] = st.selectbox("Order rows by", dates, format_func=label_of.get) if dates else None
            elif op == "cast_type":
                column = st.selectbox("Column", names, format_func=label_of.get)
                params = {"column": column, "to": st.selectbox("New type", list(CASTABLE), format_func=TYPE_LABELS.get)}
            elif op in ("trim_text", "normalize_case"):
                params["columns"] = st.multiselect("Text columns", [n for n in names if type_of[n] in TEXTUAL],
                                                   format_func=label_of.get)
                if op == "normalize_case":
                    case_labels = {"most_common": "Use the most common spelling", "title": "Title Case",
                                   "lower": "lower case", "upper": "UPPER CASE"}
                    params["case"] = st.selectbox("How", list(case_labels), format_func=case_labels.get)
            elif op == "remove_outliers":
                params = {"column": st.selectbox("Numeric column", [n for n in names if type_of[n] in NUMERIC],
                                                 format_func=label_of.get),
                          "k": st.slider("Strictness (IQR multiplier)", 1.0, 5.0, 1.5, 0.5,
                                         help="Rows outside Q1 - k×IQR to Q3 + k×IQR are removed. Higher is less strict.")}
            elif op == "rename_column":
                params = {"column": st.selectbox("Column", names, format_func=label_of.get),
                          "new_name": st.text_input("New name")}
            if st.button("Preview step", icon=":material/visibility:"):
                show_preview(CleaningStep(op, params))

        pending = st.session_state.get(PREVIEW_KEY)
        if pending and pending["dataset"] == dataset.id:
            summary = pending["preview"]["summary"]
            with st.container(border=True, key="card-preview"):
                st.subheader("Preview")
                st.markdown(f"**{summary.description}**")
                bits = [f"Rows: {summary.rows_before:,} to {summary.rows_after:,}"]
                if summary.cells_changed:
                    bits.append(f"cells changed: {summary.cells_changed:,}")
                st.caption(". ".join(bits) + ".")
                if "before" in pending["preview"]:
                    b, a = st.columns(2)
                    b.markdown("Before")
                    b.dataframe(pending["preview"]["before"], width="stretch")
                    a.markdown("After")
                    a.dataframe(pending["preview"]["after"], width="stretch")
                elif summary.rows_before == summary.rows_after and not summary.cells_changed:
                    st.caption("This step would not change anything.")
                apply_col, cancel_col = st.columns(2)
                if apply_col.button("Apply step", type="primary", width="stretch", icon=":material/check:"):
                    try:
                        workspace.add_step(dataset, pending["step"])
                        account.sync_steps(dataset)
                        st.session_state[PREVIEW_KEY] = None
                        st.session_state["clean_flash"] = f"Applied: {summary.description}."
                        st.rerun()
                    except CleaningError as exc:
                        st.error(str(exc))
                if cancel_col.button("Discard", width="stretch"):
                    st.session_state[PREVIEW_KEY] = None
                    st.rerun()

    with recipe_col:
        with st.container(border=True, key="card-recipe"):
            st.subheader("Applied steps")
            if flash := st.session_state.pop("clean_flash", None):
                st.success(flash, icon=":material/check_circle:")
            if not dataset.steps:
                st.caption("No steps yet. The working data is the original file with detected types.")
            _, _, summaries = apply_recipe(workspace.typed_original(dataset), copy.deepcopy(dataset.columns), dataset.steps)
            summary_iter = iter(summaries)
            for i, step in enumerate(dataset.steps):
                text = next(summary_iter).description if step.is_active else describe(step)
                left, mid, right = st.columns([5, 1.2, 1.2], vertical_alignment="center")
                left.markdown(f"{i + 1}. {text}" + ("" if step.is_active else "  \n*Switched off*"))
                if mid.button("Off" if step.is_active else "On", key=f"toggle-{i}", width="stretch",
                              help="Switch this step off or on without deleting it"):
                    workspace.toggle_step(dataset, i)
                    account.sync_steps(dataset)
                    st.rerun()
                if right.button("Delete", key=f"del-{i}", width="stretch"):
                    workspace.remove_step(dataset, i)
                    account.sync_steps(dataset)
                    st.rerun()
            st.caption(f"Working data: {len(frame):,} rows. Original file: {dataset.rows:,} rows, unchanged."
                       + (" Steps are saved to your workspace." if dataset.saved else ""))
