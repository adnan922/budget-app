"""CI round-trip backup & restore test using fake data and an ephemeral age keypair.

Never touches real production backups or the owner's real private key (Decision D8 / PRD Q4).

Usage:
    python -m app.backup.restore_test
"""

from __future__ import annotations

import csv
import os
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text

from app.ledger import LedgerService
from app.platform import get_settings, normalize_sqlalchemy_url, session_scope

from .restore import TABLES_TO_COUNT
from .service import age_decrypt, age_encrypt, export_redacted_csv, run_pg_dump, run_pg_restore


def _count_rows(db_url: str) -> dict[str, int]:
    engine = create_engine(normalize_sqlalchemy_url(db_url))
    counts: dict[str, int] = {}
    try:
        with engine.connect() as conn:
            for table in TABLES_TO_COUNT:
                counts[table] = int(conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one())  # noqa: S608
    finally:
        engine.dispose()
    return counts


def _generate_ephemeral_age_keypair(identity_path: Path) -> str:
    res = subprocess.run(
        ["age-keygen", "-o", str(identity_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    # age-keygen prints "Public key: age1..." to stderr
    combined = res.stdout + "\n" + res.stderr
    for line in combined.splitlines():
        if line.startswith("Public key:"):
            return line.split(":", 1)[1].strip()
    for line in identity_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# public key:"):
            return line.split(":", 1)[1].strip()
    raise RuntimeError("Could not parse public key from age-keygen output.")


def main() -> int:
    settings = get_settings()
    if settings.app_env == "production":
        print("Refusing to run restore_test in APP_ENV=production.", file=sys.stderr)
        return 1

    target_url = os.environ.get("RESTORE_TARGET_DATABASE_URL")
    if not target_url:
        print("RESTORE_TARGET_DATABASE_URL is required.", file=sys.stderr)
        return 1

    source_url = settings.effective_direct_database_url
    if source_url == target_url:
        print("Source and target database URLs must differ.", file=sys.stderr)
        return 1

    # 1. Run migrations on source DB
    subprocess.run(["alembic", "upgrade", "head"], check=True)

    # 2. Seed synthetic fake records (via LedgerService only — preserves backup module boundary)
    fake_user_id = uuid4()
    with session_scope(direct=True) as session:
        ledger = LedgerService(session, cipher=None, settings=settings)
        acc = ledger.create_account(
            fake_user_id,
            "Restore Test Bank",
            "bank",
            idempotency_key="rt-acc-1",
            opening_balance_paise=10_000_00,
            opened_on=date(2026, 1, 1),
        )
        cat = ledger.create_category(fake_user_id, "Test Groceries", "expense")
        ledger.record_expense(
            fake_user_id,
            acc.id,
            1_250_00,
            date(2026, 1, 2),
            "rt-exp-1",
            category_id=cat.id,
        )

    source_counts = _count_rows(source_url)

    # 3. Dump, export CSV, encrypt with ephemeral key, decrypt, restore into target
    with tempfile.TemporaryDirectory(prefix="budget-restore-test-") as tmp:
        tmp_dir = Path(tmp)
        identity_path = tmp_dir / "ephemeral-age-key.txt"
        pub_key = _generate_ephemeral_age_keypair(identity_path)

        dump_raw = tmp_dir / "test.dump"
        dump_enc = tmp_dir / "test.dump.age"
        dump_dec = tmp_dir / "test-restored.dump"
        csv_raw = tmp_dir / "test.csv"
        csv_enc = tmp_dir / "test.csv.age"
        csv_dec = tmp_dir / "test-restored.csv"

        run_pg_dump(source_url, dump_raw)
        with session_scope(direct=True) as session:
            csv_rows = export_redacted_csv(session, csv_raw)

        age_encrypt(dump_raw, dump_enc, pub_key)
        age_encrypt(csv_raw, csv_enc, pub_key)
        age_decrypt(dump_enc, dump_dec, identity_path)
        age_decrypt(csv_enc, csv_dec, identity_path)

        # Verify CSV header contains no note or payee columns
        with csv_dec.open("r", encoding="utf-8", newline="") as fh:
            reader = list(csv.reader(fh))
        header = reader[0]
        if "note" in header or "note_enc" in header:
            raise RuntimeError(f"Unexpected note column in redacted CSV: {header}")
        if "payee" in header or "payee_enc" in header:
            raise RuntimeError(f"Unexpected payee column in redacted CSV: {header}")
        if len(reader) - 1 != csv_rows or csv_rows != source_counts["ledger_transactions"]:
            raise RuntimeError("Redacted CSV row count does not match ledger_transactions.")

        run_pg_restore(dump_dec, target_url)

    target_counts = _count_rows(target_url)
    if source_counts != target_counts:
        print(f"Row count mismatch! source={source_counts} target={target_counts}", file=sys.stderr)
        return 1

    print(f"Restore verification passed. Counts matched: {target_counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
