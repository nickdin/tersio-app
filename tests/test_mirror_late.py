"""Ticket #474: the mirror counts late judgments (spec #146, ADR-0014).

A late judgment is a second verdict line carrying ``late: true``.  The mirror
already lets the last verdict line for a dictation stand; what this ticket adds
is that the page says how many of the counted judgments came late, and marks
those rows in its list of edited and thumbed-down dictations.  A record with no
``late`` field anywhere reads exactly as before: the golden below was rendered
by the base commit's ``tersio/mirror.py``, before it changed.

Every test writes its record into its own ``tmp_path``.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from test_mirror import _tables
from tersio import mirror
from tersio.emplog import (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_NEVER_SHOWN,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
)

NOW = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)
GOLDEN = Path(__file__).parent / "goldens" / "474-mirror-without-late.html"
WHOLE = "The whole record"


def _stamp(n: int) -> str:
    return (NOW - timedelta(days=1, seconds=-n)).isoformat(timespec="milliseconds")


def _dictation(n: int, *, outcome: str = "boxed_cleaned") -> dict:
    return {
        "timestamp": _stamp(n),
        "mode": "cleaned",
        "outcome": outcome,
        "raw_text": f"raw {n}",
        "cleaned_text": f"cleaned {n}",
        "profile": {
            "name": "standard", "polish": 3, "written_language": 3, "freedom": 3,
            "structure": 3, "emoji": False, "addition_swedish": "", "addition_english": "",
        },
        "cleanup_provider": "anthropic",
        "cleanup_model": "m",
        "whisper_model": "w",
        "language": "sv",
        "audio_peak": 0.4,
    }


def _verdict(n: int, verdict: str, *, edited: str | None = None,
             late: bool | None = None) -> dict:
    line = {
        "timestamp": _stamp(n), "kind": "verdict", "dictation": _stamp(n),
        "verdict": verdict, "reason": None, "edited_text": edited, "took_part": False,
    }
    if late is not None:
        line["late"] = late
    return line


def _every_ending() -> list[dict]:
    """One dictation per ending, none of them with a ``late`` field."""
    lines: list[dict] = []
    lines += [_dictation(1), _verdict(1, VERDICT_COPIED)]
    lines += [_dictation(2), _verdict(2, VERDICT_EDITED, edited="edited 2")]
    lines += [_dictation(3), _verdict(3, VERDICT_WRONG)]
    lines += [_dictation(4), _verdict(4, VERDICT_UNJUDGED)]
    lines += [_dictation(5, outcome="pasted_cleaned"), _verdict(5, VERDICT_NEVER_SHOWN)]
    lines += [_dictation(6)]  # no judgment filed yet
    lines += [_dictation(7, outcome="empty")]  # nothing to judge
    return lines


def _page(tmp_path: Path, lines: list[dict]) -> str:
    path = tmp_path / "empirics.jsonl"
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in lines),
                    encoding="utf-8")
    out = mirror.build_page(record=path, page=tmp_path / "mirror.html", now=NOW)
    # The listing names where each recording would be, under the test's own folder.
    return re.sub(r"<code>[^<]*/audio/", "<code>AUDIO/", out.read_text(encoding="utf-8"))


def test_a_record_with_no_late_field_renders_the_page_it_always_did(tmp_path: Path) -> None:
    """guard: Box 7 — the golden was rendered by ``7d8197d``'s ``tersio/mirror.py``."""
    assert _page(tmp_path, _every_ending()) == GOLDEN.read_text(encoding="utf-8")


# ---- late judgments ---------------------------------------------------


def _rows(page: str, table: str = "Language") -> dict[str, list[str]]:
    return _tables(page)[(WHOLE, table)]


def _summary(page: str) -> str:
    """The whole record's summary paragraph (the second one on the page)."""
    return re.findall(r"<p>\d+ dictation\(s\)[^<]*</p>", page)[1]


