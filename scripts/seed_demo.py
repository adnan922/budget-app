"""Seed realistic FAKE INR demo data into a development database for screenshots.

Usage:
    python -m scripts.seed_demo --username demo --password DemoPassword123!

Never run this against your personal production database.
"""

from __future__ import annotations

import argparse
import sys
from datetime import timedelta

from app.auth import AuthService
from app.ledger import LedgerService
from app.platform import SystemClock, get_settings, session_scope
from app.recurring import RecurringService


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed fake demo data for local screenshots.")
    parser.add_argument("--username", default="demo", help="Demo username")
    parser.add_argument("--password", required=True, help="Demo password (min 12 chars)")
    args = parser.parse_args()

    settings = get_settings()
    if settings.app_env == "production":
        print("Refusing to seed demo data in APP_ENV=production.", file=sys.stderr)
        return 1

    clock = SystemClock(settings.timezone)
    today = clock.today()

    with session_scope() as session:
        auth = AuthService(session, settings, clock)
        created = auth.create_user(args.username, args.password)
        user_id = created.user.user_id
        cipher = auth.build_cipher_for_dek(created.raw_dek)

        ledger = LedgerService(session, cipher, settings=settings, clock=clock)
        recurring = RecurringService(session, ledger, clock)

        # Accounts with opening balances
        bank = ledger.create_account(
            user_id,
            "HDFC Savings (Demo)",
            "bank",
            idempotency_key="demo-acc-bank",
            opening_balance_paise=45_000_00,
            opened_on=today - timedelta(days=90),
        )
        cash = ledger.create_account(
            user_id,
            "Wallet Cash",
            "cash",
            idempotency_key="demo-acc-cash",
            opening_balance_paise=3_500_00,
            opened_on=today - timedelta(days=90),
        )
        upi = ledger.create_account(
            user_id,
            "UPI Lite",
            "wallet",
            idempotency_key="demo-acc-upi",
            opening_balance_paise=2_000_00,
            opened_on=today - timedelta(days=90),
        )

        # Categories
        cat_food = ledger.create_category(user_id, "Food & Dining", "expense")
        cat_rent = ledger.create_category(user_id, "Rent & Utilities", "expense")
        cat_travel = ledger.create_category(user_id, "Transit", "expense")
        cat_groceries = ledger.create_category(user_id, "Groceries", "expense")
        cat_salary = ledger.create_category(user_id, "Salary", "income")

        # Recurring salary starting 2 months ago
        start_salary = (today.replace(day=1) - timedelta(days=45)).replace(day=1)
        recurring.create_rule(
            user_id=user_id,
            account_id=bank.id,
            label="Monthly Salary (Demo)",
            amount_paise=75_000_00,
            day_of_month=1,
            start_date=start_salary,
            category_id=cat_salary.id,
        )
        recurring.catch_up(user_id)

        # Sample expenses
        samples = [
            (bank.id, cat_rent.id, 18_000_00, 12, "Monthly flat rent", "Landlord Demo"),
            (upi.id, cat_food.id, 420_00, 5, "Filter coffee and dosa", "Corner Darshini"),
            (bank.id, cat_groceries.id, 3_250_50, 4, "Weekly vegetables and staples", "Fresh Mart"),
            (upi.id, cat_travel.id, 650_00, 3, "Metro smart card top-up", "Namma Metro"),
            (cash.id, cat_food.id, 280_00, 2, "Lunch", "Local Mess"),
            (bank.id, cat_rent.id, 1_450_00, 1, "Electricity bill", "BESCOM"),
        ]
        for idx, (acc_id, cat_id, amt, days_ago, note, payee) in enumerate(samples):
            ledger.record_expense(
                user_id=user_id,
                account_id=acc_id,
                amount_paise=amt,
                occurred_on=today - timedelta(days=days_ago),
                idempotency_key=f"demo-exp-{idx}",
                category_id=cat_id,
                note=note,
                payee=payee,
            )

        # Sample transfer
        ledger.record_transfer(
            user_id=user_id,
            from_account_id=bank.id,
            to_account_id=cash.id,
            amount_paise=2_000_00,
            occurred_on=today - timedelta(days=6),
            idempotency_key="demo-xfer-1",
            note="ATM withdrawal",
        )

    print(f"Seeded demo user '{args.username}'.")
    print(f"One-time recovery key (demo only): {created.recovery_key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
