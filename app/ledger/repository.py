"""Private database access layer for the ledger module (append-only transactions)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import String, and_, case, func, or_, select, tuple_
from sqlalchemy.orm import Session, aliased

from .models import AccountModel, CategoryModel, TransactionModel
from .schemas import ExportRow, GroupBy, SummaryRow, TransactionFilters


class LedgerRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    # --- Accounts ---
    def add_account(self, account: AccountModel) -> AccountModel:
        self._session.add(account)
        self._session.flush()
        return account

    def get_account(self, user_id: UUID, account_id: UUID) -> AccountModel | None:
        stmt = select(AccountModel).where(
            AccountModel.user_id == user_id,
            AccountModel.id == account_id,
        )
        return self._session.scalar(stmt)

    def get_account_by_idempotency_key(self, user_id: UUID, idempotency_key: str) -> AccountModel | None:
        stmt = select(AccountModel).where(
            AccountModel.user_id == user_id,
            AccountModel.idempotency_key == idempotency_key,
        )
        return self._session.scalar(stmt)

    def get_account_by_name(self, user_id: UUID, name: str) -> AccountModel | None:
        stmt = select(AccountModel).where(
            AccountModel.user_id == user_id,
            AccountModel.name == name,
        )
        return self._session.scalar(stmt)

    def list_accounts(self, user_id: UUID, *, include_archived: bool = False) -> list[AccountModel]:
        stmt = select(AccountModel).where(AccountModel.user_id == user_id)
        if not include_archived:
            stmt = stmt.where(AccountModel.archived.is_(False))
        stmt = stmt.order_by(AccountModel.archived.asc(), AccountModel.name.asc())
        return list(self._session.scalars(stmt).all())

    # --- Categories ---
    def add_category(self, category: CategoryModel) -> CategoryModel:
        self._session.add(category)
        self._session.flush()
        return category

    def get_category(self, user_id: UUID, category_id: UUID) -> CategoryModel | None:
        stmt = select(CategoryModel).where(
            CategoryModel.user_id == user_id,
            CategoryModel.id == category_id,
        )
        return self._session.scalar(stmt)

    def get_category_by_name_kind(self, user_id: UUID, name: str, kind: str) -> CategoryModel | None:
        stmt = select(CategoryModel).where(
            CategoryModel.user_id == user_id,
            CategoryModel.name == name,
            CategoryModel.kind == kind,
        )
        return self._session.scalar(stmt)

    def list_categories(self, user_id: UUID, *, kind: str | None = None) -> list[CategoryModel]:
        stmt = select(CategoryModel).where(CategoryModel.user_id == user_id)
        if kind is not None:
            stmt = stmt.where(CategoryModel.kind == kind)
        stmt = stmt.order_by(CategoryModel.kind.asc(), CategoryModel.name.asc())
        return list(self._session.scalars(stmt).all())

    # --- Transactions (append-only: no update/delete methods) ---
    def add_transaction(self, tx: TransactionModel) -> TransactionModel:
        self._session.add(tx)
        self._session.flush()
        return tx

    def get_transaction(self, user_id: UUID, transaction_id: UUID) -> TransactionModel | None:
        stmt = select(TransactionModel).where(
            TransactionModel.user_id == user_id,
            TransactionModel.id == transaction_id,
        )
        return self._session.scalar(stmt)

    def get_transaction_by_idempotency_key(self, user_id: UUID, idempotency_key: str) -> TransactionModel | None:
        stmt = select(TransactionModel).where(
            TransactionModel.user_id == user_id,
            TransactionModel.idempotency_key == idempotency_key,
        )
        return self._session.scalar(stmt)

    def get_transfer_legs(self, user_id: UUID, transfer_id: UUID) -> list[TransactionModel]:
        stmt = (
            select(TransactionModel)
            .where(
                TransactionModel.user_id == user_id,
                TransactionModel.transfer_id == transfer_id,
            )
            .order_by(TransactionModel.direction.desc())  # 'out' then 'in'
        )
        return list(self._session.scalars(stmt).all())

    def get_reversal_for(self, user_id: UUID, transaction_id: UUID) -> TransactionModel | None:
        stmt = select(TransactionModel).where(
            TransactionModel.user_id == user_id,
            TransactionModel.reverses_id == transaction_id,
        )
        return self._session.scalar(stmt)

    def get_reversed_ids(self, user_id: UUID, tx_ids: list[UUID]) -> set[UUID]:
        if not tx_ids:
            return set()
        stmt = select(TransactionModel.reverses_id).where(
            TransactionModel.user_id == user_id,
            TransactionModel.reverses_id.in_(tx_ids),
        )
        return {rid for rid in self._session.scalars(stmt).all() if rid is not None}

    def get_balance(
        self,
        user_id: UUID,
        account_id: UUID | None = None,
        as_of: date | None = None,
    ) -> int:
        signed_amount = case(
            (TransactionModel.direction == "in", TransactionModel.amount_paise),
            else_=-TransactionModel.amount_paise,
        )
        stmt = select(func.coalesce(func.sum(signed_amount), 0)).where(TransactionModel.user_id == user_id)
        if account_id is not None:
            stmt = stmt.where(TransactionModel.account_id == account_id)
        if as_of is not None:
            stmt = stmt.where(TransactionModel.occurred_on <= as_of)
        result = self._session.scalar(stmt)
        return int(result or 0)

    def list_transactions(
        self,
        user_id: UUID,
        filters: TransactionFilters,
        cursor_tuple: tuple[date, datetime, UUID] | None,
        limit: int,
    ) -> list[TransactionModel]:
        stmt = select(TransactionModel).where(TransactionModel.user_id == user_id)
        if filters.account_id is not None:
            stmt = stmt.where(TransactionModel.account_id == filters.account_id)
        if filters.category_id is not None:
            stmt = stmt.where(TransactionModel.category_id == filters.category_id)
        if filters.direction is not None:
            stmt = stmt.where(TransactionModel.direction == filters.direction)
        if filters.source is not None:
            stmt = stmt.where(TransactionModel.source == filters.source)
        if filters.start_date is not None:
            stmt = stmt.where(TransactionModel.occurred_on >= filters.start_date)
        if filters.end_date is not None:
            stmt = stmt.where(TransactionModel.occurred_on <= filters.end_date)
        if cursor_tuple is not None:
            c_date, c_created, c_id = cursor_tuple
            stmt = stmt.where(
                tuple_(
                    TransactionModel.occurred_on,
                    TransactionModel.created_at,
                    TransactionModel.id,
                )
                < (c_date, c_created, c_id)
            )
        stmt = stmt.order_by(
            TransactionModel.occurred_on.desc(),
            TransactionModel.created_at.desc(),
            TransactionModel.id.desc(),
        ).limit(limit + 1)
        return list(self._session.scalars(stmt).all())

    def summarize(
        self,
        user_id: UUID,
        start: date,
        end: date,
        group_by: GroupBy,
    ) -> list[SummaryRow]:
        orig = aliased(TransactionModel)
        opening_ids = select(orig.id).where(
            orig.user_id == user_id,
            orig.source == "opening",
        )

        expense_expr = func.coalesce(
            func.sum(
                case(
                    (
                        and_(
                            TransactionModel.source != "reversal",
                            TransactionModel.direction == "out",
                        ),
                        TransactionModel.amount_paise,
                    ),
                    (
                        and_(
                            TransactionModel.source == "reversal",
                            TransactionModel.direction == "in",
                        ),
                        -TransactionModel.amount_paise,
                    ),
                    else_=0,
                )
            ),
            0,
        ).label("expense_paise")

        income_expr = func.coalesce(
            func.sum(
                case(
                    (
                        and_(
                            TransactionModel.source != "reversal",
                            TransactionModel.direction == "in",
                        ),
                        TransactionModel.amount_paise,
                    ),
                    (
                        and_(
                            TransactionModel.source == "reversal",
                            TransactionModel.direction == "out",
                        ),
                        -TransactionModel.amount_paise,
                    ),
                    else_=0,
                )
            ),
            0,
        ).label("income_paise")

        base_filter = and_(
            TransactionModel.user_id == user_id,
            TransactionModel.occurred_on >= start,
            TransactionModel.occurred_on <= end,
            TransactionModel.source.notin_(("transfer", "opening")),
            TransactionModel.transfer_id.is_(None),
            or_(
                TransactionModel.reverses_id.is_(None),
                TransactionModel.reverses_id.notin_(opening_ids),
            ),
        )

        if group_by == "category":
            key_expr = func.coalesce(func.cast(TransactionModel.category_id, String), "uncategorized").label("grp_key")
            label_expr = func.coalesce(CategoryModel.name, "Uncategorized").label("grp_label")
            stmt = (
                select(key_expr, label_expr, expense_expr, income_expr)
                .outerjoin(CategoryModel, TransactionModel.category_id == CategoryModel.id)
                .where(base_filter)
                .group_by(key_expr, label_expr)
                .order_by(expense_expr.desc(), label_expr.asc())
            )
        elif group_by == "month":
            fmt = func.to_char(TransactionModel.occurred_on, "YYYY-MM")
            stmt = (
                select(fmt.label("grp_key"), fmt.label("grp_label"), expense_expr, income_expr)
                .where(base_filter)
                .group_by(fmt)
                .order_by(fmt.asc())
            )
        else:  # day
            fmt = func.to_char(TransactionModel.occurred_on, "YYYY-MM-DD")
            stmt = (
                select(fmt.label("grp_key"), fmt.label("grp_label"), expense_expr, income_expr)
                .where(base_filter)
                .group_by(fmt)
                .order_by(fmt.asc())
            )

        rows = self._session.execute(stmt).all()
        return [
            SummaryRow(
                key=str(r.grp_key),
                label=str(r.grp_label),
                expense_paise=int(r.expense_paise or 0),
                income_paise=int(r.income_paise or 0),
            )
            for r in rows
        ]

    # --- System-level export for backup (ONLY non-user-scoped query) ---
    def iter_export_rows(self, batch_size: int = 1000) -> Iterator[ExportRow]:
        stmt = (
            select(
                TransactionModel.id,
                TransactionModel.user_id,
                TransactionModel.account_id,
                TransactionModel.category_id,
                TransactionModel.direction,
                TransactionModel.amount_paise,
                TransactionModel.source,
                TransactionModel.reverses_id,
                TransactionModel.transfer_id,
                TransactionModel.occurred_on,
                TransactionModel.created_at,
            )
            .order_by(TransactionModel.created_at.asc(), TransactionModel.id.asc())
            .execution_options(yield_per=batch_size)
        )
        for row in self._session.execute(stmt):
            yield ExportRow(
                id=row.id,
                user_id=row.user_id,
                account_id=row.account_id,
                category_id=row.category_id,
                direction=row.direction,
                amount_paise=row.amount_paise,
                source=row.source,
                reverses_id=row.reverses_id,
                transfer_id=row.transfer_id,
                occurred_on=row.occurred_on,
                created_at=row.created_at,
            )
