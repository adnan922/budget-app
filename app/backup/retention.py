"""Pure Grandfather-Father-Son (GFS) backup retention logic."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True, slots=True)
class RemoteBackupFile:
    file_id: str
    name: str
    artifact_kind: str  # "dump" or "csv"
    created_at: datetime


def classify_artifact_kind(filename: str) -> str | None:
    if filename.endswith(".dump.age"):
        return "dump"
    if filename.endswith(".csv.age"):
        return "csv"
    return None


def select_files_to_delete(
    files: list[RemoteBackupFile],
    *,
    keep_daily: int = 7,
    keep_weekly: int = 4,
    keep_monthly: int = 12,
) -> list[RemoteBackupFile]:
    """Return backup files eligible for deletion under GFS retention.

    Retention is applied independently per `artifact_kind` (dump vs csv).
    For each bucket (day, ISO week, month), the newest file is retained.
    """
    by_kind: dict[str, list[RemoteBackupFile]] = {}
    for f in files:
        by_kind.setdefault(f.artifact_kind, []).append(f)

    to_delete: list[RemoteBackupFile] = []
    for group in by_kind.values():
        ordered = sorted(
            group,
            key=lambda f: f.created_at.astimezone(UTC) if f.created_at.tzinfo else f.created_at.replace(tzinfo=UTC),
            reverse=True,
        )
        keep_ids: set[str] = set()
        seen_days: set[tuple[int, int, int]] = set()
        seen_weeks: set[tuple[int, int]] = set()
        seen_months: set[tuple[int, int]] = set()

        for item in ordered:
            ts = item.created_at.astimezone(UTC) if item.created_at.tzinfo else item.created_at.replace(tzinfo=UTC)
            day_key = (ts.year, ts.month, ts.day)
            iso = ts.isocalendar()
            week_key = (iso.year, iso.week)
            month_key = (ts.year, ts.month)

            kept = False
            if day_key not in seen_days and len(seen_days) < keep_daily:
                seen_days.add(day_key)
                kept = True
            if week_key not in seen_weeks and len(seen_weeks) < keep_weekly:
                seen_weeks.add(week_key)
                kept = True
            if month_key not in seen_months and len(seen_months) < keep_monthly:
                seen_months.add(month_key)
                kept = True

            if kept:
                keep_ids.add(item.file_id)

        for item in ordered:
            if item.file_id not in keep_ids:
                to_delete.append(item)

    return to_delete
