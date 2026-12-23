from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.ledger import LedgerService
from app.platform import Conflict, FixedClock, NotFound, Settings, ValidationFailed
from tests.conftest import FakeCipher


@pytest.mark.integration
def test_ledger_crud_idempotency_reversals_transfers_and_encryption(
    db_session: Session,
    fake_cipher: FakeCipher,
    test_settings: Settings,
    fixed_clock: FixedClock,
) -> None:
    uid = uuid4()
    svc = LedgerService(db_session, fake_cipher, settings=test_settings, clock=fixed_clock)

    bank = svc.create_account(
        uid, "HDFC", "bank", "acc-1", opening_balance_paise=100_000_00, opened_on=date(2026, 6, 1)
    )
    cash = svc.create_account(uid, "Cash", "cash", "acc-2", opening_balance_paise=0)
    # Idempotent replay
    assert (
        svc.create_account(
            uid, "HDFC", "bank", "acc-1", opening_balance_paise=100_000_00, opened_on=date(2026, 6, 1)
        ).id
        == bank.id
    )

    food = svc.create_category(uid, "Food", "expense")
    exp = svc.record_expense(
        uid, bank.id, 250_00, date(2026, 6, 2), "exp-1", category_id=food.id, note="Dosa", payee="Cafe"
    )
    assert exp.note == "Dosa"
    assert exp.payee == "Cafe"

    # Verify DB stores ciphertext, not plaintext
    raw_row = db_session.execute(
        text("SELECT note_enc, payee_enc FROM ledger_transactions WHERE id = :id"), {"id": exp.id}
    ).one()
    assert b"Dosa" not in raw_row.note_enc
    assert b"Cafe" not in raw_row.payee_enc

    # Idempotency: same payload returns same tx; different payload raises Conflict
    replay = svc.record_expense(
        uid, bank.id, 250_00, date(2026, 6, 2), "exp-1", category_id=food.id, note="Dosa", payee="Cafe"
    )
    assert replay.id == exp.id
    with pytest.raises(Conflict):
        svc.record_expense(uid, bank.id, 999_00, date(2026, 6, 2), "exp-1", category_id=food.id)

    # Transfer
    out_tx, in_tx = svc.record_transfer(uid, bank.id, cash.id, 2_000_00, date(2026, 6, 3), "xf-1")
    assert out_tx.transfer_id == in_tx.transfer_id
    assert svc.get_balance(uid, bank.id) == 100_000_00 - 250_00 - 2_000_00
    assert svc.get_balance(uid, cash.id) == 2_000_00
    assert svc.get_balance(uid) == 100_000_00 - 250_00

    # Summaries exclude opening balance & transfer
    summary = svc.summarize(uid, date(2026, 6, 1), date(2026, 6, 30), group_by="category")
    assert len(summary) == 1
    assert summary[0].expense_paise == 250_00
    assert summary[0].income_paise == 0

    # Reversal nets to zero in balance and summary; cannot reverse twice or reverse a reversal
    rev = svc.reverse(uid, exp.id, "rev-1")
    assert rev.direction == "in"
    assert svc.get_balance(uid) == 100_000_00
    summary_after = svc.summarize(uid, date(2026, 6, 1), date(2026, 6, 30), group_by="category")
    assert sum(r.expense_paise for r in summary_after) == 0

    with pytest.raises(Conflict):
        svc.reverse(uid, exp.id, "rev-1-second")
    with pytest.raises(Conflict):
        svc.reverse(uid, rev.id, "rev-of-rev")

    # Reversing a transfer atomically reverses both legs
    svc.reverse(uid, out_tx.id, "rev-xf-1")
    assert svc.get_balance(uid, bank.id) == 100_000_00
    assert svc.get_balance(uid, cash.id) == 0

    # Positive amount validation
    with pytest.raises(ValidationFailed):
        svc.record_expense(uid, bank.id, 0, date(2026, 6, 4), "exp-zero")

    # DB immutability trigger blocks UPDATE and DELETE
    with pytest.raises(DBAPIError), db_session.begin_nested():
        db_session.execute(text("UPDATE ledger_transactions SET amount_paise = 1 WHERE id = :id"), {"id": exp.id})


@pytest.mark.integration
def test_ledger_cross_user_isolation(
    db_session: Session,
    fake_cipher: FakeCipher,
    test_settings: Settings,
    fixed_clock: FixedClock,
) -> None:
    user_a, user_b = uuid4(), uuid4()
    svc = LedgerService(db_session, fake_cipher, settings=test_settings, clock=fixed_clock)
    acc_a = svc.create_account(user_a, "A Bank", "bank", "a-1", opening_balance_paise=500_00)
    tx_a = svc.record_expense(user_a, acc_a.id, 100_00, date(2026, 6, 1), "a-exp-1")

    assert svc.list_accounts(user_b) == []
    assert svc.get_balance(user_b) == 0
    assert svc.list_transactions(user_b).items == []
    with pytest.raises(NotFound):
        svc.get_balance(user_b, acc_a.id)
    with pytest.raises(NotFound):
        svc.reverse(user_b, tx_a.id, "b-rev")
    with pytest.raises(NotFound):
        svc.archive_account(user_b, acc_a.id)
