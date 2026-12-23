"""Public interface for the auth module."""

from .api import auth_router
from .dependencies import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    ensure_csrf_cookie,
    get_client_ip,
    get_current_user,
    get_field_cipher,
    get_optional_session,
    get_optional_user,
    rotate_csrf_cookie,
    set_session_cookie,
    verify_csrf_token,
)
from .middleware import CsrfMiddleware, SecurityHeadersMiddleware
from .schemas import AuthenticatedSession, CreatedUser
from .service import AuthService

__all__ = [
    "CSRF_COOKIE_NAME",
    "SESSION_COOKIE_NAME",
    "AuthService",
    "AuthenticatedSession",
    "CreatedUser",
    "CsrfMiddleware",
    "SecurityHeadersMiddleware",
    "auth_router",
    "clear_session_cookie",
    "ensure_csrf_cookie",
    "get_client_ip",
    "get_current_user",
    "get_field_cipher",
    "get_optional_session",
    "get_optional_user",
    "rotate_csrf_cookie",
    "set_session_cookie",
    "verify_csrf_token",
]
