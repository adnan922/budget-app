from __future__ import annotations

import pytest
from cryptography.exceptions import InvalidTag

from app.auth.crypto import (
    AesGcmFieldCipher,
    SessionSealer,
    generate_dek,
    generate_recovery_key,
    normalize_recovery_key,
    unwrap_dek_with_key,
    wrap_dek_with_key,
)


@pytest.mark.unit
def test_field_cipher_roundtrip_and_unique_nonce() -> None:
    dek = generate_dek()
    cipher = AesGcmFieldCipher(dek)
    c1 = cipher.encrypt("filter coffee")
    c2 = cipher.encrypt("filter coffee")
    assert c1 != c2
    assert cipher.decrypt(c1) == "filter coffee"
    assert cipher.decrypt(c2) == "filter coffee"
    with pytest.raises(InvalidTag):
        cipher.decrypt(c1[:-1] + bytes([c1[-1] ^ 0xFF]))


@pytest.mark.unit
def test_session_sealer_and_key_wrap() -> None:
    sealer = SessionSealer("super-secret-session-key-for-unit-test")
    token = sealer.seal({"uid": "123", "sv": 1})
    assert sealer.open(token) == {"uid": "123", "sv": 1}
    with pytest.raises(ValueError):
        SessionSealer("different-secret-key-for-unit-testing").open(token)

    dek = generate_dek()
    kek = generate_dek()
    wrapped = wrap_dek_with_key(dek, kek)
    assert unwrap_dek_with_key(wrapped, kek) == dek
    with pytest.raises(InvalidTag):
        unwrap_dek_with_key(wrapped, generate_dek())

    rk = generate_recovery_key()
    assert len(normalize_recovery_key(rk)) == 52
    assert normalize_recovery_key(f"  {rk.lower()}  ") == normalize_recovery_key(rk)
