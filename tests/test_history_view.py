"""Ticket #475: the history's view, built from the record (spec #146, ADR-0014).

``tersio.history.build`` takes the mirror's own reading of the record, the time
and a filter, and returns the rows.  Every test writes its record into its own
``tmp_path`` and injects the clock; none waits on real time and none touches
the user's real record.
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from tersio import audiostore, history, mirror
from tersio.emplog import (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_NEVER_SHOWN,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
)
from tersio.history import Filter, Period, build, parse_date
from tersio.verdict import LATE_WINDOW

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)


def _stamp(when: datetime) -> str:
    return when.isoformat(timespec="milliseconds")


def _dictation(
    when: datetime,
    *,
    outcome: str = "boxed_cleaned",
    raw: "str | None" = None,
    cleaned: "str | None" = None,
    language: str = "sv",
    mode: str = "cleaned",
    target: "str | None" = None,
) -> dict:
    return {
        "timestamp": _stamp(when),
        "mode": mode,
        "outcome": outcome,
        "raw_text": raw if raw is not None else f"raw {_stamp(when)}",
        "cleaned_text": cleaned if cleaned is not None else f"cleaned {_stamp(when)}",
        "profile": None,
        "cleanup_model": "m",
        "whisper_model": "w",
        "language": language,
        "target_language": target,
        "audio_peak": 0.4,
    }


def _verdict(
    when: datetime,
    verdict: str,
    *,
    edited: "str | None" = None,
    late: "bool | None" = None,
) -> dict:
    line = {
        "timestamp": _stamp(when + timedelta(seconds=1)),
        "kind": "verdict",
        "dictation": _stamp(when),
        "verdict": verdict,
        "reason": None,
        "edited_text": edited,
        "took_part": False,
    }
    if late is not None:
        line["late"] = late
    return line


def _read(tmp_path: Path, lines: "list[dict]") -> mirror.Record:
    path = tmp_path / "empirics.jsonl"
    path.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines),
        encoding="utf-8",
    )
    return mirror.read_record(path)


def _at(days_ago: int = 0, *, hour: int = 10, minute: int = 0, second: int = 0) -> datetime:
    day = NOW.date() - timedelta(days=days_ago)
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=ZONE)


# ---------------------------------------------------------------------------
# A record holding every ending
# ---------------------------------------------------------------------------


def _every_ending() -> "tuple[list[dict], dict[str, datetime]]":
    """One dictation per ending, a minute apart, oldest first.  Returns the lines
    and the time each one was made, by name."""
    base = NOW - timedelta(hours=3)
    times = {
        name: base + timedelta(minutes=index)
        for index, name in enumerate(
            (
                "copied",
                "edited",
                "wrong",
                "unjudged",
                "never_shown",
                "unfiled",
                "raw",
                "translated",
                "empty",
                "transcription_error",
                "no_key",
                "server_down",
                "undelivered",
            )
        )
    }
    lines: "list[dict]" = []
    lines += [_dictation(times["copied"]), _verdict(times["copied"], VERDICT_COPIED)]
    lines += [
        _dictation(times["edited"]),
        _verdict(times["edited"], VERDICT_EDITED, edited="my own words"),
    ]
    lines += [_dictation(times["wrong"]), _verdict(times["wrong"], VERDICT_WRONG)]
    lines += [_dictation(times["unjudged"]), _verdict(times["unjudged"], VERDICT_UNJUDGED)]
    lines += [
        _dictation(times["never_shown"], outcome="pasted_cleaned"),
        _verdict(times["never_shown"], VERDICT_NEVER_SHOWN),
    ]
    lines += [_dictation(times["unfiled"])]
    lines += [
        _dictation(
            times["raw"], outcome="boxed_raw", mode="raw", raw="as heard", language="en"
        )
    ]
    lines += [
        _dictation(
            times["translated"],
            mode="translated",
            cleaned="in english",
            target="en",
        )
    ]
    lines += [_dictation(times["empty"], outcome="empty", raw="", cleaned="")]
    lines += [_dictation(times["transcription_error"], outcome="transcription_error", raw=None, cleaned=None)]
    lines += [_dictation(times["no_key"], outcome="no_cleanup_key", cleaned=None)]
    lines += [_dictation(times["server_down"], outcome="cleanup_server_unreachable", cleaned=None)]
    lines += [_dictation(times["undelivered"], outcome="undelivered")]
    return lines, times


def test_a_record_holding_every_ending_lists_the_dictations_whose_text_reached_the_user(
    tmp_path: Path,
) -> None:
    lines, times = _every_ending()

    rows = build(_read(tmp_path, lines), NOW).rows

    assert [row.when for row in rows] == [
        times["translated"],
        times["raw"],
        times["unfiled"],
        times["never_shown"],
        times["unjudged"],
        times["wrong"],
        times["edited"],
        times["copied"],
    ], "newest first, and neither an empty dictation, a failed transcription, a cleaned one with no key or with the server down, nor one the clipboard refused"


def test_the_row_carries_the_text_language_mode_and_judgment_the_record_holds(
    tmp_path: Path,
) -> None:
    lines, times = _every_ending()

    by_when = {row.when: row for row in build(_read(tmp_path, lines), NOW).rows}

    cleaned = by_when[times["copied"]]
    assert (cleaned.text, cleaned.language, cleaned.mode, cleaned.judgment) == (
        f"cleaned {_stamp(times['copied'])}",
        "sv",
        history.CLEANED,
        VERDICT_COPIED,
    )
    raw = by_when[times["raw"]]
    assert (raw.text, raw.language, raw.mode) == ("as heard", "en", history.RAW)
    translated = by_when[times["translated"]]
    assert (translated.text, translated.language, translated.mode) == (
        "in english",
        "sv → en",
        history.TRANSLATED,
    )
    assert by_when[times["unfiled"]].judgment is None, "no judgment line is not a judgment"
    assert by_when[times["never_shown"]].judgment == VERDICT_NEVER_SHOWN
    assert by_when[times["unjudged"]].judgment == VERDICT_UNJUDGED


def test_the_users_edit_wins_over_the_delivered_text(tmp_path: Path) -> None:
    lines, times = _every_ending()

    by_when = {row.when: row for row in build(_read(tmp_path, lines), NOW).rows}

    assert by_when[times["edited"]].text == "my own words"


def test_a_later_judgment_stands_in_the_row_and_says_it_came_late(tmp_path: Path) -> None:
    """The mirror's reader lets the last verdict line stand; the history reads
    through it and so reads the same judgment, late flag included."""
    when = _at(0, hour=14, minute=30)
    lines = [
        _dictation(when),
        _verdict(when, VERDICT_COPIED),
        _verdict(when, VERDICT_WRONG, late=True),
    ]

    (row,) = build(_read(tmp_path, lines), NOW).rows

    assert (row.judgment, row.late) == (VERDICT_WRONG, True)


def test_two_dictations_with_one_time_list_the_later_line_first(tmp_path: Path) -> None:
    when = _at(0, hour=9)
    lines = [
        _dictation(when, cleaned="first line"),
        _dictation(when, cleaned="second line"),
    ]

    rows = build(_read(tmp_path, lines), NOW).rows

    assert [row.text for row in rows] == ["second line", "first line"]


def test_a_text_with_nothing_in_it_is_not_a_row(tmp_path: Path) -> None:
    lines = [_dictation(_at(0, hour=9), cleaned="   ")]

    assert build(_read(tmp_path, lines), NOW).rows == ()


def test_a_dictation_with_a_time_that_cannot_be_read_is_left_out_and_counted_by_the_mirror(
    tmp_path: Path,
) -> None:
    """A guard: it passes on the code that still carried the unreachable note.

    A record on disk holds one dictation whose stamp is not a time.  The mirror's
    reader skips that line and counts it as a line it could not read (#484), so
    the history never receives it: the view lists only the readable dictation
    and says nothing of its own, and the count lives in the mirror's problems.
    The break this forbids: the history guessing a day for the line, or saying
    a second note about it that the mirror page already says."""
    readable_line = _dictation(_at(0, hour=10))
    bad_line = dict(_dictation(_at(0, hour=11)), timestamp="yesterday sometime")

    record = _read(tmp_path, [bad_line, readable_line])
    view = build(record, NOW)

    assert [row.stamp for row in view.rows] == [readable_line["timestamp"]]
    assert view.problem is None
    assert record.problems == [
        "1 line(s) of the record could not be read and are not counted."
    ]


# ---------------------------------------------------------------------------
# The recording
# ---------------------------------------------------------------------------


def test_a_row_knows_whether_its_recording_is_still_kept(tmp_path: Path) -> None:
    kept, pruned = _at(0, hour=9), _at(0, hour=10)
    lines = [_dictation(kept), _dictation(pruned)]
    record = _read(tmp_path, lines)
    folder = tmp_path / audiostore.AUDIO_DIRNAME
    folder.mkdir()
    audiostore.path_for(_stamp(kept), folder).write_bytes(b"RIFF")

    by_when = {row.when: row for row in build(record, NOW).rows}

    assert by_when[kept].recording is True
    assert by_when[pruned].recording is False
    assert Path(by_when[kept].audio_path) == audiostore.path_for(_stamp(kept), folder)


# ---------------------------------------------------------------------------
# Freshness is the late rule's word
# ---------------------------------------------------------------------------


def test_a_row_is_fresh_while_the_late_rule_would_let_it_be_judged(tmp_path: Path) -> None:
    just_inside = NOW - LATE_WINDOW + timedelta(seconds=1)
    exactly = NOW - LATE_WINDOW
    lines = [_dictation(just_inside), _dictation(exactly)]

    by_when = {row.when: row.fresh for row in build(_read(tmp_path, lines), NOW).rows}

    assert by_when == {just_inside: True, exactly: False}, (
        "exactly an hour is too old: the window is 'under an hour' (tersio.verdict)"
    )


# ---------------------------------------------------------------------------
# Periods, with an injected clock
# ---------------------------------------------------------------------------


def _days_listed(tmp_path: Path, narrowed: Filter, lines: "list[dict]") -> "list[datetime]":
    return [row.when for row in build(_read(tmp_path, lines), NOW, narrowed).rows]


def test_today_is_from_midnight_to_midnight_in_the_clocks_own_zone(tmp_path: Path) -> None:
    last_second_of_yesterday = _at(1, hour=23, minute=59, second=59)
    first_second_of_today = _at(0, hour=0, minute=0, second=0)
    lines = [_dictation(last_second_of_yesterday), _dictation(first_second_of_today)]

    assert _days_listed(tmp_path, Filter(Period.TODAY), lines) == [first_second_of_today]


def test_today_reads_a_line_written_in_another_zone_by_the_clocks_day(tmp_path: Path) -> None:
    """23:30 on 1 December in UTC is 01:30 on 2 December here (+02:00), so a
    line written in UTC is today by the clock's day, not the line's."""
    utc = timezone.utc
    in_utc = datetime(2026, 12, 1, 23, 30, tzinfo=utc)
    lines = [_dictation(in_utc)]

    assert _days_listed(tmp_path, Filter(Period.TODAY), lines) == [in_utc]


def test_the_last_seven_days_are_today_and_the_six_dates_before_it(tmp_path: Path) -> None:
    oldest_in = _at(6, hour=0, minute=0)
    newest_out = _at(7, hour=23, minute=59, second=59)
    lines = [_dictation(newest_out), _dictation(oldest_in), _dictation(_at(0))]

    assert _days_listed(tmp_path, Filter(Period.LAST_SEVEN_DAYS), lines) == [
        _at(0),
        oldest_in,
    ]


def test_two_dates_take_both_ends_as_whole_days(tmp_path: Path) -> None:
    before = _at(5, hour=23, minute=59, second=59)
    first_day_start = _at(4, hour=0)
    last_day_end = _at(2, hour=23, minute=59, second=59)
    after = _at(1, hour=0)
    lines = [_dictation(t) for t in (before, first_day_start, last_day_end, after)]
    narrowed = Filter(Period.DATES, first=_at(4).date(), last=_at(2).date())

    assert _days_listed(tmp_path, narrowed, lines) == [last_day_end, first_day_start]


def test_two_dates_with_one_end_open_reach_as_far_as_the_record_does(tmp_path: Path) -> None:
    old, recent = _at(40), _at(1)
    lines = [_dictation(old), _dictation(recent)]

    assert _days_listed(tmp_path, Filter(Period.DATES, first=_at(10).date()), lines) == [recent]
    assert _days_listed(tmp_path, Filter(Period.DATES, last=_at(10).date()), lines) == [old]


def test_two_dates_in_the_wrong_order_say_so_and_list_nothing(tmp_path: Path) -> None:
    lines = [_dictation(_at(1))]
    narrowed = Filter(Period.DATES, first=_at(0).date(), last=_at(3).date())

    view = build(_read(tmp_path, lines), NOW, narrowed)

    assert view.rows == ()
    assert view.problem == history.DATES_REVERSED


def test_the_whole_record_is_listed_when_no_period_is_chosen(tmp_path: Path) -> None:
    lines = [_dictation(_at(400)), _dictation(_at(0))]

    assert len(build(_read(tmp_path, lines), NOW).rows) == 2


# ---------------------------------------------------------------------------
# The word
# ---------------------------------------------------------------------------


def test_a_word_matches_without_regard_to_case(tmp_path: Path) -> None:
    lines = [
        _dictation(_at(0, hour=9), cleaned="Faktura från Telia"),
        _dictation(_at(0, hour=10), cleaned="inget om det"),
    ]

    texts = [row.text for row in build(_read(tmp_path, lines), NOW, Filter(words="TELIA")).rows]

    assert texts == ["Faktura från Telia"]


def test_a_word_is_matched_against_the_text_the_user_ended_with(tmp_path: Path) -> None:
    when = _at(0, hour=9)
    lines = [
        _dictation(when, cleaned="the delivered words"),
        _verdict(when, VERDICT_EDITED, edited="the corrected words"),
    ]
    record = _read(tmp_path, lines)

    assert [r.text for r in build(record, NOW, Filter(words="corrected")).rows] == [
        "the corrected words"
    ]
    assert build(record, NOW, Filter(words="delivered")).rows == ()


def test_a_word_and_a_period_narrow_together(tmp_path: Path) -> None:
    lines = [
        _dictation(_at(3, hour=9), cleaned="invoice old"),
        _dictation(_at(0, hour=9), cleaned="invoice new"),
        _dictation(_at(0, hour=10), cleaned="something else"),
    ]

    rows = build(_read(tmp_path, lines), NOW, Filter(Period.TODAY, words="invoice")).rows

    assert [r.text for r in rows] == ["invoice new"]


def test_nothing_that_matches_still_counts_what_was_there(tmp_path: Path) -> None:
    lines = [_dictation(_at(0, hour=9))]

    view = build(_read(tmp_path, lines), NOW, Filter(words="no such word"))

    assert (view.rows, view.total) == ((), 1)


# ---------------------------------------------------------------------------
# The dates typed into the window
# ---------------------------------------------------------------------------


def test_a_typed_date_is_read_and_a_blank_one_is_an_open_end() -> None:
    assert parse_date(" 2026-12-02 ") == date(2026, 12, 2)
    assert parse_date("   ") is None


def test_a_typed_date_that_is_not_one_is_refused_naming_what_to_write() -> None:
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        parse_date("2 december")


# ---------------------------------------------------------------------------
# Many rows
# ---------------------------------------------------------------------------


def test_only_the_newest_rows_are_drawn_and_the_rest_are_counted(tmp_path: Path) -> None:
    count = history.SHOWN_AT_MOST + 5
    lines = [_dictation(_at(0, hour=0) + timedelta(seconds=n)) for n in range(count)]

    view = build(_read(tmp_path, lines), NOW)

    assert (len(view.rows), len(view.shown), view.hidden) == (count, history.SHOWN_AT_MOST, 5)
    assert view.shown[0].when > view.shown[-1].when


def test_building_the_view_from_a_year_of_dictating_is_timed(
    tmp_path: Path, record_property: "pytest.RecordProperty"
) -> None:
    """36 500 dictations, a year at a hundred a day.  The number goes in the
    report; the bound only says it is not minutes."""
    start = NOW - timedelta(days=365)
    lines = []
    for n in range(36_500):
        when = start + timedelta(seconds=n * 864)
        lines.append(_dictation(when, cleaned=f"dictation number {n}"))
        if n % 3 == 0:
            lines.append(_verdict(when, VERDICT_COPIED))
    began = time.perf_counter()
    record = _read(tmp_path, lines)
    reading = time.perf_counter() - began

    began = time.perf_counter()
    view = build(record, NOW)
    whole = time.perf_counter() - began
    began = time.perf_counter()
    narrowed = build(record, NOW, Filter(Period.LAST_SEVEN_DAYS, words="number 3"))
    narrowed_in = time.perf_counter() - began

    record_property("build_36500_seconds", round(whole, 3))
    print(
        f"36500 dictations: writing and reading the record {reading:.3f} s (the "
        f"mirror's reader, and the test writing the file); history.build {whole:.3f} s; narrowed {narrowed_in:.3f} s"
    )
    assert len(view.rows) == 36_500
    assert narrowed.rows and all(
        "number 3" in row.text for row in narrowed.rows
    )
    assert whole < 20
