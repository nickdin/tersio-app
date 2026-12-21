"""The mirror: how often Tersio got it right, as one page opened from the tray.

GitHub issue #139, spec #129, ADR-0006.  Every test here writes its own record
file into ``tmp_path`` and reads the page back as HTML; nothing reaches the real
record, a real browser or a desktop.  ``conftest.py``'s wall already points
:func:`tersio.emplog.log_path` at each test's own directory, and the last tests
in this file check that the mirror's defaults follow it.

The page is read back through :func:`_tables`, which parses the HTML the way a
reader of it would see it — rows under a section and a table — rather than
searching the text for numbers, so a count in the wrong row or the wrong
section fails instead of passing by coincidence.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import os
import stat
import subprocess
from datetime import datetime, timedelta, timezone
from functools import partial
from html.parser import HTMLParser
from pathlib import Path

import pytest

from tersio import audiostore, emplog, mirror, tray
from tersio.config import Profile
from tersio.emplog import (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_NEVER_SHOWN,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
)
from tersio.pipeline import OUTCOMES, QUIET_PEAK

NOW = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)

HEADERS = ["copied", "edited", "wrong", "unjudged", "never shown", "too quiet", "rate"]


# ---------------------------------------------------------------------------
# A record, written by hand
# ---------------------------------------------------------------------------


def _stamp(days_ago: float, n: int = 0) -> str:
    return (NOW - timedelta(days=days_ago, seconds=-n)).isoformat(timespec="milliseconds")


#: The dials a built line carries unless a test says otherwise; not Standard's.
_DIALS = {"polish": 3, "written_language": 3, "freedom": 3, "structure": 3, "emoji": False}


class _Record:
    """Builds a record file line by line, in the shape :mod:`tersio.emplog` writes."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._n = 0

    def dictation(
        self,
        *,
        days_ago: float = 1,
        verdict: str | None = VERDICT_COPIED,
        language: str | None = "sv",
        mode: str = "cleaned",
        model: str | None = "some-model",
        profile: str | None = "standard",
        addition_swedish: str = "",
        addition_english: str = "",
        dials: dict | None = None,
        peak: float | None = 0.4,
        outcome: str = "boxed_cleaned",
    ) -> str:
        self._n += 1
        stamp = _stamp(days_ago, self._n)
        entry = {
            "timestamp": stamp,
            "mode": mode,
            "outcome": outcome,
            "raw_text": "raw",
            "cleaned_text": "cleaned",
            "profile": None
            if profile is None
            else {
                "name": profile,
                **(_DIALS if dials is None else dials),
                "addition_swedish": addition_swedish,
                "addition_english": addition_english,
            },
            "cleanup_provider": None if model is None else "anthropic",
            "cleanup_model": model,
            "whisper_model": "w",
            "language": language,
            "audio_peak": peak,
        }
        self._append(entry)
        if verdict is not None:
            self._append(
                {
                    "timestamp": stamp,
                    "kind": "verdict",
                    "dictation": stamp,
                    "verdict": verdict,
                    "reason": None,
                    "edited_text": "edited" if verdict == VERDICT_EDITED else None,
                    "took_part": False,
                }
            )
        return stamp

    def raw_line(self, text: str) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(text + "\n")

    def _append(self, entry: dict) -> None:
        self.raw_line(json.dumps(entry, ensure_ascii=False))


@pytest.fixture
def record(tmp_path: Path) -> _Record:
    return _Record(tmp_path / "empirics.jsonl")


def _build(record: _Record) -> str:
    page = mirror.build_page(
        record=record.path, page=record.path.with_name("mirror.html"), now=NOW
    )
    return page.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Reading the page back
# ---------------------------------------------------------------------------


