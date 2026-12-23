from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.backup.retention import RemoteBackupFile, select_files_to_delete


@pytest.mark.unit
def test_gfs_retention_keeps_daily_weekly_monthly_separately_per_kind() -> None:
    base = datetime(2026, 12, 22, 2, 0, tzinfo=UTC)
    files: list[RemoteBackupFile] = []
    # 60 consecutive days of dumps and csvs
    for i in range(60):
        ts = base - timedelta(days=i)
        files.append(RemoteBackupFile(f"d-{i}", f"b-{i}.dump.age", "dump", ts))
        files.append(RemoteBackupFile(f"c-{i}", f"b-{i}.csv.age", "csv", ts))

    to_delete = select_files_to_delete(files, keep_daily=7, keep_weekly=4, keep_monthly=12)
    deleted_ids = {f.file_id for f in to_delete}

    # Newest 7 days of each kind are always kept
    for i in range(7):
        assert f"d-{i}" not in deleted_ids
        assert f"c-{i}" not in deleted_ids
    # Old duplicates within the same week/month are pruned
    assert len(to_delete) > 80
