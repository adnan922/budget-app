"""Public Pydantic schemas for the ledger module."""

from __future__ import annotations

from datetime import date, datetime
from typing import Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")

AccountType = Literal["cash", "bank", "wallet"]
CategoryKind = Literal["expense", "income"]
Direction = Literal["in", "out"]
TransactionSource = Literal["manual", "recurring", "reversal", "transfer", "opening"]
GroupBy = Literal["category", "month", "day"]


class Account(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    name: str
    type: AccountType
    archived: bool
    created_at: datetime


class Category(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    name: str
    kind: CategoryKind
    created_at: datetime


class Transaction(BaseModel):
    id: UUID
    user_id: UUID
    account_id: UUID
    category_id: UUID | None
    direction: Direction
    amount_paise: int
    source: TransactionSource
    reverses_id: UUID | None
    transfer_id: UUID | None
    occurred_on: date
    created_at: datetime
    note: str | None = None
    payee: str | None = None
    idempotency_key: str
    is_reversed: bool = False


class TransactionFilters(BaseModel):
    account_id: UUID | None = None
    category_id: UUID | None = None
    direction: Direction | None = None
    source: TransactionSource | None = None
    start_date: date | None = None
    end_date: date | None = None


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None


class SummaryRow(BaseModel):
    key: str
    label: str
    expense_paise: int
    income_paise: int


class ExportRow(BaseModel):
    """System-level redacted transaction row for encrypted CSV backups (no note/payee)."""

    id: UUID
    user_id: UUID
    account_id: UUID
    category_id: UUID | None
    direction: Direction
    amount_paise: int
    source: TransactionSource
    reverses_id: UUID | None
    transfer_id: UUID | None
    occurred_on: date
    created_at: datetime


# Request payloads for JSON API
class CreateAccountRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    type: AccountType
    opening_balance_paise: int = Field(default=0, ge=0)
    opened_on: date | None = None


class RenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


class CreateCategoryRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    kind: CategoryKind


class RecordEntryRequest(BaseModel):
    account_id: UUID
    amount_paise: int = Field(..., gt=0)
    occurred_on: date
    category_id: UUID | None = None
    note: str | None = Field(default=None, max_length=500)
    payee: str | None = Field(default=None, max_length=200)


class RecordTransferRequest(BaseModel):
    from_account_id: UUID
    to_account_id: UUID
    amount_paise: int = Field(..., gt=0)
    occurred_on: date
    note: str | None = Field(default=None, max_length=500)
