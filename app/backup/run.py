"""CLI entrypoint for nightly encrypted backup to Google Drive.

Usage:
    python -m app.backup.run
"""

from __future__ import annotations

import logging
import re
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

from app.platform import SystemClock, configure_logging, get_settings, session_scope

from .models import BackupRunModel
from .repository import BackupRepository
from .retention import select_files_to_delete
from .service import (
    age_encrypt,
    build_drive_service,
    export_redacted_csv,
    list_drive_backups,
    run_pg_dump,
    upload_to_drive,
)

logger = logging.getLogger(__name__)


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    clock = SystemClock(settings.timezone)

    if not settings.backup_age_public_key:
        logger.error("backup_missing_public_key")
        return 1
    if not settings.backup_drive_folder_id:
        logger.error("backup_missing_drive_folder_id")
        return 1

    run_id = uuid4()
    started_at = clock.now()
    stamp = started_at.strftime("%Y%m%dT%H%M%SZ")

    with session_scope(direct=True) as session:
        BackupRepository(session).add(BackupRunModel(id=run_id, started_at=started_at, status="running"))

    try:
        with tempfile.TemporaryDirectory(prefix="budget-backup-") as tmp:
            tmp_dir = Path(tmp)
            dump_raw = tmp_dir / f"budget-{stamp}.dump"
            dump_enc = tmp_dir / f"budget-{stamp}.dump.age"
            csv_raw = tmp_dir / f"budget-{stamp}.csv"
            csv_enc = tmp_dir / f"budget-{stamp}.csv.age"

            run_pg_dump(settings.effective_direct_database_url, dump_raw)
            with session_scope(direct=True) as session:
                row_count = export_redacted_csv(session, csv_raw)

            age_encrypt(dump_raw, dump_enc, settings.backup_age_public_key)
            age_encrypt(csv_raw, csv_enc, settings.backup_age_public_key)
            dump_raw.unlink(missing_ok=True)
            csv_raw.unlink(missing_ok=True)

            total_bytes = dump_enc.stat().st_size + csv_enc.stat().st_size
            drive = build_drive_service(settings)
            dump_file_id = upload_to_drive(drive, settings.backup_drive_folder_id, dump_enc)
            upload_to_drive(drive, settings.backup_drive_folder_id, csv_enc)

            remote_files = list_drive_backups(drive, settings.backup_drive_folder_id)
            to_delete = select_files_to_delete(
                remote_files,
                keep_daily=settings.backup_keep_daily,
                keep_weekly=settings.backup_keep_weekly,
                keep_monthly=settings.backup_keep_monthly,
            )
            for obsolete in to_delete:
                drive.files().delete(fileId=obsolete.file_id).execute()

        with session_scope(direct=True) as session:
            run_row = session.get(BackupRunModel, run_id)
            if run_row is not None:
                run_row.status = "success"
                run_row.finished_at = clock.now()
                run_row.size_bytes = total_bytes
                run_row.drive_file_id = dump_file_id

        logger.info(
            "backup_completed",
            extra={
                "run_id": str(run_id),
                "size_bytes": total_bytes,
                "csv_rows": row_count,
                "pruned_files": len(to_delete),
            },
        )
        return 0
    except Exception as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            tool = Path(str(exc.cmd[0])).name if exc.cmd else "unknown"
            raw_err = exc.stderr if isinstance(exc.stderr, str) else ""
            redacted = re.sub(r"postgres(?:ql)?(?:\+\w+)?://\S+", "[REDACTED_URL]", raw_err)
            redacted = re.sub(r"AGE-SECRET-KEY-\S+", "[REDACTED_KEY]", redacted)
            redacted = re.sub(r"age1[0-9a-z]+", "[REDACTED_RECIPIENT]", redacted)
            redacted = " ".join(redacted.split())[:300]
            safe_err = f"CalledProcessError:{tool}:{exc.returncode}"
            logger.error(
                "backup_failed",
                extra={
                    "run_id": str(run_id),
                    "error_type": safe_err,
                    "tool": tool,
                    "returncode": exc.returncode,
                    "stderr_summary": redacted,
                },
            )
        else:
            safe_err = f"{type(exc).__name__}"
            logger.error("backup_failed", extra={"run_id": str(run_id), "error_type": safe_err})
        with session_scope(direct=True) as session:
            run_row = session.get(BackupRunModel, run_id)
            if run_row is not None:
                run_row.status = "failed"
                run_row.finished_at = clock.now()
                run_row.error = safe_err
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
