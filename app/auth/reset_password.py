"""CLI script to reset a forgotten password using the one-time recovery key.

Usage:
    python -m app.auth.reset_password --username adnan
"""

from __future__ import annotations

import argparse
import getpass
import sys

from app.platform import AppError, get_settings, session_scope

from .service import AuthService


def main() -> int:
    parser = argparse.ArgumentParser(description="Reset a Budget App user's password via recovery key.")
    parser.add_argument("--username", required=True, help="Login username")
    args = parser.parse_args()

    recovery_key = getpass.getpass("Recovery key: ")
    new_password = getpass.getpass("New password (min 12 chars): ")
    confirm = getpass.getpass("Confirm new password: ")
    if new_password != confirm:
        print("Error: passwords do not match.", file=sys.stderr)
        return 1

    settings = get_settings()
    try:
        with session_scope(direct=True) as session:
            auth = AuthService(session, settings)
            next_key = auth.reset_password_with_recovery_key(args.username, recovery_key, new_password)
    except AppError as exc:
        print(f"Error ({exc.code}): {exc.message}", file=sys.stderr)
        return 1

    print("Password reset successful. Existing sessions have been invalidated.")
    print()
    print("=== NEW ONE-TIME RECOVERY KEY (REPLACES OLD KEY) ===")
    print(next_key)
    print("====================================================")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
