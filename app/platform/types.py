"""Shared cross-module types and protocols (no domain dependencies)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class UserContext:
    """Minimal authenticated user identity exposed to domain modules."""

    user_id: UUID


class FieldCipher(Protocol):
    """Request-scoped authenticated encryption interface for sensitive fields."""

    def encrypt(self, plaintext: str) -> bytes:
        """Encrypt UTF-8 plaintext into authenticated ciphertext bytes."""
        ...

    def decrypt(self, ciphertext: bytes) -> str:
        """Decrypt authenticated ciphertext bytes back to UTF-8 plaintext."""
        ...
