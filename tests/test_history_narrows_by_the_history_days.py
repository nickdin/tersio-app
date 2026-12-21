"""Ticket #576: the History window puts a row on a day by the history's own rule.

:func:`tersio.history.build` turns the filter's period into a first and last
day and puts each dictation on a day with :func:`tersio.history.day_of`, which
reads the window's clock (``datetime.now().astimezone()``, a fixed offset equal
to the machine's own) as the machine's zone, summer time and all.  The window
does not call ``build`` when the period changes: since #487 it narrows the rows
it already built (:func:`tersio.history_window._narrow`).  That second road kept
its own copy of the period rule and put a row on a day with
``row.when.astimezone(now.tzinfo)``, the clock's fixed offset.  For a dictation
from the other side of a daylight-saving change, near midnight, the two roads
filed it under different days.  Both rules now have one home in
:mod:`tersio.history` (:func:`~tersio.history.period_days` and
:func:`~tersio.history.on_days`), which both roads ask.

The machine's zone is pinned to ``Europe/Stockholm`` for every test here, so the
dates below split the old rules wherever the suite runs.  The part, its loop and
its record are those of ``tests/test_history_window.py``; nothing here touches
the desktop, and every record is the test's own ``tmp_path`` file.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from tests.test_history_fixes_view import stockholm_machine  # noqa: F401 — used by name
from tests.test_history_window import (  # noqa: F401 — the fixtures are used by name
    _World,
    _line,
    loop,
    world,
)
from tersio import history, history_window, mirror
from tersio.history import Filter, Period

CET = timezone(timedelta(hours=1))
CEST = timezone(timedelta(hours=2))

#: Autumn: the clocks went back at 03:00 on 2026-10-25.  The window's clock that
#: morning is +01:00; a dictation at half past midnight was stamped +02:00.  In
#: Stockholm it is on the 25th; read in +01:00 it would be 23:30 on the 24th.
AUTUMN_CLOCK = datetime(2026, 10, 25, 9, 0, tzinfo=CET)
AUTUMN_DICTATION = datetime(2026, 10, 25, 0, 30, tzinfo=CEST)
AUTUMN_DAY = date(2026, 10, 25)

#: Spring: the clocks went forward at 02:00 on 2026-03-29.  The window's clock
#: that morning is +02:00; a dictation at half past eleven the night before was
#: stamped +01:00.  In Stockholm it is on the 28th; read in +02:00 it would be
#: 00:30 on the 29th.
SPRING_CLOCK = datetime(2026, 3, 29, 9, 0, tzinfo=CEST)
SPRING_DICTATION = datetime(2026, 3, 28, 23, 30, tzinfo=CET)
SPRING_DAY = date(2026, 3, 28)

TEXT = "Ring Anna om fakturan."


def _one_dictation_at(world: _World, clock: datetime, when: datetime) -> None:
    """The part's clock at *clock*, and one dictation, at *when*, in its record."""
    world.clock = clock
    world.write(_line(when, TEXT))
    world.part.refresh()


def _narrowed_and_fresh(world: _World, narrowed: Filter) -> "tuple[history.HistoryView, history.HistoryView]":
    """The part's view after the user chose *narrowed*, and a fresh build of the
    same record at the same clock with the same filter."""
    world.part.set_period(narrowed.period)
    if narrowed.period is Period.DATES:
        world.part.set_dates(
            narrowed.first.isoformat() if narrowed.first else "",
            narrowed.last.isoformat() if narrowed.last else "",
        )
    fresh = history_window.build(mirror.read_record(world.path), world.clock, narrowed)
    return world.part.snapshot().view, fresh


@pytest.mark.parametrize(
    ("narrowed", "listed"),
    [
        (Filter(Period.TODAY), [TEXT]),
        (Filter(Period.DATES, first=AUTUMN_DAY, last=AUTUMN_DAY), [TEXT]),
        (Filter(Period.DATES, first=AUTUMN_DAY - timedelta(days=1), last=AUTUMN_DAY - timedelta(days=1)), []),
        (Filter(Period.LAST_SEVEN_DAYS), [TEXT]),
    ],
    ids=["today", "two-dates-on-its-day", "two-dates-on-the-day-before", "last-seven-days"],
)
def test_autumn_the_window_keeps_the_row_a_fresh_build_keeps(
    stockholm_machine: None, world: _World, narrowed: Filter, listed: "list[str]"
) -> None:
    """A dictation at 00:30 +02:00 on the night the clocks went back, the clock
    at 09:00 +01:00 the same morning: it is on the 25th, on both roads.

    Break it catches: ``_narrow`` putting the row on a day with
    ``row.when.astimezone(now.tzinfo)`` (23:30 on the 24th), so *Today* and the
    25th alone drop a row a fresh build keeps, and the 24th alone keeps one it
    drops.  The last seven days reach both days, so that case guards the two
    roads staying equal and is not evidence for the break."""
    _one_dictation_at(world, AUTUMN_CLOCK, AUTUMN_DICTATION)

    view, fresh = _narrowed_and_fresh(world, narrowed)

    assert [row.text for row in view.rows] == listed
    assert view == fresh


