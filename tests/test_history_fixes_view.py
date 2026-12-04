"""Tickets #494 and #496: the history's days follow the time zone, and its
fixture holds every ending the log writes.

#494: the window's clock is ``datetime.now().astimezone()``, a fixed offset (in
winter +01:00 in Stockholm), so a day read at that offset puts a summer line
stamped ``00:30+02:00`` on the day before.  The machine's own zone knows the
summer offset; the tests set it with ``TZ`` and restore it.

#496: one line per outcome in ``pipeline.OUTCOMES``, so a mode or text that
stops following an outcome is noticed.
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tersio import history, mirror, pipeline
from tersio.history import Filter, Period, build

STOCKHOLM = ZoneInfo("Europe/Stockholm")


@pytest.fixture
def stockholm_machine(monkeypatch: pytest.MonkeyPatch):
    """The machine's own zone is Stockholm for the test, and put back after."""
    monkeypatch.setenv("TZ", "Europe/Stockholm")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _record(tmp_path: Path, lines: "list[dict]") -> mirror.Record:
    path = tmp_path / "empirics.jsonl"
    path.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines),
        encoding="utf-8",
    )
    return mirror.read_record(path)


def _line(
    when: datetime,
    *,
    outcome: str = "boxed_cleaned",
    mode: str = "cleaned",
    target: "str | None" = None,
    raw: "str | None" = "as heard",
    cleaned: "str | None" = "as cleaned",
    language: str = "sv",
) -> dict:
    return {
        "timestamp": when.isoformat(timespec="milliseconds"),
        "mode": mode,
        "outcome": outcome,
        "raw_text": raw,
        "cleaned_text": cleaned,
        "profile": None,
        "cleanup_model": "m",
        "whisper_model": "w",
        "language": language,
        "target_language": target,
        "audio_peak": 0.4,
    }


# ---------------------------------------------------------------------------
# #494: a dictation's day is read in the clock's zone at its own moment
# ---------------------------------------------------------------------------


def _winter_clock_as_the_window_makes_it() -> datetime:
    """What ``datetime.now().astimezone()`` gives in Stockholm in December: a
    fixed +01:00, which knows nothing of summer time."""
    return datetime(2026, 12, 2, 15, 0, tzinfo=timezone(timedelta(hours=1)))


def test_a_summer_dictation_just_after_midnight_keeps_its_summer_day_in_winter(
    tmp_path: Path, stockholm_machine: None
) -> None:
    summer = datetime(2026, 7, 1, 0, 30, tzinfo=timezone(timedelta(hours=2)))
    record = _record(tmp_path, [_line(summer)])
    day = date(2026, 7, 1)

    narrowed = build(
        record,
        _winter_clock_as_the_window_makes_it(),
        Filter(Period.DATES, first=day, last=day),
    )

    assert [row.when for row in narrowed.rows] == [summer]
    assert narrowed.rows[0].when_words.startswith("2026-07-01 00:30")


def test_the_day_before_does_not_take_the_summer_dictation(
    tmp_path: Path, stockholm_machine: None
) -> None:
    summer = datetime(2026, 7, 1, 0, 30, tzinfo=timezone(timedelta(hours=2)))
    record = _record(tmp_path, [_line(summer)])
    day = date(2026, 6, 30)

    narrowed = build(
        record,
        _winter_clock_as_the_window_makes_it(),
        Filter(Period.DATES, first=day, last=day),
    )

    assert narrowed.rows == ()


def test_a_clock_that_carries_the_zone_itself_reads_the_same_days(tmp_path: Path) -> None:
    """The clock the daemon could hand over just as well: the zone, not an offset."""
    summer = datetime(2026, 7, 1, 0, 30, tzinfo=timezone(timedelta(hours=2)))
    clock = datetime(2026, 12, 2, 15, 0, tzinfo=STOCKHOLM)
    day = date(2026, 7, 1)

    record = _record(tmp_path, [_line(summer)])
    narrowed = build(record, clock, Filter(Period.DATES, first=day, last=day))

    assert [row.when for row in narrowed.rows] == [summer]


