# Module: `recurring`

## Purpose
Monthly recurring credit rules (days 1–28) and idempotent lazy catch-up. Depends only on `platform` and `ledger`.

## Public Interface (`app/recurring/__init__.py`)
- `RecurringService(session, ledger: LedgerService, clock)`
- `RecurringRule`, `CatchUpResult`, `preview_backfill_count`
- `recurring_router` (`/api/v1/recurring/...`)

## Decisions & Notes
- Stores `last_posted_month` (`YYYY-MM`) on each rule (Gap 3). `update_rule` and `deactivate_rule` run catch-up for that rule *before* applying changes so historical due months are posted with the old amount and edits only affect future months.
- Each posted credit uses idempotency key `recurring:{rule_id}:{YYYY-MM}`. A reversed salary entry keeps that key, so it is never re-posted (FR-23).
- `catch_up(user_id)` isolates failures per rule (FR-24): if one rule references an archived account, it logs a safe warning (rule ID only) and continues posting other rules.
- Recurring credits have `note=None` and `payee=None` because no user cipher is required.
