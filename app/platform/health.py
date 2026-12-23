"""Liveness and readiness probe endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db_session

health_router = APIRouter(tags=["platform"])


@health_router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe: returns 200 if the process is running (no DB call)."""
    return {"status": "ok"}


@health_router.get("/readyz")
def readyz(session: Session = Depends(get_db_session)) -> JSONResponse:
    """Readiness probe: verifies the database is awake and reachable."""
    try:
        session.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable"},
        )
    return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ready"})
