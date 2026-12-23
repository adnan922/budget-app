# Budget App (v1)

A personal money tracker built as a **zero-cost, production-grade modular monolith** using Python 3.12, FastAPI, PostgreSQL (Neon), Jinja2 + HTMX + Chart.js, and PWA. Designed for single-user personal use at ₹0/month today, and structured to scale cleanly into a multi-user public SaaS when needed.

## Architecture at a Glance

```mermaid
graph TD
    Browser[Phone / Laptop PWA] -->|HTTPS + Sealed Cookie| Web[web module]
    Web -->|in-process| Auth[auth module]
    Web -->|in-process| Ledger[ledger module]
    Web -->|in-process| Recurring[recurring module]
    Web -->|read-only status| Backup[backup module]
    Recurring -->|in-process| Ledger
    Backup -->|export_all_for_backup| Ledger

    Web --> Platform[platform module]
    Auth --> Platform
    Ledger --> Platform
    Recurring --> Platform
    Backup --> Platform

    Platform --> Neon[(Neon PostgreSQL)]
    GHA[GitHub Actions] -->|nightly pg_dump + age| Drive[(Google Drive)]
    GHA -->|monthly fake-data restore| CI_PG[(Throwaway Postgres)]
```

### Key System-Design Choices

| Concept | Implementation | Why |
|---|---|---|
| **Modular monolith** | 6 packages (`platform`, `ledger`, `auth`, `recurring`, `web`, `backup`), boundaries enforced by `import-linter` + AST tests, zero cross-module FKs | Clean separation without microservice hosting costs; any module can be extracted later |
| **Append-only ledger** | Whole paise (`BIGINT`), no edits/deletes, PostgreSQL trigger blocks `UPDATE`/`DELETE` on `ledger_transactions`, mistakes fixed via single-use reversals | Audit trail and exact balances; zero floating-point rounding drift |
| **Unified idempotency** | `UNIQUE (user_id, idempotency_key)` + HMAC payload hash; identical repeat returns original row, conflicting repeat returns `409` | Safe retries on weak mobile networks; reused by recurring credits (`recurring:{rule_id}:{YYYY-MM}`) |
| **Envelope encryption** | Per-user random 32-byte AES-256-GCM DEK, wrapped by Argon2id KEK (and by a one-time recovery key). Notes and payees encrypted; amounts stay plaintext for SQL aggregation | Password changes re-wrap the DEK without re-encrypting rows; session cookie carries the sealed DEK so the server holds no keys across restarts |
| **Lazy recurring catch-up** | Monthly rules (day 1–28) with `last_posted_month`; `catch_up()` runs on dashboard load (and before edits/deactivation) | Correctness never depends on a free-tier cron running on time |
| **Public-key off-platform backups** | Nightly GitHub Actions `pg_dump` + redacted CSV, encrypted with `age` **public** key, uploaded to Google Drive via OAuth (`drive.file`), GFS retention (7d/4w/12m) | CI can encrypt backups but **cannot** decrypt them; owner keeps the private key offline |
| **Multi-tenant ready** | `user_id UUID NOT NULL` on every user-owned table, required on every service/repo method, composite indexes, cross-user isolation tests per module | Single user in v1 (CLI-created, no sign-up), ready for public launch without a schema rewrite |
| **Cold-start PWA** | Service worker caches only static shell + `waking.html` (never financial data); polls `/readyz` while Render/Neon wakes | Free-tier cold starts feel intentional instead of broken |

> **Honest security note:** This app is **not** zero-knowledge. Because the server receives your password during login and temporarily holds the unwrapped DEK inside the signed/encrypted session cookie per request, a compromised app host can read notes and payees for active sessions. It protects against a leaked database snapshot, leaked backups, and offline guessing. See [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md).

## Screens

| Route | Purpose |
|---|---|
| `/login` | Sign in (username + password) |
| `/` | Dashboard: total & per-account balances, spend by category & month, last backup status, triggers `recurring.catch_up()` |
| `/add` | Record expense, credit, or transfer (hidden idempotency key; preserves input on validation error) |
| `/transactions` | Cursor-paginated history with filters and atomic single-use reversal |
| `/recurring` | Manage monthly salary/credit rules with past-start backfill preview |
| `/settings` | Create (with opening balance), rename, archive accounts; create/rename categories; change password |

