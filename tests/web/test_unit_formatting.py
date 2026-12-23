from __future__ import annotations

import pytest

from app.web.formatting import format_inr, parse_inr_to_paise


@pytest.mark.unit
def test_format_inr_indian_grouping() -> None:
    assert format_inr(0) == "₹0.00"
    assert format_inr(5) == "₹0.05"
    assert format_inr(10000) == "₹100.00"
    assert format_inr(12345678) == "₹1,23,456.78"
    assert format_inr(-50050) == "-₹500.50"
    assert format_inr(50050, show_sign=True) == "+₹500.50"


@pytest.mark.unit
def test_parse_inr_to_paise_exact() -> None:
    assert parse_inr_to_paise("1,250.50") == 125050
    assert parse_inr_to_paise("₹ 19.99") == 1999
    assert parse_inr_to_paise("0", allow_zero=True) == 0
    with pytest.raises(ValueError):
        parse_inr_to_paise("0")
    with pytest.raises(ValueError):
        parse_inr_to_paise("-10")
    with pytest.raises(ValueError):
        parse_inr_to_paise("10.123")
    with pytest.raises(ValueError):
        parse_inr_to_paise("abc")