class _Page(HTMLParser):
    """Collects ``{(section, table): {row label: [cells]}}`` and the page's text."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: dict[tuple[str, str], dict[str, list[str]]] = {}
        self.text: list[str] = []
        self._section = ""
        self._table = ""
        self._heading: str | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._skip = False

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in ("style", "title"):
            self._skip = True
        elif tag in ("h1", "h2", "h3"):
            self._heading = tag
            self._buf = []
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "title"):
            self._skip = False
        elif tag in ("h2", "h3") and self._heading == tag:
            text = "".join(self._buf)
            if tag == "h2":
                self._section, self._table = text, ""
            else:
                self._table = text
                self.tables.setdefault((self._section, text), {})
            self._heading = None
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row and self._row[0] not in ("Language", "Mode", "Cleanup model", "Profile"):
                self.tables[(self._section, self._table)][self._row[0]] = self._row[1:]
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        self.text.append(data + " ")
        if self._heading is not None:
            self._buf.append(data)
        if self._cell is not None:
            self._cell.append(data)


def _tables(page: str) -> dict[tuple[str, str], dict[str, list[str]]]:
    parser = _Page()
    parser.feed(page)
    return parser.tables


def _plain(page: str) -> str:
    parser = _Page()
    parser.feed(page)
    return " ".join("".join(parser.text).split())


RECENT = "The last 30 days"
WHOLE = "The whole record"


def _row(page: str, section: str, table: str, label: str) -> list[str]:
    rows = _tables(page)[(section, table)]
    # The model table tags the measured row; the label is what comes before the tag.
    for name, cells in rows.items():
        if name == label or name == f"{label} measured":
            return cells
    raise AssertionError(f"no row {label!r} in {section!r} / {table!r}; rows: {list(rows)}")


# ---------------------------------------------------------------------------
# Counts, per language, mode, model and profile, for both stretches
# ---------------------------------------------------------------------------


def test_the_page_counts_per_language_mode_model_and_profile_for_both_stretches(
    record: _Record,
) -> None:
    # Recent: Swedish cleaned, two copied and one edited; English raw, one wrong.
    record.dictation(days_ago=2)
    record.dictation(days_ago=3)
    record.dictation(days_ago=4, verdict=VERDICT_EDITED)
    record.dictation(days_ago=5, language="en", mode="raw", model=None, profile=None,
                     verdict=VERDICT_WRONG)
    # Older than the stretch: one Swedish copied, on another model and profile.
    record.dictation(days_ago=90, model="older-model", profile="terse")

    page = _build(record)

    assert _row(page, RECENT, "Language", "sv") == ["2", "1", "0", "0", "0", "0", "67% 2 of 3"]
    assert _row(page, RECENT, "Language", "en") == ["0", "0", "1", "0", "0", "0", "0% 0 of 1"]
    assert _row(page, RECENT, "Mode", "cleaned") == ["2", "1", "0", "0", "0", "0", "67% 2 of 3"]
    assert _row(page, RECENT, "Mode", "raw") == ["0", "0", "1", "0", "0", "0", "0% 0 of 1"]
    assert _row(page, RECENT, "Cleanup model", "some-model") == [
        "2", "1", "0", "0", "0", "0", "67% 2 of 3"
    ]
    assert _row(page, RECENT, "Cleanup model", "raw mode, no cleanup")[2] == "1"
    assert _row(page, RECENT, "Profile", "standard") == [
        "2", "1", "0", "0", "0", "0", "67% 2 of 3"
    ]
    assert ("The last 30 days", "Profile") in _tables(page)
    assert "terse" not in _tables(page)[(RECENT, "Profile")]

    # The whole record has the old dictation as well.
    assert _row(page, WHOLE, "Language", "sv") == ["3", "1", "0", "0", "0", "0", "75% 3 of 4"]
    assert _row(page, WHOLE, "Cleanup model", "older-model")[0] == "1"
    assert _row(page, WHOLE, "Profile", "terse")[0] == "1"


def test_a_dictation_thirty_one_days_old_is_only_in_the_whole_record(record: _Record) -> None:
    record.dictation(days_ago=29.9)
    record.dictation(days_ago=31)

    page = _build(record)

    assert _row(page, RECENT, "Language", "sv")[0] == "1"
    assert _row(page, WHOLE, "Language", "sv")[0] == "2"


def test_a_record_with_nothing_in_the_last_thirty_days_says_so(record: _Record) -> None:
    record.dictation(days_ago=60)

    page = _build(record)

    assert (RECENT, "Language") not in _tables(page)
    assert "Nothing was dictated in the last 30 days." in _plain(page)
    assert _row(page, WHOLE, "Language", "sv")[0] == "1"


def test_the_last_judgment_of_a_dictation_is_the_one_counted(record: _Record) -> None:
    stamp = record.dictation(verdict=VERDICT_UNJUDGED)
    record._append(
        {"timestamp": _stamp(0.5), "kind": "verdict", "dictation": stamp,
         "verdict": VERDICT_COPIED, "took_part": False}
    )

    page = _build(record)

    assert _row(page, RECENT, "Language", "sv")[:4] == ["1", "0", "0", "0"]


def test_a_line_written_by_the_real_log_is_read(tmp_path: Path) -> None:
    """The fixtures above are hand-made; this one is the log's own writing."""
    path = tmp_path / "empirics.jsonl"
    stamp = emplog.write_entry(
        mode="cleaned",
        outcome="boxed_cleaned",
        raw_text="hej",
        cleaned_text="Hej.",
        profile=Profile(name="standard"),
        cleanup_provider="anthropic",
        cleanup_model="claude-haiku-4-5",
        whisper_model="w",
        language="sv",
        audio_peak=0.5,
        path=path,
    )
    emplog.write_verdict(dictation=stamp, verdict=VERDICT_COPIED, path=path)

    page = mirror.build_page(record=path, page=tmp_path / "mirror.html").read_text()

    now_row = _row(page, WHOLE, "Cleanup model", "claude-haiku-4-5")
    assert now_row == ["1", "0", "0", "0", "0", "0", "100% 1 of 1"]


