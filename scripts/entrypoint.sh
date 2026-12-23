#!/usr/bin/env sh
set -eu

# Run Alembic migrations at container start (Render free tier has no pre-deploy hook).
# Uses DATABASE_DIRECT_URL if configured (recommended for Neon), otherwise DATABASE_URL.
if [ "${SKIP_MIGRATIONS:-false}" != "true" ]; then
  echo "Running database migrations..."
  alembic upgrade head
fi

# Single worker on free tier to fit 512 MB RAM; override WEB_CONCURRENCY when scaling up.
WORKERS="${WEB_CONCURRENCY:-1}"
echo "Starting uvicorn on port ${PORT:-8000} with ${WORKERS} worker(s)..."
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --workers "${WORKERS}" \
  --proxy-headers \
  --forwarded-allow-ips="*"
