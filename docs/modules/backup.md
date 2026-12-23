# Module: `backup`

## Purpose
Nightly encrypted `pg_dump` + redacted CSV export (via `ledger.export_all_for_backup()`), `age` public-key encryption, Google Drive upload (`drive.file` scope), GFS retention (7 daily / 4 weekly / 12 monthly), local restore CLI, and CI fake-data restore verification.

## Public Interface (`app/backup/__init__.py`)
- `BackupStatus`, `get_last_backup_status` (read-only; used by `web`)

## CLI Entrypoints
- `python -m app.backup.run` (nightly job; encrypts with public key only)
- `python -m app.backup.restore <dump.age> <target-db-url> --identity <key.txt>`
- `python -m app.backup.restore_test` (CI monthly round-trip test using fake data and an ephemeral keypair — Gap 1 / Q4)

## Notes
- `backup_runs` intentionally has no `user_id` column (system-level).
- `age` CLI and `postgresql-client` (`pg_dump`/`pg_restore`) are required where backup/restore runs (installed automatically in GitHub Actions workflows).
