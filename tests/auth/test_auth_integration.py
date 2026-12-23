from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.auth import AuthService
from app.platform import FixedClock, RateLimited, Settings, Unauthorized


@pytest.mark.integration
def test_auth_lifecycle_password_change_recovery_and_revocation(
    db_session: Session,
    test_settings: Settings,
    fixed_clock: FixedClock,
) -> None:
    auth = AuthService(db_session, test_settings, fixed_clock)
    created = auth.create_user("alice", "InitialStrongPass123!")
    sess1 = auth.authenticate("alice", "InitialStrongPass123!", "127.0.0.1")
    assert auth.resolve_session(sess1.cookie_token) is not None

    cipher1 = auth.build_cipher_for_dek(sess1.dek)
    ct = cipher1.encrypt("private note")

    # Change password preserves DEK and revokes old cookie (Gap 6)
    sess2 = auth.change_password(created.user.user_id, "InitialStrongPass123!", "NewStrongPass456!")
    assert auth.resolve_session(sess1.cookie_token) is None
    assert auth.resolve_session(sess2.cookie_token) is not None
    assert auth.build_cipher_for_dek(sess2.dek).decrypt(ct) == "private note"

    # Logout revokes copied cookie immediately
    auth.logout(created.user.user_id)
    assert auth.resolve_session(sess2.cookie_token) is None

    # Recovery key resets password and still decrypts old note (Q5)
    new_rk = auth.reset_password_with_recovery_key("alice", created.recovery_key, "RecoveredPass789!")
    assert new_rk != created.recovery_key
    sess3 = auth.authenticate("alice", "RecoveredPass789!", "127.0.0.1")
    assert auth.build_cipher_for_dek(sess3.dek).decrypt(ct) == "private note"

    # Rate limiting kicks in after configured failures
    for _ in range(test_settings.login_rate_limit_max_attempts):
        with pytest.raises(Unauthorized):
            auth.authenticate("alice", "wrong-password-xxx", "10.0.0.99")
    with pytest.raises(RateLimited):
        auth.authenticate("alice", "RecoveredPass789!", "10.0.0.99")


@pytest.mark.integration
def test_auth_cross_user_isolation(
    db_session: Session,
    test_settings: Settings,
    fixed_clock: FixedClock,
) -> None:
    auth = AuthService(db_session, test_settings, fixed_clock)
    alice = auth.create_user("alice_iso", "AlicePassword123!")
    bob = auth.create_user("bob_iso", "BobPassword1234!")
    assert alice.raw_dek != bob.raw_dek
    sess_a = auth.authenticate("alice_iso", "AlicePassword123!", "127.0.0.1")
    # Logging out Bob does not affect Alice's session
    auth.logout(bob.user.user_id)
    assert auth.resolve_session(sess_a.cookie_token) is not None