# ---------------------------------------------------------------------------
# The profile split
# ---------------------------------------------------------------------------


def test_a_profile_whose_addition_changed_appears_as_two_rows(record: _Record) -> None:
    record.dictation(days_ago=20, profile="standard", verdict=VERDICT_EDITED)
    record.dictation(days_ago=19, profile="standard", verdict=VERDICT_EDITED)
    record.dictation(days_ago=5, profile="standard", addition_swedish="Stavning: Tersio",
                     verdict=VERDICT_COPIED)
    record.dictation(days_ago=4, profile="standard", addition_swedish="Stavning: Tersio",
                     verdict=VERDICT_COPIED)
    record.dictation(days_ago=3, profile="terse")

    page = _build(record)
    rows = _tables(page)[(WHOLE, "Profile")]

    standard_rows = {label: cells for label, cells in rows.items() if label.startswith("standard")}
    assert len(standard_rows) == 2
    before, after = standard_rows.values()
    assert before[:3] == ["0", "2", "0"] and before[-1] == "0% 0 of 2"
    assert after[:3] == ["2", "0", "0"] and after[-1] == "100% 2 of 2"
    # A profile whose addition never changed keeps its plain name.
    assert "terse" in rows
    # The recent stretch reads the same rows under the same names.
    recent_labels = set(_tables(page)[(RECENT, "Profile")])
    assert recent_labels <= set(rows)


def test_a_change_back_is_a_third_row_and_not_a_merge_with_the_first(record: _Record) -> None:
    record.dictation(days_ago=9, profile="standard")
    record.dictation(days_ago=8, profile="standard", addition_english="Keep it short.")
    record.dictation(days_ago=7, profile="standard")

    rows = _tables(_build(record))[(WHOLE, "Profile")]

    assert len([label for label in rows if label.startswith("standard")]) == 3


def test_the_english_addition_alone_also_splits_a_profile(record: _Record) -> None:
    record.dictation(days_ago=9, profile="standard")
    record.dictation(days_ago=8, profile="standard", addition_english="Keep it short.")

    rows = _tables(_build(record))[(WHOLE, "Profile")]

    assert len([label for label in rows if label.startswith("standard")]) == 2


def _old_line(record: _Record, profile: dict) -> None:
    record._append({"timestamp": _stamp(2), "mode": "cleaned", "outcome": "boxed_cleaned",
                    "language": "sv", "cleanup_model": "m", "audio_peak": 0.4,
                    "profile": profile})


def test_lines_written_before_the_addition_existed_do_not_split_a_profile(
    record: _Record,
) -> None:
    """All five dials and no addition fields: the additions read as empty."""
    _old_line(record, {"name": "standard", **_DIALS})
    record.dictation(days_ago=1, profile="standard")

    rows = _tables(_build(record))[(WHOLE, "Profile")]

    assert list(rows) == ["standard"]


def test_a_line_missing_dials_is_not_merged_with_a_line_that_has_them(
    record: _Record,
) -> None:
    _old_line(record, {"name": "standard", "polish": 3})
    record.dictation(days_ago=1, profile="standard")

    rows = _tables(_build(record))[(WHOLE, "Profile")]

    assert list(rows) == [
        f"standard — version 1, from {_stamp(2)[:10]}, dials unknown",
        f"standard — version 2, from {_stamp(1)[:10]}",
    ]


# ---------------------------------------------------------------------------
# The rate
# ---------------------------------------------------------------------------


def test_the_rate_leaves_out_unjudged_and_never_shown_and_counts_them(record: _Record) -> None:
    record.dictation(verdict=VERDICT_COPIED)
    record.dictation(verdict=VERDICT_COPIED)
    record.dictation(verdict=VERDICT_COPIED)
    record.dictation(verdict=VERDICT_EDITED)
    before = _row(_build(record), RECENT, "Language", "sv")
    assert before == ["3", "1", "0", "0", "0", "0", "75% 3 of 4"]

    record.dictation(verdict=VERDICT_UNJUDGED)
    record.dictation(verdict=VERDICT_NEVER_SHOWN)
    after = _row(_build(record), RECENT, "Language", "sv")

    assert after[3] == "1", "the unjudged dictation is counted"
    assert after[4] == "1", "the never-shown dictation is counted"
    assert after[-1] == before[-1], "and the rate has not moved"


def test_a_dictation_with_text_to_judge_and_no_judgment_line_counts_as_not_judged_yet(
    record: _Record,
) -> None:
    """Its box may still be up, so it is not *unjudged* (issue #191)."""
    record.dictation(verdict=None)

    page = _build(record)
    row = _row(page, RECENT, "Language", "sv")

    assert row[3] == "0" and row[-1] == "no rate"
    assert "1 not judged yet" in _plain(page)


