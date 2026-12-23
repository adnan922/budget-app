"""Injectable clock abstraction so domain code never calls datetime.now()."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from .config import get_settings


class Clock(Protocol):
    """Clock interface providing UTC timestamps and local dates."""

    def now(self) -> datetime:
        """Return current timezone-aware UTC datetime."""
        ...

    def today(self) -> date:
        """Return today's date in the configured local timezone."""
        ...


class SystemClock:
    """Production clock backed by the OS clock and an IANA timezone."""

    def __init__(self, timezone_name: str = "Asia/Kolkata") -> None:
        self._tz = ZoneInfo(timezone_name)

    def now(self) -> datetime:
        return datetime.now(tz=UTC)

    def today(self) -> date:
        return self.now().astimezone(self._tz).date()


class FixedClock:
    """Deterministic clock for tests."""

    def __init__(self, current_utc: datetime, timezone_name: str = "Asia/Kolkata") -> None:
        if current_utc.tzinfo is None:
            current_utc = current_utc.replace(tzinfo=UTC)
        self._now = current_utc.astimezone(UTC)
        self._tz = ZoneInfo(timezone_name)

    def now(self) -> datetime:
        return self._now

    def today(self) -> date:
        return self._now.astimezone(self._tz).date()

    def set(self, current_utc: datetime) -> None:
        if current_utc.tzinfo is None:
            current_utc = current_utc.replace(tzinfo=UTC)
        self._now = current_utc.astimezone(UTC)


def get_clock() -> Clock:
    """FastAPI dependency returning a SystemClock configured from settings."""
    return SystemClock(get_settings().timezone)
