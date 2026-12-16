"""Home: what InsightFlow AI is, the current build status and the active configuration."""

import streamlit as st

from insightflow import __version__
from insightflow.ui import state
from insightflow.ui.components import page_header

config = st.session_state[state.APP_CONFIG]
settings = st.session_state.get("supabase_settings")
supabase_error = st.session_state.get("supabase_error")

page_header(
    "InsightFlow AI",
    "Upload a CSV or Excel file, understand your data and answer business questions "
    "without code, SQL or statistics.",
)

st.info(
    "This is the project skeleton (version " + __version__ + "). Analytics features are "
    "being built in milestones; pages marked *Not built yet* do not work yet.",
    icon=":material/construction:",
)

left, right = st.columns(2)

with left, st.container(border=True):
    st.subheader("Build status")
    st.table(
        {
            "Milestone": [
                "0 Project skeleton", "1 Synthetic demo data", "2 Engine: ingest, profile, clean",
                "3 Engine: queries and charts", "4 First end-to-end app",
                "5 Accounts and saving (Supabase)", "6 Insights and Ask Your Data",
                "7 Retail and HR templates", "8 Reports", "9 Hardening and launch",
            ],
            "Status": ["Done", "Done", "Done"] + ["Not started"] * 7,
        }
    )

with right, st.container(border=True):
    st.subheader("Configuration")
    st.markdown(
        f"- Upload limits: **{config.max_upload_mb} MB**, **{config.max_rows:,} rows**, "
        f"**{config.max_columns} columns** (CSV and XLSX)\n"
        f"- Default currency: **{config.default_currency}**\n"
        f"- Default date format: **{config.default_date_format}**\n"
        f"- Relative dates measured from: **"
        f"{'latest date in the dataset' if config.default_reference_mode == 'latest_in_data' else 'today'}**"
    )
    st.markdown("**Supabase**")
    if supabase_error:
        st.error(supabase_error)
    elif settings is None:
        st.warning("Not configured: running in local mode. Add [supabase] secrets to enable accounts.")
    else:
        st.success(
            f"Secrets found for project `{settings.project_ref}`. "
            "The connection has not been tested yet (milestone 5)."
        )
