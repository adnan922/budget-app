"""Envelope encryption, field cipher, session cookie sealing, and password hashing."""

from __future__ import annotations

import base64
import json
import os
import secrets
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_FIELD_VERSION = b"\x01"
_NONCE_LEN = 12
_DEK_LEN = 32
_SESSION_HKDF_INFO = b"budget-app-session-seal-v1"

DEFAULT_ARGON2_TIME_COST = 3
DEFAULT_ARGON2_MEMORY_COST = 65_536  # 64 MiB
DEFAULT_ARGON2_PARALLELISM = 4
DEFAULT_ARGON2_HASH_LEN = 32


def generate_dek() -> bytes:
    """Generate a fresh 256-bit random data encryption key."""
    return os.urandom(_DEK_LEN)


def generate_recovery_key() -> str:
    """Generate a human-transcribable 256-bit one-time recovery key (grouped base32)."""
    raw = secrets.token_bytes(32)
    encoded = base64.b32encode(raw).decode("ascii").rstrip("=")
    # 52 base32 chars -> groups of 4: XXXX-XXXX-...
    return "-".join(encoded[i : i + 4] for i in range(0, len(encoded), 4))


def normalize_recovery_key(key: str) -> str:
    """Strip whitespace/hyphens and uppercase a user-entered recovery key."""
    return "".join(ch for ch in key.strip().upper() if ch not in {"-", " ", "\t", "\n"})


def wrap_dek_with_key(dek: bytes, kek: bytes) -> bytes:
    """Wrap a DEK using AES-256-GCM with the supplied 32-byte KEK."""
    if len(kek) != 32:
        raise ValueError("KEK must be 32 bytes.")
    nonce = os.urandom(_NONCE_LEN)
    ct = AESGCM(kek).encrypt(nonce, dek, None)
    return _FIELD_VERSION + nonce + ct


def unwrap_dek_with_key(wrapped: bytes, kek: bytes) -> bytes:
    """Unwrap a DEK using AES-256-GCM. Raises InvalidTag on wrong key or tampering."""
    if len(wrapped) < 1 + _NONCE_LEN + 16 or wrapped[:1] != _FIELD_VERSION:
        raise InvalidTag("Unsupported or truncated wrapped key format.")
    nonce = wrapped[1 : 1 + _NONCE_LEN]
    ct = wrapped[1 + _NONCE_LEN :]
    return AESGCM(kek).decrypt(nonce, ct, None)


class AesGcmFieldCipher:
    """Request-scoped AES-256-GCM field cipher implementing platform.FieldCipher."""

    def __init__(self, dek: bytes) -> None:
        if len(dek) != _DEK_LEN:
            raise ValueError("DEK must be 32 bytes.")
        self._aesgcm = AESGCM(dek)

    def encrypt(self, plaintext: str) -> bytes:
        nonce = os.urandom(_NONCE_LEN)
        ct = self._aesgcm.encrypt(nonce, plaintext.encode("utf-8"), _FIELD_VERSION)
        return _FIELD_VERSION + nonce + ct

    def decrypt(self, ciphertext: bytes) -> str:
        if len(ciphertext) < 1 + _NONCE_LEN + 16:
            raise ValueError("Ciphertext is truncated.")
        version = ciphertext[:1]
        if version != _FIELD_VERSION:
            raise ValueError("Unsupported ciphertext version.")
        nonce = ciphertext[1 : 1 + _NONCE_LEN]
        ct = ciphertext[1 + _NONCE_LEN :]
        return self._aesgcm.decrypt(nonce, ct, version).decode("utf-8")


class SessionSealer:
    """Seals and opens session cookie payloads using HKDF-SHA256 + AES-256-GCM."""

    def __init__(self, session_secret: str) -> None:
        key = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=_SESSION_HKDF_INFO,
        ).derive(session_secret.encode("utf-8"))
        self._aesgcm = AESGCM(key)

    def seal(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        nonce = os.urandom(_NONCE_LEN)
        ct = self._aesgcm.encrypt(nonce, raw, _FIELD_VERSION)
        return base64.urlsafe_b64encode(_FIELD_VERSION + nonce + ct).decode("ascii")

    def open(self, token: str) -> dict[str, Any]:
        """Decrypt and parse a sealed cookie token. Raises ValueError on failure."""
        try:
            blob = base64.urlsafe_b64decode(token.encode("ascii"))
            if len(blob) < 1 + _NONCE_LEN + 16 or blob[:1] != _FIELD_VERSION:
                raise ValueError("Invalid token version or length.")
            nonce = blob[1 : 1 + _NONCE_LEN]
            ct = blob[1 + _NONCE_LEN :]
            raw = self._aesgcm.decrypt(nonce, ct, _FIELD_VERSION)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Invalid session payload.")
            return data
        except Exception as exc:
            raise ValueError("Invalid or tampered session token.") from exc


def _get_password_hasher() -> Any:
    from argon2 import PasswordHasher

    return PasswordHasher(
        time_cost=DEFAULT_ARGON2_TIME_COST,
        memory_cost=DEFAULT_ARGON2_MEMORY_COST,
        parallelism=DEFAULT_ARGON2_PARALLELISM,
        hash_len=DEFAULT_ARGON2_HASH_LEN,
    )


def hash_password(password: str) -> str:
    """Hash a password using Argon2id."""
    return str(_get_password_hasher().hash(password))


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a password against an Argon2id hash in constant time."""
    from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

    try:
        return bool(_get_password_hasher().verify(password_hash, password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def derive_kek(secret: str, kdf_params: dict[str, Any] | None = None) -> tuple[bytes, dict[str, Any]]:
    """Derive a 32-byte KEK from a password or recovery key using Argon2id."""
    from argon2.low_level import Type, hash_secret_raw

    if kdf_params is None:
        salt = os.urandom(16)
        params: dict[str, Any] = {
            "algo": "argon2id",
            "salt_b64": base64.b64encode(salt).decode("ascii"),
            "time_cost": DEFAULT_ARGON2_TIME_COST,
            "memory_cost": DEFAULT_ARGON2_MEMORY_COST,
            "parallelism": DEFAULT_ARGON2_PARALLELISM,
        }
    else:
        if kdf_params.get("algo") != "argon2id":
            raise ValueError("Unsupported KDF algorithm.")
        params = dict(kdf_params)
        salt = base64.b64decode(params["salt_b64"].encode("ascii"))

    kek = hash_secret_raw(
        secret=secret.encode("utf-8"),
        salt=salt,
        time_cost=int(params["time_cost"]),
        memory_cost=int(params["memory_cost"]),
        parallelism=int(params["parallelism"]),
        hash_len=32,
        type=Type.ID,
    )
    return kek, params
