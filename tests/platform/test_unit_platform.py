from __future__ import annotations

import json
import logging

import pytest

from app.platform.logging import JsonFormatter, scrub_mapping
from tests.db_safety import validate_test_database_url


@pytest.mark.unit
def test_log_scrubber_redacts_sensitive_keys() -> None:
    raw = {
        "user_id": "abc",
        "amount_paise": 50000,
        "note": "secret lunch",
        "payee": "friend",
        "password_hash": "hash",
        "nested": {"session_token": "tok", "ok": 1},
    }
    cleaned = scrub_mapping(raw)
    assert cleaned["user_id"] == "abc"
    assert cleaned["amount_paise"] == "[REDACTED]"
    assert cleaned["note"] == "[REDACTED]"
    assert cleaned["payee"] == "[REDACTED]"
    assert cleaned["password_hash"] == "[REDACTED]"
    assert cleaned["nested"]["session_token"] == "[REDACTED]"
    assert cleaned["nested"]["ok"] == 1


@pytest.mark.unit
def test_json_formatter_outputs_valid_json() -> None:
    fmt = JsonFormatter()
    rec = logging.LogRecord("test", logging.INFO, __file__, 1, "hello", (), None)
    rec.amount_paise = 1234
    rec.rule_id = "r1"
    parsed = json.loads(fmt.format(rec))
    assert parsed["message"] == "hello"
    assert parsed["amount_paise"] == "[REDACTED]"
    assert parsed["rule_id"] == "r1"


@pytest.mark.unit
def test_db_safety_rejects_missing_equal_or_prod() -> None:
    with pytest.raises(RuntimeError):
        validate_test_database_url(None, "postgresql://u:p@h/db")
    with pytest.raises(RuntimeError):
        validate_test_database_url("postgresql://u:p@h/budget_test", "postgresql://u:p@h/budget_test")
    with pytest.raises(RuntimeError):
        validate_test_database_url("postgresql://u:p@h/budget_prod", "postgresql://u:p@h/other")
    with pytest.raises(RuntimeError):
        validate_test_database_url("postgresql://u:p@h/my_budget", "postgresql://u:p@h/other")
    ok = validate_test_database_url(
        "postgresql+psycopg://u:p@ep-dev.neon.tech/budget_test",
        "postgresql+psycopg://u:p@ep-main.neon.tech/budget_prod",
    )
    assert "budget_test" in ok