def test_a_row_with_nothing_to_divide_by_shows_no_rate_rather_than_zero(record: _Record) -> None:
    record.dictation(verdict=VERDICT_UNJUDGED)
    record.dictation(verdict=VERDICT_NEVER_SHOWN)

    row = _row(_build(record), RECENT, "Language", "sv")

    assert row[-1] == "no rate"


def test_endings_with_nothing_to_judge_are_counted_apart_and_not_in_the_tables(
    record: _Record,
) -> None:
    record.dictation(verdict=VERDICT_COPIED)
    for outcome in mirror.NOTHING_TO_JUDGE:
        record.dictation(verdict=None, outcome=outcome, peak=0.4)

    page = _build(record)

    assert _row(page, RECENT, "Language", "sv")[:4] == ["1", "0", "0", "0"]
    assert "5 dictation(s), of which 4 ended with nothing to judge" in _plain(page)


def test_the_outcomes_with_nothing_to_judge_are_real_outcomes() -> None:
    assert set(mirror.NOTHING_TO_JUDGE) <= set(OUTCOMES)


# ---------------------------------------------------------------------------
# Quiet dictations
# ---------------------------------------------------------------------------


def test_quiet_dictations_are_counted_from_the_peak_field(record: _Record) -> None:
    record.dictation(peak=QUIET_PEAK / 2)  # quiet
    record.dictation(peak=QUIET_PEAK / 10, language="en")  # quiet
    record.dictation(peak=QUIET_PEAK)  # exactly at the line is not below it
    record.dictation(peak=0.4)
    record.dictation(peak=None)  # no peak recorded: not counted as quiet

    page = _build(record)

    assert _row(page, RECENT, "Language", "sv")[5] == "1"
    assert _row(page, RECENT, "Language", "en")[5] == "1"
    assert "2 recording(s) were too quiet" in _plain(page)


def test_a_quiet_dictation_that_ended_empty_is_still_counted_as_quiet(record: _Record) -> None:
    """A quiet microphone is the reason most empty dictations are empty."""
    record.dictation(verdict=VERDICT_COPIED)
    record.dictation(verdict=None, outcome="empty", peak=0.001)

    assert "1 recording(s) were too quiet" in _plain(_build(record))


# ---------------------------------------------------------------------------
# An empty record
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("contents", [None, "", "\n\n"])
def test_an_empty_record_produces_a_page_that_says_so_and_shows_no_rate(
    tmp_path: Path, contents: str | None
) -> None:
    path = tmp_path / "empirics.jsonl"
    if contents is not None:
        path.write_text(contents)

    page = mirror.build_page(record=path, page=tmp_path / "mirror.html", now=NOW).read_text()

    text = _plain(page)
    assert "The record is empty" in text
    assert "no rate to show" in text
    assert "%" not in text
    assert _tables(page) == {}
    assert "<table" not in page


