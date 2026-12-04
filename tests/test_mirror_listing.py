"""The mirror's listing of what went wrong (GitHub issue #140, spec #129).

Under each section's counts, every edited and every thumbed-down dictation is
listed with its raw, cleaned and edited text and the recording's path; copied
and unjudged ones are not.  Every test writes its own record into ``tmp_path``
and reads the page back as HTML rows, so a dictation listed in the wrong
section or the wrong column fails instead of passing by coincidence.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import pytest

from tersio import audiostore, mirror
from tersio.emplog import (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_NEVER_SHOWN,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
)

NOW = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)


class _Record:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._n = 0

    def add(
        self,
        verdict: str | None,
        *,
        raw: str,
        cleaned: str | None,
        edited: str | None = None,
        days_ago: float = 1,
        mode: str = "cleaned",
    ) -> str:
        self._n += 1
        stamp = (NOW - timedelta(days=days_ago, seconds=-self._n)).isoformat(
            timespec="milliseconds"
        )
        self._write(
            {
                "timestamp": stamp,
                "mode": mode,
                "outcome": "boxed_cleaned",
                "raw_text": raw,
                "cleaned_text": cleaned,
                "language": "sv",
                "cleanup_model": None if cleaned is None else "m",
                "audio_peak": 0.4,
            }
        )
        if verdict is not None:
            self._write(
                {
                    "timestamp": stamp,
                    "kind": "verdict",
                    "dictation": stamp,
                    "verdict": verdict,
                    "reason": None,
                    "edited_text": edited,
                    "took_part": False,
                }
            )
        return stamp

    def _write(self, entry: dict) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


@pytest.fixture
def record(tmp_path: Path) -> _Record:
    return _Record(tmp_path / "empirics.jsonl")


class _Listings(HTMLParser):
    """Collects the rows of each ``listing`` table under the section it sits in."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: dict[str, list[list[str]]] = {}
        self._h2: list[str] | None = None
        self._section = ""
        self._in_listing = False
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        if tag == "h2":
            self._h2 = []
        elif tag == "table":
            self._in_listing = ("class", "listing") in attrs
        elif tag == "tr" and self._in_listing:
            self._row = []
        elif tag == "td" and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):  # noqa: ANN001
        if tag == "h2" and self._h2 is not None:
            self._section = "".join(self._h2)
            self._h2 = None
        elif tag == "td" and self._cell is not None and self._row is not None:
            self._row.append("".join(self._cell))
            self._cell = None
        elif tag == "tr" and self._row:
            self.rows.setdefault(self._section, []).append(self._row)
            self._row = None
        elif tag == "table":
            self._in_listing = False

    def handle_data(self, data):  # noqa: ANN001
        if self._h2 is not None:
            self._h2.append(data)
        if self._cell is not None:
            self._cell.append(data)


def _page(record: _Record) -> str:
    return mirror.build_page(
        record=record.path, page=record.path.with_name("mirror.html"), now=NOW
    ).read_text(encoding="utf-8")


def _listings(record: _Record) -> dict[str, list[list[str]]]:
    parser = _Listings()
    parser.feed(_page(record))
    return parser.rows


RECENT = "The last 30 days"
WHOLE = "The whole record"


def _audio(record: _Record, stamp: str) -> str:
    return str(audiostore.path_for(stamp, record.path.parent / audiostore.AUDIO_DIRNAME))


def test_every_edited_and_thumbed_down_dictation_is_listed_and_no_other(record):
    edited = record.add(VERDICT_EDITED, raw="ra1", cleaned="cl1", edited="ed1")
    wrong = record.add(VERDICT_WRONG, raw="ra2", cleaned="cl2")
    record.add(VERDICT_COPIED, raw="ra3", cleaned="cl3")
    record.add(VERDICT_UNJUDGED, raw="ra4", cleaned="cl4")
    record.add(VERDICT_NEVER_SHOWN, raw="ra5", cleaned="cl5")
    record.add(None, raw="ra6", cleaned="cl6")

    rows = _listings(record)

    for section in (RECENT, WHOLE):
        assert [(r[2], r[3], r[4], r[5]) for r in rows[section]] == [
            ("ra1", "cl1", "ed1", _audio(record, edited)),
            ("ra2", "cl2", "", _audio(record, wrong)),
        ]
        assert [r[1] for r in rows[section]] == ["edited", "thumbs-down"]


def test_a_thumbed_down_raw_dictation_has_an_empty_cleaned_column(record):
    stamp = record.add(VERDICT_WRONG, raw="just what was heard", cleaned=None, mode="raw")

    row = _listings(record)[WHOLE][0]

    assert (row[2], row[3], row[4]) == ("just what was heard", "", "")
    assert row[5] == _audio(record, stamp)


def test_the_recent_listing_leaves_out_what_is_older_than_thirty_days(record):
    record.add(VERDICT_WRONG, raw="recent", cleaned="c", days_ago=1)
    record.add(VERDICT_EDITED, raw="old", cleaned="c", edited="e", days_ago=31)

    rows = _listings(record)

    assert [r[2] for r in rows[RECENT]] == ["recent"]
    assert [r[2] for r in rows[WHOLE]] == ["recent", "old"]  # file order


def test_the_listing_comes_after_the_counts_in_its_section(record):
    record.add(VERDICT_WRONG, raw="x", cleaned="c")
    page = _page(record)

    recent, whole = page.index(RECENT), page.index(WHOLE)
    counts = [i for i in range(len(page)) if page.startswith("<h3>Language", i)]
    lists = [i for i in range(len(page)) if page.startswith("<h3>Edited and thumbed down", i)]

    assert recent < counts[0] < lists[0] < whole < counts[1] < lists[1]


def test_text_in_the_listing_is_escaped(record):
    record.add(VERDICT_WRONG, raw="<b>&", cleaned="<i>")

    assert _listings(record)[WHOLE][0][2:4] == ["<b>&", "<i>"]


def test_a_record_with_nothing_wrong_has_no_listing(record):
    record.add(VERDICT_COPIED, raw="r", cleaned="c")

    assert _listings(record) == {}