@pytest.mark.parametrize(
    ("narrowed", "listed"),
    [
        (Filter(Period.TODAY), []),
        (Filter(Period.DATES, first=SPRING_DAY, last=SPRING_DAY), [TEXT]),
        (Filter(Period.DATES, first=SPRING_DAY + timedelta(days=1), last=None), []),
        (Filter(Period.LAST_SEVEN_DAYS), [TEXT]),
    ],
    ids=["today", "two-dates-on-its-day", "from-the-day-after", "last-seven-days"],
)
def test_spring_the_window_drops_the_row_a_fresh_build_drops(
    stockholm_machine: None, world: _World, narrowed: Filter, listed: "list[str]"
) -> None:
    """A dictation at 23:30 +01:00 the night before the clocks went forward, the
    clock at 09:00 +02:00 the next morning: it is on the 28th, on both roads.

    Break it catches: ``_narrow`` putting the row on a day with
    ``row.when.astimezone(now.tzinfo)`` (00:30 on the 29th), so *Today* and an
    open range from the 29th keep a row a fresh build drops, and the 28th alone
    drops one it keeps.  The last seven days reach both days, so that case
    guards the two roads staying equal and is not evidence for the break."""
    _one_dictation_at(world, SPRING_CLOCK, SPRING_DICTATION)

    view, fresh = _narrowed_and_fresh(world, narrowed)

    assert [row.text for row in view.rows] == listed
    assert view == fresh


@pytest.mark.parametrize(
    ("narrowed", "days"),
    [
        (Filter(), (None, None)),
        (Filter(Period.TODAY), (AUTUMN_DAY, AUTUMN_DAY)),
        (Filter(Period.LAST_SEVEN_DAYS), (date(2026, 10, 19), AUTUMN_DAY)),
        (Filter(Period.DATES), (None, None)),
        (Filter(Period.DATES, first=date(2026, 10, 1)), (date(2026, 10, 1), None)),
        (Filter(Period.DATES, last=date(2026, 10, 1)), (None, date(2026, 10, 1))),
        (Filter(Period.DATES, first=AUTUMN_DAY, last=AUTUMN_DAY), (AUTUMN_DAY, AUTUMN_DAY)),
        (
            Filter(Period.DATES, first=AUTUMN_DAY, last=date(2026, 10, 24)),
            history.DATES_REVERSED,
        ),
    ],
    ids=["all", "today", "last-seven-days", "dates-both-open", "from", "until", "one-day", "reversed"],
)
def test_the_period_rule_gives_the_days_the_filter_reaches(
    stockholm_machine: None, narrowed: Filter, days: object
) -> None:
    """Break it catches: *today* or the last seven days counted from another day
    than the clock's own, seven days that are not today and the six before it,
    an open end closed, or reversed dates listed instead of said."""
    assert history.period_days(narrowed, AUTUMN_CLOCK) == days


@pytest.mark.parametrize(
    ("clock", "moment", "first", "last", "kept"),
    [
        (AUTUMN_CLOCK, AUTUMN_DICTATION, AUTUMN_DAY, AUTUMN_DAY, True),
        (AUTUMN_CLOCK, AUTUMN_DICTATION, None, date(2026, 10, 24), False),
        (AUTUMN_CLOCK, AUTUMN_DICTATION, AUTUMN_DAY, None, True),
        (SPRING_CLOCK, SPRING_DICTATION, SPRING_DAY, SPRING_DAY, True),
        (SPRING_CLOCK, SPRING_DICTATION, date(2026, 3, 29), None, False),
        (SPRING_CLOCK, SPRING_DICTATION, None, SPRING_DAY, True),
        (SPRING_CLOCK, SPRING_DICTATION, None, None, True),
    ],
)
def test_the_day_rule_puts_a_moment_on_the_machine_zones_day(
    stockholm_machine: None,
    clock: datetime,
    moment: datetime,
    first: "date | None",
    last: "date | None",
    kept: bool,
) -> None:
    """Break it catches: the moment put on a day in the clock's fixed offset
    rather than the machine's zone at the moment (the 24th in autumn, the 29th
    in spring), an end counted as exclusive, or an open end closed."""
    assert history.on_days(clock, first, last)(moment) is kept


def test_two_dates_in_the_wrong_order_still_say_so_on_both_roads(
    stockholm_machine: None, world: _World
) -> None:
    """Break it catches: the window's narrowing losing the reversed-dates answer
    when it stopped keeping its own period branch, and listing rows instead."""
    _one_dictation_at(world, AUTUMN_CLOCK, AUTUMN_DICTATION)
    narrowed = Filter(Period.DATES, first=AUTUMN_DAY, last=AUTUMN_DAY - timedelta(days=1))

    view, fresh = _narrowed_and_fresh(world, narrowed)

    assert view.rows == ()
    assert view.problem == history.DATES_REVERSED
    assert view == fresh
