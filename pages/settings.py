"""Settings: workspace name, display preferences and account."""

import streamlit as st

from insightflow.config import CURRENCIES, DATE_FORMATS
from insightflow.services import auth
from insightflow.services.repository import RepositoryError
from insightflow.ui import account, state
from insightflow.ui.theme import page_header

CURRENCY_LABELS = {"INR": "Indian rupee (₹)", "USD": "US dollar ($)", "EUR": "Euro (€)", "GBP": "Pound sterling (£)",
                   "AED": "UAE dirham (AED)", "SGD": "Singapore dollar (S$)", "JPY": "Japanese yen (¥)"}
REFERENCE_LABELS = {"latest_in_data": "Latest date in the dataset", "today": "Today's date"}

page_header("Settings", "Display preferences apply to every page. They change how values look, never the values.")
config = st.session_state[state.APP_CONFIG]
ws = account.current_workspace() or {}
saved = ws.get("settings") or {}

if flash := st.session_state.pop("settings_flash", None):
    st.success(flash, icon=":material/check_circle:")

left, right = st.columns([3, 2], gap="large")
with left, st.container(border=True, key="card-preferences"):
    st.subheader("Workspace")
    with st.form("settings-form", border=False):
        name = st.text_input("Workspace name", value=st.session_state.get("workspace_name") or ws.get("name") or "My workspace",
                             max_chars=100)
        currency_default = st.session_state.get("display_currency") or saved.get("currency") or config.default_currency
        currency = st.selectbox("Display currency", CURRENCIES, index=CURRENCIES.index(currency_default)
                                if currency_default in CURRENCIES else 0, format_func=CURRENCY_LABELS.get,
                                help="Used to format amounts. Amounts are never converted between currencies.")
        date_default = st.session_state.get("display_date_format") or saved.get("date_format") or config.default_date_format
        date_format = st.selectbox("Date format", DATE_FORMATS, index=DATE_FORMATS.index(date_default)
                                   if date_default in DATE_FORMATS else 0,
                                   help="How dates are shown, and the order assumed for ambiguous dates in new uploads.")
        ref_default = st.session_state.get("default_reference_mode") or saved.get("reference_mode") or config.default_reference_mode
        reference = st.radio("Relative periods such as 'Last month' are measured from", list(REFERENCE_LABELS),
                             index=list(REFERENCE_LABELS).index(ref_default) if ref_default in REFERENCE_LABELS else 0,
                             format_func=REFERENCE_LABELS.get)
        if st.form_submit_button("Save settings", type="primary"):
            try:
                account.save_settings(name, {"currency": currency, "date_format": date_format,
                                             "reference_mode": reference})
                where = "to your workspace" if account.signed_in() else "for this browser session"
                st.session_state["settings_flash"] = f"Settings saved {where}."
                st.rerun()
            except RepositoryError as exc:
                st.error(str(exc))
    if not account.signed_in():
        st.caption("Local mode: settings last for this browser session." if not account.enabled()
                   else "Sign in to keep these settings in your workspace.")

with right:
    with st.container(border=True, key="card-account"):
        st.subheader("Account")
        if account.signed_in():
            st.markdown(f"Signed in as **{account.user().email}**")
            if st.button("Sign out", icon=":material/logout:", width="stretch"):
                account.sign_out()
                st.rerun()
        elif account.enabled():
            st.write("You are not signed in.")
        else:
            st.write("Accounts are not configured in this copy of the app (local mode).")
    if account.signed_in():
        with st.container(border=True, key="card-password"):
            st.subheader("Change password")
            with st.form("password-form", border=False):
                new = st.text_input("New password", type="password", autocomplete="new-password")
                again = st.text_input("Confirm new password", type="password", autocomplete="new-password")
                if st.form_submit_button("Change password"):
                    if new != again:
                        st.error("The two passwords do not match.")
                    else:
                        try:
                            auth.change_password(account.client(), new)
                            st.success("Password changed.")
                        except auth.AuthError as exc:
                            st.error(str(exc))
