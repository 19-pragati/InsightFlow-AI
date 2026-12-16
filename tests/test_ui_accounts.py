"""Signed-in UI flows with accounts enabled, using the in-memory Supabase stand-in."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

from insightflow import workspace
from tests.fake_supabase import FakeSupabase

ROOT = Path(__file__).resolve().parents[1]
SECRETS = {"supabase": {"url": "https://abcdefghijklmnopqrst.supabase.co", "publishable_key": "sb_publishable_testkey"}}


def start(fake: FakeSupabase) -> AppTest:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.secrets["supabase"] = SECRETS["supabase"]
    at.session_state["sb"] = fake  # the per-session client the app would otherwise create
    at.run()
    assert not at.exception, at.exception
    return at


def texts(at: AppTest) -> str:
    return "\n".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [s.value for s in at.success]
                     + [e.value for e in at.error])


def sign_up(at: AppTest, email="pragati@example.com", password="password123") -> None:
    at.switch_page("pages/sign_in.py")
    at.run()
    at.text_input(key="su-email").input(email)
    at.text_input(key="su-password").input(password)
    at.text_input(key="su-confirm").input(password)
    next(b for b in at.button if b.label == "Create account").click().run()
    assert not at.exception, at.exception


def test_signed_out_users_only_see_home_and_sign_in():
    at = start(FakeSupabase())
    labels = [b.label for b in at.button]
    assert "Sign in or create an account" in labels and "Try the sample data" not in labels
    at.switch_page("pages/sign_in.py")
    at.run()
    assert [t.label for t in at.tabs] == ["Sign in", "Create account", "Forgot password"]


def test_sign_up_opens_the_workspace_and_wrong_password_is_explained():
    fake = FakeSupabase()
    at = start(fake)
    sign_up(at)
    assert at.session_state["user"].email == "pragati@example.com"
    assert at.session_state["workspace"]["name"] == "My workspace"
    # (The sidebar "Signed in as" note is not exposed by AppTest with st.navigation; checked in a browser.)
    assert any(b.label == "Try the sample data" for b in at.button)  # home now offers the full app

    at.switch_page("pages/settings.py")
    at.run()
    next(b for b in at.button if b.label == "Sign out").click().run()
    assert at.session_state["user"] is None
    assert "sb" not in at.session_state  # sign-out discards the session's client and its tokens
    at.session_state["sb"] = fake          # the next sign-in would create a fresh client; reuse the fake

    at.switch_page("pages/sign_in.py")
    at.run()
    at.text_input(key="si-email").input("pragati@example.com")
    at.text_input(key="si-password").input("not-the-password")
    next(b for b in at.button if b.label == "Sign in").click().run()
    assert "The email or password is not correct." in texts(at)


def test_save_sample_to_workspace_reopen_and_delete_securely():
    fake = FakeSupabase()
    at = start(fake)
    sign_up(at)
    at.switch_page("pages/datasets.py")
    at.run()
    assert "Nothing saved yet" in texts(at)
    at.button(key="demo-survey").click().run()
    ds = workspace.active(at.session_state)
    at.button(key=f"save-{ds.id}").click().run()
    assert not at.exception, at.exception
    assert f"Saved {ds.name} to your workspace." in texts(at)
    assert len(fake.files) == 1 and len(fake.rows["datasets"]) == 1 and len(fake.rows["dataset_columns"]) == 9

    at.button(key=f"del-{ds.id}").click().run()
    assert not at.exception, at.exception
    assert fake.files == {} and fake.rows["datasets"] == [] and fake.rows["dataset_columns"] == []
    assert workspace.active(at.session_state) is None
    assert "and its stored file" in texts(at)


def test_cleaning_steps_sync_to_the_workspace():
    fake = FakeSupabase()
    at = start(fake)
    sign_up(at)
    at.switch_page("pages/datasets.py")
    at.run()
    at.button(key="demo-retail").click().run()
    ds = workspace.active(at.session_state)
    at.button(key=f"save-{ds.id}").click().run()
    at.switch_page("pages/prepare.py")
    at.run()
    at.button(key="sug-0").click().run()
    next(b for b in at.button if b.label == "Apply step").click().run()
    assert not at.exception, at.exception
    assert [r["operation"] for r in fake.rows["cleaning_steps"]] == ["drop_duplicates"]


def test_settings_are_saved_to_the_workspace():
    fake = FakeSupabase()
    at = start(fake)
    sign_up(at)
    at.switch_page("pages/settings.py")
    at.run()
    at.selectbox[0].set_value("USD")
    next(b for b in at.button if b.label == "Save settings").click().run()
    assert not at.exception, at.exception
    assert fake.rows["workspaces"][0]["settings"]["currency"] == "USD"
    assert at.session_state["display_currency"] == "USD"
    assert "Settings saved to your workspace." in texts(at)
