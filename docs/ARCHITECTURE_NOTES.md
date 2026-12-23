# Architecture v1.1 Amendments Applied in v1 Codebase

This codebase implements `ARCHITECTURE.md` v1.1 plus the confirmed PRD (Draft 1.2) decisions and gap fixes:

1. **Q1 (Budget limits):** Deferred to v1.1 as its own module.
2. **Q2 / CCR-1 (Transfers):** Added `LedgerService.record_transfer(...)`, `source="transfer"`, `transfer_id` linking both rows, distinct idempotency keys (`{key}:out`, `{key}:in`), exclusion from summaries, and atomic reversal of both legs.
3. **Q3 / CCR-2 (Opening balances):** Updated `LedgerService.create_account(...)` to accept `idempotency_key`, `opening_balance_paise=0`, and `opened_on=None`; adds `source="opening"` row excluded from summaries. Also added `rename_account` and `rename_category` (FR-9).
4. **Q4 / Gap 1 (Restore test vs. D8):** `restore-test.yml` runs `python -m app.backup.restore_test` with fake seed data and an ephemeral `age` keypair generated inside CI. CI never receives the real private key.
5. **Q5 (Forgotten password):** Added a one-time 256-bit recovery key shown once during `create_user`, stored wrapped in `recovery_wrapped_data_key` / `recovery_kdf_params`, plus `python -m app.auth.reset_password`.
6. **Q6 (Reviewer visibility):** Added `scripts/seed_demo.py`, `docs/screenshots/.gitkeep`, and Mermaid architecture diagram in `README.md`.
7. **Gap 3 (Recurring edits & past months):** Added `last_posted_month` (`YYYY-MM`) on `recurring_rules` and catch-up before `update_rule` / `deactivate_rule`.
8. **Gap 5 (Honest security summary):** Documented in `README.md` and `docs/THREAT_MODEL.md` that the app is not zero-knowledge.
9. **Gap 6 (Logout invalidation):** Added `session_version` on `auth_users`, embedded in sealed cookies and incremented on logout, password change, and recovery reset.
10. **Gap 7 (Tables without `user_id`):** Documented that both `backup_runs` and `auth_login_attempts` intentionally omit `user_id`.
