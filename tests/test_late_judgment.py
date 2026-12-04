"""Ticket #474: the thumbs-down key works after a copy (spec #146, ADR-0014).

The rule for what may still move lives in :func:`tersio.verdict.late_move`; the
thumbs-down key and :meth:`~tersio.verdict.Marker.judge_late` ask it.  Every test
writes into its own ``tmp_path`` and injects the clock, so none waits on real
time.  ``Marker.judge`` stays once per dictation, and its tests are in
``tests/test_verdict.py``, unchanged.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tersio import verdict
from tersio.verdict import (
    ALREADY,
    LATE_WINDOW,
    NOT_WRITTEN,
    TOO_OLD,
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_NEVER_SHOWN,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
    LateRefusal,
    Marker,
    late_move,
)

DICTATED = datetime(2026, 12, 2, 10, 0, 0, tzinfo=timezone.utc)
STAMP = DICTATED.isoformat(timespec="milliseconds")

JUST_UNDER = LATE_WINDOW - timedelta(seconds=1)  # 59:59
JUST_OVER = LATE_WINDOW + timedelta(seconds=1)  # 60:01

ALL = (VERDICT_COPIED, VERDICT_EDITED, VERDICT_WRONG, VERDICT_UNJUDGED, VERDICT_NEVER_SHOWN)

#: The spec's table (#146 *Implementation Decisions*), written out by hand and
#: never read from the module: current judgment -> the moves it allows.
TABLE = {
    VERDICT_COPIED: {VERDICT_EDITED, VERDICT_WRONG},
    VERDICT_EDITED: {VERDICT_EDITED, VERDICT_WRONG},
    VERDICT_UNJUDGED: {VERDICT_COPIED, VERDICT_EDITED, VERDICT_WRONG},
    VERDICT_NEVER_SHOWN: {VERDICT_WRONG},
    VERDICT_WRONG: set(),
}


# ---- the rule ---------------------------------------------------------


@pytest.mark.parametrize("requested", ALL)
@pytest.mark.parametrize("current", ALL)
def test_the_rule_answers_the_specs_table_for_every_pair_inside_the_hour(
    current: str, requested: str
) -> None:
    move = late_move(current, requested, JUST_UNDER)
    if requested in TABLE[current]:
        assert move.allowed and move.refusal is None
    elif current == VERDICT_WRONG:
        assert not move.allowed and move.refusal is LateRefusal.FINAL
    else:
        assert not move.allowed and move.refusal is LateRefusal.NOT_A_MOVE


@pytest.mark.parametrize("requested", ALL)
@pytest.mark.parametrize("current", ALL)
def test_past_the_hour_every_allowed_move_is_refused_as_too_old(
    current: str, requested: str
) -> None:
    move = late_move(current, requested, JUST_OVER)
    assert not move.allowed
    if requested in TABLE[current]:
        assert move.refusal is LateRefusal.TOO_OLD
    elif current == VERDICT_WRONG:
        assert move.refusal is LateRefusal.FINAL
    else:
        assert move.refusal is LateRefusal.NOT_A_MOVE


def test_the_window_is_under_an_hour_and_is_sixty_minutes() -> None:
    assert LATE_WINDOW == timedelta(minutes=60)
    assert late_move(VERDICT_COPIED, VERDICT_WRONG, timedelta(minutes=59, seconds=59)).allowed
    exactly = late_move(VERDICT_COPIED, VERDICT_WRONG, timedelta(minutes=60))
    assert exactly.refusal is LateRefusal.TOO_OLD
    over = late_move(VERDICT_COPIED, VERDICT_WRONG, timedelta(minutes=60, seconds=1))
    assert over.refusal is LateRefusal.TOO_OLD


def test_a_dictation_with_no_judgment_has_no_late_move() -> None:
    assert late_move(None, VERDICT_WRONG, timedelta(0)).refusal is LateRefusal.NOT_A_MOVE


def test_a_negative_age_is_fresh() -> None:
    assert late_move(VERDICT_COPIED, VERDICT_WRONG, timedelta(seconds=-5)).allowed


def test_dictation_age_is_measured_from_the_stamp() -> None:
    assert verdict.dictation_age(STAMP, DICTATED + timedelta(minutes=7)) == timedelta(minutes=7)


# ---- the key ----------------------------------------------------------


def _marker(tmp_path: Path, *, minutes: float = 5) -> tuple[Marker, Path]:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path, clock=lambda: DICTATED + timedelta(minutes=minutes))
    return marker, path


def _lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def _logged(marker: Marker) -> None:
    marker.remember(STAMP)


def test_the_key_after_a_copy_writes_one_late_wrong_line_beside_the_copy(tmp_path: Path) -> None:
    marker, path = _marker(tmp_path)
    _logged(marker)
    assert marker.judge(STAMP, VERDICT_COPIED)
    before = path.read_text(encoding="utf-8")

    result = marker.mark()

    assert result.written and result.message == verdict.MARKED
    after = path.read_text(encoding="utf-8")
    assert after.startswith(before), "the first line is untouched"
    lines = _lines(path)
    assert [x["verdict"] for x in lines] == [VERDICT_COPIED, VERDICT_WRONG]
    assert lines[1]["late"] is True and lines[1]["dictation"] == STAMP
    assert "late" not in lines[0]


def test_an_in_the_moment_judgment_carries_no_late_field(tmp_path: Path) -> None:
    marker, path = _marker(tmp_path)
    _logged(marker)
    assert marker.mark().written
    assert "late" not in _lines(path)[0]


def test_the_key_after_an_edit_writes_a_late_wrong_line(tmp_path: Path) -> None:
    marker, path = _marker(tmp_path)
    _logged(marker)
    assert marker.judge(STAMP, VERDICT_EDITED, edited_text="my edit")
    assert marker.mark().written
    lines = _lines(path)
    assert [x["verdict"] for x in lines] == [VERDICT_EDITED, VERDICT_WRONG]
    assert lines[0]["edited_text"] == "my edit" and lines[1]["late"] is True


def test_the_key_after_a_dismiss_writes_a_late_wrong_line(tmp_path: Path) -> None:
    marker, path = _marker(tmp_path)
    _logged(marker)
    assert marker.judge(STAMP, VERDICT_UNJUDGED)
    assert marker.mark().written
    assert [x["verdict"] for x in _lines(path)] == [VERDICT_UNJUDGED, VERDICT_WRONG]
    assert _lines(path)[1]["late"] is True


NEWER = (DICTATED + timedelta(minutes=1)).isoformat(timespec="milliseconds")


def test_the_key_on_a_pasted_dictation_judges_it_wrong_in_the_moment(tmp_path: Path) -> None:
    """#482, the daemon's order: the never-shown note is still waiting when the key lands.

    One plain ``wrong`` (#102), no ``late`` field, and the note never files.
    """
    marker, path = _marker(tmp_path)
    _logged(marker)
    marker.never_shown(STAMP)
    assert marker.mark().written
    marker.settle_at_shutdown()  # would file the note, were it still waiting
    lines = _lines(path)
    assert [x["verdict"] for x in lines] == [VERDICT_WRONG]
    assert lines[0]["dictation"] == STAMP and "late" not in lines[0]


def test_the_key_after_a_newer_dictation_judges_that_one_and_the_pasted_one_files_never_shown(
    tmp_path: Path,
) -> None:
    """#482: ``remember(next)`` moves the latest on *and* files the earlier note."""
    marker, path = _marker(tmp_path)
    _logged(marker)
    marker.never_shown(STAMP)
    marker.remember(NEWER)
    assert marker.mark().written
    lines = _lines(path)
    assert [(x["dictation"], x["verdict"]) for x in lines] == [
        (STAMP, VERDICT_NEVER_SHOWN),
        (NEWER, VERDICT_WRONG),
    ]
    assert all("late" not in x for x in lines)


def test_a_filed_never_shown_takes_a_late_wrong_through_the_late_road(tmp_path: Path) -> None:
    """The history's road (#476): a filed never-shown is not the key's to move."""
    marker, path = _marker(tmp_path)
    _logged(marker)
    marker.never_shown(STAMP)
    marker.flush_never_shown()
    assert [x["verdict"] for x in _lines(path)] == [VERDICT_NEVER_SHOWN]
    assert marker.judge_late(STAMP, VERDICT_WRONG).written
    lines = _lines(path)
    assert [x["verdict"] for x in lines] == [VERDICT_NEVER_SHOWN, VERDICT_WRONG]
    assert lines[1]["late"] is True


def test_a_second_press_on_a_thumbed_down_dictation_writes_nothing(tmp_path: Path) -> None:
    marker, path = _marker(tmp_path)
    _logged(marker)
    marker.judge(STAMP, VERDICT_COPIED)
    assert marker.mark().written
    again = marker.mark()
    assert not again.written and again.message == ALREADY
    assert len(_lines(path)) == 2


def test_a_press_on_a_dictation_over_an_hour_old_writes_nothing_and_says_so(
    tmp_path: Path,
) -> None:
    marker, path = _marker(tmp_path, minutes=61)
    _logged(marker)
    marker.judge(STAMP, VERDICT_COPIED)
    result = marker.mark()
    assert not result.written and result.message == TOO_OLD
    assert "hour" in TOO_OLD and TOO_OLD != ALREADY
    assert len(_lines(path)) == 1


def test_a_press_on_a_pasted_dictation_over_an_hour_old_writes_nothing_and_says_so(
    tmp_path: Path,
) -> None:
    """#480, paste road: its never-shown note is still waiting, and nothing was judged."""
    marker, path = _marker(tmp_path, minutes=120)
    _logged(marker)
    marker.never_shown(STAMP)
    result = marker.mark()
    assert not result.written and result.message == TOO_OLD
    assert not path.exists()
    marker.settle_at_shutdown()  # the waiting note files as before
    assert [x["verdict"] for x in _lines(path)] == [VERDICT_NEVER_SHOWN]


def test_a_press_on_a_box_left_standing_over_an_hour_writes_nothing_and_says_so(
    tmp_path: Path,
) -> None:
    """#480, box road: a box nobody dismissed, two hours on, with no judgment yet."""
    marker, path = _marker(tmp_path, minutes=120)
    _logged(marker)
    marker.showing(STAMP)
    result = marker.mark()
    assert not result.written and result.message == TOO_OLD
    assert not path.exists()


def test_a_stamp_the_key_cannot_read_as_a_time_is_judged_as_fresh_and_says_so(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Unknown is not old: the press writes as it did before #474, and the log says why."""
    marker, path = _marker(tmp_path, minutes=120)
    marker.remember("not a time")
    with caplog.at_level("WARNING", logger="tersio.verdict"):
        assert marker.mark().written
    assert [x["verdict"] for x in _lines(path)] == [VERDICT_WRONG]
    assert "cannot be read as a time" in caplog.text


def test_a_press_just_under_an_hour_on_an_unjudged_dictation_still_writes(
    tmp_path: Path,
) -> None:
    marker, path = _marker(tmp_path, minutes=59.9)
    _logged(marker)
    marker.never_shown(STAMP)
    assert marker.mark().written
    assert [x["verdict"] for x in _lines(path)] == [VERDICT_WRONG]


def test_the_hour_runs_from_the_dictation_not_from_the_judgment(tmp_path: Path) -> None:
    """Copied fifty minutes in, pressed at sixty-one: too old, though the copy was recent."""
    now = {"t": DICTATED + timedelta(minutes=50)}
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path, clock=lambda: now["t"])
    _logged(marker)
    marker.judge(STAMP, VERDICT_COPIED)
    now["t"] = DICTATED + timedelta(minutes=61)
    result = marker.mark()
    assert not result.written and result.message == TOO_OLD
    now["t"] = DICTATED + timedelta(minutes=59, seconds=59)
    assert marker.mark().written


def test_a_copy_still_crossing_onto_the_loop_answers_already_and_writes_nothing(
    tmp_path: Path,
) -> None:
    marker, path = _marker(tmp_path)
    _logged(marker)
    assert marker.claim(STAMP)  # the press has claimed; its line is not written yet
    result = marker.mark()
    assert not result.written and result.message == ALREADY
    assert not path.exists()


def test_a_dictation_landing_mid_press_is_not_judged_by_mistake(tmp_path: Path) -> None:
    marker, path = _marker(tmp_path)
    _logged(marker)
    marker.judge(STAMP, VERDICT_COPIED)
    newer = (DICTATED + timedelta(minutes=1)).isoformat(timespec="milliseconds")
    original_put = marker._put

    def put_while_a_newer_dictation_lands(*args, **kwargs):  # noqa: ANN002, ANN003
        marker.remember(newer)
        return original_put(*args, **kwargs)

    marker._put = put_while_a_newer_dictation_lands  # type: ignore[method-assign]
    assert marker.mark().written
    assert {x["dictation"] for x in _lines(path)} == {STAMP}
    # and the newer dictation can still be judged
    assert marker.mark().written
    assert _lines(path)[-1]["dictation"] == newer and "late" not in _lines(path)[-1]


def test_a_failed_late_write_gives_the_claim_back(tmp_path: Path) -> None:
    marker, path = _marker(tmp_path)
    _logged(marker)
    marker.judge(STAMP, VERDICT_COPIED)
    original_put = marker._put
    marker._put = lambda *a, **k: False  # type: ignore[method-assign]
    failed = marker.mark()
    assert not failed.written and failed.message == NOT_WRITTEN
    marker._put = original_put  # type: ignore[method-assign]
    assert marker.mark().written
    assert [x["verdict"] for x in _lines(path)] == [VERDICT_COPIED, VERDICT_WRONG]


def test_two_late_presses_cannot_both_write(tmp_path: Path) -> None:
    """A press landing while the first is writing finds the move already claimed."""
    marker, path = _marker(tmp_path)
    _logged(marker)
    marker.judge(STAMP, VERDICT_COPIED)
    original_put = marker._put
    second: list[verdict.MarkResult] = []

    def put_with_a_second_press_inside(*args, **kwargs):  # noqa: ANN002, ANN003
        second.append(marker.mark())
        return original_put(*args, **kwargs)

    marker._put = put_with_a_second_press_inside  # type: ignore[method-assign]
    assert marker.mark().written
    assert not second[0].written and second[0].message == ALREADY
    assert len(_lines(path)) == 2


def test_the_box_is_taken_down_by_a_late_thumbs_down_too(tmp_path: Path) -> None:
    marker, _ = _marker(tmp_path)
    _logged(marker)
    closed: list[str] = []
    marker.judge(STAMP, VERDICT_COPIED)
    marker.showing(STAMP, close=lambda: closed.append("closed"))
    assert marker.mark().written
    assert closed == ["closed"]


# ---- the late road, for the history that follows ----------------------


@pytest.mark.parametrize("requested", (VERDICT_COPIED, VERDICT_EDITED, VERDICT_WRONG))
@pytest.mark.parametrize("current", ALL)
def test_judge_late_follows_the_table_for_a_dictation_read_from_the_record(
    tmp_path: Path, current: str, requested: str
) -> None:
    marker, path = _marker(tmp_path)
    result = marker.judge_late(STAMP, requested, current=current, edited_text="e")
    allowed = requested in TABLE[current]
    assert result.written is allowed
    assert path.exists() is allowed
    if allowed:
        line = _lines(path)[0]
        assert line["late"] is True and line["verdict"] == requested
        assert line["edited_text"] == "e"


def test_judge_late_prefers_what_the_marker_wrote_to_what_the_record_said(
    tmp_path: Path,
) -> None:
    marker, path = _marker(tmp_path)
    marker.judge(STAMP, VERDICT_COPIED)
    # The record the caller read is older than the copy just made.
    assert not marker.judge_late(STAMP, VERDICT_COPIED, current=VERDICT_UNJUDGED).written
    assert len(_lines(path)) == 1


def test_judge_late_with_no_known_judgment_writes_nothing(tmp_path: Path) -> None:
    marker, path = _marker(tmp_path)
    result = marker.judge_late(STAMP, VERDICT_WRONG)
    assert not result.written and not path.exists()


def test_judge_late_over_an_hour_is_refused_as_too_old(tmp_path: Path) -> None:
    marker, path = _marker(tmp_path, minutes=90)
    result = marker.judge_late(STAMP, VERDICT_WRONG, current=VERDICT_COPIED)
    assert not result.written and result.message == TOO_OLD and not path.exists()


def test_judge_late_for_no_dictation_writes_nothing(tmp_path: Path) -> None:
    marker, path = _marker(tmp_path)
    assert not marker.judge_late(None, VERDICT_WRONG, current=VERDICT_COPIED).written
    assert not path.exists()


def test_judge_stays_once_per_dictation_even_when_the_rule_would_allow_a_move(
    tmp_path: Path,
) -> None:
    marker, path = _marker(tmp_path)
    assert marker.judge(STAMP, VERDICT_COPIED)
    assert not marker.judge(STAMP, VERDICT_WRONG)
    assert len(_lines(path)) == 1
