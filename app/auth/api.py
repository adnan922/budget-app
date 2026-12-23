"""Thin JSON API routes for the auth module."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.platform import Settings, Unauthorized, UserContext, get_db_session, get_settings

from .dependencies import (
    clear_session_cookie,
    get_client_ip,
    get_current_user,
    rotate_csrf_cookie,
    set_session_cookie,
)
from .schemas import AuthUserResponse, ChangePasswordRequest, LoginRequest
from .service import AuthService

auth_router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@auth_router.post("/login", response_model=AuthUserResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthUserResponse:
    auth = AuthService(session, settings)
    try:
        authed = auth.authenticate(body.username, body.password, get_client_ip(request))
    except Unauthorized:
        # Persist the recorded failed login attempt before get_db_session() rolls back.
        session.commit()
        raise
    set_session_cookie(response, authed.cookie_token, settings)
    rotate_csrf_cookie(response, settings)
    return AuthUserResponse(user_id=authed.user.user_id, username=authed.username)


@auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    user: UserContext = Depends(get_current_user),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> None:
    auth = AuthService(session, settings)
    auth.logout(user.user_id)
    clear_session_cookie(response, settings)


@auth_router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: ChangePasswordRequest,
    response: Response,
    user: UserContext = Depends(get_current_user),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> None:
    auth = AuthService(session, settings)
    updated = auth.change_password(user.user_id, body.current_password, body.new_password)
    set_session_cookie(response, updated.cookie_token, settings)
    rotate_csrf_cookie(response, settings)
