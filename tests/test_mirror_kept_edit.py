"""Ticket #485: a later judgment line with no edited text keeps the earlier edit.

Since #474 a dictation can get a second, late judgment line.  The mirror's
reader lets the last line decide the verdict and the late flag, but the text the
user ended with is theirs: a thumbs-down judges the result, it does not undo the
edit (#146's story 18, and its table, which makes *edited → thumbs-down* a legal
move).  A line that carries a new edited text replaces the old one.

Every test writes its record into its own ``tmp_path``.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tersio import history, mirror
from tersio.emplog import VERDICT_COPIED, VERDICT_EDITED, VERDICT_WRONG

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)
WHEN = datetime(2026, 12, 2, 10, 0, tzinfo=ZONE)
STAMP = WHEN.isoformat(timespec="milliseconds")


def _dictation() -> dict:
    return {
        "timestamp": STAMP, "mode": "cleaned", "outcome": "boxed_cleaned",
        "raw_text": "raw words", "cleaned_text": "cleaned words", "profile": None,
        "cleanup_model": "m", "whisper_model": "w", "language": "sv",
        "target_language": None, "audio_peak": 0.4,
    }


def _verdict(second: int, verdict: str, *, edited: str | None = None,
             late: bool | None = None) -> dict:
    line = {
        "timestamp": (WHEN + timedelta(seconds=second)).isoformat(timespec="milliseconds"),
        "kind": "verdict", "dictation": STAMP, "verdict": verdict, "reason": None,
        "edited_text": edited, "took_part": False,
    }
    if late is not None:
        line["late"] = late
    return line


def _read(tmp_path: Path, *lines: dict) -> mirror.Record:
    path = tmp_path / "empirics.jsonl"
    path.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines),
        encoding="utf-8",
    )
    return mirror.read_record(path)


def test_a_late_thumbs_down_after_an_edit_keeps_the_edit(tmp_path: Path) -> None:
    """Breaks if the bookkeeping keeps the *last* line's edited text again
    (``edited_texts[target] = edited if isinstance(edited, str) else None``): the
    late ``wrong`` line carries none and would wipe the edit."""
    read = _read(
        tmp_path, _dictation(),
        _verdict(1, VERDICT_EDITED, edited="my own words"),
        _verdict(2, VERDICT_WRONG, late=True),
    )

    (row,) = read.dictations

    assert (row.verdict, row.late, row.edited_text) == (VERDICT_WRONG, True, "my own words")


def test_a_second_edit_replaces_the_first(tmp_path: Path) -> None:
    """Guard (passes on the base too): breaks if a new edited text stops
    replacing the old one — the over-correction of keeping the *first* text."""
    read = _read(
        tmp_path, _dictation(),
        _verdict(1, VERDICT_EDITED, edited="first try"),
        _verdict(2, VERDICT_EDITED, edited="second try", late=True),
    )

    (row,) = read.dictations

    assert row.edited_text == "second try"


def test_a_late_thumbs_down_after_a_copy_leaves_the_edit_empty(tmp_path: Path) -> None:
    """Guard (passes on the base too): breaks if the fix invents an edit where
    there was none."""
    read = _read(
        tmp_path, _dictation(),
        _verdict(1, VERDICT_COPIED),
        _verdict(2, VERDICT_WRONG, late=True),
    )

    (row,) = read.dictations

    assert (row.verdict, row.edited_text) == (VERDICT_WRONG, None)


def test_the_history_row_shows_the_edit_after_a_late_thumbs_down(tmp_path: Path) -> None:
    """Breaks two ways: if the reader wipes the edit after a late thumbs-down, or
    if ``delivered_text`` in ``tersio/history.py`` again shows the edit only while
    the judgment that stands is *edited*.  Either way the row would show the
    delivered text instead of the user's own."""
    read = _read(
        tmp_path, _dictation(),
        _verdict(1, VERDICT_EDITED, edited="my own words"),
        _verdict(2, VERDICT_WRONG, late=True),
    )

    (row,) = history.build(read, NOW).rows

    assert (row.text, row.judgment, row.late) == ("my own words", VERDICT_WRONG, True)
