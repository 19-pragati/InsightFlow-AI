"""Datasets: upload a file, open a sample dataset, and manage the datasets open in this session."""

import streamlit as st

from insightflow import workspace
from insightflow.core.ingestion import IngestionError, file_type_of, list_sheets
from insightflow.ui.components import config, date_format
from insightflow.ui.theme import empty_state, page_header, pill

page_header("Datasets", "Upload a CSV or Excel file, or open a sample dataset to explore the product.")


def open_dataset(loader, label: str) -> None:
    """Run a loader with visible progress; report problems in plain language."""
    with st.status(f"Opening {label}", expanded=True) as status:
        try:
            st.write("Reading the file")
            dataset = loader()
            st.write(f"Detected {len(dataset.columns)} columns and {dataset.rows:,} rows")
            frame, cols = workspace.working(dataset)
            st.write("Checking data quality")
            workspace.profile(dataset)
            dropped = workspace.add_dataset(st.session_state, dataset)
            status.update(label=f"Opened {dataset.name}", state="complete", expanded=False)
        except IngestionError as exc:
            status.update(label="The file could not be opened", state="error", expanded=True)
            st.error(str(exc))
            return
    st.session_state["datasets_flash"] = f"{dataset.name} is ready. It is now the active dataset."
    if dropped:
        st.session_state["datasets_flash"] += f" Closed {', '.join(dropped)} to stay within {workspace.MAX_SESSION_DATASETS} open datasets."
    st.rerun()


if flash := st.session_state.pop("datasets_flash", None):
    st.success(flash, icon=":material/check_circle:")

upload_col, sample_col = st.columns([7, 5], gap="large")

with upload_col:
    with st.container(border=True, key="card-upload"):
        st.subheader("Upload a file")
        st.caption(f"CSV or Excel (.xlsx), up to {config().max_upload_mb} MB, {config().max_rows:,} rows and "
                   f"{config().max_columns} columns.")
        uploaded = st.file_uploader("Choose a file", type=["csv", "xlsx"], label_visibility="collapsed",
                                    key="uploader")
        sheet = None
        if uploaded is not None:
            content = uploaded.getvalue()
            try:
                kind = file_type_of(uploaded.name)
                if kind == "xlsx":
                    sheets = list_sheets(content)
                    sheet = st.selectbox("Worksheet", sheets, help="Each worksheet is opened as its own dataset.")
            except IngestionError as exc:
                st.error(str(exc))
                kind = None
            name = st.text_input("Dataset name", value=uploaded.name.rsplit(".", 1)[0].replace("_", " ").capitalize(),
                                 max_chars=200)
            if kind and st.button("Open dataset", type="primary", icon=":material/upload:"):
                open_dataset(lambda: workspace.load_bytes(content, uploaded.name, sheet, name=name or None,
                                                          config=config(), date_format=date_format()),
                             uploaded.name)

with sample_col:
    with st.container(border=True, key="card-samples"):
        st.subheader("Sample datasets")
        st.caption("Synthetic data generated for demonstration. No real people or businesses.")
        for key, demo in workspace.DEMOS.items():
            row_left, row_right = st.columns([4, 1.3], vertical_alignment="center")
            with row_left:
                st.markdown(f"**{demo['title']}**  \n<span style='color:#5A6478;font-size:.88rem'>"
                            f"{demo['description']}</span>", unsafe_allow_html=True)
            with row_right:
                if st.button("Open", key=f"demo-{key}", width="stretch"):
                    open_dataset(lambda key=key: workspace.load_demo(key, config()), demo["title"])

st.write("")
st.subheader("Open in this session")
store = workspace.datasets(st.session_state)
if not store:
    empty_state("No datasets yet", "Upload a file or open a sample dataset above. Datasets stay in this browser "
                "session until accounts and saved workspaces arrive.")
else:
    active_id = st.session_state.get(workspace.ACTIVE_KEY)
    for dataset in sorted(store.values(), key=lambda d: d.loaded_at, reverse=True):
        frame, cols = workspace.working(dataset)
        stats = workspace.profile(dataset)
        with st.container(border=True, key=f"card-ds-{dataset.id}"):
            info, actions = st.columns([5, 3], vertical_alignment="center")
            with info:
                badges = [pill("Active")] if dataset.id == active_id else []
                badges.append(pill("Sample" if dataset.source == "demo" else dataset.file_type.upper(), "neutral"))
                if dataset.steps:
                    badges.append(pill(f"{sum(s.is_active for s in dataset.steps)} cleaning steps", "neutral"))
                st.markdown(f"**{dataset.name}** &nbsp;{' '.join(badges)}", unsafe_allow_html=True)
                details = (f"{len(frame):,} rows, {len(cols)} columns, {stats['missing_pct']}% missing cells, "
                           f"{stats['duplicates']['duplicate_rows']:,} duplicate rows. "
                           f"From {dataset.filename}" + (f", worksheet {dataset.sheet}" if dataset.sheet else "")
                           + f", opened {dataset.loaded_at:%H:%M}.")
                st.caption(details)
            with actions:
                a1, a2, a3 = st.columns(3)
                with a1:
                    if dataset.id != active_id and st.button("Use", key=f"use-{dataset.id}", width="stretch",
                                                             help="Make this the active dataset"):
                        workspace.set_active(st.session_state, dataset.id)
                        st.rerun()
                with a2:
                    if st.button("Prepare", key=f"prep-{dataset.id}", width="stretch"):
                        workspace.set_active(st.session_state, dataset.id)
                        st.switch_page("pages/prepare.py")
                with a3:
                    with st.popover("Close", width="stretch"):
                        st.write(f"Close **{dataset.name}**? Its cleaning steps in this session are discarded. "
                                 "The original file on your computer is not affected.")
                        if st.button("Close dataset", key=f"rm-{dataset.id}", type="primary"):
                            workspace.remove_dataset(st.session_state, dataset.id)
                            st.session_state["datasets_flash"] = f"Closed {dataset.name}."
                            st.rerun()
