"""Runs the real Streamlit app headlessly with Streamlit's AppTest (no browser, no network)."""

import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
PAGES = re.findall(r'st\.Page\("([^"]+)"', (ROOT / "app.py").read_text())


def run_app(secrets=None, page=None):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30)
    for key, value in (secrets or {}).items():
        at.secrets[key] = value
    at.run()
    if page:
        at.switch_page(page)
        at.run()
    return at


def test_home_renders_in_local_mode():
    at = run_app()
    assert not at.exception
    assert any("Turn any spreadsheet into answers" in m.value for m in at.markdown)
    assert any("local mode" in w.value for w in at.warning)


UNBUILT = {"pages/ask_your_data.py", "pages/reports.py"}


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders(page):
    at = run_app(page=page)
    assert not at.exception, page


@pytest.mark.parametrize("page", sorted(UNBUILT))
def test_unbuilt_pages_say_so(page):
    at = run_app(page=page)
    assert any("Not built yet" in m.value for m in at.markdown), page


@pytest.mark.parametrize("page", sorted(set(PAGES) - UNBUILT - {"pages/home.py", "pages/datasets.py", "pages/sign_in.py"}))
def test_built_pages_are_not_marked_unbuilt(page):
    at = run_app(page=page)
    assert not any("Not built yet" in m.value for m in at.markdown), page


def test_service_role_key_is_refused_in_the_ui():
    at = run_app({"supabase": {"url": "https://abcdefghijklmnopqrst.supabase.co",
                               "publishable_key": "sb_secret_notarealkey"}})
    assert not at.exception
    assert any("service-role" in e.value for e in at.error)


def test_configured_secrets_enable_accounts_and_gate_the_data_pages():
    at = run_app({"supabase": {"url": "https://abcdefghijklmnopqrst.supabase.co",
                               "publishable_key": "sb_publishable_placeholder"}})
    assert not at.exception
    assert any("Accounts enabled with Supabase project" in s.value for s in at.success)
    assert any(b.label == "Sign in or create an account" for b in at.button)


def test_invalid_app_override_falls_back_to_defaults_with_error():
    at = run_app({"app": {"max_rows": "lots"}})
    assert not at.exception
    assert any("Invalid [app] settings" in e.value for e in at.error)
