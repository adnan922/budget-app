# Scaling Path: ₹0 Personal App → Public Multi-User Launch

v1 is engineered to stay at **₹0/month** today while avoiding architectural dead ends when you open it to public users.

## What Is Already Multi-User & Scale-Ready in v1

- **Tenant isolation column:** Every user-owned table has `user_id UUID NOT NULL` with composite indexes (`(user_id, occurred_on DESC, created_at DESC, id DESC)` and `(user_id, account_id, occurred_on)`).
- **Cursor-based pagination:** `/transactions` uses keyset/cursor pagination instead of `OFFSET`, so page 500 stays fast even with millions of rows.
- **Stateless session payloads:** The DEK and claims live inside an AES-GCM-sealed cookie rather than in-process RAM, so you can immediately scale to multiple Uvicorn workers (`WEB_CONCURRENCY`) and multiple container replicas.
- **Connection pooling:** SQLAlchemy uses `pool_pre_ping=True`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, and `DB_POOL_RECYCLE` behind Neon's PgBouncer pooler.
- **Clean module boundaries:** Enforced by `import-linter` and AST tests with zero cross-module foreign keys. Any module (e.g. `backup`, `recurring`, or a future `ai_parser`) can move to its own worker or service cleanly.

## Step-by-Step Upgrade Checklist

| Stage | Users / Load | Changes Required | Approx. Infra Changes |
|---|---|---|---|
| **Stage 0 (Current v1)** | 1 user | None | Render free, Neon free, GitHub Actions free, Google Drive free (₹0) |
| **Stage 1: Always-on & Beta** | 10–200 users | Remove cold starts; move migrations out of container entrypoint into a pre-deploy command; enable public sign-up (`POST /api/v1/auth/register`) + email verification + per-user default categories | Render Starter (always-on, pre-deploy hook), Neon Launch, custom domain, transactional email (e.g. Resend/Postmark) |
| **Stage 2: Security Hardening for Public** | 200–2,000 users | Enable PostgreSQL **Row-Level Security (RLS)** keyed on `app.current_user_id` session variable; add **TOTP 2FA**; add **Redis** for rate limiting (replacing `auth_login_attempts` table queries) and caching `session_version` lookups; add structured error tracking (Sentry) & metrics (Prometheus/OpenTelemetry) | Managed Redis (Upstash/Render), Sentry/OTel backend |
| **Stage 3: Horizontal Scale** | 2,000–50,000+ users | Increase `WEB_CONCURRENCY` and container replicas behind a load balancer; move `recurring.catch_up` for heavy accounts and CSV/PDF exports to a background queue (RQ/Celery/Dramatiq); add optional **monthly balance snapshot** table (`ledger_snapshots`) while keeping `ledger_transactions` as the append-only source of truth; move backups from single Drive file to cloud object storage (R2/S3) + Postgres PITR | Dedicated Postgres (Neon Scale / RDS) with read replicas & PITR, worker service, S3/R2 |
| **Stage 4: Product Modules** | Any | Add `budgets` (v1.1), `ai_parser` (natural-language expense entry), `currencies` (multi-currency with FX rates), and `imports` (CSV/UPI) as new isolated packages under `app/` | Optional LLM API budget / strict rate limits |

## Code Hotspots Already Designed for Easy Swaps

1. **`app/auth/service.py` (rate limiting & session version):** Backed by `AuthRepository`. Swap to a Redis-backed repository with the same methods when request volume grows.
2. **`app/ledger/repository.py` (`get_balance`):** Currently sums `ledger_transactions` using `(user_id, account_id, occurred_on)`. When a single user exceeds ~100k transactions, add a `ledger_balance_snapshots` table and sum only rows after the latest snapshot without changing `LedgerService`'s contract.
3. **`scripts/entrypoint.sh`:** Set `SKIP_MIGRATIONS=true` once you move `alembic upgrade head` into a paid pre-deploy command, and raise `WEB_CONCURRENCY` to match CPU/RAM.
4. **Cross-cutting logging:** Already emits JSON with `request_id`; wire straight into OpenTelemetry or Datadog/Loki log drains.
