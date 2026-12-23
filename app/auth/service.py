"""Authentication, envelope encryption, recovery, and rate-limiting service."""

from __future__ import annotations

import base64
import logging
import re
from datetime import timedelta
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidTag
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.platform import (
    Clock,
    Conflict,
    FieldCipher,
    NotFound,
    RateLimited,
    Settings,
    SystemClock,
    Unauthorized,
    UserContext,
    ValidationFailed,
    get_settings,
)

from .crypto import (
    AesGcmFieldCipher,
    SessionSealer,
    derive_kek,
    generate_dek,
    generate_recovery_key,
    hash_password,
    normalize_recovery_key,
    unwrap_dek_with_key,
    verify_password,
    wrap_dek_with_key,
)
from .models import LoginAttemptModel, UserModel
from .repository import AuthRepository
from .schemas import AuthenticatedSession, CreatedUser

logger = logging.getLogger(__name__)

_USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,62}$")
_MIN_PASSWORD_LEN = 12
_DUMMY_PASSWORD_HASH: str | None = None


def _get_dummy_password_hash() -> str:
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = hash_password("dummy-timing-equalizer-password-value")
    return _DUMMY_PASSWORD_HASH


class AuthService:
    def __init__(
        self,
        session: Session,
        settings: Settings | None = None,
        clock: Clock | None = None,
    ) -> None:
        self._session = session
        self._repo = AuthRepository(session)
        self._settings = settings or get_settings()
        self._clock = clock or SystemClock(self._settings.timezone)
        self._sealer = SessionSealer(self._settings.session_secret)

    def _normalize_username(self, username: str) -> str:
        return username.strip().lower()

    def _validate_password(self, password: str) -> None:
        if len(password) < _MIN_PASSWORD_LEN:
            raise ValidationFailed(f"Password must be at least {_MIN_PASSWORD_LEN} characters long.")
        if len(password) > 256:
            raise ValidationFailed("Password is too long.")

    def build_cipher_for_dek(self, dek: bytes) -> FieldCipher:
        return AesGcmFieldCipher(dek)

    def _seal_for_user(self, user: UserModel, dek: bytes) -> str:
        exp = int((self._clock.now() + timedelta(seconds=self._settings.session_ttl_seconds)).timestamp())
        return self._sealer.seal(
            {
                "uid": str(user.id),
                "u": user.username,
                "sv": user.session_version,
                "dek": base64.b64encode(dek).decode("ascii"),
                "exp": exp,
            }
        )

    def create_user(self, username: str, password: str) -> CreatedUser:
        norm = self._normalize_username(username)
        if not _USERNAME_RE.match(norm):
            raise ValidationFailed("Username must be 2-63 lowercase letters, digits, '.', '_' or '-'.")
        self._validate_password(password)
        if self._repo.get_by_username(norm) is not None:
            raise Conflict("Username already exists.")

        dek = generate_dek()
        pw_hash = hash_password(password)
        kek, kdf_params = derive_kek(password)
        wrapped_dek = wrap_dek_with_key(dek, kek)

        recovery_key = generate_recovery_key()
        rec_norm = normalize_recovery_key(recovery_key)
        rec_kek, rec_kdf_params = derive_kek(rec_norm)
        rec_wrapped_dek = wrap_dek_with_key(dek, rec_kek)

        user = UserModel(
            id=uuid4(),
            username=norm,
            password_hash=pw_hash,
            wrapped_data_key=wrapped_dek,
            kdf_params=kdf_params,
            recovery_wrapped_data_key=rec_wrapped_dek,
            recovery_kdf_params=rec_kdf_params,
            session_version=1,
            created_at=self._clock.now(),
            active=True,
        )
        try:
            with self._session.begin_nested():
                self._repo.add_user(user)
        except IntegrityError as exc:
            raise Conflict("Username already exists.") from exc

        logger.info("auth_user_created", extra={"user_id": str(user.id)})
        return CreatedUser(
            user=UserContext(user_id=user.id),
            username=user.username,
            recovery_key=recovery_key,
            raw_dek=dek,
        )

    def authenticate(self, username: str, password: str, client_ip: str) -> AuthenticatedSession:
        norm = self._normalize_username(username)
        safe_ip = (client_ip or "unknown")[:64]
        now = self._clock.now()
        since = now - timedelta(seconds=self._settings.login_rate_limit_window_seconds)

        recent_failures = self._repo.count_recent_failures(norm, safe_ip, since)
        if recent_failures >= self._settings.login_rate_limit_max_attempts:
            logger.warning("auth_login_rate_limited", extra={"username": norm})
            raise RateLimited("Too many failed login attempts. Please try again later.")

        user = self._repo.get_by_username(norm)
        if user is None or not user.active:
            # Equalize response timing so attackers cannot enumerate valid usernames.
            verify_password(_get_dummy_password_hash(), password)
            password_ok = False
        else:
            password_ok = verify_password(user.password_hash, password)

        if user is None or not user.active or not password_ok:
            self._repo.record_login_attempt(
                LoginAttemptModel(id=uuid4(), username=norm, ip=safe_ip, succeeded=False, at=now)
            )
            logger.info("auth_login_failed", extra={"username": norm})
            raise Unauthorized("Invalid username or password.")

        try:
            kek, _ = derive_kek(password, user.kdf_params)
            dek = unwrap_dek_with_key(user.wrapped_data_key, kek)
        except InvalidTag as exc:
            raise Unauthorized("Invalid username or password.") from exc

        self._repo.record_login_attempt(
            LoginAttemptModel(id=uuid4(), username=norm, ip=safe_ip, succeeded=True, at=now)
        )
        # Opportunistically prune stale login attempts older than 24 hours
        self._repo.prune_old_attempts(now - timedelta(hours=24))

        cookie_token = self._seal_for_user(user, dek)
        logger.info("auth_login_succeeded", extra={"user_id": str(user.id)})
        return AuthenticatedSession(
            user=UserContext(user_id=user.id),
            username=user.username,
            session_version=user.session_version,
            dek=dek,
            cookie_token=cookie_token,
        )

    def resolve_session(self, cookie_token: str | None) -> AuthenticatedSession | None:
        if not cookie_token:
            return None
        try:
            payload = self._sealer.open(cookie_token)
            exp = int(payload["exp"])
            if exp <= int(self._clock.now().timestamp()):
                return None
            user_id = UUID(payload["uid"])
            sv = int(payload["sv"])
            dek = base64.b64decode(payload["dek"].encode("ascii"))
            if len(dek) != 32:
                return None
        except Exception:
            return None

        user = self._repo.get_by_id(user_id)
        if user is None or not user.active or user.session_version != sv:
            return None

        return AuthenticatedSession(
            user=UserContext(user_id=user.id),
            username=user.username,
            session_version=user.session_version,
            dek=dek,
            cookie_token=cookie_token,
        )

    def logout(self, user_id: UUID) -> None:
        """Increment session_version so all existing cookies (including copied ones) are revoked."""
        user = self._repo.get_by_id(user_id)
        if user is None:
            return
        user.session_version += 1
        self._session.flush()
        logger.info("auth_logout", extra={"user_id": str(user_id)})

    def change_password(
        self,
        user_id: UUID,
        current_password: str,
        new_password: str,
    ) -> AuthenticatedSession:
        """Re-wrap the existing DEK under a new password without re-encrypting stored rows."""
        self._validate_password(new_password)
        user = self._repo.get_by_id(user_id)
        if user is None or not user.active:
            raise NotFound("User not found.")
        if not verify_password(user.password_hash, current_password):
            raise Unauthorized("Current password is incorrect.")

        try:
            old_kek, _ = derive_kek(current_password, user.kdf_params)
            dek = unwrap_dek_with_key(user.wrapped_data_key, old_kek)
        except InvalidTag as exc:
            raise Unauthorized("Current password is incorrect.") from exc

        new_kek, new_kdf_params = derive_kek(new_password)
        user.password_hash = hash_password(new_password)
        user.wrapped_data_key = wrap_dek_with_key(dek, new_kek)
        user.kdf_params = new_kdf_params
        user.session_version += 1
        self._session.flush()

        logger.info("auth_password_changed", extra={"user_id": str(user_id)})
        return AuthenticatedSession(
            user=UserContext(user_id=user.id),
            username=user.username,
            session_version=user.session_version,
            dek=dek,
            cookie_token=self._seal_for_user(user, dek),
        )

    def reset_password_with_recovery_key(
        self,
        username: str,
        recovery_key: str,
        new_password: str,
    ) -> str:
        """Reset password using the one-time recovery key; returns a newly rotated recovery key."""
        norm = self._normalize_username(username)
        self._validate_password(new_password)
        user = self._repo.get_by_username(norm)
        if (
            user is None
            or not user.active
            or user.recovery_wrapped_data_key is None
            or user.recovery_kdf_params is None
        ):
            raise Unauthorized("Invalid username or recovery key.")

        rec_norm = normalize_recovery_key(recovery_key)
        try:
            rec_kek, _ = derive_kek(rec_norm, user.recovery_kdf_params)
            dek = unwrap_dek_with_key(user.recovery_wrapped_data_key, rec_kek)
        except InvalidTag as exc:
            raise Unauthorized("Invalid username or recovery key.") from exc

        new_kek, new_kdf_params = derive_kek(new_password)
        next_recovery_key = generate_recovery_key()
        next_rec_kek, next_rec_kdf_params = derive_kek(normalize_recovery_key(next_recovery_key))

        user.password_hash = hash_password(new_password)
        user.wrapped_data_key = wrap_dek_with_key(dek, new_kek)
        user.kdf_params = new_kdf_params
        user.recovery_wrapped_data_key = wrap_dek_with_key(dek, next_rec_kek)
        user.recovery_kdf_params = next_rec_kdf_params
        user.session_version += 1
        self._session.flush()

        logger.info("auth_password_reset_via_recovery", extra={"user_id": str(user.id)})
        return next_recovery_key
