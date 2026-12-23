"""FastAPI dependencies and cookie/CSRF helpers for the auth module."""

from __future__ import annotations

import hmac
import secrets

from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session

from app.platform import (
    FieldCipher,
    Forbidden,
    Settings,
    Unauthorized,
    UserContext,
    get_db_session,
    get_settings,
)

from .schemas import AuthenticatedSession
from .service import AuthService

SESSION_COOKIE_NAME = "budget_session"
CSRF_COOKIE_NAME = "budget_csrf"
_UNSET = object()


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=bool(settings.cookie_secure),
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=bool(settings.cookie_secure),
        samesite="lax",
        path="/",
    )


def rotate_csrf_cookie(response: Response, settings: Settings) -> str:
    """Issue a fresh CSRF cookie (call on login and password change)."""
    token = secrets.token_urlsafe(32)
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=token,
        max_age=settings.session_ttl_seconds,
        httponly=False,
        secure=bool(settings.cookie_secure),
        samesite="lax",
        path="/",
    )
    return token


def ensure_csrf_cookie(request: Request, response: Response, settings: Settings) -> str:
    existing = request.cookies.get(CSRF_COOKIE_NAME)
    if existing and len(existing) >= 32:
        return existing
    return rotate_csrf_cookie(response, settings)


def verify_csrf_token(request: Request, submitted_token: str | None) -> None:
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    if not cookie_token or not submitted_token or not hmac.compare_digest(cookie_token, submitted_token):
        raise Forbidden("Invalid or missing CSRF token.", code="csrf_failed")


def extract_client_ip(forwarded_for: str | None, client_host: str | None) -> str:
    """Extract client IP safely behind a single trusted reverse proxy (e.g. Render).

    Uses the rightmost non-empty X-Forwarded-For entry (appended by the proxy)
    instead of the leftmost (which clients can spoof).
    """
    if forwarded_for:
        parts = [p.strip() for p in forwarded_for.split(",") if p.strip()]
        if parts:
            return parts[-1][:64]
    if client_host:
        return client_host[:64]
    return "unknown"


def get_client_ip(request: Request) -> str:
    host = request.client.host if request.client else None
    return extract_client_ip(request.headers.get("X-Forwarded-For"), host)


def get_optional_session(
    request: Request,
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedSession | None:
    cached = getattr(request.state, "_auth_session", _UNSET)
    if cached is not _UNSET:
        return cached  # type: ignore[return-value]
    token = request.cookies.get(SESSION_COOKIE_NAME)
    auth = AuthService(session, settings)
    resolved = auth.resolve_session(token)
    request.state._auth_session = resolved
    return resolved


def get_optional_user(
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
) -> UserContext | None:
    return auth_session.user if auth_session is not None else None


def get_current_user(
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
) -> UserContext:
    if auth_session is None:
        raise Unauthorized("Authentication required.")
    return auth_session.user


def get_field_cipher(
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
) -> FieldCipher:
    if auth_session is None:
        raise Unauthorized("Authentication required.")
    from .crypto import AesGcmFieldCipher

    return AesGcmFieldCipher(auth_session.dek)
