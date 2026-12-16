import base64
import json

import pytest

from insightflow.services.supabase_client import (
    SupabaseConfigError,
    get_session_client,
    read_supabase_settings,
)

URL = "https://abcdefghijklmnopqrst.supabase.co"


def fake_jwt(role: str) -> str:
    def enc(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    return f"{enc({'alg': 'HS256'})}.{enc({'role': role, 'iss': 'supabase'})}.signature"


def test_missing_section_means_local_mode():
    assert read_supabase_settings({}) is None
    assert read_supabase_settings({"app": {}}) is None


def test_valid_publishable_key_is_accepted():
    settings = read_supabase_settings({"supabase": {"url": URL + "/", "publishable_key": "sb_publishable_test"}})
    assert settings.url == URL
    assert settings.project_ref == "abcdefghijklmnopqrst"


def test_legacy_anon_jwt_is_accepted():
    assert read_supabase_settings({"supabase": {"url": URL, "publishable_key": fake_jwt("anon")}})


@pytest.mark.parametrize(
    "section",
    [
        {"url": URL},
        {"publishable_key": "sb_publishable_test"},
        {"url": "http://abcdefghijklmnopqrst.supabase.co", "publishable_key": "k"},
        {"url": "https://evil.example.com", "publishable_key": "k"},
        {"url": URL, "publishable_key": "sb_secret_abc"},
        {"url": URL, "publishable_key": fake_jwt("service_role")},
        {"url": "https://YOUR-PROJECT-REF.supabase.co", "publishable_key": "YOUR-PUBLISHABLE-KEY"},
    ],
)
def test_unsafe_or_incomplete_settings_are_rejected(section):
    with pytest.raises(SupabaseConfigError):
        read_supabase_settings({"supabase": section})


def test_existing_session_client_is_reused_without_network():
    sentinel = object()
    state = {"sb": sentinel}
    settings = read_supabase_settings({"supabase": {"url": URL, "publishable_key": "sb_publishable_test"}})
    assert get_session_client(state, settings) is sentinel
