"""Session-state keys and defaults.

All user-specific data lives in ``st.session_state`` (one per browser session). Nothing
user-specific is placed in ``st.cache_data`` or ``st.cache_resource``, which are shared
by every visitor of the app.
"""

from __future__ import annotations

from collections.abc import MutableMapping
from typing import Any

SB_CLIENT = "sb"
USER = "user"
WORKSPACE = "workspace"
ACTIVE_DATASET = "active_dataset"
FRAMES = "frames"
CLEAN_PREVIEW = "clean_preview"
BUILDER_SPEC = "builder_spec"
QA_HISTORY = "qa_history"
APP_CONFIG = "app_config"

QA_HISTORY_LIMIT = 10

_DEFAULTS: dict[str, Any] = {
    USER: None,
    WORKSPACE: None,
    ACTIVE_DATASET: None,
    FRAMES: {},
    CLEAN_PREVIEW: None,
    BUILDER_SPEC: None,
    QA_HISTORY: [],
}


def init_state(state: MutableMapping[str, Any]) -> None:
    """Set any missing keys to fresh defaults (new containers per session)."""
    for key, default in _DEFAULTS.items():
        if key not in state:
            state[key] = default.copy() if isinstance(default, (dict, list)) else default


DATASETS = "datasets"
DISPLAY_KEYS = ("display_currency", "display_date_format", "default_reference_mode", "workspace_name")


def clear_user_data(state: MutableMapping[str, Any]) -> None:
    """Forget everything tied to the signed-in user (used on sign-out and session expiry)."""
    for key in (SB_CLIENT, DATASETS, *DISPLAY_KEYS, *_DEFAULTS):
        state.pop(key, None)
    init_state(state)


def push_question(state: MutableMapping[str, Any], entry: Any) -> None:
    """Keep the most recent questions of this session, newest last."""
    if QA_HISTORY not in state:
        state[QA_HISTORY] = []
    history = state[QA_HISTORY]
    history.append(entry)
    del history[:-QA_HISTORY_LIMIT]
