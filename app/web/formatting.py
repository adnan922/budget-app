"""INR currency formatting and exact rupee-to-paise parsing (never uses floats)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation


def _group_indian(digits: str) -> str:
    """Format an integer digit string using Indian numbering (3, then groups of 2)."""
    if len(digits) <= 3:
        return digits
    last_three = digits[-3:]
    rest = digits[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return ",".join(groups) + "," + last_three


def format_inr(paise: int, *, show_sign: bool = False) -> str:
    """Format integer paise as Indian Rupees, e.g. 12345678 -> '₹1,23,456.78'."""
    negative = paise < 0
    abs_paise = abs(paise)
    rupees, rem = divmod(abs_paise, 100)
    grouped = _group_indian(str(rupees))
    if negative:
        prefix = "-₹"
    elif show_sign and paise > 0:
        prefix = "+₹"
    else:
        prefix = "₹"
    return f"{prefix}{grouped}.{rem:02d}"


def format_rupees_plain(paise: int) -> str:
    """Format integer paise as a plain decimal string for form inputs (e.g. '1250.50')."""
    rupees, rem = divmod(abs(paise), 100)
    return f"{rupees}.{rem:02d}"


def parse_inr_to_paise(raw: str, *, allow_zero: bool = False) -> int:
    """Parse a user-typed rupee string (e.g. '1,250.50') into integer paise using Decimal."""
    cleaned = raw.strip().replace(",", "").replace("₹", "").strip()
    if not cleaned:
        raise ValueError("Amount is required.")
    try:
        dec = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError("Enter a valid numeric amount.") from exc
    if not dec.is_finite():
        raise ValueError("Enter a finite numeric amount.")
    if dec < 0 or (dec == 0 and not allow_zero):
        msg = "Amount cannot be negative." if allow_zero else "Amount must be greater than zero."
        raise ValueError(msg)
    scaled = dec * Decimal(100)
    if scaled != scaled.to_integral_value():
        raise ValueError("Amount can have at most two decimal places (paise).")
    return int(scaled)
