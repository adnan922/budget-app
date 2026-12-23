"""Private database access layer for the auth module."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from .models import LoginAttemptModel, UserModel


class AuthRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_user(self, user: UserModel) -> UserModel:
        self._session.add(user)
        self._session.flush()
        return user

    def get_by_id(self, user_id: UUID) -> UserModel | None:
        stmt = select(UserModel).where(UserModel.id == user_id)
        return self._session.scalar(stmt)

    def get_by_username(self, username: str) -> UserModel | None:
        stmt = select(UserModel).where(UserModel.username == username)
        return self._session.scalar(stmt)

    def record_login_attempt(self, attempt: LoginAttemptModel) -> None:
        self._session.add(attempt)
        self._session.flush()

    def count_recent_failures(self, username: str, ip: str, since: datetime) -> int:
        stmt = select(func.count(LoginAttemptModel.id)).where(
            LoginAttemptModel.at >= since,
            LoginAttemptModel.succeeded.is_(False),
            or_(
                LoginAttemptModel.username == username,
                LoginAttemptModel.ip == ip,
            ),
        )
        return int(self._session.scalar(stmt) or 0)

    def prune_old_attempts(self, before: datetime) -> int:
        stmt = delete(LoginAttemptModel).where(LoginAttemptModel.at < before)
        res = self._session.execute(stmt)
        return int(res.rowcount or 0)