def test_a_fixed_offset_clock_that_is_not_the_machines_zone_keeps_its_own_offset(
    tmp_path: Path, stockholm_machine: None
) -> None:
    """A clock at +05:00 is not Stockholm's winter offset: its days are its own,
    so nothing is taken from the machine."""
    clock = datetime(2026, 12, 2, 15, 0, tzinfo=timezone(timedelta(hours=5)))
    # 21:30 UTC on 1 December is 02:30 on 2 December at +05:00: today there.
    line = datetime(2026, 12, 1, 21, 30, tzinfo=timezone.utc)
    record = _record(tmp_path, [_line(line)])

    narrowed = build(record, clock, Filter(Period.TODAY))

    assert [row.when for row in narrowed.rows] == [line]


# ---------------------------------------------------------------------------
# #496: one line per outcome the log writes
# ---------------------------------------------------------------------------

_BASE = datetime(2026, 12, 2, 9, 0, tzinfo=timezone(timedelta(hours=2)))
_NOW = datetime(2026, 12, 2, 15, 0, tzinfo=timezone(timedelta(hours=2)))

#: What the history shows for each outcome whose text reached the user: the
#: text and the mode.  A *_cleaned ending reads cleaned, any other raw.
_EXPECTED = {
    "boxed_cleaned": ("as cleaned", history.CLEANED),
    "boxed_raw": ("as heard", history.RAW),
    "boxed_fallback_raw": ("as heard", history.RAW),
    "pasted_cleaned": ("as cleaned", history.CLEANED),
    "pasted_raw": ("as heard", history.RAW),
    "clipboard_cleaned": ("as cleaned", history.CLEANED),
    "clipboard_raw": ("as heard", history.RAW),
    "fallback_raw": ("as heard", history.RAW),
    "clipboard_fallback_raw": ("as heard", history.RAW),
}


def _one_line_per_outcome() -> "tuple[list[dict], dict[str, datetime]]":
    times = {
        outcome: _BASE + timedelta(minutes=index)
        for index, outcome in enumerate(pipeline.OUTCOMES)
    }
    lines = []
    for outcome, when in times.items():
        raw = "" if outcome == "empty" else "as heard"
        cleaned = "" if outcome == "empty" else "as cleaned"
        lines.append(_line(when, outcome=outcome, raw=raw, cleaned=cleaned))
    return lines, times


def test_the_listed_outcomes_are_every_outcome_whose_text_reached_the_user(
    tmp_path: Path,
) -> None:
    lines, times = _one_line_per_outcome()

    rows = build(_record(tmp_path, lines), _NOW).rows

    reached = set(pipeline.OUTCOMES) - pipeline.FAILED_OUTCOMES
    assert {row.when for row in rows} == {times[outcome] for outcome in reached}


@pytest.mark.parametrize("outcome", sorted(_EXPECTED))
def test_each_outcome_shows_its_text_and_its_mode(tmp_path: Path, outcome: str) -> None:
    lines, times = _one_line_per_outcome()

    by_when = {row.when: row for row in build(_record(tmp_path, lines), _NOW).rows}

    row = by_when[times[outcome]]
    assert (row.text, row.mode) == _EXPECTED[outcome]


def test_every_outcome_is_either_expected_here_or_one_that_delivers_nothing() -> None:
    """A new outcome added to the log makes this fail until the history knows it."""
    assert set(_EXPECTED) == set(pipeline.OUTCOMES) - pipeline.FAILED_OUTCOMES


def test_a_translation_that_fell_back_to_raw_reads_raw(tmp_path: Path) -> None:
    """The pipeline gives up the target when the translation fell back, so the
    line holds ``target_language: null`` and a ``…_fallback_raw`` outcome."""
    fell_back = _BASE
    lines = [
        _line(
            fell_back,
            outcome="boxed_fallback_raw",
            mode="translated",
            target=None,
            raw="hej världen",
            cleaned=None,
        )
    ]

    row = build(_record(tmp_path, lines), _NOW).rows[0]

    assert (row.text, row.mode, row.language) == ("hej världen", history.RAW, "sv")


def test_a_translation_that_worked_reads_translated(tmp_path: Path) -> None:
    lines = [_line(_BASE, mode="translated", target="en", cleaned="hello world")]

    row = build(_record(tmp_path, lines), _NOW).rows[0]

    assert (row.text, row.mode, row.language) == ("hello world", history.TRANSLATED, "sv → en")
