"""Three-layer safety validator ensuring tests never touch a real database (Decision D14)."""

from __future__ import annotations

from urllib.parse import urlparse


def _normalize(url: str) -> str:
    return url.strip().replace("postgres://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")


def validate_test_database_url(test_url: str | None, app_database_url: str | None) -> str:
    """Validate TEST_DATABASE_URL before running any migration or query.

    Layer 1: TEST_DATABASE_URL must be set and must NOT equal DATABASE_URL.
    Layer 2: The database name or hostname must explicitly contain 'dev' or 'test',
             and the database name must NOT contain 'prod'.
    (Layer 3 is per-run throwaway schema creation/drop in tests/conftest.py.)
    """
    if not test_url or not test_url.strip():
        raise RuntimeError("TEST_DATABASE_URL is not set. Tests refuse to fall back to DATABASE_URL.")

    norm_test = _normalize(test_url)
    if app_database_url and norm_test == _normalize(app_database_url):
        raise RuntimeError("TEST_DATABASE_URL equals DATABASE_URL. Refusing to run tests against the app database.")

    parsed = urlparse(norm_test)
    db_name = (parsed.path or "").lstrip("/").lower()
    host = (parsed.hostname or "").lower()

    if "prod" in db_name:
        raise RuntimeError(f"Refusing to run tests against database '{db_name}' because its name contains 'prod'.")
    if not any(marker in db_name or marker in host for marker in ("dev", "test")):
        raise RuntimeError(
            f"Refusing to run tests: database name '{db_name}' and host '{host}' must contain 'dev' or 'test'."
        )
    return test_url.strip()