Screenshots with fake data belong in `docs/screenshots/` (see `python -m scripts.seed_demo`).

## Quick Start (Local Development — No Docker Required)

1. **Create a free Neon dev project** (two databases: `budget_dev` and `budget_test`).
2. **Create a virtual environment and install dependencies:**
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate
   # Linux/macOS: source .venv/bin/activate
   pip install --upgrade pip
   pip install -e ".[dev]"
   ```
3. **Configure environment variables:**
   ```bash
   cp .env.example .env
   # Edit .env with your Neon pooled DATABASE_URL, direct DATABASE_DIRECT_URL,
   # TEST_DATABASE_URL (must contain "dev" or "test" and differ from DATABASE_URL),
   # and a generated SESSION_SECRET.
   ```
4. **Run database migrations:**
   ```bash
   alembic upgrade head
   ```
5. **Create your user (prints a one-time recovery key — store it offline!):**
   ```bash
   python -m app.auth.create_user --username yourname
   ```
6. **Start the app:**
   ```bash
   uvicorn app.main:app --reload
   ```
   Open `http://127.0.0.1:8000`.

### Optional: Seed Fake Demo Data (for screenshots)
```bash
python -m scripts.seed_demo --username demo --password DemoPassword123!
```

## Running Checks & Tests

```bash
ruff check .
ruff format --check .
lint-imports
pytest -v
```

To run only pure unit tests (no database required):
```bash
pytest -m unit -v
```

## Password Reset (Forgotten Password)

If you forget your password, reset it using the one-time recovery key printed when the user was created (this preserves access to encrypted notes and payees, rotates the recovery key, and invalidates existing sessions):

```bash
python -m app.auth.reset_password --username yourname
```

## Deployment (₹0/month)

1. Push this repository to GitHub (verify `.env` and `*.key` are ignored).
2. **Neon (free):** Create a production project; copy the pooled URL (`DATABASE_URL`) and direct URL (`DATABASE_DIRECT_URL`).
3. **Render (free):** Create a new Blueprint or Docker Web Service using `render.yaml` / `Dockerfile`. Set `DATABASE_URL`, `DATABASE_DIRECT_URL`, and `ALLOWED_ORIGINS` (`https://<your-app>.onrender.com`). `SESSION_SECRET` is auto-generated by `render.yaml`.
4. **Create your production user from your laptop** (Render free tier has no shell access):
   ```bash
   DATABASE_URL="<neon-prod-direct-url>" SESSION_SECRET="<any-temp-secret>" \
     python -m app.auth.create_user --username yourname
   ```
5. **Backups (GitHub Actions + Google Drive):**
   - Generate an `age` keypair locally (`age-keygen -o age-key.txt`). Keep **two offline copies** of the private key; never upload it to GitHub.
   - Create a Google Cloud OAuth 2.0 **Desktop** client, enable Google Drive API, set the OAuth consent screen to **In production** (avoids 7-day token expiry), and run `python -m scripts.get_drive_refresh_token --client-secrets client_secret.json` (do **not** use OAuth Playground, which revokes tokens after 24 hours).
   - Add the secrets referenced in `.github/workflows/backup.yml` to your GitHub repo (`DATABASE_URL`, `DATABASE_DIRECT_URL`, `BACKUP_AGE_PUBLIC_KEY`, `BACKUP_DRIVE_FOLDER_ID`, `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REFRESH_TOKEN`).
   - Trigger `Nightly Encrypted Backup` once manually via `workflow_dispatch`.
6. **Disaster recovery (test every 3 months with a real backup):**
   ```bash
   python -m app.backup.restore path/to/backup-YYYYMMDD.dump.age \
     "postgresql://user:pass@host/empty_db?sslmode=require" \
     --identity path/to/age-key.txt
   ```

## Documentation

- [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md) — assets, trust boundaries, honest limits, mitigations.
- [`docs/SCALING.md`](docs/SCALING.md) — step-by-step upgrade path from ₹0 personal tool to paid multi-user public launch.
- [`docs/modules/`](docs/modules/) — handoff notes for each module (`platform`, `ledger`, `auth`, `recurring`, `web`, `backup`).
