"""InsightFlow AI: Streamlit entry point.

Run locally with ``streamlit run app.py``. Sets page config and theme, loads configuration
and secrets safely, initialises per-session state and defines the navigation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from insightflow import workspace
from insightflow.config import ConfigError, load_config
from insightflow.services.supabase_client import SupabaseConfigError, read_supabase_settings
from insightflow.ui import state
from insightflow.ui.theme import apply_theme, sidebar_dataset

ROOT = Path(__file__).resolve().parent

st.set_page_config(
    page_title="InsightFlow AI",
    page_icon=str(ROOT / "assets" / "icon.svg"),
    layout="wide",
    initial_sidebar_state="auto",  # expanded on desktop, collapsed on phones
)


def _read_secrets() -> dict[str, Any]:
    """Return Streamlit secrets as a dict, or {} when no secrets file exists."""
    try:
        return st.secrets.to_dict()
    except Exception:  # no secrets.toml locally, or unreadable: run in local mode
        return {}


secrets = _read_secrets()
state.init_state(st.session_state)

try:
    st.session_state[state.APP_CONFIG] = load_config(secrets.get("app"))
    config_error = None
except ConfigError as exc:
    st.session_state[state.APP_CONFIG] = load_config()
    config_error = str(exc)

try:
    st.session_state["supabase_settings"] = read_supabase_settings(secrets)
    st.session_state["supabase_error"] = None
except SupabaseConfigError as exc:
    st.session_state["supabase_settings"] = None
    st.session_state["supabase_error"] = str(exc)

apply_theme()
st.logo(str(ROOT / "assets" / "logo.svg"), icon_image=str(ROOT / "assets" / "icon.svg"), size="large")

if config_error:
    st.error(f"Invalid [app] settings in secrets, defaults are used instead: {config_error}")

from insightflow.ui import account  # noqa: E402  (needs session config above)

home = st.Page("pages/home.py", title="Home", icon=":material/home:", default=True)
sign_in = st.Page("pages/sign_in.py", title="Sign in", icon=":material/login:")
settings_page = st.Page("pages/settings.py", title="Settings", icon=":material/settings:")
app_pages = {
    "Data": [
        st.Page("pages/datasets.py", title="Datasets", icon=":material/folder_open:"),
        st.Page("pages/prepare.py", title="Prepare", icon=":material/tune:"),
        st.Page("pages/explore.py", title="Explore", icon=":material/table_view:"),
    ],
    "Analyze": [
        st.Page("pages/dashboard.py", title="Dashboard", icon=":material/dashboard:"),
        st.Page("pages/analysis_builder.py", title="Analysis Builder", icon=":material/build:"),
        st.Page("pages/ask_your_data.py", title="Ask Your Data", icon=":material/chat:"),
    ],
    "Share": [
        st.Page("pages/reports.py", title="Reports", icon=":material/description:"),
    ],
}

if account.enabled() and not account.signed_in():
    # Accounts are configured: data pages need a signed-in user (private workspace + RLS).
    pages = {"": [home, sign_in]}
elif account.enabled():
    pages = {"": [home], **app_pages, "Account": [settings_page]}
else:
    # Local mode (no Supabase secrets): everything works for this browser session only.
    pages = {"": [home], **app_pages, "Account": [sign_in, settings_page]}

navigation = st.navigation(pages, position="sidebar")

active = workspace.active(st.session_state)
if active is not None:
    frame, cols = workspace.working(active)
    sidebar_dataset(active.name, f"{len(frame):,} rows, {len(cols)} columns")
elif not (account.enabled() and not account.signed_in()):
    sidebar_dataset(None, None)
if account.signed_in():
    with st.sidebar:
        st.caption(f"Signed in as {account.user().email}")

navigation.run()
