"""Composition root: wires modules, middleware, routers, and static files together."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.auth import (
    CsrfMiddleware,
    SecurityHeadersMiddleware,
    auth_router,
    get_current_user,
    get_field_cipher,
)
from app.ledger import create_ledger_router
from app.platform import (
    RequestIdMiddleware,
    configure_logging,
    get_settings,
    health_router,
    register_error_handlers,
)
from app.recurring import create_recurring_router
from app.web import STATIC_DIR, web_router


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        docs_url=None if settings.is_production else "/api/docs",
        redoc_url=None,
    )

    # Middleware (last added runs outermost)
    app.add_middleware(CsrfMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestIdMiddleware)

    register_error_handlers(app)

    # Static assets
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # Routers
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(create_ledger_router(get_current_user, get_field_cipher))
    app.include_router(create_recurring_router(get_current_user))
    app.include_router(web_router)

    return app


app = create_app()
