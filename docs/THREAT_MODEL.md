# Threat Model

## 1. Assets

1. **Financial integrity:** Balances, amounts, dates, and append-only ledger history.
2. **Sensitive metadata:** Transaction notes and payees (who you paid and why).
3. **Authentication & recovery credentials:** Passwords, Argon2id hashes, session cookies, and one-time recovery keys.
4. **Backups:** Encrypted full PostgreSQL dumps and redacted CSV exports in Google Drive.

## 2. What Can Each Party See?

| Party | Can see | Cannot see |
|---|---|---|
| **Database host (Neon)** | Amounts, dates, account names, categories, usernames, `user_id`s, recurring rule labels | Plaintext notes and payees (AES-256-GCM encrypted with per-user DEK), plaintext passwords |
| **App host (Render)** | Everything transiently during an authenticated request (because the password arrives at login and the DEK is unwrapped per request) | Data at rest for logged-out users after a restart (no DEK stored in memory or DB); backups in Drive |
| **CI (GitHub Actions)** | Metadata during backup dump (runs `pg_dump` over TLS) | Plaintext notes/payees; contents of encrypted backups after upload (`age` private key is never stored in CI) |
| **Google Drive** | Encrypted `.age` blobs and filenames/timestamps | Any database or CSV contents |
| **Public repo viewers** | Source code, migrations, tests, docs, fake-data screenshots | Any real data, secrets, or credentials |

## 3. Honest Boundary: NOT Zero-Knowledge

This system is **not** zero-knowledge. Because it is a server-rendered web application, the server receives the user's password on `POST /login` and decrypts the sealed session cookie (containing the DEK) on each authenticated request to render notes and payees.

- **Protected against:** Leaked database dumps, stolen Neon credentials (notes/payees remain ciphertext), leaked Google Drive backups (protected by `age` public-key encryption), offline password cracking (Argon2id), stolen old session cookies after logout/password change (`session_version` check).
- **Not protected against:** A malicious or compromised Render container/runtime that hooks Python memory during login or active requests. Do not market or describe this project as "zero-knowledge."

## 4. Threats & Mitigations

| Threat | Mitigation |
|---|---|
| **Silent tampering with past entries** | Append-only ledger; no update/delete APIs; PostgreSQL trigger blocks `UPDATE` and `DELETE` on `ledger_transactions`. |
| **Brute-force login** | Argon2id password hashing + per-username and per-IP sliding-window rate limit stored in `auth_login_attempts` (default 10 failures per 15 min). |
| **Copied session cookie reused after logout** | Per-user `session_version` column on `auth_users`, embedded in the sealed cookie and verified on every request. Incremented on logout, password change, and recovery reset. |
| **Cross-site request forgery (CSRF)** | `SameSite=Lax` cookie + CSRF token verified via double-submit cookie & form field/`X-CSRF-Token` header on all mutating routes. |
| **XSS stealing session cookie** | Session cookie is `HttpOnly`, `Secure` (in production), `SameSite=Lax`. Jinja2 autoescaping is enabled. Strict CSP (`script-src 'self' https://cdn.jsdelivr.net`), no inline scripts. |
| **Sensitive data in logs** | Structured JSON logger scrubs forbidden keys (`amount`, `note`, `payee`, `password`, `key`, `token`, `secret`, `cookie`, `authorization`). Error handlers never return raw stack traces. |
| **Cross-user data leakage** | Every user-owned table has `user_id NOT NULL`; every repository/service method requires `user_id`; every module has cross-user isolation tests. (Postgres RLS is planned before public launch.) |
| **Duplicate charges on flaky mobile network** | Client-generated UUID `idempotency_key` + `UNIQUE (user_id, idempotency_key)` + HMAC payload hash (`409 Conflict` on mismatch). |
| **CI decrypting real backups** | `backup.yml` only receives `BACKUP_AGE_PUBLIC_KEY`. `restore-test.yml` uses fake seed data and an ephemeral `age` keypair generated inside the run. |
| **Forgotten password locking out encrypted notes** | One-time 256-bit recovery key shown once at account creation wraps a second copy of the DEK (`recovery_wrapped_data_key`). |
| **Tests touching production DB** | Three-layer safety in `tests/conftest.py`: uses `TEST_DATABASE_URL` (never equal to `DATABASE_URL`), requires `dev`/`test` in DB name/host, creates and drops a throwaway schema per run. |

## 5. Residual Risks & Operational Hygiene

- Losing both the password and the recovery key permanently makes encrypted notes and payees unrecoverable.
- Losing the `age` private key permanently makes all Drive backups unrecoverable; store at least two offline copies.
- Both `backup_runs` and `auth_login_attempts` intentionally omit `user_id` (system-level tables).
