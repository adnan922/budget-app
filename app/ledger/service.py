"""Business rules for the append-only ledger module."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.platform import (
    Clock,
    Conflict,
    FieldCipher,
    NotFound,
    Settings,
    SystemClock,
    ValidationFailed,
    get_settings,
)

from .models import AccountModel, CategoryModel, TransactionModel
from .repository import LedgerRepository
from .schemas import (
    Account,
    AccountType,
    Category,
    CategoryKind,
    ExportRow,
    GroupBy,
    Page,
    SummaryRow,
    Transaction,
    TransactionFilters,
)

_VALID_ACCOUNT_TYPES = {"cash", "bank", "wallet"}
_VALID_CATEGORY_KINDS = {"expense", "income"}
_VALID_CREDIT_SOURCES = {"manual", "recurring"}
_VALID_GROUP_BY = {"category", "month", "day"}


def _encode_cursor(occurred_on: date, created_at: datetime, tx_id: UUID) -> str:
    raw = json.dumps(
        {"o": occurred_on.isoformat(), "c": created_at.isoformat(), "i": str(tx_id)},
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[date, datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return (
            date.fromisoformat(data["o"]),
            datetime.fromisoformat(data["c"]),
            UUID(data["i"]),
        )
    except Exception as exc:
        raise ValidationFailed("Invalid pagination cursor.") from exc


class LedgerService:
    """Append-only ledger service enforcing idempotency, tenant isolation, and encryption."""

    def __init__(
        self,
        session: Session,
        cipher: FieldCipher | None,
        *,
        settings: Settings | None = None,
        clock: Clock | None = None,
    ) -> None:
        self._session = session
        self._repo = LedgerRepository(session)
        self._cipher = cipher
        self._settings = settings or get_settings()
        self._clock = clock or SystemClock(self._settings.timezone)

    def _hash_payload(self, op: str, payload: dict[str, Any]) -> str:
        canonical = json.dumps(
            {"op": op, **payload},
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        ).encode("utf-8")
        secret = self._settings.session_secret.encode("utf-8")
        return hmac.new(secret, canonical, hashlib.sha256).hexdigest()

    def _encrypt_opt(self, value: str | None) -> bytes | None:
        if value is None or self._cipher is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        return self._cipher.encrypt(stripped)

    def _decrypt_opt(self, value: bytes | None) -> str | None:
        if value is None or self._cipher is None:
            return None
        return self._cipher.decrypt(value)

    def _to_transaction(self, model: TransactionModel, *, is_reversed: bool = False) -> Transaction:
        return Transaction(
            id=model.id,
            user_id=model.user_id,
            account_id=model.account_id,
            category_id=model.category_id,
            direction=model.direction,  # type: ignore[arg-type]
            amount_paise=model.amount_paise,
            source=model.source,  # type: ignore[arg-type]
            reverses_id=model.reverses_id,
            transfer_id=model.transfer_id,
            occurred_on=model.occurred_on,
            created_at=model.created_at,
            note=self._decrypt_opt(model.note_enc),
            payee=self._decrypt_opt(model.payee_enc),
            idempotency_key=model.idempotency_key,
            is_reversed=is_reversed,
        )

    def _validate_idempotency_key(self, key: str) -> str:
        cleaned = key.strip()
        if not cleaned or len(cleaned) > 180:
            raise ValidationFailed("idempotency_key must be between 1 and 180 characters.")
        return cleaned

    def _require_active_account(self, user_id: UUID, account_id: UUID) -> AccountModel:
        account = self._repo.get_account(user_id, account_id)
        if account is None:
            raise NotFound("Account not found.")
        if account.archived:
            raise Conflict("Cannot post transactions to an archived account.")
        return account

    def _validate_category(self, user_id: UUID, category_id: UUID | None, expected_kind: CategoryKind) -> None:
        if category_id is None:
            return
        cat = self._repo.get_category(user_id, category_id)
        if cat is None:
            raise NotFound("Category not found.")
        if cat.kind != expected_kind:
            raise ValidationFailed(f"Category must be of kind '{expected_kind}'.")

    # --- Accounts ---
    def create_account(
        self,
        user_id: UUID,
        name: str,
        type: AccountType,
        idempotency_key: str,
        opening_balance_paise: int = 0,
        opened_on: date | None = None,
    ) -> Account:
        cleaned_name = name.strip()
        if not cleaned_name or len(cleaned_name) > 100:
            raise ValidationFailed("Account name must be between 1 and 100 characters.")
        if type not in _VALID_ACCOUNT_TYPES:
            raise ValidationFailed("Account type must be cash, bank, or wallet.")
        if opening_balance_paise < 0:
            raise ValidationFailed("Opening balance cannot be negative.")
        idem = self._validate_idempotency_key(idempotency_key)
        effective_date = opened_on or self._clock.today()

        req_hash = self._hash_payload(
            "create_account",
            {
                "name": cleaned_name,
                "type": type,
                "opening_balance_paise": opening_balance_paise,
                "opened_on": effective_date.isoformat(),
            },
        )
        existing = self._repo.get_account_by_idempotency_key(user_id, idem)
        if existing is not None:
            if existing.request_hash != req_hash:
                raise Conflict("Idempotency key reused with a different account payload.")
            return Account.model_validate(existing)

        if self._repo.get_account_by_name(user_id, cleaned_name) is not None:
            raise Conflict("An account with that name already exists.")

        now = self._clock.now()
        account = AccountModel(
            id=uuid4(),
            user_id=user_id,
            name=cleaned_name,
            type=type,
            archived=False,
            idempotency_key=idem,
            request_hash=req_hash,
            created_at=now,
        )
        try:
            with self._session.begin_nested():
                self._repo.add_account(account)
                if opening_balance_paise > 0:
                    opening_tx = TransactionModel(
                        id=uuid4(),
                        user_id=user_id,
                        account_id=account.id,
                        category_id=None,
                        direction="in",
                        amount_paise=opening_balance_paise,
                        source="opening",
                        reverses_id=None,
                        transfer_id=None,
                        occurred_on=effective_date,
                        created_at=now,
                        note_enc=None,
                        payee_enc=None,
                        idempotency_key=f"{idem}:opening",
                        request_hash=req_hash,
                    )
                    self._repo.add_transaction(opening_tx)
        except IntegrityError as exc:
            replay = self._repo.get_account_by_idempotency_key(user_id, idem)
            if replay is not None and replay.request_hash == req_hash:
                return Account.model_validate(replay)
            raise Conflict("Account could not be created due to a naming or key conflict.") from exc

        return Account.model_validate(account)

    def list_accounts(self, user_id: UUID, *, include_archived: bool = False) -> list[Account]:
        return [Account.model_validate(a) for a in self._repo.list_accounts(user_id, include_archived=include_archived)]

    def rename_account(self, user_id: UUID, account_id: UUID, new_name: str) -> Account:
        cleaned = new_name.strip()
        if not cleaned or len(cleaned) > 100:
            raise ValidationFailed("Account name must be between 1 and 100 characters.")
        account = self._repo.get_account(user_id, account_id)
        if account is None:
            raise NotFound("Account not found.")
        conflict = self._repo.get_account_by_name(user_id, cleaned)
        if conflict is not None and conflict.id != account.id:
            raise Conflict("An account with that name already exists.")
        account.name = cleaned
        self._session.flush()
        return Account.model_validate(account)

    def archive_account(self, user_id: UUID, account_id: UUID) -> Account:
        account = self._repo.get_account(user_id, account_id)
        if account is None:
            raise NotFound("Account not found.")
        account.archived = True
        self._session.flush()
        return Account.model_validate(account)

    # --- Categories ---
    def create_category(self, user_id: UUID, name: str, kind: CategoryKind) -> Category:
        cleaned = name.strip()
        if not cleaned or len(cleaned) > 100:
            raise ValidationFailed("Category name must be between 1 and 100 characters.")
        if kind not in _VALID_CATEGORY_KINDS:
            raise ValidationFailed("Category kind must be expense or income.")
        if self._repo.get_category_by_name_kind(user_id, cleaned, kind) is not None:
            raise Conflict("A category with that name and kind already exists.")
        cat = CategoryModel(
            id=uuid4(),
            user_id=user_id,
            name=cleaned,
            kind=kind,
            created_at=self._clock.now(),
        )
        try:
            with self._session.begin_nested():
                self._repo.add_category(cat)
        except IntegrityError as exc:
            raise Conflict("A category with that name and kind already exists.") from exc
        return Category.model_validate(cat)

    def list_categories(self, user_id: UUID, *, kind: CategoryKind | None = None) -> list[Category]:
        return [Category.model_validate(c) for c in self._repo.list_categories(user_id, kind=kind)]

    def rename_category(self, user_id: UUID, category_id: UUID, new_name: str) -> Category:
        cleaned = new_name.strip()
        if not cleaned or len(cleaned) > 100:
            raise ValidationFailed("Category name must be between 1 and 100 characters.")
        cat = self._repo.get_category(user_id, category_id)
        if cat is None:
            raise NotFound("Category not found.")
        conflict = self._repo.get_category_by_name_kind(user_id, cleaned, cat.kind)
        if conflict is not None and conflict.id != cat.id:
            raise Conflict("A category with that name and kind already exists.")
        cat.name = cleaned
        self._session.flush()
        return Category.model_validate(cat)

    # --- Transactions ---
    def _record_single(
        self,
        *,
        user_id: UUID,
        account_id: UUID,
        direction: Literal["in", "out"],
        source: Literal["manual", "recurring"],
        expected_kind: CategoryKind,
        amount_paise: int,
        occurred_on: date,
        idempotency_key: str,
        category_id: UUID | None,
        note: str | None,
        payee: str | None,
    ) -> Transaction:
        if amount_paise <= 0:
            raise ValidationFailed("Amount must be greater than zero.")
        idem = self._validate_idempotency_key(idempotency_key)
        norm_note = note.strip() if note and note.strip() else None
        norm_payee = payee.strip() if payee and payee.strip() else None

        req_hash = self._hash_payload(
            f"record_{direction}",
            {
                "account_id": str(account_id),
                "category_id": str(category_id) if category_id else None,
                "direction": direction,
                "source": source,
                "amount_paise": amount_paise,
                "occurred_on": occurred_on.isoformat(),
                "note": norm_note,
                "payee": norm_payee,
            },
        )
        existing = self._repo.get_transaction_by_idempotency_key(user_id, idem)
        if existing is not None:
            if existing.request_hash != req_hash:
                raise Conflict("Idempotency key reused with a different payload.")
            is_rev = self._repo.get_reversal_for(user_id, existing.id) is not None
            return self._to_transaction(existing, is_reversed=is_rev)

        self._require_active_account(user_id, account_id)
        self._validate_category(user_id, category_id, expected_kind)

        tx = TransactionModel(
            id=uuid4(),
            user_id=user_id,
            account_id=account_id,
            category_id=category_id,
            direction=direction,
            amount_paise=amount_paise,
            source=source,
            reverses_id=None,
            transfer_id=None,
            occurred_on=occurred_on,
            created_at=self._clock.now(),
            note_enc=self._encrypt_opt(norm_note),
            payee_enc=self._encrypt_opt(norm_payee),
            idempotency_key=idem,
            request_hash=req_hash,
        )
        try:
            with self._session.begin_nested():
                self._repo.add_transaction(tx)
        except IntegrityError as exc:
            replay = self._repo.get_transaction_by_idempotency_key(user_id, idem)
            if replay is not None and replay.request_hash == req_hash:
                is_rev = self._repo.get_reversal_for(user_id, replay.id) is not None
                return self._to_transaction(replay, is_reversed=is_rev)
            raise Conflict("Duplicate or conflicting idempotency key.") from exc

        return self._to_transaction(tx, is_reversed=False)

    def record_expense(
        self,
        user_id: UUID,
        account_id: UUID,
        amount_paise: int,
        occurred_on: date,
        idempotency_key: str,
        category_id: UUID | None = None,
        note: str | None = None,
        payee: str | None = None,
    ) -> Transaction:
        return self._record_single(
            user_id=user_id,
            account_id=account_id,
            direction="out",
            source="manual",
            expected_kind="expense",
            amount_paise=amount_paise,
            occurred_on=occurred_on,
            idempotency_key=idempotency_key,
            category_id=category_id,
            note=note,
            payee=payee,
        )

    def record_credit(
        self,
        user_id: UUID,
        account_id: UUID,
        amount_paise: int,
        occurred_on: date,
        idempotency_key: str,
        source: Literal["manual", "recurring"] = "manual",
        category_id: UUID | None = None,
        note: str | None = None,
        payee: str | None = None,
    ) -> Transaction:
        if source not in _VALID_CREDIT_SOURCES:
            raise ValidationFailed("Credit source must be 'manual' or 'recurring'.")
        return self._record_single(
            user_id=user_id,
            account_id=account_id,
            direction="in",
            source=source,
            expected_kind="income",
            amount_paise=amount_paise,
            occurred_on=occurred_on,
            idempotency_key=idempotency_key,
            category_id=category_id,
            note=note,
            payee=payee,
        )

    def record_transfer(
        self,
        user_id: UUID,
        from_account_id: UUID,
        to_account_id: UUID,
        amount_paise: int,
        occurred_on: date,
        idempotency_key: str,
        note: str | None = None,
    ) -> tuple[Transaction, Transaction]:
        if amount_paise <= 0:
            raise ValidationFailed("Amount must be greater than zero.")
        if from_account_id == to_account_id:
            raise ValidationFailed("Source and destination accounts must be different.")
        idem = self._validate_idempotency_key(idempotency_key)
        norm_note = note.strip() if note and note.strip() else None
        out_key = f"{idem}:out"
        in_key = f"{idem}:in"

        req_hash = self._hash_payload(
            "record_transfer",
            {
                "from_account_id": str(from_account_id),
                "to_account_id": str(to_account_id),
                "amount_paise": amount_paise,
                "occurred_on": occurred_on.isoformat(),
                "note": norm_note,
            },
        )
        existing_out = self._repo.get_transaction_by_idempotency_key(user_id, out_key)
        if existing_out is not None:
            if existing_out.request_hash != req_hash:
                raise Conflict("Idempotency key reused with a different transfer payload.")
            existing_in = self._repo.get_transaction_by_idempotency_key(user_id, in_key)
            if existing_in is None:
                raise Conflict("Incomplete transfer detected for idempotency key.")
            rev_ids = self._repo.get_reversed_ids(user_id, [existing_out.id, existing_in.id])
            return (
                self._to_transaction(existing_out, is_reversed=existing_out.id in rev_ids),
                self._to_transaction(existing_in, is_reversed=existing_in.id in rev_ids),
            )

        self._require_active_account(user_id, from_account_id)
        self._require_active_account(user_id, to_account_id)

        transfer_id = uuid4()
        now = self._clock.now()
        out_tx = TransactionModel(
            id=uuid4(),
            user_id=user_id,
            account_id=from_account_id,
            category_id=None,
            direction="out",
            amount_paise=amount_paise,
            source="transfer",
            reverses_id=None,
            transfer_id=transfer_id,
            occurred_on=occurred_on,
            created_at=now,
            note_enc=self._encrypt_opt(norm_note),
            payee_enc=None,
            idempotency_key=out_key,
            request_hash=req_hash,
        )
        in_tx = TransactionModel(
            id=uuid4(),
            user_id=user_id,
            account_id=to_account_id,
            category_id=None,
            direction="in",
            amount_paise=amount_paise,
            source="transfer",
            reverses_id=None,
            transfer_id=transfer_id,
            occurred_on=occurred_on,
            created_at=now,
            note_enc=self._encrypt_opt(norm_note),
            payee_enc=None,
            idempotency_key=in_key,
            request_hash=req_hash,
        )
        try:
            with self._session.begin_nested():
                self._repo.add_transaction(out_tx)
                self._repo.add_transaction(in_tx)
        except IntegrityError as exc:
            replay_out = self._repo.get_transaction_by_idempotency_key(user_id, out_key)
            replay_in = self._repo.get_transaction_by_idempotency_key(user_id, in_key)
            if replay_out is not None and replay_in is not None and replay_out.request_hash == req_hash:
                return self._to_transaction(replay_out), self._to_transaction(replay_in)
            raise Conflict("Duplicate or conflicting transfer idempotency key.") from exc

        return self._to_transaction(out_tx), self._to_transaction(in_tx)

    def reverse(self, user_id: UUID, transaction_id: UUID, idempotency_key: str) -> Transaction:
        idem = self._validate_idempotency_key(idempotency_key)
        req_hash = self._hash_payload("reverse", {"transaction_id": str(transaction_id)})

        existing = self._repo.get_transaction_by_idempotency_key(user_id, idem)
        if existing is not None:
            if existing.request_hash != req_hash:
                raise Conflict("Idempotency key reused with a different reversal payload.")
            return self._to_transaction(existing, is_reversed=False)

        original = self._repo.get_transaction(user_id, transaction_id)
        if original is None:
            raise NotFound("Transaction not found.")
        if original.source == "reversal":
            raise Conflict("Cannot reverse a reversal entry.")
        if self._repo.get_reversal_for(user_id, original.id) is not None:
            raise Conflict("Transaction has already been reversed.")

        now = self._clock.now()
        if original.transfer_id is not None:
            legs = self._repo.get_transfer_legs(user_id, original.transfer_id)
            rev_transfer_id = uuid4()
            primary_rev: TransactionModel | None = None
            try:
                with self._session.begin_nested():
                    for leg in legs:
                        if self._repo.get_reversal_for(user_id, leg.id) is not None:
                            raise Conflict("Transfer has already been reversed.")
                        leg_key = idem if leg.id == original.id else f"{idem}:pair"
                        rev = TransactionModel(
                            id=uuid4(),
                            user_id=user_id,
                            account_id=leg.account_id,
                            category_id=None,
                            direction="in" if leg.direction == "out" else "out",
                            amount_paise=leg.amount_paise,
                            source="reversal",
                            reverses_id=leg.id,
                            transfer_id=rev_transfer_id,
                            occurred_on=leg.occurred_on,
                            created_at=now,
                            note_enc=leg.note_enc,
                            payee_enc=leg.payee_enc,
                            idempotency_key=leg_key,
                            request_hash=req_hash,
                        )
                        self._repo.add_transaction(rev)
                        if leg.id == original.id:
                            primary_rev = rev
            except IntegrityError as exc:
                replay = self._repo.get_transaction_by_idempotency_key(user_id, idem)
                if replay is not None and replay.request_hash == req_hash:
                    return self._to_transaction(replay)
                raise Conflict("Transfer has already been reversed.") from exc
            if primary_rev is None:
                raise Conflict("Transfer reversal failed.")
            return self._to_transaction(primary_rev)

        rev = TransactionModel(
            id=uuid4(),
            user_id=user_id,
            account_id=original.account_id,
            category_id=original.category_id,
            direction="in" if original.direction == "out" else "out",
            amount_paise=original.amount_paise,
            source="reversal",
            reverses_id=original.id,
            transfer_id=None,
            occurred_on=original.occurred_on,
            created_at=now,
            note_enc=original.note_enc,
            payee_enc=original.payee_enc,
            idempotency_key=idem,
            request_hash=req_hash,
        )
        try:
            with self._session.begin_nested():
                self._repo.add_transaction(rev)
        except IntegrityError as exc:
            replay = self._repo.get_transaction_by_idempotency_key(user_id, idem)
            if replay is not None and replay.request_hash == req_hash:
                return self._to_transaction(replay)
            raise Conflict("Transaction has already been reversed.") from exc

        return self._to_transaction(rev)

    # --- Queries ---
    def get_balance(
        self,
        user_id: UUID,
        account_id: UUID | None = None,
        as_of: date | None = None,
    ) -> int:
        if account_id is not None and self._repo.get_account(user_id, account_id) is None:
            raise NotFound("Account not found.")
        return self._repo.get_balance(user_id, account_id=account_id, as_of=as_of)

    def list_transactions(
        self,
        user_id: UUID,
        filters: TransactionFilters | None = None,
        cursor: str | None = None,
        limit: int = 25,
    ) -> Page[Transaction]:
        if limit < 1 or limit > 100:
            raise ValidationFailed("limit must be between 1 and 100.")
        active_filters = filters or TransactionFilters()
        cursor_tuple = _decode_cursor(cursor) if cursor else None
        rows = self._repo.list_transactions(user_id, active_filters, cursor_tuple, limit)
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        reversed_ids = self._repo.get_reversed_ids(user_id, [r.id for r in page_rows])
        items = [self._to_transaction(r, is_reversed=r.id in reversed_ids) for r in page_rows]
        next_cursor: str | None = None
        if has_more and page_rows:
            last = page_rows[-1]
            next_cursor = _encode_cursor(last.occurred_on, last.created_at, last.id)
        return Page(items=items, next_cursor=next_cursor)

    def summarize(
        self,
        user_id: UUID,
        start: date,
        end: date,
        group_by: GroupBy = "category",
    ) -> list[SummaryRow]:
        if group_by not in _VALID_GROUP_BY:
            raise ValidationFailed("group_by must be category, month, or day.")
        if start > end:
            raise ValidationFailed("start date must be on or before end date.")
        return self._repo.summarize(user_id, start, end, group_by)

    def export_all_for_backup(self) -> Iterator[ExportRow]:
        """System-level export for the backup module. Emits no notes or payees."""
        return self._repo.iter_export_rows()
