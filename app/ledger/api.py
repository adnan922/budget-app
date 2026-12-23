"""Thin JSON API routes for the ledger module (wired by app/main.py)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session

from app.platform import FieldCipher, UserContext, ValidationFailed, get_db_session

from .schemas import (
    Account,
    Category,
    CategoryKind,
    CreateAccountRequest,
    CreateCategoryRequest,
    Direction,
    GroupBy,
    Page,
    RecordEntryRequest,
    RecordTransferRequest,
    RenameRequest,
    SummaryRow,
    Transaction,
    TransactionFilters,
    TransactionSource,
)
from .service import LedgerService


def _require_idempotency_header(
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> str:
    if not idempotency_key or not idempotency_key.strip():
        raise ValidationFailed("Missing Idempotency-Key header.")
    return idempotency_key.strip()


def create_ledger_router(
    get_current_user: Callable[..., Any],
    get_field_cipher: Callable[..., Any],
) -> APIRouter:
    """Build the ledger router with injected auth dependencies (preserves module boundary)."""
    router = APIRouter(prefix="/api/v1/ledger", tags=["ledger"])

    def _service(
        session: Session = Depends(get_db_session),
        cipher: FieldCipher = Depends(get_field_cipher),
    ) -> LedgerService:
        return LedgerService(session, cipher)

    @router.post("/accounts", response_model=Account, status_code=status.HTTP_201_CREATED)
    def create_account(
        body: CreateAccountRequest,
        user: UserContext = Depends(get_current_user),
        idem: str = Depends(_require_idempotency_header),
        svc: LedgerService = Depends(_service),
    ) -> Account:
        return svc.create_account(
            user.user_id,
            body.name,
            body.type,
            idem,
            opening_balance_paise=body.opening_balance_paise,
            opened_on=body.opened_on,
        )

    @router.get("/accounts", response_model=list[Account])
    def list_accounts(
        include_archived: bool = False,
        user: UserContext = Depends(get_current_user),
        svc: LedgerService = Depends(_service),
    ) -> list[Account]:
        return svc.list_accounts(user.user_id, include_archived=include_archived)

    @router.patch("/accounts/{account_id}", response_model=Account)
    def rename_account(
        account_id: UUID,
        body: RenameRequest,
        user: UserContext = Depends(get_current_user),
        svc: LedgerService = Depends(_service),
    ) -> Account:
        return svc.rename_account(user.user_id, account_id, body.name)

    @router.post("/accounts/{account_id}/archive", response_model=Account)
    def archive_account(
        account_id: UUID,
        user: UserContext = Depends(get_current_user),
        svc: LedgerService = Depends(_service),
    ) -> Account:
        return svc.archive_account(user.user_id, account_id)

    @router.post("/categories", response_model=Category, status_code=status.HTTP_201_CREATED)
    def create_category(
        body: CreateCategoryRequest,
        user: UserContext = Depends(get_current_user),
        svc: LedgerService = Depends(_service),
    ) -> Category:
        return svc.create_category(user.user_id, body.name, body.kind)

    @router.get("/categories", response_model=list[Category])
    def list_categories(
        kind: CategoryKind | None = None,
        user: UserContext = Depends(get_current_user),
        svc: LedgerService = Depends(_service),
    ) -> list[Category]:
        return svc.list_categories(user.user_id, kind=kind)

    @router.patch("/categories/{category_id}", response_model=Category)
    def rename_category(
        category_id: UUID,
        body: RenameRequest,
        user: UserContext = Depends(get_current_user),
        svc: LedgerService = Depends(_service),
    ) -> Category:
        return svc.rename_category(user.user_id, category_id, body.name)

    @router.post("/expenses", response_model=Transaction, status_code=status.HTTP_201_CREATED)
    def record_expense(
        body: RecordEntryRequest,
        user: UserContext = Depends(get_current_user),
        idem: str = Depends(_require_idempotency_header),
        svc: LedgerService = Depends(_service),
    ) -> Transaction:
        return svc.record_expense(
            user.user_id,
            body.account_id,
            body.amount_paise,
            body.occurred_on,
            idem,
            category_id=body.category_id,
            note=body.note,
            payee=body.payee,
        )

    @router.post("/credits", response_model=Transaction, status_code=status.HTTP_201_CREATED)
    def record_credit(
        body: RecordEntryRequest,
        user: UserContext = Depends(get_current_user),
        idem: str = Depends(_require_idempotency_header),
        svc: LedgerService = Depends(_service),
    ) -> Transaction:
        return svc.record_credit(
            user.user_id,
            body.account_id,
            body.amount_paise,
            body.occurred_on,
            idem,
            source="manual",
            category_id=body.category_id,
            note=body.note,
            payee=body.payee,
        )

    @router.post(
        "/transfers",
        response_model=list[Transaction],
        status_code=status.HTTP_201_CREATED,
    )
    def record_transfer(
        body: RecordTransferRequest,
        user: UserContext = Depends(get_current_user),
        idem: str = Depends(_require_idempotency_header),
        svc: LedgerService = Depends(_service),
    ) -> list[Transaction]:
        out_tx, in_tx = svc.record_transfer(
            user.user_id,
            body.from_account_id,
            body.to_account_id,
            body.amount_paise,
            body.occurred_on,
            idem,
            note=body.note,
        )
        return [out_tx, in_tx]

    @router.post(
        "/transactions/{transaction_id}/reverse",
        response_model=Transaction,
        status_code=status.HTTP_201_CREATED,
    )
    def reverse_transaction(
        transaction_id: UUID,
        user: UserContext = Depends(get_current_user),
        idem: str = Depends(_require_idempotency_header),
        svc: LedgerService = Depends(_service),
    ) -> Transaction:
        return svc.reverse(user.user_id, transaction_id, idem)

    @router.get("/transactions", response_model=Page[Transaction])
    def list_transactions(
        account_id: UUID | None = None,
        category_id: UUID | None = None,
        direction: Direction | None = None,
        source: TransactionSource | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        cursor: str | None = None,
        limit: int = Query(default=25, ge=1, le=100),
        user: UserContext = Depends(get_current_user),
        svc: LedgerService = Depends(_service),
    ) -> Page[Transaction]:
        filters = TransactionFilters(
            account_id=account_id,
            category_id=category_id,
            direction=direction,
            source=source,
            start_date=start_date,
            end_date=end_date,
        )
        return svc.list_transactions(user.user_id, filters, cursor, limit)

    @router.get("/balance")
    def get_balance(
        account_id: UUID | None = None,
        as_of: date | None = None,
        user: UserContext = Depends(get_current_user),
        svc: LedgerService = Depends(_service),
    ) -> dict[str, int]:
        return {"balance_paise": svc.get_balance(user.user_id, account_id=account_id, as_of=as_of)}

    @router.get("/summary", response_model=list[SummaryRow])
    def summarize(
        start: date,
        end: date,
        group_by: GroupBy = "category",
        user: UserContext = Depends(get_current_user),
        svc: LedgerService = Depends(_service),
    ) -> list[SummaryRow]:
        return svc.summarize(user.user_id, start, end, group_by)

    return router
