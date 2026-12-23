"""Schemas for the auth module."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel, Field

from app.platform import UserContext


@dataclass(frozen=True, slots=True)
class CreatedUser:
    user: UserContext
    username: str
    recovery_key: str
    raw_dek: bytes


@dataclass(frozen=True, slots=True)
class AuthenticatedSession:
    user: UserContext
    username: str
    session_version: int
    dek: bytes
    cookie_token: str


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=12, max_length=256)


class AuthUserResponse(BaseModel):
    user_id: UUID
    username: str
