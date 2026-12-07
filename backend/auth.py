"""Firebase Auth gate for the API.

Firebase Hosting (the frontend origin) cannot sit behind IAP, so access control
lives here (DECISIONS R12 alternative): every request must carry a Firebase ID
token minted by Google sign-in whose verified email is in `AUTH_ALLOWED_EMAILS`.
`AUTH_ENABLED` is off by default, so local dev and `/health` stay open.
"""

from functools import lru_cache

from fastapi import Request
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from backend.config import get_settings


class AuthError(Exception):
    """A request failed the Firebase Auth gate; middleware turns this into a 401."""


@lru_cache(maxsize=1)
def _firebase_request() -> google_requests.Request:
    # Shares one transport (and its connection pool) across token checks.
    return google_requests.Request()


def _allowed_emails() -> frozenset[str]:
    # Recomputed per call: settings are lru-cached elsewhere and tests mutate env.
    raw = get_settings().auth_allowed_emails
    return frozenset(e.strip().lower() for e in raw.split(",") if e.strip())


def _verify(token: str) -> str:
    """Return the verified email for a Firebase ID token, or raise AuthError."""
    settings = get_settings()
    if not settings.firebase_project_id:
        raise AuthError("AUTH_ENABLED is set but FIREBASE_PROJECT_ID is empty")
    try:
        claims = id_token.verify_firebase_token(
            token,
            request=_firebase_request(),
            audience=settings.firebase_project_id,
        )
    except ValueError as exc:
        raise AuthError(f"invalid ID token: {exc}") from exc

    email = claims.get("email")
    if not email:
        raise AuthError("token has no email claim")

    allowed = _allowed_emails()
    if not allowed or email.lower() not in allowed:
        raise AuthError("email is not allowed")

    return email


def authorize(request: Request) -> str:
    """Enforce the Firebase Auth gate; returns the verified email.

    A no-op when `AUTH_ENABLED` is false so the gate never breaks local dev.
    Raises AuthError when a token is missing, invalid, or the email is not
    allowed; the caller turns that into a 401 response.
    """
    if not get_settings().auth_enabled:
        return ""
    header = request.headers.get("authorization") or ""
    if not header.startswith("Bearer "):
        raise AuthError("missing Bearer token")
    return _verify(header[len("Bearer "):].strip())
