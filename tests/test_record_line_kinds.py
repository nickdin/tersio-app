"""Ticket #625: the record's reader tells a line's kind apart.

Before this ticket :func:`tersio.mirror.read_record` read every line that was
not a judgment and had a timestamp as a dictation.  A new kind of line — the
revision's, written by the spec in #624 — would then have been counted as a
dictation by the mirror and listed as a row by the History, both of which read
the record through that one reader.

The kinds, as the reader now takes them:

- no ``kind`` at all: a dictation (emplog writes none on a dictation line, and
  59 lines were written before judgments existed);
- ``"verdict"``: a judgment;
- ``"revision"``: a revision, kept in a list of its own since #638;
- any other text: a line of another kind, left out of the dictations and
  counted apart in :attr:`tersio.mirror.Record.other_kinds` — never as damage;
- a ``kind`` that is there but is not text: a damaged line.

Every test writes its record into its own ``tmp_path``.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tersio import history, mirror
from tersio.emplog import VERDICT_COPIED

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)
WHEN = datetime(2026, 12, 2, 10, 0, tzinfo=ZONE)


def _stamp(minutes: float) -> str:
    return (WHEN + timedelta(minutes=minutes)).isoformat(timespec="milliseconds")


DICTATION_STAMP = _stamp(0)
OTHER_STAMP = _stamp(5)


def _dictation(stamp: str = DICTATION_STAMP) -> dict:
    return {
        "timestamp": stamp, "mode": "cleaned", "outcome": "boxed_cleaned",
        "raw_text": "raw words", "cleaned_text": "cleaned words", "profile": None,
        "cleanup_model": "m", "whisper_model": "w", "language": "sv",
        "target_language": None, "audio_peak": 0.4,
    }


def _verdict(target: str, minutes: float) -> dict:
    return {
        "timestamp": _stamp(minutes), "kind": "verdict", "dictation": target,
        "verdict": VERDICT_COPIED, "reason": None, "edited_text": None,
        "took_part": False,
    }


def _other(stamp: str = OTHER_STAMP, kind: object = "newer-kind") -> dict:
    """A line of a kind the reader does not know, shaped as much like a
    dictation as possible — outcome, mode, texts — so that only its ``kind``
    tells it apart."""
    line = _dictation(stamp)
    line["kind"] = kind
    line["cleaned_text"] = "revised words"
    return line


def _write(tmp_path: Path, *lines: dict) -> Path:
    path = tmp_path / "empirics.jsonl"
    path.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines),
        encoding="utf-8",
    )
    return path


def test_a_line_of_an_unknown_kind_is_not_counted_as_a_dictation(tmp_path: Path) -> None:
    """Breaks on an unknown kind read as a dictation: the other line carries a
    timestamp, a mode and an outcome, so the old reader counted it, and the
    mirror said two dictations and the History listed two rows."""
    record = mirror.read_record(
        _write(tmp_path, _dictation(), _verdict(DICTATION_STAMP, 1), _other())
    )

    section = mirror.count(
        record.dictations, mirror.profile_labels(record.dictations), "The whole record"
    )
    rows = history.build(record, NOW).rows

    assert section.total == 1
    assert [row.stamp for row in rows] == [DICTATION_STAMP]
    assert "1 dictation(s)" in mirror.render(record, NOW)


def test_a_judgment_of_a_line_of_another_kind_is_not_an_orphan(tmp_path: Path) -> None:
    """Breaks if the other line's stamp is left out of the stamps a judgment
    may point at: a revision is judged too (#624), and its judgment would then
    be reported as pointing at a dictation that is not in the record."""
    record = mirror.read_record(
        _write(tmp_path, _dictation(), _other(), _verdict(OTHER_STAMP, 6))
    )

    assert record.problems == []
    assert [d.verdict for d in record.dictations] == [None]


def test_the_page_names_the_lines_it_left_out(tmp_path: Path) -> None:
    """Breaks if lines of another kind are skipped in silence: the page's
    notes must say how many were left out and of which kind, so that a count
    that looks low is never a mystery."""
    record = mirror.read_record(
        _write(tmp_path, _dictation(), _other(), _other(_stamp(7)))
    )

    page = mirror.render(record, NOW)

    assert dict(record.other_kinds) == {"newer-kind": 2}
    assert "2 line(s) of a kind this page does not read (“newer-kind”)" in page


def test_a_record_of_only_other_kinds_is_empty_not_unreadable(tmp_path: Path) -> None:
    """Breaks if the left-out lines are put into ``problems``: a record with
    no dictation and only such lines would then be headed *could not be read*,
    telling the user their record is damaged when it is only newer."""
    record = mirror.read_record(_write(tmp_path, _other()))

    page = mirror.render(record, NOW)

    assert record.problems == []
    assert "<h1>The record is empty</h1>" in page
    assert "“newer-kind”" in page


def test_a_kind_that_is_not_text_is_a_damaged_line(tmp_path: Path) -> None:
    """Breaks on a ``null`` kind read as a missing one: emplog's contract is
    that a dictation carries *no* ``kind``, so a line with ``"kind": null`` is
    not one Tersio wrote as a dictation, and counting it would inflate the
    dictations.  A number is no kind's name either."""
    record = mirror.read_record(
        _write(tmp_path, _dictation(), _other(_stamp(5), None), _other(_stamp(6), 7))
    )

    assert [d.stamp for d in record.dictations] == [DICTATION_STAMP]
    assert record.problems == [
        "2 line(s) of the record could not be read and are not counted."
    ]
    assert not record.other_kinds


def test_a_judgment_of_a_line_with_a_kind_that_is_not_text_is_not_also_an_orphan(
    tmp_path: Path,
) -> None:
    """Breaks if such a line's stamp is left out of the damaged stamps: its
    judgment would then be reported a second time, as one pointing at a
    dictation that is not in the record, when the line is there and damaged."""
    record = mirror.read_record(
        _write(tmp_path, _dictation(), _other(OTHER_STAMP, None), _verdict(OTHER_STAMP, 6))
    )

    assert record.problems == [
        "1 line(s) of the record could not be read and are not counted."
    ]


def test_a_record_of_todays_lines_has_nothing_left_out(tmp_path: Path) -> None:
    """Breaks if a dictation (no ``kind``) or a judgment (``"verdict"``) is
    taken for a line of another kind: either would vanish from the counts and
    raise the left-out note on every record written so far."""
    record = mirror.read_record(
        _write(tmp_path, _dictation(), _verdict(DICTATION_STAMP, 1))
    )

    assert [(d.stamp, d.verdict) for d in record.dictations] == [
        (DICTATION_STAMP, VERDICT_COPIED)
    ]
    assert record.problems == []
    assert not record.other_kinds
    assert mirror.left_out_note(record) is None
