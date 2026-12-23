"""Business rules for recurring monthly credits and lazy catch-up."""

from __future__ import annotations

import logging
from datetime import date
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.ledger import LedgerService, Transaction
from app.platform import AppError, Clock, Conflict, NotFound, ValidationFailed

from .models import RecurringRuleModel
from .repository import RecurringRepository
from .schedule import due_months_for_rule, format_year_month
from .schemas import CatchUpReport, RecurringRule

logger = logging.getLogger(__name__)


class RecurringService:
    """Manages monthly recurring credit rules and idempotent on-demand catch-up."""

    def __init__(self, session: Session, ledger: LedgerService, clock: Clock) -> None:
        self._session = session
        self._repo = RecurringRepository(session)
        self._ledger = ledger
        self._clock = clock

    def _validate_rule_fields(
        self,
        *,
        label: str,
        amount_paise: int,
        day_of_month: int,
        start_date: date,
        end_date: date | None,
    ) -> str:
        cleaned = label.strip()
        if not cleaned or len(cleaned) > 120:
            raise ValidationFailed("Label must be between 1 and 120 characters.")
        if amount_paise <= 0:
            raise ValidationFailed("Amount must be greater than zero.")
        if not (1 <= day_of_month <= 28):
            raise ValidationFailed("Day of month must be between 1 and 28.")
        if end_date is not None and end_date < start_date:
            raise ValidationFailed("End date must be on or after start date.")
        return cleaned

    def _verify_account_and_category(self, user_id: UUID, account_id: UUID, category_id: UUID | None) -> None:
        accounts = self._ledger.list_accounts(user_id, include_archived=False)
        if not any(a.id == account_id for a in accounts):
            raise ValidationFailed("Selected account must exist and not be archived.")
        if category_id is not None:
            cats = self._ledger.list_categories(user_id, kind="income")
            if not any(c.id == category_id for c in cats):
                raise ValidationFailed("Selected category must be an existing income category.")

    def create_rule(
        self,
        user_id: UUID,
        account_id: UUID,
        label: str,
        amount_paise: int,
        day_of_month: int,
        start_date: date,
        end_date: date | None = None,
        category_id: UUID | None = None,
    ) -> RecurringRule:
        cleaned_label = self._validate_rule_fields(
            label=label,
            amount_paise=amount_paise,
            day_of_month=day_of_month,
            start_date=start_date,
            end_date=end_date,
        )
        self._verify_account_and_category(user_id, account_id, category_id)
        now = self._clock.now()
        rule = RecurringRuleModel(
            id=uuid4(),
            user_id=user_id,
            account_id=account_id,
            category_id=category_id,
            label=cleaned_label,
            amount_paise=amount_paise,
            day_of_month=day_of_month,
            start_date=start_date,
            end_date=end_date,
            last_posted_month=None,
            active=True,
            created_at=now,
            updated_at=now,
        )
        self._repo.add(rule)
        logger.info("recurring_rule_created", extra={"user_id": str(user_id), "rule_id": str(rule.id)})
        return RecurringRule.model_validate(rule)

    def _catch_up_single_rule(self, rule: RecurringRuleModel, today: date) -> tuple[list[Transaction], bool]:
        """Post due months for a single rule. Returns (posted_txs, failed)."""
        due = due_months_for_rule(
            day_of_month=rule.day_of_month,
            start_date=rule.start_date,
            end_date=rule.end_date,
            last_posted_month=rule.last_posted_month,
            today=today,
        )
        if not due:
            return [], False

        posted: list[Transaction] = []
        for ym, occurred_on in due:
            idem_key = f"recurring:{rule.id}:{ym}"
            try:
                with self._session.begin_nested():
                    tx = self._ledger.record_credit(
                        user_id=rule.user_id,
                        account_id=rule.account_id,
                        amount_paise=rule.amount_paise,
                        occurred_on=occurred_on,
                        idempotency_key=idem_key,
                        source="recurring",
                        category_id=rule.category_id,
                        note=None,
                        payee=None,
                    )
                    rule.last_posted_month = ym
                    rule.updated_at = self._clock.now()
                    self._session.flush()
                    posted.append(tx)
            except AppError as exc:
                logger.warning(
                    "recurring_rule_catchup_failed",
                    extra={
                        "user_id": str(rule.user_id),
                        "rule_id": str(rule.id),
                        "month": ym,
                        "error_code": exc.code,
                    },
                )
                return posted, True
        return posted, False

    def update_rule(
        self,
        user_id: UUID,
        rule_id: UUID,
        *,
        account_id: UUID | None = None,
        label: str | None = None,
        amount_paise: int | None = None,
        day_of_month: int | None = None,
        end_date: date | None = None,
        clear_end_date: bool = False,
        category_id: UUID | None = None,
        clear_category: bool = False,
    ) -> RecurringRule:
        """Update a rule for future periods only. Runs catch-up first (Gap 3)."""
        rule = self._repo.get(user_id, rule_id)
        if rule is None:
            raise NotFound("Recurring rule not found.")
        if not rule.active:
            raise Conflict("Cannot update an inactive recurring rule.")

        today = self._clock.today()
        # Post any due past months using the OLD amount before mutating the rule (Gap 3)
        self._catch_up_single_rule(rule, today)

        new_account_id = account_id if account_id is not None else rule.account_id
        new_label = label if label is not None else rule.label
        new_amount = amount_paise if amount_paise is not None else rule.amount_paise
        new_day = day_of_month if day_of_month is not None else rule.day_of_month
        new_end = None if clear_end_date else (end_date if end_date is not None else rule.end_date)
        new_cat = None if clear_category else (category_id if category_id is not None else rule.category_id)

        cleaned_label = self._validate_rule_fields(
            label=new_label,
            amount_paise=new_amount,
            day_of_month=new_day,
            start_date=rule.start_date,
            end_date=new_end,
        )
        self._verify_account_and_category(user_id, new_account_id, new_cat)

        # If day_of_month is shifted earlier into the current month after already passing,
        # advance last_posted_month to current month so edits never retroactively create a due entry.
        current_ym = format_year_month(today.year, today.month)
        if (
            (rule.last_posted_month is None or rule.last_posted_month < current_ym)
            and day_of_month is not None
            and new_day <= today.day
            and new_day < rule.day_of_month
        ):
            rule.last_posted_month = current_ym

        rule.account_id = new_account_id
        rule.label = cleaned_label
        rule.amount_paise = new_amount
        rule.day_of_month = new_day
        rule.end_date = new_end
        rule.category_id = new_cat
        rule.updated_at = self._clock.now()
        self._session.flush()
        logger.info("recurring_rule_updated", extra={"user_id": str(user_id), "rule_id": str(rule.id)})
        return RecurringRule.model_validate(rule)

    def deactivate_rule(self, user_id: UUID, rule_id: UUID) -> RecurringRule:
        """Stop a rule after catching up any already-due periods."""
        rule = self._repo.get(user_id, rule_id)
        if rule is None:
            raise NotFound("Recurring rule not found.")
        if rule.active:
            self._catch_up_single_rule(rule, self._clock.today())
            rule.active = False
            rule.updated_at = self._clock.now()
            self._session.flush()
            logger.info(
                "recurring_rule_deactivated",
                extra={"user_id": str(user_id), "rule_id": str(rule.id)},
            )
        return RecurringRule.model_validate(rule)

    def list_rules(self, user_id: UUID, *, active_only: bool = False) -> list[RecurringRule]:
        return [RecurringRule.model_validate(r) for r in self._repo.list_rules(user_id, active_only=active_only)]

    def catch_up_with_report(self, user_id: UUID) -> CatchUpReport:
        """Post all due-but-missing credits up to today, isolating failures per rule (FR-24)."""
        today = self._clock.today()
        rules = self._repo.list_rules(user_id, active_only=True)
        all_posted: list[Transaction] = []
        failed_labels: list[str] = []
        for rule in rules:
            posted, failed = self._catch_up_single_rule(rule, today)
            all_posted.extend(posted)
            if failed:
                failed_labels.append(rule.label)
        return CatchUpReport(posted=all_posted, failed_rule_labels=failed_labels)

    def catch_up(self, user_id: UUID) -> list[Transaction]:
        """Contract method: posts every due-but-missing credit up to today."""
        return self.catch_up_with_report(user_id).posted