def test_a_record_that_cannot_be_read_says_so_rather_than_claiming_it_is_empty(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    unreadable = tmp_path / "empirics.jsonl"
    unreadable.mkdir()  # reading a directory fails with an OSError

    with caplog.at_level(logging.ERROR):
        page = mirror.build_page(record=unreadable, page=tmp_path / "mirror.html", now=NOW)

    text = _plain(page.read_text())
    assert "could not be read" in text
    assert "not an empty record" in text
    assert "The record is empty" not in text
    assert any("could not read the record" in r.message for r in caplog.records)


def test_a_read_failure_with_no_message_still_names_its_cause_on_the_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #289: a bare ``OSError()`` left the page blank after the colon."""
    record = tmp_path / "empirics.jsonl"
    record.write_text("")

    def refuse(self: Path, *args: object, **kwargs: object) -> str:
        raise OSError()

    monkeypatch.setattr(Path, "read_text", refuse)

    page = mirror.build_page(record=record, page=tmp_path / "mirror.html", now=NOW)
    monkeypatch.undo()  # the page itself is read back through the real read_text

    assert "could not be read: OSError" in _plain(page.read_text())


# ---------------------------------------------------------------------------
# What the page says about the record and the model
# ---------------------------------------------------------------------------


def test_the_page_names_the_measured_model_from_the_cleanup_modules_constant(
    record: _Record, monkeypatch: pytest.MonkeyPatch
) -> None:
    record.dictation()
    monkeypatch.setattr(mirror, "MEASURED_MODEL", "a-model-nobody-typed-into-the-page")

    assert "a-model-nobody-typed-into-the-page" in _plain(_build(record))


def test_the_page_is_told_the_measured_model_by_the_cleanup_module_and_holds_no_copy_of_it() -> None:
    from tersio import cleanup

    source = Path(mirror.__file__).read_text()
    assert mirror.MEASURED_MODEL is cleanup.MEASURED_MODEL
    assert mirror.MEASURED_MODEL_OPENROUTER is cleanup.MEASURED_MODEL_OPENROUTER
    assert cleanup.MEASURED_MODEL not in source.replace("MEASURED_MODEL", "")
    assert cleanup.MEASURED_MODEL_OPENROUTER not in source.replace("MEASURED_MODEL_OPENROUTER", "")


def test_the_measured_models_row_is_tagged_and_another_is_not(record: _Record) -> None:
    record.dictation(model=mirror.MEASURED_MODEL)
    record.dictation(model="somebody-elses-model")

    rows = _tables(_build(record))[(WHOLE, "Cleanup model")]

    assert f"{mirror.MEASURED_MODEL} measured" in rows
    assert "somebody-elses-model" in rows


def test_damage_in_the_record_is_named_on_the_page(record: _Record) -> None:
    """Breaks if the reader stops reading an unknown judgment word as
    ``VERDICT_UNJUDGED``: the damage note is still written, but the dictation
    falls out of every column of the table, so the unjudged cell reads ``0``."""
    record.dictation(verdict=VERDICT_COPIED)
    record.raw_line("this is not json")
    record.dictation(verdict="thumbs_up")  # a word the vocabulary does not have
    record._append({"timestamp": _stamp(0.1), "kind": "verdict",
                    "dictation": "no-such-dictation", "verdict": VERDICT_WRONG})

    page = _build(record)
    text = _plain(page)

    assert "1 line(s) of the record could not be read" in text
    assert "“thumbs_up”" in text
    assert "point at a dictation that is not in the record" in text
    # the dictation with the strange word is still counted, as unjudged
    copied, _edited, _wrong, unjudged, *_rest = _row(page, RECENT, "Language", "sv")
    assert (copied, unjudged) == ("1", "1")


def test_the_page_says_nothing_about_why_an_edit_was_made(record: _Record) -> None:
    record.dictation(verdict=VERDICT_EDITED)

    text = _plain(_build(record)).lower()

    for interpretation in ("misheard", "mistake", "error of", "cleanup failed", "tersio was wrong"):
        assert interpretation not in text


def test_everything_from_the_record_is_escaped(record: _Record) -> None:
    record.dictation(profile="<script>alert(1)</script>", model="<b>m</b>", language="<i>")

    page = _build(record)

    assert "<script>" not in page
    assert "<b>m</b>" not in page
    assert "&lt;script&gt;" in page


# ---------------------------------------------------------------------------
# Writing the page: where, and who can read it
# ---------------------------------------------------------------------------


def test_the_page_is_written_mode_600_beside_the_record(tmp_path: Path) -> None:
    directory = tmp_path / "state"
    record_path = directory / "empirics.jsonl"

    page = mirror.build_page(record=record_path, now=NOW)

    assert page == directory / mirror.PAGE_NAME
    assert stat.S_IMODE(os.stat(page).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(directory).st_mode) == 0o700


def test_a_page_left_readable_by_an_earlier_run_is_tightened(tmp_path: Path) -> None:
    """``os.open``'s mode applies only to a file it creates, so a page that
    already exists at 644 has to be tightened on the open handle."""
    directory = tmp_path / "state"
    directory.mkdir()
    old = directory / mirror.PAGE_NAME
    old.write_text("an old page")
    old.chmod(0o644)

    page = mirror.build_page(record=directory / "empirics.jsonl", now=NOW)

    assert stat.S_IMODE(os.stat(page).st_mode) == 0o600


def test_building_again_replaces_the_page(record: _Record) -> None:
    record.dictation()
    first = _build(record)
    record.dictation(verdict=VERDICT_WRONG)

    assert _build(record) != first


def test_the_defaults_follow_the_record_the_suite_redirects(tmp_path: Path) -> None:
    """No test reaches the real record: with no arguments the mirror reads where
    ``emplog.log_path`` points, which ``conftest.py`` moves into ``tmp_path``."""
    assert emplog.log_path().parent == tmp_path or tmp_path in emplog.log_path().parents

    page = mirror.build_page(now=NOW)

    assert page == emplog.log_path().parent / mirror.PAGE_NAME
    assert tmp_path in page.parents
    assert "The record is empty" in _plain(page.read_text())


def test_the_mirror_imports_nothing_that_could_send_it_anywhere() -> None:
    source = Path(mirror.__file__).read_text()
    for name in ("socket", "http", "urllib", "httpx", "requests", "smtplib", "dbus"):
        assert f"import {name}" not in source and f"from {name}" not in source


# ---------------------------------------------------------------------------
# The opener
# ---------------------------------------------------------------------------


class _FakeProcess:
    def __init__(self, code: int | None) -> None:
        self._code = code

    def wait(self, timeout: float | None = None) -> int:
        if self._code is None:
            raise subprocess.TimeoutExpired("xdg-open", timeout or 0)
        return self._code


class _Spawner:
    """Stands where ``subprocess.Popen`` is.  *answers* is what each launch does, in order."""

    def __init__(self, *answers: int | None | type[Exception]) -> None:
        self.answers = list(answers)
        self.launched: list[list[str]] = []

    def __call__(self, argv: list[str], **_kwargs: object) -> _FakeProcess:
        self.launched.append(argv)
        answer = self.answers.pop(0)
        if isinstance(answer, type):
            raise answer()
        return _FakeProcess(answer)


PAGE = Path("/state/mirror.html")


def test_xdg_open_runs_in_a_scope_of_its_own_and_hands_over_the_pages_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spawner = _Spawner(0, 0)  # the scope probe (#195), then xdg-open
    monkeypatch.setattr(mirror, "_spawn", spawner)

    mirror.xdg_open(PAGE)

    _probe, argv = spawner.launched
    assert argv[:3] == ["systemd-run", "--user", "--scope"]
    assert argv[-2:] == ["xdg-open", str(PAGE)]
    (unit,) = [a for a in argv if a.startswith("--unit=")]
    assert unit.startswith("--unit=tersio-mirror-")
    assert not unit.removeprefix("--unit=").startswith("app-")


def test_two_openings_never_share_a_scope_name(monkeypatch: pytest.MonkeyPatch) -> None:
    spawner = _Spawner(0, 0, 0, 0)  # a probe and an xdg-open per opening (#195)
    monkeypatch.setattr(mirror, "_spawn", spawner)

    mirror.xdg_open(PAGE)
    mirror.xdg_open(PAGE)

    units = [next(a for a in argv if a.startswith("--unit=")) for argv in spawner.launched]
    assert len(set(units)) == len(units) == 4


def test_without_systemd_run_the_page_is_still_opened_and_the_loss_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    spawner = _Spawner(FileNotFoundError, 0)
    monkeypatch.setattr(mirror, "_spawn", spawner)

    with caplog.at_level(logging.WARNING):
        mirror.xdg_open(PAGE)

    assert spawner.launched[1] == ["xdg-open", str(PAGE)]
    assert any("control group of its own" in r.message for r in caplog.records)


def test_when_nothing_can_open_the_page_the_error_says_where_it_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mirror, "_spawn", _Spawner(1, 3))

    with pytest.raises(mirror.MirrorError, match=str(PAGE)):
        mirror.xdg_open(PAGE)


