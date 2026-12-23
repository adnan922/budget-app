"""CLI entrypoint to decrypt and restore an encrypted pg_dump locally.

Usage:
    python -m app.backup.restore path/to/budget-20261222.dump.age \
        "postgresql://user:pass@host/empty_db?sslmode=require" \
        --identity path/to/age-key.txt
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine, text

from app.platform import normalize_sqlalchemy_url

from .service import age_decrypt, run_pg_restore

TABLES_TO_COUNT = [
    "auth_users",
    "ledger_accounts",
    "ledger_categories",
    "ledger_transactions",
    "recurring_rules",
    "backup_runs",
]


def print_row_counts(target_db_url: str) -> dict[str, int]:
    engine = create_engine(normalize_sqlalchemy_url(target_db_url))
    counts: dict[str, int] = {}
    try:
        with engine.connect() as conn:
            for table in TABLES_TO_COUNT:
                cnt = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()  # noqa: S608
                counts[table] = int(cnt)
                print(f"  {table}: {cnt}")
    finally:
        engine.dispose()
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Decrypt and restore a Budget App backup.")
    parser.add_argument("encrypted_file", type=Path, help="Path to .dump.age file")
    parser.add_argument("target_db_url", help="Target PostgreSQL connection URL (direct)")
    parser.add_argument(
        "--identity",
        type=Path,
        required=True,
        help="Path to the local age private key file",
    )
    args = parser.parse_args()

    if not args.encrypted_file.is_file():
        print(f"Error: backup file not found: {args.encrypted_file}", file=sys.stderr)
        return 1
    if not args.identity.is_file():
        print(f"Error: identity key file not found: {args.identity}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="budget-restore-") as tmp:
        decrypted_dump = Path(tmp) / "restore.dump"
        print("Decrypting backup with age...")
        age_decrypt(args.encrypted_file, decrypted_dump, args.identity)
        print("Restoring into target PostgreSQL database...")
        run_pg_restore(decrypted_dump, args.target_db_url)
        decrypted_dump.unlink(missing_ok=True)

    print("Restore complete. Restored row counts:")
    print_row_counts(args.target_db_url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
