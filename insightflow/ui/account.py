"""Account state for the Streamlit app: who is signed in, their workspace and its settings.

Accounts are enabled only when Supabase secrets are configured. Without them the app runs in
local mode: everything works for the browser session and nothing is saved.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from insightflow import workspace
from insightflow.config import CURRENCIES, DATE_FORMATS, REFERENCE_MODES
from insightflow.services import auth, persistence, repository
from insightflow.services.supabase_client import get_session_client
from insightflow.ui import state


def enabled() -> bool:
    return st.session_state.get("supabase_settings") is not None


def client() -> Any:
    return get_session_client(st.session_state, st.session_state["supabase_settings"])


def user() -> auth.SignedInUser | None:
    return st.session_state.get(state.USER)


def signed_in() -> bool:
    return user() is not None


def current_workspace() -> dict[str, Any] | None:
    return st.session_state.get(state.WORKSPACE)


def apply_settings(settings: dict[str, Any], name: str | None = None) -> None:
    """Copy workspace settings into the session keys the pages read."""
    config = st.session_state[state.APP_CONFIG]
    currency = settings.get("currency", config.default_currency)
    date_format = settings.get("date_format", config.default_date_format)
    reference = settings.get("reference_mode", config.default_reference_mode)
    st.session_state["display_currency"] = currency if currency in CURRENCIES else config.default_currency
    st.session_state["display_date_format"] = date_format if date_format in DATE_FORMATS else config.default_date_format
    st.session_state["default_reference_mode"] = reference if reference in REFERENCE_MODES else config.default_reference_mode
    if name is not None:
        st.session_state["workspace_name"] = name


def complete_sign_in(signed: auth.SignedInUser) -> None:
    """Load the user's workspace after a successful sign-in."""
    for key in (state.DATASETS, state.ACTIVE_DATASET):  # nothing from before sign-in carries over
        st.session_state.pop(key, None)
    st.session_state[state.USER] = signed
    ws = repository.get_workspace(client())
    st.session_state[state.WORKSPACE] = ws
    apply_settings(ws.get("settings") or {}, ws.get("name"))


def sign_out() -> None:
    if enabled() and state.SB_CLIENT in st.session_state:
        auth.sign_out(client())
    state.clear_user_data(st.session_state)


def save_settings(name: str, settings: dict[str, Any]) -> None:
    """Save to the workspace when signed in; otherwise keep for this session only."""
    if signed_in():
        ws = current_workspace()
        updated = repository.update_workspace(client(), ws["id"], name=name, settings=settings)
        st.session_state[state.WORKSPACE] = {**ws, **updated, "name": name, "settings": settings}
    apply_settings(settings, name)


# --- dataset persistence helpers (show errors, never lose session work) ---------------------

def can_save() -> bool:
    return enabled() and signed_in() and current_workspace() is not None


def save_dataset(dataset: workspace.SessionDataset) -> bool:
    if not can_save():
        return False
    try:
        persistence.save_dataset(client(), current_workspace()["id"], dataset)
        return True
    except persistence.PersistenceError as exc:
        st.error(str(exc), icon=":material/cloud_off:")
        return False


def sync_columns(dataset: workspace.SessionDataset) -> None:
    if can_save() and dataset.saved:
        try:
            persistence.sync_columns(client(), current_workspace()["id"], dataset)
        except persistence.PersistenceError as exc:
            st.session_state["sync_error"] = str(exc)


def sync_steps(dataset: workspace.SessionDataset) -> None:
    if can_save() and dataset.saved:
        try:
            persistence.sync_steps(client(), current_workspace()["id"], dataset)
        except persistence.PersistenceError as exc:
            st.session_state["sync_error"] = str(exc)


def show_sync_error() -> None:
    if message := st.session_state.pop("sync_error", None):
        st.warning(message, icon=":material/cloud_off:")