def test_a_missing_xdg_open_is_an_error_naming_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mirror, "_spawn", _Spawner(FileNotFoundError, FileNotFoundError))

    with pytest.raises(mirror.MirrorError, match="xdg-open is not installed"):
        mirror.xdg_open(PAGE)


def test_an_opener_still_running_when_the_wait_ends_is_taken_as_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Some openers stay until the browser closes; that is not a failure."""
    spawner = _Spawner(0, None)  # the scope probe answers; xdg-open is still running
    monkeypatch.setattr(mirror, "_spawn", spawner)

    mirror.xdg_open(PAGE)

    assert len(spawner.launched) == 2


def test_open_mirror_builds_the_page_then_hands_the_opener_its_path(record: _Record) -> None:
    record.dictation()
    opened: list[Path] = []

    built = mirror.open_mirror(
        opened.append, record=record.path, page=record.path.with_name("mirror.html"), now=NOW
    )

    assert opened == [built]
    assert built.read_text(), "the page was written before the opener was called"


# ---------------------------------------------------------------------------
# The tray
# ---------------------------------------------------------------------------


class _FakeIcon:
    def __init__(self) -> None:
        self.refreshes = 0

    async def start(self) -> None: ...

    async def refresh(self) -> None:
        self.refreshes += 1

    async def close(self) -> None: ...


def test_the_menu_has_the_mirror_only_when_the_tray_can_open_it() -> None:
    without = tray.Tray(pause=tray.Pause(), stop=lambda: None)
    with_it = tray.Tray(pause=tray.Pause(), stop=lambda: None, open_mirror=lambda: None)

    assert tray.MIRROR_ITEM not in [item.id for item in without.menu()]
    item = next(i for i in with_it.menu() if i.id == tray.MIRROR_ITEM)
    assert item.enabled and item.label == tray.MIRROR_LABEL
    # Its number is its own: no other entry answers to it.
    assert len({i.id for i in with_it.menu()}) == len(with_it.menu())


def test_clicking_the_menu_item_opens_the_page_through_the_fake_opener(record: _Record) -> None:
    record.dictation()
    opened: list[Path] = []
    page = record.path.with_name("mirror.html")
    the_tray = tray.Tray(
        pause=tray.Pause(),
        stop=lambda: None,
        open_mirror=partial(
            mirror.open_mirror, opened.append, record=record.path, page=page, now=NOW
        ),
    )

    asyncio.run(the_tray.clicked(tray.MIRROR_ITEM))

    assert opened == [page]
    assert page.exists()


def test_a_click_builds_and_opens_off_the_event_loop() -> None:
    import threading

    threads: list[threading.Thread] = []
    the_tray = tray.Tray(
        pause=tray.Pause(),
        stop=lambda: None,
        open_mirror=lambda: threads.append(threading.current_thread()),
    )

    async def click() -> threading.Thread:
        await the_tray.clicked(tray.MIRROR_ITEM)
        return threading.current_thread()

    loop_thread = asyncio.run(click())

    assert threads and threads[0] is not loop_thread


def test_a_failing_opener_is_logged_and_never_reaches_the_panel(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def refuse() -> None:
        raise mirror.MirrorError("xdg-open is not installed. The page is at /x/mirror.html.")

    the_tray = tray.Tray(pause=tray.Pause(), stop=lambda: None, open_mirror=refuse)

    with caplog.at_level(logging.ERROR):
        asyncio.run(the_tray.clicked(tray.MIRROR_ITEM))

    assert any("/x/mirror.html" in r.message for r in caplog.records)


def test_a_click_on_the_mirror_of_a_tray_that_has_none_is_ignored() -> None:
    the_tray = tray.Tray(pause=tray.Pause(), stop=lambda: None)

    asyncio.run(the_tray.clicked(tray.MIRROR_ITEM))  # no exception, nothing to open


def test_build_hands_the_opener_to_the_tray() -> None:
    opener = lambda: None  # noqa: E731

    built = asyncio.run(
        tray.build(object(), pause=tray.Pause(), stop=lambda: None, open_mirror=opener,
                   icon=_FakeIcon())
    )

    assert tray.MIRROR_ITEM in [item.id for item in built.menu()]


def test_the_daemon_gives_its_tray_the_mirror(monkeypatch: pytest.MonkeyPatch) -> None:
    """Through a real ``run()`` with the desktop faked: the menu the panel is
    given has the entry, and a click reaches the page opener with a page that
    was written under the (redirected) state directory."""
    from test_tray_in_the_daemon import _run_until_the_icon_is_up

    opened: list[Path] = []
    monkeypatch.setattr(mirror, "xdg_open", opened.append)

    async def use_the_menu(started) -> None:  # noqa: ANN001
        the_tray = started.trays[0]
        assert tray.MIRROR_ITEM in [item.id for item in the_tray.menu()]
        await the_tray.clicked(tray.MIRROR_ITEM)

    _run_until_the_icon_is_up(monkeypatch, use_the_menu)

    (page,) = opened
    assert page == emplog.log_path().parent / mirror.PAGE_NAME
    assert page.exists()


# ---------------------------------------------------------------------------
# Ticket #484: a stamp that is a valid time still gets its audio path
# ---------------------------------------------------------------------------

GOLDEN_ROWS = Path(__file__).parent / "goldens" / "484-read-record-rows.json"


def _good_record(record: _Record) -> None:
    """A fixed record of good lines only: every ending, a translation, a profile."""
    record.dictation(days_ago=1, verdict=VERDICT_COPIED)
    record.dictation(days_ago=2, verdict=VERDICT_EDITED, language="en")
    record.dictation(days_ago=3, verdict=VERDICT_WRONG, profile="formal",
                     addition_swedish="skriv kort", dials={**_DIALS, "polish": 5})
    record.dictation(days_ago=4, verdict=VERDICT_UNJUDGED, mode="raw", model=None)
    record.dictation(days_ago=5, verdict=VERDICT_NEVER_SHOWN, outcome="pasted_cleaned")
    record.dictation(days_ago=6, verdict=None)  # no judgment filed yet
    record.dictation(days_ago=7, verdict=None, outcome="empty", peak=0.001)


def _rows_as_data(read: mirror.Record, audio_directory: Path) -> list[dict]:
    """Every field of every row, whole, with the audio path relative to its directory."""
    rows = []
    for dictation in read.dictations:
        row = json.loads(json.dumps(dataclasses.asdict(dictation), default=str))  # tuples as the file holds them: lists
        row["when"] = None if dictation.when is None else dictation.when.isoformat()
        row["audio_path"] = str(Path(dictation.audio_path).relative_to(audio_directory))
        rows.append(row)
    return rows


def test_a_stamp_that_is_a_valid_time_still_gets_its_audio_path_as_before(
    record: _Record,
) -> None:
    """Guard (golden made at base 671a1bd): breaks if the row list the reader
    returns for good lines changes at all, the audio path included — for
    instance an audio path built from something other than the stamp."""
    _good_record(record)

    read = mirror.read_record(record.path)

    audio_directory = record.path.parent / audiostore.AUDIO_DIRNAME
    assert _rows_as_data(read, audio_directory) == json.loads(
        GOLDEN_ROWS.read_text(encoding="utf-8")
    )


def test_a_dictation_line_whose_stamp_is_not_a_time_is_counted_and_skipped(
    record: _Record,
) -> None:
    """Breaks if the reader builds the audio path from an unreadable stamp again:
    the audio store raises ``ValueError`` out of ``read_record``, which promises
    it never raises, and the good line beside the damaged one is lost with it."""
    good = record.dictation()
    record._append({"timestamp": "not a time", "mode": "cleaned",
                    "outcome": "boxed_cleaned", "language": "sv"})

    read = mirror.read_record(record.path)

    assert [row.stamp for row in read.dictations] == [good]
    assert read.problems == ["1 line(s) of the record could not be read and are not counted."]


def test_a_judgment_of_a_dictation_with_a_stamp_that_is_not_a_time_is_not_an_orphan(
    record: _Record,
) -> None:
    """Breaks if the damaged stamp is skipped without being remembered: its
    judgment would then be reported as pointing at a dictation not in the record,
    a second complaint about one damaged line."""
    record.dictation()
    record._append({"timestamp": "not a time", "mode": "cleaned"})
    record._append({"timestamp": _stamp(0.5), "kind": "verdict",
                    "dictation": "not a time", "verdict": VERDICT_COPIED})

    read = mirror.read_record(record.path)

    assert read.problems == ["1 line(s) of the record could not be read and are not counted."]


# ---------------------------------------------------------------------------
# Ticket #582: the same record, read with less work per dictation
# ---------------------------------------------------------------------------


def test_the_dials_read_as_json_whatever_their_type(record: _Record) -> None:
    """Guard: breaks if a dial is written any other way than JSON writes it, for
    instance ``True`` taking the whole-number road and reading ``True`` instead
    of ``true``, which would split one profile's row in two."""
    values = [1, -1, True, 1.0, "1", None, [1], {"b": 1, "a": 2}]
    for n, value in enumerate(values):
        record._append({"timestamp": _stamp(1, n),
                        "profile": {"name": "standard", "polish": value}})
    record._append({"timestamp": _stamp(1, len(values)), "profile": {"name": "standard"}})

    read = mirror.read_record(record.path)

    # The first of the five dials is ``polish``; the other four are on no line.
    assert [row.dials[0] for row in read.dictations] == [
        "1", "-1", "true", "1.0", '"1"', "null", "[1]", '{"a": 2, "b": 1}', None
    ]
    assert {row.dials[1:] for row in read.dictations} == {(None, None, None, None)}


