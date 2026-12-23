"""CLI script to create a user and print their one-time recovery key.

Usage:
    python -m app.auth.create_user --username adnan
"""

from __future__ import annotations

import argparse
import getpass
import sys

from app.platform import AppError, get_settings, session_scope

from .service import AuthService


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a Budget App user.")
    parser.add_argument("--username", required=True, help="Login username")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read password from stdin instead of prompting interactively",
    )
    args = parser.parse_args()

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Password (min 12 chars): ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("Error: passwords do not match.", file=sys.stderr)
            return 1

    settings = get_settings()
    try:
        with session_scope(direct=True) as session:
            auth = AuthService(session, settings)
            created = auth.create_user(args.username, password)
    except AppError as exc:
        print(f"Error ({exc.code}): {exc.message}", file=sys.stderr)
        return 1

    print(f"User '{created.username}' created (id={created.user.user_id}).")
    print()
    print("=== ONE-TIME RECOVERY KEY (SHOWN ONCE — STORE OFFLINE) ===")
    print(created.recovery_key)
    print("==========================================================")
    print("Without this key, encrypted notes and payees cannot be recovered if you forget your password.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
