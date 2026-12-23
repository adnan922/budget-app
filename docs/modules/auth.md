# Module: `auth`

## Purpose
Users, Argon2id authentication, envelope encryption (`AesGcmFieldCipher`), sealed session cookies with `session_version` revocation (Gap 6), one-time recovery key (Q5), DB-backed login rate limiting, CSRF protection, and security headers middleware.

## Public Interface (`app/auth/__init__.py`)
- `AuthService`, `CreatedUser`
- `get_current_user`, `get_optional_user`, `get_field_cipher`
- `auth_router` (`/api/v1/auth/...`)
- `SecurityHeadersMiddleware`, `CsrfMiddleware`, `ensure_csrf_cookie`, `CSRF_COOKIE_NAME`, `SESSION_COOKIE_NAME`

## CLI Entrypoints
- `python -m app.auth.create_user --username <name>`
- `python -m app.auth.reset_password --username <name>`

## Notes
- `auth_login_attempts` intentionally has no `user_id` column (Gap 7).
- DEK is 32 random bytes, wrapped using Argon2id + AES-256-GCM. Password change re-wraps the DEK without re-encrypting rows.
- Session cookie carries `{uid, sv, dek, exp}` sealed with AES-256-GCM using an HKDF-SHA256 key derived from `SESSION_SECRET`.
- Field ciphertext format: `b"\x01" + nonce (12B) + ciphertext_and_tag` (versioned for future rotation).
