"""Pure-Python security regression tests (run under `pytest -m unit`)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.auth.dependencies import extract_client_ip
from app.backup.service import validate_drive_folder_id

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.unit
def test_extract_client_ip_uses_rightmost_proxy_entry() -> None:
    # Attacker prepends a spoofed IP; reverse proxy appends the real client IP on the right.
    assert extract_client_ip("1.2.3.4, 203.0.113.55", "10.0.0.1") == "203.0.113.55"
    assert extract_client_ip("203.0.113.9", "10.0.0.1") == "203.0.113.9"
    assert extract_client_ip(None, "127.0.0.1") == "127.0.0.1"
    assert extract_client_ip("", None) == "unknown"


@pytest.mark.unit
def test_validate_drive_folder_id_blocks_query_injection() -> None:
    assert validate_drive_folder_id("1AbCdEfGhIjKlMnOpQrStUvWxYz") == "1AbCdEfGhIjKlMnOpQrStUvWxYz"
    for bad in ("", "abc", "abc' or '1'='1", "../etc", "has spaces here"):
        with pytest.raises(ValueError):
            validate_drive_folder_id(bad)


@pytest.mark.unit
def test_all_html_post_forms_include_csrf_token_and_no_raw_safe_filter() -> None:
    templates_dir = REPO_ROOT / "app" / "web" / "templates"
    for html_file in sorted(templates_dir.rglob("*.html")):
        content = html_file.read_text(encoding="utf-8")
        assert "| safe" not in content and "|safe" not in content, (
            f"Raw |safe filter found in {html_file.name}; use autoescaping or |tojson."
        )
        for form in re.findall(r"<form\b[^>]*method=['\"]post['\"][^>]*>.*?</form>", content, re.S | re.I):
            assert 'name="csrf_token"' in form, f"POST form missing csrf_token in {html_file.name}"


@pytest.mark.unit
def test_service_worker_never_caches_financial_pages_or_api() -> None:
    sw_text = (REPO_ROOT / "app" / "web" / "static" / "sw.js").read_text(encoding="utf-8")
    assert '"/api/' not in sw_text
    assert '"/transactions"' not in sw_text
    assert '"/settings"' not in sw_text
    assert "/static/waking.html" in sw_text
