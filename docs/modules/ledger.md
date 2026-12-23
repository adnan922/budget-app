# Module: `ledger`

## Purpose
Append-only accounting core for accounts, categories, transactions, transfers (CCR-1), opening balances (CCR-2), atomic reversals, computed balances, cursor-paginated history, summaries, and system-level redacted backup export.

## Public Interface (`app/ledger/__init__.py`)
- `LedgerService(session, cipher: FieldCipher | None, settings=None, clock=None)`
- Schemas: `Account`, `Category`, `Transaction`, `TransactionFilters`, `Page`, `SummaryRow`, `ExportRow`
- `ledger_router` (`/api/v1/ledger/...`)

## Key Invariants
- All money is whole paise (`BIGINT`), strictly `> 0`.
- `ledger_transactions` is append-only; a PostgreSQL trigger (`trg_ledger_transactions_immutable`) rejects `UPDATE` and `DELETE`.
- `UNIQUE (user_id, idempotency_key)` + HMAC-SHA256 `request_hash`: identical retry returns the original row; mismatched retry raises `Conflict` (409).
- `reverses_id` has a partial unique index per user (`WHERE reverses_id IS NOT NULL`), so each entry can be reversed at most once. Reversing a reversal is rejected.
- Reversals copy the original `occurred_on` and `category_id` so every balance and summary (category, month, day) sums to zero.
- Transfers store two linked rows (`transfer_id`, keys `{key}:out` and `{key}:in`). Reversing either leg atomically reverses both.
- Summaries exclude `source IN ('transfer', 'opening')` and rows with `transfer_id IS NOT NULL`.
- `export_all_for_backup()` is the only non-user-scoped function and emits zero `note`/`payee` data.
