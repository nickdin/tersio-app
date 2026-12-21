"""The words an editable History row says about when its text stops being
changeable (#553), asked of ``HistoryRow`` without any toolkit."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tersio.history import HistoryRow


def _row(when: datetime) -> HistoryRow:
    return HistoryRow(
        stamp="s", when=when, text="t", language="sv", mode="cleaned", judgment="unjudged",
        fresh=True, late=False, audio_path="/nowhere.wav", recording=False, heard=None,
    )


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (14, 59, "Can be changed until 15:59"),
        (23, 30, "Can be changed until 00:30"),
    ],
)
def test_the_deadline_is_the_dictations_own_time_plus_an_hour(
    hour: int, minute: int, expected: str
) -> None:
    """Breaks it catches: a deadline computed from now or the clock's zone (the
    expected words are written from the ticket, not computed), a window other
    than sixty minutes, and a deadline past midnight shown with a date."""
    when = datetime(2026, 12, 2, hour, minute, tzinfo=timezone(timedelta(hours=1)))
    assert _row(when).deadline_words == expected


@pytest.mark.parametrize("offset", [1, 2])
def test_the_deadline_is_read_in_the_offset_the_line_was_written_with(offset: int) -> None:
    """Break it catches: converting to the clock's zone, which would move one of
    these two rows by an hour.  Both say 14:59 on their own clock, so both must
    answer 15:59."""
    when = datetime(2026, 12, 2, 14, 59, tzinfo=timezone(timedelta(hours=offset)))
    assert _row(when).deadline_words == "Can be changed until 15:59"
