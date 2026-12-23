# Budget App: Architecture (v1.1)

This is the single source of truth. Every module chat reads it. A chat works ONLY on its own module and follows the contracts here. If a contract must change, see section 13.

---

## 1. Purpose and hard constraints

A personal budgeting app used on laptop and phone. Main goal of the project: **learn and demonstrate production-grade system design**, not feature count.

- **Cost: zero.** Every service must have a free tier we can live on. No paid plans until the owner decides.
- **Free-tier realities are design inputs:** the web service sleeps when idle, the database suspends when idle, the filesystem is ephemeral, and scheduled jobs can be delayed. Design for these; do not "fix" them with paid services.
- **Single user in v1, multi-user-ready by design** (section 6.4).
- **Public repo** (for the resume): no real data, no secrets, ever.
- **Simple first.** Things in section 14 are deliberately not built yet.

## 2. Architecture style: modular monolith

One deployable FastAPI app. Code is split into modules (Python packages) with strict boundaries. Modules talk through small public interfaces, never through each other's internals.

Why not microservices: one user, zero budget, and each extra service adds cost, deployment and failure modes with no benefit. Module boundaries give most of the design benefit; they can become services later if ever needed.

## 3. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Language / framework | Python 3.12, FastAPI | Owner's choice; typed, modern, auto API docs |
| UI | Jinja2 + HTMX + Chart.js | Server-rendered, no separate JS frontend |
| Phone + laptop | PWA (manifest + service worker) | One codebase, installable, no app store |
| Database | PostgreSQL on Neon (free) | Real transactions and constraints, which a ledger needs |
| Data access | SQLAlchemy 2.x + Alembic | Standard ORM, versioned migrations |
| Config | pydantic-settings | Typed env-based config |
| Passwords | argon2-cffi | Current recommended hash |
| Encryption | `cryptography` (AES-GCM) for fields; `age` (public-key) for backups | Field privacy; backup job can encrypt but never decrypt |
| Backup target | Google Drive API | Free, off-platform from the app |
| Hosting | Render free web service (Docker) | Free, HTTPS, deploys from GitHub |
| CI / scheduled jobs | GitHub Actions | Free tests and nightly backup |
| Quality | pytest, ruff, import-linter | Tests, lint, and **enforced module boundaries** |
| Dev / test database | A separate Neon dev project (direct, non-pooled URL); CI uses a throwaway Postgres service | Avoids heavy local Docker on a low-RAM laptop; same engine as production |

## 4. Repository layout

```
budget-app/
  app/
    main.py              # composition root: wires modules together
    platform/            # config, db, logging, errors, clock, shared types
    ledger/
    recurring/
    auth/
    web/                 # routes, templates/, static/
    backup/
  migrations/            # single Alembic history
  tests/                 # tests/<module>/...
  scripts/
  docs/                  # ARCHITECTURE.md, THREAT_MODEL.md, modules/<name>.md
  .github/workflows/     # ci.yml, backup.yml, restore-test.yml
  Dockerfile             # production image; built by CI, not necessarily locally
  pyproject.toml
  .env.example
```

Each module package has the same internal shape:

```
app/<module>/
  __init__.py      # PUBLIC interface only (what other modules may import)
  models.py        # SQLAlchemy tables (private)
  schemas.py       # pydantic types
  repository.py    # DB access (private)
  service.py       # business rules
  api.py           # thin HTTP routes (if any)
```

## 5. Modules and allowed dependencies

| # | Module | Owns | May depend on |
|---|---|---|---|
| 1 | platform | Config, DB engine/session, migrations setup, logging, error types, clock, shared interfaces, Dockerfile, CI, deploy, `/healthz` | none |
| 2 | ledger | Accounts, categories, transactions, balances, summaries, idempotency | platform |
| 3 | recurring | Recurring credit rules, catch-up logic | platform, ledger |
| 4 | auth | Users, login, sessions, rate limiting, security headers, field encryption, threat model | platform |
| 5 | web | Pages, forms, dashboard, PWA | platform, ledger, recurring, auth, backup (read-only status) |
| 6 | backup | DB dump, CSV export, encryption, Drive upload, retention, restore | platform, ledger (export function only) |

Rules (enforced in CI by import-linter):

1. A module may import only from another module's `__init__.py` (its public interface), never its models, repository or internals.
2. Dependencies only point in the directions in the table. No cycles.
3. No foreign keys across modules. `user_id` is a plain UUID in every table. Integrity is enforced by the app layer (tradeoff: no DB-level guarantee, in return for independent modules).
4. Only `app/main.py` wires modules together.