def test_each_timestamp_is_parsed_once(
    record: _Record, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Breaks if a dictation's timestamp is parsed a second time, or its
    recording is named by the old road that parses the text again."""
    stamps = [record.dictation(days_ago=days) for days in (3, 2, 1)]
    parsed: list[str] = []
    moments: list[datetime] = []
    named_from_text: list[str] = []
    real_parse, real_name = mirror._parse_time, audiostore.file_name

    def counting_parse(stamp: str) -> datetime | None:
        parsed.append(stamp)
        moments.append(real_parse(stamp))
        return moments[-1]

    def counting_name(stamp: str) -> str:
        named_from_text.append(stamp)
        return real_name(stamp)

    monkeypatch.setattr(mirror, "_parse_time", counting_parse)
    monkeypatch.setattr(audiostore, "file_name", counting_name)

    read = mirror.read_record(record.path)

    assert parsed == stamps
    assert named_from_text == []
    assert all(row.when is moment for row, moment in zip(read.dictations, moments, strict=True))


@pytest.mark.parametrize("record_given", ["absolute", "bare file name"])
def test_the_recordings_path_is_the_audio_stores_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record_given: str
) -> None:
    """Guard: breaks if the path joined as text differs from the one the audio
    store makes, for instance ``./audio/…`` where it says ``audio/…``."""
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "empirics.jsonl" if record_given == "absolute" else Path("empirics.jsonl")
    names = {
        "2026-01-15T09:00:00.125+01:00": "20260115T090000.125+0100.wav",
        "2026-07-15T09:00:00.250+02:00": "20260715T090000.250+0200.wav",
        "2026-07-16T09:00:00.375-03:30": "20260716T090000.375-0330.wav",
        "2026-07-17T09:00:00.500+00:00": "20260717T090000.500+0000.wav",
    }
    written = _Record(path)
    for stamp in names:
        written._append({"timestamp": stamp})

    read = mirror.read_record(path)

    audio_directory = path.parent / audiostore.AUDIO_DIRNAME
    assert [row.audio_path for row in read.dictations] == [
        str(audiostore.path_for(stamp, audio_directory)) for stamp in names
    ]
    # And against the names as written here, which no code under test computed.
    assert [row.audio_path for row in read.dictations] == [
        f"{audio_directory}/{name}" for name in names.values()
    ]
