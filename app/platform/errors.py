"""Application error hierarchy and FastAPI exception handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base error raised by domain modules and converted to HTTP responses."""

    def __init__(
        self,
        code: str,
        message: str,
        http_status: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details or {}


class NotFound(AppError):
    def __init__(self, message: str = "Resource not found.", code: str = "not_found") -> None:
        super().__init__(code=code, message=message, http_status=404)


class Conflict(AppError):
    def __init__(self, message: str = "Conflict with existing state.", code: str = "conflict") -> None:
        super().__init__(code=code, message=message, http_status=409)


class ValidationFailed(AppError):
    def __init__(
        self,
        message: str = "Validation failed.",
        code: str = "validation_failed",
    ) -> None:
        super().__init__(code=code, message=message, http_status=422)


class Unauthorized(AppError):
    def __init__(self, message: str = "Authentication required.", code: str = "unauthorized") -> None:
        super().__init__(code=code, message=message, http_status=401)


class Forbidden(AppError):
    def __init__(self, message: str = "Forbidden.", code: str = "forbidden") -> None:
        super().__init__(code=code, message=message, http_status=403)


class RateLimited(AppError):
    def __init__(
        self,
        message: str = "Too many attempts. Please try again later.",
        code: str = "rate_limited",
    ) -> None:
        super().__init__(code=code, message=message, http_status=429)


def register_error_handlers(app: FastAPI) -> None:
    """Register global handlers so raw exceptions never leak to callers."""

    @app.exception_handler(AppError)
    async def _handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_failed", "message": "Invalid request payload."}},
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(request: Request, _exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled exception while processing request",
            extra={"path": request.url.path, "method": request.method},
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "An unexpected error occurred.",
                }
            },
        )