## 6. Cross-cutting conventions (all modules obey)

### 6.1 Money
Integers in **paise** (`BIGINT`). Never floats. Single currency INR in v1. Formatting happens only in the web layer.

### 6.2 Time
Timestamps are `timestamptz` stored in UTC. A transaction's `occurred_on` is a plain `DATE` in the user's local time (Asia/Kolkata in v1, from config). "Today" always comes from `platform.Clock`, never `datetime.now()`, so tests can control time.

### 6.3 IDs
UUID primary keys, generated in the app.

### 6.4 Multi-tenancy (user_id everywhere)
- Every user-owned table has `user_id UUID NOT NULL`, indexed.
- Every repository and service function takes `user_id` as a required argument. No function returns user data without it.
- Unique constraints include `user_id`.
- Every module must include a cross-user isolation test (user A can never read or change user B's data).
- v1 has no sign-up; the first user is created by a CLI script. The schema still supports many users.

### 6.5 Idempotency
- Client-generated `idempotency_key` per write (hidden form field in web, `Idempotency-Key` header in JSON API).
- Ledger enforces `UNIQUE (user_id, idempotency_key)`. A repeat with the same payload returns the original record; a repeat with a different payload returns a 409 error.
- Recurring uses keys of the form `recurring:{rule_id}:{YYYY-MM}`, so the same mechanism protects against double salary.

### 6.6 Errors
`platform.AppError(code, message, http_status)` and subclasses (`NotFound`, `Conflict`, `ValidationFailed`, `Unauthorized`). Modules raise these; platform converts them to HTTP responses. No raw exceptions leak to users.

### 6.7 Logging
Structured JSON logs, one request id per request. Never log amounts, notes, payees, passwords, keys or tokens.

### 6.8 Config and secrets
All config from environment variables via `platform.Settings`. `.env.example` lists every variable with a fake value. Secrets live only in Render env vars and GitHub Actions secrets.

### 6.9 Tables and migrations
Table names are prefixed with the module: `ledger_*`, `recurring_*`, `auth_*`, `backup_*`. One Alembic history in `migrations/`; each module adds its own revision files, named with the module prefix. Migrations must be reversible where practical.

### 6.10 API style
Business logic lives in services (in-process calls). The web module calls services directly, not over HTTP. Modules that need HTTP expose thin JSON routes under `/api/v1/<module>/`. Routes contain no business logic.

## 7. Module contracts (public interfaces)

Signatures are the contract. Internals are each module's business.

### 7.1 platform
- `get_settings() -> Settings`
- `get_db_session()`: FastAPI dependency yielding a SQLAlchemy session (pool_pre_ping on, pooled Neon URL).
- `Base`: declarative base with a naming convention for constraints.
- `Clock`: `now() -> datetime (UTC)`, `today() -> date (local)`.
- `AppError` hierarchy (6.6).
- `UserContext(user_id: UUID)`: the only "who is the user" type other modules see.
- `FieldCipher` (Protocol): `encrypt(plaintext: str) -> bytes`, `decrypt(ciphertext: bytes) -> str`. Request-scoped. Defined here so ledger never imports auth.
- `/healthz` (process alive) and `/readyz` (DB reachable).

### 7.2 ledger
`LedgerService(session, cipher: FieldCipher | None)`:
- Accounts: `create_account`, `list_accounts`, `archive_account`
- Categories: `create_category`, `list_categories`
- `record_expense(user_id, account_id, amount_paise, occurred_on, idempotency_key, category_id=None, note=None, payee=None) -> Transaction`
- `record_credit(user_id, account_id, amount_paise, occurred_on, idempotency_key, source="manual"|"recurring", category_id=None, note=None, payee=None) -> Transaction`
- `reverse(user_id, transaction_id, idempotency_key) -> Transaction` (corrections are new entries, never edits or deletes)
- `get_balance(user_id, account_id=None, as_of=None) -> int`
- `list_transactions(user_id, filters, cursor, limit) -> Page[Transaction]`
- `summarize(user_id, start, end, group_by: "category"|"month"|"day") -> list[SummaryRow]`
- `export_all_for_backup() -> Iterator[ExportRow]`: the ONE system-level (not user-scoped) function, used only by backup. Returns no encrypted fields in plaintext.

Rules: transactions are append-only. Balance is computed, never stored. Notes and payees are encrypted via `FieldCipher` before storage; if `cipher` is None they are stored as null and returned as null. Amounts, dates, accounts and categories are NOT encrypted (needed for SQL aggregation).

### 7.3 recurring
`RecurringService(session, ledger: LedgerService, clock)`:
- `create_rule(user_id, account_id, label, amount_paise, day_of_month, start_date, end_date=None, category_id=None)`; `update_rule`, `deactivate_rule`, `list_rules`
- `catch_up(user_id) -> list[Transaction]`: posts every due-but-missing credit up to today. Safe to call any number of times, from any caller, at any time.

Rules: v1 supports monthly rules only (day 1 to 28). Each credit uses idempotency key `recurring:{rule_id}:{YYYY-MM}`. Rule changes affect future periods only. Recurring credits carry no note or payee (system-posted, no encryption key available); the rule's `label` is non-sensitive plaintext. Correctness never depends on a scheduler: `catch_up` is called when the user opens the app (by web), and may optionally also be triggered by a scheduled job.

### 7.4 auth
- `get_current_user` (FastAPI dependency) -> `UserContext`; raises `Unauthorized` if not logged in.
- `get_field_cipher` (FastAPI dependency) -> `FieldCipher` for the current session.
- JSON routes: `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `POST /api/v1/auth/change-password`.
- Middleware: security headers, CSRF protection, login rate limiting.
- CLI: `python -m app.auth.create_user`.

Design: envelope encryption. A random data key is wrapped by a key derived from the user's password and stored wrapped. At login the data key is unwrapped and kept only inside a server-signed, encrypted, HttpOnly, Secure, SameSite session cookie with an expiry (the server holds no keys in memory across restarts). Password change re-wraps the data key; it does not re-encrypt data. The login page itself is rendered by web; the logic is auth's.

Open question for the auth chat: recovery if the password is forgotten (a recovery key shown once is the likely answer).

### 7.5 web
Pages: `/login`, `/` (dashboard), `/add`, `/transactions`, `/recurring`, `/settings`. Mobile-first. PWA: manifest, icons, a service worker that caches only the static shell (never financial data). Shows loading/waking state for cold starts. On dashboard load, calls `recurring.catch_up`. Dashboard shows balance, spend by category, spend by month, and last backup status. Contains no business logic.

### 7.6 backup
- `python -m app.backup.run`: creates (a) a full `pg_dump` and (b) a readable CSV of transactions (no notes/payees), encrypts both with the `age` PUBLIC key, uploads to Drive, applies retention, records a row in `backup_runs`.
- `python -m app.backup.restore <file> <target-db-url>`: decrypts (needs the private key, supplied by the owner locally) and restores.
- `get_last_backup_status() -> BackupStatus | None` (public, read-only; used by web).
- Retention: 7 daily, 4 weekly, 12 monthly (tunable).
- Monthly `restore-test.yml`: restores the latest backup into a throwaway Postgres in CI and checks row counts. A backup that has never been restored does not count as a backup.

`backup_runs` is the only table not scoped by `user_id` (system-level), by design.

## 8. Data model summary

| Table | Key columns |
|---|---|
| `ledger_accounts` | id, user_id, name, type (cash/bank/wallet), archived |
| `ledger_categories` | id, user_id, name, kind (expense/income) |
| `ledger_transactions` | id, user_id, account_id, category_id?, direction (in/out), amount_paise (>0), source (manual/recurring/reversal), reverses_id?, occurred_on, created_at, note_enc?, payee_enc?, idempotency_key; UNIQUE (user_id, idempotency_key) |
| `recurring_rules` | id, user_id, account_id, category_id?, label, amount_paise, day_of_month, start_date, end_date?, active |
| `auth_users` | id, username, password_hash, wrapped_data_key, kdf_params, created_at, active |
| `auth_login_attempts` | id, username, ip, at (for rate limiting) |
| `backup_runs` | id, started_at, finished_at, status, size_bytes, drive_file_id, error |

## 9. Security summary (full version lives in docs/THREAT_MODEL.md, written by the auth chat)

What the host (Render/Neon/GitHub) can see: amounts, dates, categories, account names. What it cannot read: notes and payees (app-level encrypted with a key it never stores) and backups (public-key encrypted, private key only with the owner). This split is deliberate: encrypting amounts would break SQL aggregation. Documented honestly in the threat model.

## 10. Deployment and operations

- GitHub (public) -> GitHub Actions CI (ruff, import-linter, pytest against a Postgres service) -> Render builds the Docker image and deploys.
- Render free web service, Neon free Postgres (use the pooled connection string).
- Migrations run at container start (`alembic upgrade head && uvicorn ...`), since Render's pre-deploy command is a paid feature (verify).
- Scheduled jobs on GitHub Actions: nightly backup, monthly restore test.
- No custom domain (use the `onrender.com` URL; HTTPS included).
- CI builds the Docker image on every push, so a broken Dockerfile is caught before Render sees it.
- **Test database safety (three layers):** (1) tests read `TEST_DATABASE_URL`, never `DATABASE_URL`, and refuse to start if they are equal; (2) tests refuse to run unless the database name/project is clearly marked as dev or test; (3) each test run creates a throwaway schema (e.g. `test_ab12cd`), runs migrations inside it, and drops it afterward. The same code works on the Neon dev project and on CI's Postgres service.
- Tests and migrations use the direct (non-pooled) Neon URL; only the running app uses the pooled URL.

## 11. Known risks and things to verify (do not assume)

- Render free tier: sleeps after ~15 min idle (cold start about a minute); free instance hours are limited; terms can change.
- Neon: compute suspends when idle; connections drop. Use `pool_pre_ping` and the pooled URL.
- GitHub Actions: scheduled runs can be delayed; scheduled workflows in public repos can be auto-disabled after a long period of no repo activity. Check free-minute limits for private repos.
- Google Drive: service accounts have no storage quota on personal Drive. Plan: OAuth refresh token with the narrow `drive.file` scope. OAuth apps left in "Testing" status can have refresh tokens that expire after about 7 days; set the app to production status (verify current behavior).
- `pg_dump` client version must be compatible with Neon's Postgres version.
- Neon dev project: check the current free plan for how many projects are allowed and what the monthly compute limit is. Test runs consume compute hours, and the first run after idle is slow.
- Pooled Neon URLs (PgBouncer) can misbehave with session-level settings such as `search_path`; verify and use the direct URL for tests and migrations.
- Free-tier prices and limits change: re-verify before relying on them.

## 12. Build order

Platform -> Ledger -> Auth -> Recurring -> Web -> Backup (Backup can start after Ledger exists).

During early work, modules use fakes: ledger tests use a fake `FieldCipher`; web tests can use fake services.

**Definition of done for any module:** code in its package only; tests passing including a user-isolation test; import-linter passing; contract section of this file satisfied; a short `docs/modules/<name>.md` handoff note written (what exists, how to run it, decisions made, open issues).

## 13. Working agreement for module chats

1. A chat works only on its module. It may read this file and other modules' handoff notes, but does not write code for another module.
2. If a chat needs a change to another module's contract, it does NOT work around it. It writes a **Contract Change Request** (what, why, proposed signature, impact) for the owner to carry to the right chat, and the owner updates this file's version number.
3. The owner updates this file and adds handoff notes to Project knowledge after each module is done. Chats cannot see each other's work otherwise.
4. Decisions made go in the decision log below.
5. Teach as you build: explain the design reasoning and tradeoffs in plain language, one concept at a time. Ask the owner before major decisions. Keep steps small.

## 14. Deliberately deferred (roadmap, not v1)

2FA (TOTP), offline entry queue, n8n automations, AI expense parsing, bank/UPI import, sign-up flow, Postgres row-level security, job queue, caching layer, monitoring dashboards, paid always-on hosting.

## 15. Decision log

| # | Decision | Reason |
|---|---|---|
| D1 | Modular monolith | One user, zero budget, learn boundaries |
| D2 | user_id on every table, no sign-up in v1 | Multi-user-ready without building it |
| D3 | Money as integer paise; append-only ledger; computed balance | Correctness and audit trail |
| D4 | Single idempotency mechanism in ledger, reused by recurring | One place to get it right |
| D5 | Lazy catch-up for recurring credits, no dependency on cron | Free-tier hosting sleeps |
| D6 | Envelope encryption; data key in sealed session cookie | No server-held keys across restarts |
| D7 | Only notes and payees encrypted in DB; amounts in plaintext | Needed for SQL aggregation |
| D8 | Backups: public-key (age) encryption in CI | CI can encrypt but never decrypt |
| D9 | GitHub Actions for scheduled jobs | Render cron jobs are not free (verify) |
| D10 | No cross-module foreign keys | Independent modules; enforced by app layer |
| D11 | FieldCipher and UserContext defined in platform | Avoid ledger -> auth dependency |
| D12 | Public repo, no real data | Resume visibility |
| D13 | Dev database is a separate Neon project, not local Docker | 8 GB RAM laptop; Docker Desktop too heavy |
| D14 | Test isolation: TEST_DATABASE_URL, name check, schema per run | Tests must never touch real data |
