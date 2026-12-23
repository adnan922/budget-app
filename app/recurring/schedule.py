"""Pure scheduling math for monthly recurring credits (days 1 to 28)."""

from __future__ import annotations

from datetime import date


def next_year_month(year: int, month: int) -> tuple[int, int]:
    if month == 12:
        return year + 1, 1
    return year, month + 1


def parse_year_month(ym: str) -> tuple[int, int]:
    parts = ym.split("-")
    if len(parts) != 2:
        raise ValueError(f"Invalid YYYY-MM string: {ym!r}")
    return int(parts[0]), int(parts[1])


def format_year_month(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def due_months_for_rule(
    *,
    day_of_month: int,
    start_date: date,
    end_date: date | None,
    last_posted_month: str | None,
    today: date,
) -> list[tuple[str, date]]:
    """Return ordered list of (YYYY-MM, occurred_on) pairs due on or before `today`."""
    if not (1 <= day_of_month <= 28):
        raise ValueError("day_of_month must be between 1 and 28.")

    cutoff = min(today, end_date) if end_date is not None else today
    if start_date > cutoff:
        return []

    cur_y, cur_m = start_date.year, start_date.month
    if last_posted_month is not None:
        lp_y, lp_m = parse_year_month(last_posted_month)
        after_y, after_m = next_year_month(lp_y, lp_m)
        if (after_y, after_m) > (cur_y, cur_m):
            cur_y, cur_m = after_y, after_m

    results: list[tuple[str, date]] = []
    while (cur_y, cur_m) <= (cutoff.year, cutoff.month):
        occurred = date(cur_y, cur_m, day_of_month)
        if occurred < start_date:
            cur_y, cur_m = next_year_month(cur_y, cur_m)
            continue
        if occurred > cutoff:
            break
        results.append((format_year_month(cur_y, cur_m), occurred))
        cur_y, cur_m = next_year_month(cur_y, cur_m)
    return results


def preview_backfill_count(
    *,
    day_of_month: int,
    start_date: date,
    end_date: date | None,
    today: date,
) -> int:
    """Return how many credits a new rule starting in the past will immediately post."""
    return len(
        due_months_for_rule(
            day_of_month=day_of_month,
            start_date=start_date,
            end_date=end_date,
            last_posted_month=None,
            today=today,
        )
    )
