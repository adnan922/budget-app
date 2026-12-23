"""Obtain a long-lived Google OAuth2 refresh token for the narrow drive.file scope.

Run this locally instead of Google OAuth Playground (Playground tokens expire after 24h).
Make sure your OAuth consent screen is set to "In production" so the token does not
expire after 7 days.

Usage:
    python -m scripts.get_drive_refresh_token --client-secrets path/to/client_secret.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/drive.file"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a Google Drive OAuth2 refresh token.")
    parser.add_argument(
        "--client-secrets",
        type=Path,
        required=True,
        help="Path to the Desktop OAuth client JSON downloaded from Google Cloud Console",
    )
    args = parser.parse_args()

    if not args.client_secrets.is_file():
        print(f"Error: file not found: {args.client_secrets}", file=sys.stderr)
        return 1

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(args.client_secrets), SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not creds.refresh_token:
        print(
            "Error: Google did not return a refresh token. "
            "Revoke prior access at myaccount.google.com/permissions and retry.",
            file=sys.stderr,
        )
        return 1

    print("Success! Copy this refresh token into your GitHub Actions secret GOOGLE_OAUTH_REFRESH_TOKEN:")
    print()
    print(creds.refresh_token)
    print()
    print("Delete the downloaded client_secret.json or keep it outside this repository.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
