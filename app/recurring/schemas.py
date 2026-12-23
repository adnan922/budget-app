"""Public schemas for the recurring module."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.ledger import Transaction


class RecurringRule(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    account_id: UUID
    category_id: UUID | None
    label: str
    amount_paise: int
    day_of_month: int
    start_date: date
    end_date: date | None
    last_posted_month: str | None
    active: bool
    created_at: datetime
    updated_at: datetime


class CatchUpReport(BaseModel):
    posted: list[Transaction]
    failed_rule_labels: list[str]


class CreateRuleRequest(BaseModel):
    account_id: UUID
    label: str = Field(..., min_length=1, max_length=120)
    amount_paise: int = Field(..., gt=0)
    day_of_month: int = Field(..., ge=1, le=28)
    start_date: date
    end_date: date | None = None
    category_id: UUID | None = None


class UpdateRuleRequest(BaseModel):
    account_id: UUID | None = None
    label: str | None = Field(default=None, min_length=1, max_length=120)
    amount_paise: int | None = Field(default=None, gt=0)
    day_of_month: int | None = Field(default=None, ge=1, le=28)
    end_date: date | None = None
    clear_end_date: bool = False
    category_id: UUID | None = None
    clear_category: bool = False
