# Module: `platform`

## Purpose
Shared infrastructure with zero dependencies on any domain module: typed settings, SQLAlchemy engine/session factory, declarative `Base` with constraint naming conventions, `Clock` abstraction, `AppError` hierarchy, `UserContext`, `FieldCipher` protocol, structured JSON logging with secret scrubbing, and `/healthz` + `/readyz` endpoints.

## Public Interface (`app/platform/__init__.py`)
- `Settings`, `get_settings`, `normalize_sqlalchemy_url`, `to_libpq_url`
- `Base`, `get_engine`, `get_session_factory`, `get_db_session`, `session_scope`, `reset_engine_cache`
- `Clock`, `SystemClock`, `FixedClock`
- `AppError`, `NotFound`, `Conflict`, `ValidationFailed`, `Unauthorized`, `RateLimited`, `register_error_handlers`
- `UserContext`, `FieldCipher`
- `configure_logging`, `RequestIdMiddleware`, `get_request_id`
- `health_router`

## Decisions & Notes
- `FieldCipher` and `UserContext` live here (D11) so `ledger` never imports `auth`.
- `get_settings()` validates `SESSION_SECRET` length (>= 32 chars in production).
- `/healthz` checks process liveness only (never hits DB). `/readyz` executes `SELECT 1` to confirm Neon is awake.
- Open issues: none for v1.
