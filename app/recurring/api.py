"""Thin JSON API routes for the recurring module (wired by app/main.py)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.ledger import LedgerService, Transaction
from app.platform import Clock, UserContext, get_clock, get_db_session

from .schemas import CreateRuleRequest, RecurringRule, UpdateRuleRequest
from .service import RecurringService


def create_recurring_router(get_current_user: Callable[..., Any]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/recurring", tags=["recurring"])

    def _service(
        session: Session = Depends(get_db_session),
        clock: Clock = Depends(get_clock),
    ) -> RecurringService:
        # Recurring posts credits without note/payee, so no FieldCipher is required.
        return RecurringService(session, LedgerService(session, cipher=None, clock=clock), clock)

    @router.post("/rules", response_model=RecurringRule, status_code=status.HTTP_201_CREATED)
    def create_rule(
        body: CreateRuleRequest,
        user: UserContext = Depends(get_current_user),
        svc: RecurringService = Depends(_service),
    ) -> RecurringRule:
        return svc.create_rule(
            user_id=user.user_id,
            account_id=body.account_id,
            label=body.label,
            amount_paise=body.amount_paise,
            day_of_month=body.day_of_month,
            start_date=body.start_date,
            end_date=body.end_date,
            category_id=body.category_id,
        )

    @router.get("/rules", response_model=list[RecurringRule])
    def list_rules(
        active_only: bool = False,
        user: UserContext = Depends(get_current_user),
        svc: RecurringService = Depends(_service),
    ) -> list[RecurringRule]:
        return svc.list_rules(user.user_id, active_only=active_only)

    @router.patch("/rules/{rule_id}", response_model=RecurringRule)
    def update_rule(
        rule_id: UUID,
        body: UpdateRuleRequest,
        user: UserContext = Depends(get_current_user),
        svc: RecurringService = Depends(_service),
    ) -> RecurringRule:
        return svc.update_rule(
            user.user_id,
            rule_id,
            account_id=body.account_id,
            label=body.label,
            amount_paise=body.amount_paise,
            day_of_month=body.day_of_month,
            end_date=body.end_date,
            clear_end_date=body.clear_end_date,
            category_id=body.category_id,
            clear_category=body.clear_category,
        )

    @router.post("/rules/{rule_id}/deactivate", response_model=RecurringRule)
    def deactivate_rule(
        rule_id: UUID,
        user: UserContext = Depends(get_current_user),
        svc: RecurringService = Depends(_service),
    ) -> RecurringRule:
        return svc.deactivate_rule(user.user_id, rule_id)

    @router.post("/catch-up", response_model=list[Transaction])
    def catch_up(
        user: UserContext = Depends(get_current_user),
        svc: RecurringService = Depends(_service),
    ) -> list[Transaction]:
        return svc.catch_up(user.user_id)

    return router
