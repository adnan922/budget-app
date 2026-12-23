from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.backup import get_last_backup_status
from app.backup.models import BackupRunModel
from app.backup.repository import BackupRepository
from app.backup.service import export_redacted_csv
from app.ledger import LedgerService
from app.platform import FixedClock, Settings
from tests.conftest import FakeCipher


@pytest.mark.integration
def test_backup_export_omits_notes_and_payees_and_status_reads_latest(
    db_session: Session,
    fake_cipher: FakeCipher,
    test_settings: Settings,
    fixed_clock: FixedClock,
    tmp_path: Path,
) -> None:
    assert get_last_backup_status(db_session) is None

    uid = uuid4()
    ledger = LedgerService(db_session, fake_cipher, settings=test_settings, clock=fixed_clock)
    acc = ledger.create_account(uid, "Bank", "bank", "bk-1")
    ledger.record_expense(uid, acc.id, 100_00, date(2026, 6, 1), "bk-e1", note="TOPSECRET", payee="CIA")

    csv_path = tmp_path / "export.csv"
    count = export_redacted_csv(db_session, csv_path)
    assert count == 1
    content = csv_path.read_text(encoding="utf-8")
    assert "TOPSECRET" not in content
    assert "CIA" not in content
    rows = list(csv.reader(content.splitlines()))
    assert "note" not in rows[0] and "payee" not in rows[0]

    BackupRepository(db_session).add(
        BackupRunModel(
            id=uuid4(),
            started_at=fixed_clock.now(),
            finished_at=fixed_clock.now(),
            status="success",
            size_bytes=4096,
            drive_file_id="drive-123",
        )
    )
    status = get_last_backup_status(db_session)
    assert status is not None
    assert status.status == "success"
    assert status.drive_file_id == "drive-123"
