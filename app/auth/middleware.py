"""Security headers and CSRF protection middleware."""

from __future__ import annotations

import hmac
from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.platform import get_settings

from .dependencies import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_CSP = (
    "default-src 'self'; "
    "script-src 'self' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "manifest-src 'self'; "
    "worker-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach defensive HTTP security headers to every response."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        settings = get_settings()
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Content-Security-Policy", _CSP)
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if settings.is_production:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response


class CsrfMiddleware(BaseHTTPMiddleware):
    """Verify Origin/Referer and X-CSRF-Token on unsafe requests without consuming request body.

    HTML form routes additionally verify the `csrf_token` form field via `verify_csrf_token`.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method not in _UNSAFE_METHODS:
            return await call_next(request)

        settings = get_settings()
        origin = request.headers.get("Origin")
        if origin:
            req_origin = f"{request.url.scheme}://{request.url.netloc}".rstrip("/")
            allowed = {req_origin} | settings.parsed_allowed_origins
            parsed = urlparse(origin)
            origin_host = parsed.netloc
            req_host = request.headers.get("Host", request.url.netloc)
            if origin.rstrip("/") not in allowed and origin_host != req_host:
                return JSONResponse(
                    status_code=403,
                    content={"error": {"code": "csrf_origin", "message": "Origin not allowed."}},
                )

        # For cookie-authenticated JSON/API requests (except login), always require X-CSRF-Token.
        if request.url.path.startswith("/api/v1/") and request.url.path != "/api/v1/auth/login":
            has_session = SESSION_COOKIE_NAME in request.cookies
            cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
            if has_session or cookie_token:
                header_token = request.headers.get("X-CSRF-Token", "")
                if not cookie_token or not hmac.compare_digest(cookie_token, header_token):
                    return JSONResponse(
                        status_code=403,
                        content={
                            "error": {
                                "code": "csrf_failed",
                                "message": "Invalid or missing X-CSRF-Token header.",
                            }
                        },
                    )

        return await call_next(request)
