"""Datasets: upload a file, open a sample, reopen saved datasets, and delete them securely."""

from datetime import datetime

import streamlit as st

from insightflow import workspace
from insightflow.core.ingestion import IngestionError, file_type_of, list_sheets
from insightflow.services import persistence, repository
from insightflow.ui import account
from insightflow.ui.components import config, date_format
from insightflow.ui.theme import empty_state, page_header, pill

page_header("Datasets", "Upload a CSV or Excel file, reopen a saved dataset, or start with a sample.")


def open_dataset(loader, label: str, save: bool) -> None:
    """Run a loader with visible progress; save uploads to the workspace when signed in."""
    with st.status(f"Opening {label}", expanded=True) as status:
        try:
            st.write("Reading the file")
            dataset = loader()
            st.write(f"Detected {len(dataset.columns)} columns and {dataset.rows:,} rows")
            st.write("Checking data quality")
            workspace.profile(dataset)
            saved_note = ""
            if save and account.can_save():
                st.write("Saving to your private workspace")
                if account.save_dataset(dataset):
                    saved_note = " Saved to your workspace."
            dropped = workspace.add_dataset(st.session_state, dataset)
            status.update(label=f"Opened {dataset.name}", state="complete", expanded=False)
        except IngestionError as exc:
            status.update(label="The file could not be opened", state="error", expanded=True)
            st.error(str(exc))
            return
    message = f"{dataset.name} is ready and is now the active dataset.{saved_note}"
    if dropped:
        message += f" Closed {', '.join(dropped)} to stay within {workspace.MAX_SESSION_DATASETS} open datasets."
    st.session_state["datasets_flash"] = message
    st.rerun()


if flash := st.session_state.pop("datasets_flash", None):
    st.success(flash, icon=":material/check_circle:")
if problem := st.session_state.pop("datasets_error", None):
    st.error(problem, icon=":material/error:")

upload_col, sample_col = st.columns([7, 5], gap="large")
with upload_col, st.container(border=True, key="card-upload"):
    st.subheader("Upload a file")
    st.caption(f"CSV or Excel (.xlsx), up to {config().max_upload_mb} MB, {config().max_rows:,} rows and "
               f"{config().max_columns} columns."
               + (" Uploads are saved to your private workspace." if account.can_save() else ""))
    uploaded = st.file_uploader("Choose a file", type=["csv", "xlsx"], label_visibility="collapsed", key="uploader")
    if uploaded is not None:
        content = uploaded.getvalue()
        sheet = None
        try:
            kind = file_type_of(uploaded.name)
            if kind == "xlsx":
                sheet = st.selectbox("Worksheet", list_sheets(content), help="Each worksheet is opened as its own dataset.")
        except IngestionError as exc:
            st.error(str(exc))
            kind = None
        name = st.text_input("Dataset name", value=uploaded.name.rsplit(".", 1)[0].replace("_", " ").capitalize(),
                             max_chars=200)
        if kind and st.button("Open dataset", type="primary", icon=":material/upload:"):
            open_dataset(lambda: workspace.load_bytes(content, uploaded.name, sheet, name=name or None,
                                                      config=config(), date_format=date_format()),
                         uploaded.name, save=True)

with sample_col, st.container(border=True, key="card-samples"):
    st.subheader("Sample datasets")
    st.caption("Synthetic data generated for demonstration. No real people or businesses.")
    for key, demo in workspace.DEMOS.items():
        row_left, row_right = st.columns([4, 1.3], vertical_alignment="center")
        row_left.markdown(f"**{demo['title']}**  \n<span style='color:#5A6478;font-size:.88rem'>"
                          f"{demo['description']}</span>", unsafe_allow_html=True)
        if row_right.button("Open", key=f"demo-{key}", width="stretch"):
            open_dataset(lambda key=key: workspace.load_demo(key, config()), demo["title"], save=False)

store = workspace.datasets(st.session_state)
active_id = st.session_state.get(workspace.ACTIVE_KEY)

