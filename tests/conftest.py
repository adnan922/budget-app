"""Pytest fixtures with three-layer PostgreSQL isolation and fake FieldCipher."""

from __future__ import annotations

import os
from collections.abc import Iterator

try:
    from dotenv import load_dotenv

    load_dotenv(override=False)
except ImportError:
    pass

# Safe fallback defaults so `pytest -m unit` never crashes if `.env` is absent.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused:unused@localhost:5432/budget_unused")
os.environ.setdefault("SESSION_SECRET", "test-only-session-secret-0123456789abcdef0123456789")
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.platform import FixedClock, Settings, normalize_sqlalchemy_url

from .db_safety import validate_test_database_url

REPO_ROOT = Path(__file__).resolve().parent.parent


class FakeCipher:
    """Deterministic reversible fake cipher for unit/ledger tests (never use in prod)."""

    def __init__(self, prefix: bytes = b"ENC:") -> None:
        self._prefix = prefix

    def encrypt(self, plaintext: str) -> bytes:
        return self._prefix + plaintext.encode("utf-8")[::-1]

    def decrypt(self, ciphertext: bytes) -> str:
        if not ciphertext.startswith(self._prefix):
            raise ValueError("Invalid fake ciphertext.")
        return ciphertext[len(self._prefix) :][::-1].decode("utf-8")


@pytest.fixture
def fake_cipher() -> FakeCipher:
    return FakeCipher()


@pytest.fixture
def fixed_clock() -> FixedClock:
    return FixedClock(datetime(2026, 6, 15, 6, 0, 0, tzinfo=UTC), timezone_name="Asia/Kolkata")


@pytest.fixture(scope="session")
def test_db_url() -> str:
    return validate_test_database_url(
        os.environ.get("TEST_DATABASE_URL"),
        os.environ.get("DATABASE_URL"),
    )


@pytest.fixture(scope="session")
def test_settings(test_db_url: str) -> Settings:
    return Settings(
        app_env="test",
        database_url=test_db_url,
        database_direct_url=test_db_url,
        session_secret="test-only-session-secret-0123456789abcdef0123456789",
        cookie_secure=False,
        timezone="Asia/Kolkata",
        login_rate_limit_max_attempts=3,
        login_rate_limit_window_seconds=900,
    )


@pytest.fixture(scope="session")
def migrated_engine(test_db_url: str) -> Iterator[tuple[Engine, str]]:
    """Layer 3 safety: create a throwaway schema, run Alembic migrations, drop on exit."""
    schema = f"test_{uuid4().hex[:8]}"
    engine = create_engine(normalize_sqlalchemy_url(test_db_url), future=True)

    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))

    try:
        alembic_cfg = Config(str(REPO_ROOT / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        alembic_cfg.set_main_option("sqlalchemy.url", normalize_sqlalchemy_url(test_db_url))
        alembic_cfg.attributes["target_schema"] = schema
        with engine.connect() as conn:
            alembic_cfg.attributes["connection"] = conn
            command.upgrade(alembic_cfg, "head")
            conn.commit()
        yield engine, schema
    finally:
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()


@pytest.fixture
def db_session(migrated_engine: tuple[Engine, str]) -> Iterator[Session]:
    """Yield a session wrapped in a rolled-back outer transaction (no DELETEs needed)."""
    engine, schema = migrated_engine
    conn = engine.connect()
    outer_tx = conn.begin()
    conn.execute(text(f'SET search_path TO "{schema}"'))
    session = Session(
        bind=conn,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    try:
        yield session
    finally:
        session.close()
        outer_tx.rollback()
        conn.close()
