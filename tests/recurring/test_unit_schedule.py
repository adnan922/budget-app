from __future__ import annotations

from datetime import date

import pytest

from app.recurring.schedule import due_months_for_rule, preview_backfill_count


@pytest.mark.unit
def test_due_months_skips_before_start_and_respects_last_posted() -> None:
    due = due_months_for_rule(
        day_of_month=1,
        start_date=date(2026, 1, 15),
        end_date=None,
        last_posted_month=None,
        today=date(2026, 4, 1),
    )
    assert due == [
        ("2026-02", date(2026, 2, 1)),
        ("2026-03", date(2026, 3, 1)),
        ("2026-04", date(2026, 4, 1)),
    ]

    due_after = due_months_for_rule(
        day_of_month=1,
        start_date=date(2026, 1, 15),
        end_date=date(2026, 5, 1),
        last_posted_month="2026-04",
        today=date(2026, 6, 10),
    )
    assert due_after == [("2026-05", date(2026, 5, 1))]
    assert (
        preview_backfill_count(day_of_month=5, start_date=date(2026, 1, 1), end_date=None, today=date(2026, 3, 4)) == 2
    )
