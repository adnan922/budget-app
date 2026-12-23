"""Structured JSON logging with request-ID correlation and sensitive-field scrubbing."""

from __future__ import annotations

import json
import logging
import re
import sys
import time
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

_request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

_FORBIDDEN_KEY_FRAGMENTS = (
    "amount",
    "note",
    "payee",
    "password",
    "passwd",
    "secret",
    "token",
    "key",
    "cookie",
    "authorization",
    "dek",
    "kek",
    "recovery",
)

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_STANDARD_LOG_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)


def get_request_id() -> str:
    """Return the current request ID from contextvars."""
    return _request_id_ctx.get()


def is_sensitive_key(key: str) -> bool:
    """Return True if a log field name could contain sensitive data."""
    lowered = key.lower()
    return any(fragment in lowered for fragment in _FORBIDDEN_KEY_FRAGMENTS)


def scrub_mapping(data: dict[str, Any]) -> dict[str, Any]:
    """Redact any key matching the sensitive-field denylist."""
    cleaned: dict[str, Any] = {}
    for k, v in data.items():
        if is_sensitive_key(k):
            cleaned[k] = "[REDACTED]"
        elif isinstance(v, dict):
            cleaned[k] = scrub_mapping(v)
        else:
            cleaned[k] = v
    return cleaned


class JsonFormatter(logging.Formatter):
    """Emit single-line JSON log records with scrubbed extras."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": get_request_id(),
            "message": record.getMessage(),
        }
        extras = {k: v for k, v in record.__dict__.items() if k not in _STANDARD_LOG_ATTRS and not k.startswith("_")}
        if extras:
            payload.update(scrub_mapping(extras))
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger for structured JSON output to stdout."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Attach a correlation ID to every request and log safe access metadata."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("X-Request-ID", "").strip()
        req_id = incoming if _SAFE_REQUEST_ID_RE.match(incoming) else uuid4().hex
        token = _request_id_ctx.set(req_id)
        start = time.monotonic()
        access_logger = logging.getLogger("app.access")
        try:
            response = await call_next(request)
            elapsed_ms = round((time.monotonic() - start) * 1000, 1)
            response.headers["X-Request-ID"] = req_id
            access_logger.info(
                "http_request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": elapsed_ms,
                },
            )
            return response
        finally:
            _request_id_ctx.reset(token)
