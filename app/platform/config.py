"""Typed environment-based application configuration."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_sqlalchemy_url(url: str) -> str:
    """Ensure PostgreSQL URLs use the psycopg v3 SQLAlchemy driver."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def to_libpq_url(url: str) -> str:
    """Convert a SQLAlchemy PostgreSQL URL into a standard libpq URI."""
    for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix) :]
    return url


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "production", "test"] = "development"
    app_name: str = "Budget App"
    log_level: str = "INFO"
    timezone: str = "Asia/Kolkata"

    database_url: str = Field(..., min_length=1)
    database_direct_url: str | None = None

    db_pool_size: int = 5
    db_max_overflow: int = 5
    db_pool_recycle: int = 300

    session_secret: str = Field(..., min_length=16)
    session_ttl_seconds: int = 604_800  # 7 days
    cookie_secure: bool | None = None
    login_rate_limit_max_attempts: int = 10
    login_rate_limit_window_seconds: int = 900  # 15 minutes
    allowed_origins: str = ""

    # Backup settings (optional at runtime; required by backup.run CLI)
    backup_age_public_key: str | None = None
    backup_drive_folder_id: str | None = None
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: str | None = None
    google_oauth_refresh_token: str | None = None
    backup_keep_daily: int = 7
    backup_keep_weekly: int = 4
    backup_keep_monthly: int = 12

    @model_validator(mode="after")
    def _validate_and_normalize(self) -> Settings:
        self.database_url = normalize_sqlalchemy_url(self.database_url)
        if self.database_direct_url:
            self.database_direct_url = normalize_sqlalchemy_url(self.database_direct_url)
        if self.cookie_secure is None:
            self.cookie_secure = self.app_env == "production"
        if self.app_env == "production" and len(self.session_secret) < 32:
            raise ValueError("SESSION_SECRET must be at least 32 characters in production.")
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def effective_direct_database_url(self) -> str:
        return self.database_direct_url or self.database_url

    @property
    def parsed_allowed_origins(self) -> set[str]:
        return {o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()  # type: ignore[call-arg]
