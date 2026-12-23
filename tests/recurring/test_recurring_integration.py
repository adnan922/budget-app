from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.ledger import LedgerService
from app.platform import FixedClock, NotFound, Settings
from app.recurring import RecurringService


@pytest.mark.integration
def test_recurring_catchup_idempotency_edits_reversal_and_isolation(
    db_session: Session,
    test_settings: Settings,
) -> None:
    clock = FixedClock(datetime(2026, 3, 5, 6, 0, tzinfo=UTC))
    uid = uuid4()
    other_uid = uuid4()
    ledger = LedgerService(db_session, None, settings=test_settings, clock=clock)
    rec = RecurringService(db_session, ledger, clock)

    acc = ledger.create_account(uid, "Salary Bank", "bank", "sb-1")
    rule = rec.create_rule(uid, acc.id, "Salary", 50_000_00, 1, date(2026, 1, 1))

    # First catch-up posts Jan, Feb, Mar
    posted = rec.catch_up(uid)
    assert len(posted) == 3
    assert ledger.get_balance(uid) == 150_000_00

    # Calling again posts nothing
    assert rec.catch_up(uid) == []

    # Reversing March salary stays reversed (FR-23)
    mar_tx = next(t for t in posted if t.occurred_on == date(2026, 3, 1))
    ledger.reverse(uid, mar_tx.id, "rev-mar")
    assert rec.catch_up(uid) == []
    assert ledger.get_balance(uid) == 100_000_00

    # Advance to April 10, edit rule to 60k -> catches up April at 50k FIRST (Gap 3)
    clock.set(datetime(2026, 4, 10, 6, 0, tzinfo=UTC))
    rec.update_rule(uid, rule.id, amount_paise=60_000_00)
    assert ledger.get_balance(uid) == 150_000_00

    # Advance to May 2 -> posts May at 60k
    clock.set(datetime(2026, 5, 2, 6, 0, tzinfo=UTC))
    may_posted = rec.catch_up(uid)
    assert len(may_posted) == 1
    assert may_posted[0].amount_paise == 60_000_00

    # Broken rule (archived account) does not block another active rule (FR-24)
    acc2 = ledger.create_account(uid, "Side Bank", "bank", "side-1")
    rec.create_rule(uid, acc2.id, "Stipend", 5_000_00, 1, date(2026, 6, 1))
    ledger.archive_account(uid, acc.id)
    clock.set(datetime(2026, 6, 2, 6, 0, tzinfo=UTC))
    report = rec.catch_up_with_report(uid)
    assert len(report.posted) == 1
    assert report.posted[0].amount_paise == 5_000_00
    assert report.failed_rule_labels == ["Salary"]

    # Cross-user isolation
    assert rec.list_rules(other_uid) == []
    with pytest.raises(NotFound):
        rec.deactivate_rule(other_uid, rule.id)
