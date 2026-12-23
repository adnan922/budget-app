"""Public interface for the platform module."""

from .clock import Clock, FixedClock, SystemClock, get_clock
from .config import Settings, get_settings, normalize_sqlalchemy_url, to_libpq_url
from .db import (
    Base,
    create_app_engine,
    get_db_session,
    get_engine,
    get_session_factory,
    reset_engine_cache,
    session_scope,
)
from .errors import (
    AppError,
    Conflict,
    Forbidden,
    NotFound,
    RateLimited,
    Unauthorized,
    ValidationFailed,
    register_error_handlers,
)
from .health import health_router
from .logging import RequestIdMiddleware, configure_logging, get_request_id
from .types import FieldCipher, UserContext

__all__ = [
    "AppError",
    "Base",
    "Clock",
    "Conflict",
    "FieldCipher",
    "FixedClock",
    "Forbidden",
    "NotFound",
    "RateLimited",
    "RequestIdMiddleware",
    "Settings",
    "SystemClock",
    "Unauthorized",
    "UserContext",
    "ValidationFailed",
    "configure_logging",
    "create_app_engine",
    "get_clock",
    "get_db_session",
    "get_engine",
    "get_request_id",
    "get_session_factory",
    "get_settings",
    "health_router",
    "normalize_sqlalchemy_url",
    "register_error_handlers",
    "reset_engine_cache",
    "session_scope",
    "to_libpq_url",
]
