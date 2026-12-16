"""Sign in, create an account, or reset a password. Each account gets one private workspace."""

import streamlit as st

from insightflow.services import auth
from insightflow.services.repository import RepositoryError
from insightflow.ui import account
from insightflow.ui.theme import empty_state, page_header

_, center, _ = st.columns([1, 2, 1])
with center:
    page_header("Welcome to InsightFlow AI", "Sign in to your private workspace, or create an account in a few seconds.")

    if not account.enabled():
        empty_state("Accounts are not configured",
                    "This copy of the app runs in local mode: everything works, but datasets stay in this browser "
                    "session. Add the [supabase] secrets to enable accounts and saved workspaces.")
        st.stop()

    if flash := st.session_state.pop("auth_flash", None):
        st.success(flash, icon=":material/check_circle:")

    sign_in_tab, sign_up_tab, reset_tab = st.tabs(["Sign in", "Create account", "Forgot password"])

    with sign_in_tab, st.container(border=True, key="card-sign-in"):
        with st.form("sign-in-form", border=False):
            email = st.text_input("Email", autocomplete="email", key="si-email")
            password = st.text_input("Password", type="password", autocomplete="current-password", key="si-password")
            submitted = st.form_submit_button("Sign in", type="primary", width="stretch")
        if submitted:
            try:
                with st.spinner("Signing in"):
                    account.complete_sign_in(auth.sign_in(account.client(), email, password))
                st.switch_page("pages/home.py")
            except (auth.AuthError, RepositoryError) as exc:
                st.error(str(exc))

    with sign_up_tab, st.container(border=True, key="card-sign-up"):
        with st.form("sign-up-form", border=False):
            new_email = st.text_input("Email", autocomplete="email", key="su-email")
            new_password = st.text_input("Password", type="password", autocomplete="new-password", key="su-password",
                                         help=f"At least {auth.MIN_PASSWORD} characters.")
            confirm = st.text_input("Confirm password", type="password", autocomplete="new-password", key="su-confirm")
            created = st.form_submit_button("Create account", type="primary", width="stretch")
        st.caption("Use only data you are allowed to share. Sample datasets are synthetic.")
        if created:
            if new_password != confirm:
                st.error("The two passwords do not match.")
            else:
                try:
                    with st.spinner("Creating your account"):
                        signed, has_session = auth.sign_up(account.client(), new_email, new_password)
                        if has_session:
                            account.complete_sign_in(signed)
                    if has_session:
                        st.switch_page("pages/home.py")
                    st.session_state["auth_flash"] = ("Account created. Check your email for a confirmation link, "
                                                      "then sign in.")
                    st.rerun()
                except (auth.AuthError, RepositoryError) as exc:
                    st.error(str(exc))

    with reset_tab, st.container(border=True, key="card-reset"):
        with st.form("reset-form", border=False):
            reset_email = st.text_input("Email", autocomplete="email", key="rp-email")
            sent = st.form_submit_button("Send reset link", width="stretch")
        st.caption("We send a link to set a new password. After resetting, sign in with the new password.")
        if sent:
            try:
                auth.send_password_reset(account.client(), reset_email)
                st.success("If an account exists for that email, a reset link is on its way.")
            except auth.AuthError as exc:
                st.error(str(exc))