# --- Saved in the workspace ---------------------------------------------------------------------
if account.can_save():
    st.write("")
    st.subheader("Saved in your workspace")
    try:
        records = repository.list_datasets(account.client(), account.current_workspace()["id"])
    except repository.RepositoryError as exc:
        records = []
        st.error(str(exc))
    if not records:
        empty_state("Nothing saved yet", "Files you upload are saved here automatically. Sample datasets can be "
                    "saved with Save to workspace below.")
    for record in records:
        is_open = record["id"] in store
        with st.container(border=True, key=f"card-saved-{record['id']}"):
            info, actions = st.columns([5, 3], vertical_alignment="center")
            badges = [pill("Active")] if record["id"] == active_id else ([pill("Open", "neutral")] if is_open else [])
            badges.append(pill(record["file_type"].upper(), "neutral"))
            info.markdown(f"**{record['name']}** &nbsp;{' '.join(badges)}", unsafe_allow_html=True)
            saved_on = datetime.fromisoformat(record["created_at"].replace("Z", "+00:00")).strftime("%d/%m/%Y")
            info.caption(f"{record['row_count']:,} rows, {record['column_count']} columns, "
                         f"{record['file_size_bytes'] / 1024:,.0f} KB. From {record['original_filename']}"
                         + (f", worksheet {record['sheet_name']}" if record.get("sheet_name") else "")
                         + f". Saved {saved_on}.")
            a1, a2 = actions.columns(2)
            if a1.button("Use" if is_open else "Open", key=f"open-{record['id']}", width="stretch",
                         disabled=record["id"] == active_id):
                if is_open:
                    workspace.set_active(st.session_state, record["id"])
                    st.rerun()
                else:
                    open_dataset(lambda record=record: persistence.open_dataset(account.client(), record),
                                 record["name"], save=False)
            with a2.popover("Delete", width="stretch"):
                st.write(f"Delete **{record['name']}** permanently? The stored file, its column settings, cleaning "
                         "steps and saved analyses are removed. This cannot be undone.")
                if st.button("Delete permanently", key=f"del-{record['id']}", type="primary"):
                    try:
                        persistence.delete_dataset(account.client(), record)
                        workspace.remove_dataset(st.session_state, record["id"])
                        st.session_state["datasets_flash"] = f"Deleted {record['name']} and its stored file."
                    except persistence.PersistenceError as exc:
                        st.session_state["datasets_error"] = str(exc)
                    st.rerun()

# --- Open in this session ----------------------------------------------------------------------
session_only = [d for d in store.values() if not d.saved]
if session_only or not account.can_save():
    st.write("")
    st.subheader("Open in this session")
    if not session_only:
        empty_state("No datasets yet", "Upload a file or open a sample dataset above. In local mode, datasets stay "
                    "in this browser session.")
    for dataset in sorted(session_only, key=lambda d: d.loaded_at, reverse=True):
        frame, cols = workspace.working(dataset)
        stats = workspace.profile(dataset)
        with st.container(border=True, key=f"card-ds-{dataset.id}"):
            info, actions = st.columns([5, 3], vertical_alignment="center")
            badges = [pill("Active")] if dataset.id == active_id else []
            badges.append(pill("Sample" if dataset.source == "demo" else dataset.file_type.upper(), "neutral"))
            if dataset.steps:
                badges.append(pill(f"{sum(s.is_active for s in dataset.steps)} cleaning steps", "neutral"))
            info.markdown(f"**{dataset.name}** &nbsp;{' '.join(badges)}", unsafe_allow_html=True)
            info.caption(f"{len(frame):,} rows, {len(cols)} columns, {stats['missing_pct']}% missing cells, "
                         f"{stats['duplicates']['duplicate_rows']:,} duplicate rows. From {dataset.filename}"
                         + (f", worksheet {dataset.sheet}" if dataset.sheet else "")
                         + f", opened {dataset.loaded_at:%H:%M}.")
            a1, a2, a3 = actions.columns(3)
            if dataset.id != active_id and a1.button("Use", key=f"use-{dataset.id}", width="stretch"):
                workspace.set_active(st.session_state, dataset.id)
                st.rerun()
            if account.can_save():
                if a2.button("Save to workspace", key=f"save-{dataset.id}", width="stretch"):
                    if account.save_dataset(dataset):
                        st.session_state["datasets_flash"] = f"Saved {dataset.name} to your workspace."
                        st.rerun()
            elif a2.button("Prepare", key=f"prep-{dataset.id}", width="stretch"):
                workspace.set_active(st.session_state, dataset.id)
                st.switch_page("pages/prepare.py")
            with a3.popover("Close", width="stretch"):
                st.write(f"Close **{dataset.name}**? Unsaved cleaning steps are discarded. "
                         "The original file on your computer is not affected.")
                if st.button("Close dataset", key=f"rm-{dataset.id}", type="primary"):
                    workspace.remove_dataset(st.session_state, dataset.id)
                    st.session_state["datasets_flash"] = f"Closed {dataset.name}."
                    st.rerun()
