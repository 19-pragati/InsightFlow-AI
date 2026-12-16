"""Sign up, sign in, sign out, password reset and password change through Supabase Auth.

Every function takes the browser session's own Supabase client (see ``supabase_client``),
so a signed-in session's access token is used for all later database and storage calls and
Row Level Security applies. Errors are raised as :class:`AuthError` with a message written
for the end user; the underlying error is never shown raw.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8


class AuthError(ValueError):
    """Authentication failed; the message is safe to show to the user."""


@dataclass(frozen=True)
class SignedInUser:
    id: str
    email: str


def validate_credentials(email: str, password: str | None = None) -> str:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise AuthError("Enter a valid email address.")
    if password is not None and len(password) < MIN_PASSWORD:
        raise AuthError(f"Use a password of at least {MIN_PASSWORD} characters.")
    return email


def _friendly(exc: Exception, action: str) -> AuthError:
    text = str(exc).lower()
    if "invalid login credentials" in text or "invalid_credentials" in text:
        return AuthError("The email or password is not correct.")
    if "already registered" in text or "already been registered" in text or "user_already_exists" in text:
        return AuthError("An account with this email already exists. Sign in instead.")
    if "email not confirmed" in text:
        return AuthError("Confirm your email address first, using the link we sent you.")
    if "weak" in text and "password" in text:
        return AuthError("Choose a stronger password: at least 8 characters, mixing letters and numbers.")
    if "rate limit" in text or "too many" in text:
        return AuthError("Too many attempts. Wait a minute and try again.")
    if "network" in text or "connect" in text or "timeout" in text:
        return AuthError("Could not reach the sign-in service. Check your connection and try again.")
    return AuthError(f"Could not {action}. Please try again.")


def _user_from(response: Any) -> SignedInUser | None:
    user = getattr(response, "user", None)
    if user is None:
        return None
    return SignedInUser(id=str(user.id), email=str(getattr(user, "email", "") or ""))


def sign_up(client: Any, email: str, password: str) -> tuple[SignedInUser | None, bool]:
    """Create an account. Returns (user, signed_in). ``signed_in`` is False when Supabase
    requires email confirmation first (no session is returned in that case)."""
    email = validate_credentials(email, password)
    try:
        response = client.auth.sign_up({"email": email, "password": password})
    except Exception as exc:  # noqa: BLE001 - converted to a user-facing message
        raise _friendly(exc, "create the account") from exc
    user = _user_from(response)
    if user is None:
        raise AuthError("Could not create the account. Please try again.")
    # Supabase returns a user without identities when the email is already registered.
    identities = getattr(getattr(response, "user", None), "identities", None)
    if identities == []:
        raise AuthError("An account with this email already exists. Sign in instead.")
    return user, getattr(response, "session", None) is not None


def sign_in(client: Any, email: str, password: str) -> SignedInUser:
    email = validate_credentials(email)
    if not password:
        raise AuthError("Enter your password.")
    try:
        response = client.auth.sign_in_with_password({"email": email, "password": password})
    except Exception as exc:  # noqa: BLE001
        raise _friendly(exc, "sign in") from exc
    user = _user_from(response)
    if user is None or getattr(response, "session", None) is None:
        raise AuthError("Could not sign in. Please try again.")
    return user


def sign_out(client: Any) -> None:
    try:
        client.auth.sign_out()
    except Exception:  # noqa: BLE001 - local session state is cleared by the caller anyway
        pass


def send_password_reset(client: Any, email: str, redirect_to: str | None = None) -> None:
    email = validate_credentials(email)
    try:
        options = {"redirect_to": redirect_to} if redirect_to else None
        client.auth.reset_password_for_email(email, options)
    except Exception as exc:  # noqa: BLE001
        raise _friendly(exc, "send the reset email") from exc


def change_password(client: Any, new_password: str) -> None:
    if len(new_password or "") < MIN_PASSWORD:
        raise AuthError(f"Use a password of at least {MIN_PASSWORD} characters.")
    try:
        client.auth.update_user({"password": new_password})
    except Exception as exc:  # noqa: BLE001
        raise _friendly(exc, "change the password") from exc
