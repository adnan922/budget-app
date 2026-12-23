"""Alembic environment supporting direct Neon URLs and throwaway test schemas."""

from __future__ import annotations

import os
import re
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool, text

# Import Base and all private module models so Alembic metadata is complete.
from app.auth import models as _auth_models  # noqa: F401
from app.backup import models as _backup_models  # noqa: F401
from app.ledger import models as _ledger_models  # noqa: F401
from app.platform import Base, normalize_sqlalchemy_url
from app.recurring import models as _recurring_models  # noqa: F401

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

_SCHEMA_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _get_url() -> str:
    override = config.get_main_option("sqlalchemy.url")
    if override:
        return normalize_sqlalchemy_url(override)
    raw = os.environ.get("DATABASE_DIRECT_URL") or os.environ.get("DATABASE_URL")
    if not raw:
        raise RuntimeError("DATABASE_DIRECT_URL or DATABASE_URL must be set for Alembic.")
    return normalize_sqlalchemy_url(raw)


def validate_schema_name(schema: str | None) -> str | None:
    if not schema:
        return None
    if not _SCHEMA_RE.match(schema):
        raise ValueError(f"Invalid PostgreSQL schema identifier: {schema!r}")
    return schema


def _get_target_schema() -> str | None:
    raw = config.attributes.get("target_schema") or os.environ.get("ALEMBIC_SCHEMA") or None
    return validate_schema_name(str(raw) if raw is not None else None)


def run_migrations_offline() -> None:
    url = _get_url()
    schema = _get_target_schema()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema=schema,
        include_schemas=False,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    schema = _get_target_schema()
    existing_conn = config.attributes.get("connection")

    if existing_conn is not None:
        if schema:
            existing_conn.execute(text(f'SET search_path TO "{schema}"'))
        context.configure(
            connection=existing_conn,
            target_metadata=target_metadata,
            version_table_schema=schema,
            include_schemas=False,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _get_url()
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        if schema:
            connection.execute(text(f'SET search_path TO "{schema}"'))
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table_schema=schema,
            include_schemas=False,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
