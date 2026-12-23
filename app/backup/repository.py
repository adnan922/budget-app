"""Private database access layer for backup run records."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import BackupRunModel


class BackupRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, run: BackupRunModel) -> BackupRunModel:
        self._session.add(run)
        self._session.flush()
        return run

    def get_latest(self) -> BackupRunModel | None:
        stmt = select(BackupRunModel).order_by(BackupRunModel.started_at.desc()).limit(1)
        return self._session.scalar(stmt)
