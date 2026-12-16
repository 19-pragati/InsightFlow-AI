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
    assert at.title[0].value == "InsightFlow AI"
    assert any("local mode" in w.value for w in at.warning)


@pytest.mark.parametrize("page", [p for p in PAGES if p != "pages/home.py"])
def test_every_page_renders_and_unbuilt_pages_say_so(page):
    at = run_app(page=page)
    assert not at.exception, page
    assert any("Not built yet" in m.value for m in at.markdown), page


def test_service_role_key_is_refused_in_the_ui():
    at = run_app({"supabase": {"url": "https://abcdefghijklmnopqrst.supabase.co",
                               "publishable_key": "sb_secret_notarealkey"}})
    assert not at.exception
    assert any("service-role" in e.value for e in at.error)


def test_configured_secrets_are_reported_as_untested():
    at = run_app({"supabase": {"url": "https://abcdefghijklmnopqrst.supabase.co",
                               "publishable_key": "sb_publishable_placeholder"}})
    assert not at.exception
    assert any("has not been tested" in s.value for s in at.success)


def test_invalid_app_override_falls_back_to_defaults_with_error():
    at = run_app({"app": {"max_rows": "lots"}})
    assert not at.exception
    assert any("Invalid [app] settings" in e.value for e in at.error)
