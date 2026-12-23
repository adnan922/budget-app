"""Private database access layer for the recurring module."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import RecurringRuleModel


class RecurringRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, rule: RecurringRuleModel) -> RecurringRuleModel:
        self._session.add(rule)
        self._session.flush()
        return rule

    def get(self, user_id: UUID, rule_id: UUID) -> RecurringRuleModel | None:
        stmt = select(RecurringRuleModel).where(
            RecurringRuleModel.user_id == user_id,
            RecurringRuleModel.id == rule_id,
        )
        return self._session.scalar(stmt)

    def list_rules(self, user_id: UUID, *, active_only: bool = False) -> list[RecurringRuleModel]:
        stmt = select(RecurringRuleModel).where(RecurringRuleModel.user_id == user_id)
        if active_only:
            stmt = stmt.where(RecurringRuleModel.active.is_(True))
        stmt = stmt.order_by(RecurringRuleModel.active.desc(), RecurringRuleModel.created_at.desc())
        return list(self._session.scalars(stmt).all())
