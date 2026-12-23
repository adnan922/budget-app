"""Backup helpers: dump, redacted CSV export, age encryption, Drive upload, status query."""

from __future__ import annotations

import csv
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.ledger import LedgerService
from app.platform import Settings, to_libpq_url

from .repository import BackupRepository
from .retention import RemoteBackupFile, classify_artifact_kind
from .schemas import BackupStatus

CSV_COLUMNS = [
    "id",
    "user_id",
    "account_id",
    "category_id",
    "direction",
    "amount_paise",
    "source",
    "reverses_id",
    "transfer_id",
    "occurred_on",
    "created_at",
]


def get_last_backup_status(session: Session) -> BackupStatus | None:
    """Public read-only status for the web dashboard."""
    latest = BackupRepository(session).get_latest()
    if latest is None:
        return None
    return BackupStatus.model_validate(latest)


def export_redacted_csv(session: Session, output_path: Path) -> int:
    """Export all ledger transactions to CSV without notes or payees. Returns row count."""
    ledger = LedgerService(session, cipher=None)
    count = 0
    with output_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(CSV_COLUMNS)
        for row in ledger.export_all_for_backup():
            writer.writerow(
                [
                    str(row.id),
                    str(row.user_id),
                    str(row.account_id),
                    str(row.category_id) if row.category_id else "",
                    row.direction,
                    row.amount_paise,
                    row.source,
                    str(row.reverses_id) if row.reverses_id else "",
                    str(row.transfer_id) if row.transfer_id else "",
                    row.occurred_on.isoformat(),
                    row.created_at.isoformat(),
                ]
            )
            count += 1
    return count


def run_pg_dump(database_url: str, output_path: Path) -> None:
    """Run pg_dump in custom compressed format against a direct PostgreSQL URL."""
    libpq = to_libpq_url(database_url)
    subprocess.run(
        [
            "pg_dump",
            "--format=custom",
            "--no-owner",
            "--no-acl",
            f"--file={output_path}",
            libpq,
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def age_encrypt(input_path: Path, output_path: Path, public_key: str) -> None:
    """Encrypt a file using an age public recipient key."""
    subprocess.run(
        ["age", "-r", public_key.strip(), "-o", str(output_path), str(input_path)],
        check=True,
        capture_output=True,
        text=True,
    )


def age_decrypt(input_path: Path, output_path: Path, identity_path: Path) -> None:
    """Decrypt an age-encrypted file using the owner's private identity file."""
    subprocess.run(
        ["age", "-d", "-i", str(identity_path), "-o", str(output_path), str(input_path)],
        check=True,
        capture_output=True,
        text=True,
    )


def run_pg_restore(dump_path: Path, target_db_url: str) -> None:
    """Restore a custom-format pg_dump into a target PostgreSQL database."""
    libpq = to_libpq_url(target_db_url)
    subprocess.run(
        [
            "pg_restore",
            "--clean",
            "--if-exists",
            "--no-owner",
            "--no-acl",
            f"--dbname={libpq}",
            str(dump_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def build_drive_service(settings: Settings) -> Any:
    """Build an authenticated Google Drive v3 client using an OAuth2 refresh token."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    missing = [
        name
        for name, val in [
            ("GOOGLE_OAUTH_CLIENT_ID", settings.google_oauth_client_id),
            ("GOOGLE_OAUTH_CLIENT_SECRET", settings.google_oauth_client_secret),
            ("GOOGLE_OAUTH_REFRESH_TOKEN", settings.google_oauth_refresh_token),
        ]
        if not val
    ]
    if missing:
        raise RuntimeError(f"Missing Google Drive OAuth settings: {', '.join(missing)}")

    creds = Credentials(
        token=None,
        refresh_token=settings.google_oauth_refresh_token,
        token_uri="https://oauth2.googleapis.com/token",  # noqa: S106
        client_id=settings.google_oauth_client_id,
        client_secret=settings.google_oauth_client_secret,
        scopes=["https://www.googleapis.com/auth/drive.file"],
    )
    creds.refresh(Request())
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def upload_to_drive(drive: Any, folder_id: str, file_path: Path) -> str:
    """Upload an encrypted artifact into the configured Drive folder; returns file ID."""
    from googleapiclient.http import MediaFileUpload

    metadata = {"name": file_path.name, "parents": [folder_id]}
    media = MediaFileUpload(str(file_path), mimetype="application/octet-stream", resumable=True)
    created = drive.files().create(body=metadata, media_body=media, fields="id").execute()
    return str(created["id"])


_DRIVE_FOLDER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{5,128}$")


def validate_drive_folder_id(folder_id: str) -> str:
    cleaned = folder_id.strip()
    if not _DRIVE_FOLDER_ID_RE.match(cleaned):
        raise ValueError("BACKUP_DRIVE_FOLDER_ID must contain only alphanumeric, '_' or '-' characters.")
    return cleaned


def list_drive_backups(drive: Any, folder_id: str) -> list[RemoteBackupFile]:
    """List encrypted backup files stored inside the Drive folder."""
    results: list[RemoteBackupFile] = []
    page_token: str | None = None
    safe_folder_id = validate_drive_folder_id(folder_id)
    query = f"'{safe_folder_id}' in parents and trashed = false"
    while True:
        resp = (
            drive.files()
            .list(
                q=query,
                spaces="drive",
                fields="nextPageToken, files(id, name, createdTime)",
                pageSize=200,
                pageToken=page_token,
            )
            .execute()
        )
        for item in resp.get("files", []):
            kind = classify_artifact_kind(item["name"])
            if kind is None:
                continue
            created = datetime.fromisoformat(item["createdTime"].replace("Z", "+00:00"))
            results.append(
                RemoteBackupFile(
                    file_id=item["id"],
                    name=item["name"],
                    artifact_kind=kind,
                    created_at=created,
                )
            )
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return results
