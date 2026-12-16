"""Supabase connection settings and the per-session client.

The app only ever uses the project URL and the PUBLISHABLE (anon) key, together with the
signed-in user's session, so Row Level Security applies to every request. Secret or
service-role keys are refused here because they bypass RLS.

The client is stored in the caller's per-session state, never in ``st.cache_resource``,
which would share one authenticated client between all visitors.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from typing import Any

_URL_PATTERN = re.compile(r"^https://[a-z0-9]{20}\.supabase\.co/?$")
SESSION_KEY = "sb"


class SupabaseConfigError(ValueError):
    """Raised when Supabase secrets are present but unsafe or malformed."""


@dataclass(frozen=True)
class SupabaseSettings:
    url: str
    publishable_key: str

    @property
    def project_ref(self) -> str:
        return self.url.removeprefix("https://").split(".", 1)[0]


def _jwt_role(key: str) -> str | None:
    """Return the ``role`` claim of a legacy JWT-style key, or None if it is not a JWT."""
    parts = key.split(".")
    if len(parts) != 3:
        return None
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (ValueError, json.JSONDecodeError):
        return None
    role = claims.get("role") if isinstance(claims, dict) else None
    return role if isinstance(role, str) else None


def read_supabase_settings(secrets: Mapping[str, Any]) -> SupabaseSettings | None:
    """Read and validate the ``[supabase]`` table of Streamlit secrets.

    Returns None when the table is absent (the app then runs in local demo mode).
    Raises SupabaseConfigError when it is present but incomplete or unsafe.
    """
    section = secrets.get("supabase") if secrets else None
    if not section:
        return None

    url = str(section.get("url", "")).strip()
    key = str(section.get("publishable_key", "")).strip()
    if not url or not key:
        raise SupabaseConfigError("[supabase] needs both 'url' and 'publishable_key'")
    if not _URL_PATTERN.match(url):
        raise SupabaseConfigError("[supabase].url must look like https://<project-ref>.supabase.co")
    if key.startswith("sb_secret_") or _jwt_role(key) == "service_role":
        raise SupabaseConfigError(
            "A secret/service-role key was supplied. Use the publishable (anon) key: "
            "the app depends on Row Level Security, which secret keys bypass."
        )
    if "YOUR-" in key or "YOUR-" in url:
        raise SupabaseConfigError("[supabase] still contains the example placeholder values")
    return SupabaseSettings(url=url.rstrip("/"), publishable_key=key)


def get_session_client(state: MutableMapping[str, Any], settings: SupabaseSettings) -> Any:
    """Return this session's Supabase client, creating it on first use.

    ``state`` is ``st.session_state`` in the app (a plain dict in tests).
    Live behaviour is verified in milestone 5, when auth and RLS are tested against
    the real project.
    """
    client = state.get(SESSION_KEY)
    if client is None:
        from supabase import create_client  # imported lazily: only needed once configured

        client = create_client(settings.url, settings.publishable_key)
        state[SESSION_KEY] = client
    return client