def _listing_cells(page: str) -> list[list[str]]:
    """The cells of the whole record's listing, one list per row."""
    whole = page.split("<h2>The whole record</h2>")[1]
    body = whole.split('<table class="listing">')[1]
    return [re.findall(r"<td>(.*?)</td>", row) for row in body.split("<tr>")[2:]]


def test_a_late_thumbs_down_after_a_copy_counts_the_dictation_once_under_wrong(
    tmp_path: Path,
) -> None:
    page = _page(tmp_path, [
        _dictation(1),
        _verdict(1, VERDICT_COPIED),
        _verdict(1, VERDICT_WRONG, late=True),
    ])
    assert _rows(page) == {"sv": ["0", "0", "1", "0", "0", "0", "0% 0 of 1"]}
    assert "1 dictation(s)" in _summary(page)


def test_the_summary_says_how_many_judgments_came_late(tmp_path: Path) -> None:
    page = _page(tmp_path, [
        _dictation(1), _verdict(1, VERDICT_COPIED), _verdict(1, VERDICT_WRONG, late=True),
        _dictation(2), _verdict(2, VERDICT_COPIED),
        _dictation(3), _verdict(3, VERDICT_UNJUDGED), _verdict(3, VERDICT_COPIED, late=True),
    ])
    assert "2 of the counted judgments came late" in _summary(page)
    assert _rows(page) == {"sv": ["2", "0", "1", "0", "0", "0", "67% 2 of 3"]}


def test_a_late_edit_after_a_copy_is_listed_with_its_text_and_marked_late(
    tmp_path: Path,
) -> None:
    page = _page(tmp_path, [
        _dictation(1),
        _verdict(1, VERDICT_COPIED),
        _verdict(1, VERDICT_EDITED, edited="late edit", late=True),
    ])
    assert _rows(page) == {"sv": ["0", "1", "0", "0", "0", "0", "0% 0 of 1"]}
    [row] = _listing_cells(page)
    assert row[1] == "edited, judged late"
    assert row[4] == "late edit"


def test_a_late_thumbs_down_row_in_the_listing_says_it_was_late(tmp_path: Path) -> None:
    page = _page(tmp_path, [
        _dictation(1), _verdict(1, VERDICT_COPIED), _verdict(1, VERDICT_WRONG, late=True),
        _dictation(2), _verdict(2, VERDICT_WRONG),
    ])
    assert sorted(row[1] for row in _listing_cells(page)) == [
        "thumbs-down", "thumbs-down, judged late",
    ]


def test_a_second_line_with_no_late_field_changes_nothing_on_the_page_but_the_count(
    tmp_path: Path,
) -> None:
    """The reader still lets the last line stand; only a real ``late: true`` is late."""
    page = _page(tmp_path, [
        _dictation(1), _verdict(1, VERDICT_COPIED), _verdict(1, VERDICT_WRONG),
        _dictation(2), _verdict(2, VERDICT_COPIED), _verdict(2, VERDICT_WRONG, late=False),
    ])
    assert _rows(page) == {"sv": ["0", "0", "2", "0", "0", "0", "0% 0 of 2"]}
    assert "late" not in _summary(page)
    assert all("late" not in row[1] for row in _listing_cells(page))


def test_a_late_flag_that_is_not_true_reads_as_not_late(tmp_path: Path) -> None:
    line = _verdict(1, VERDICT_WRONG)
    line["late"] = "yes"
    page = _page(tmp_path, [_dictation(1), _verdict(1, VERDICT_COPIED), line])
    assert "late" not in _summary(page)


def test_a_late_line_for_a_dictation_that_is_not_in_the_record_is_an_orphan_not_late(
    tmp_path: Path,
) -> None:
    page = _page(tmp_path, [_dictation(1), _verdict(1, VERDICT_COPIED),
                            _verdict(9, VERDICT_WRONG, late=True)])
    assert "late" not in _summary(page)
    assert "point at a dictation that is not in the record" in page
