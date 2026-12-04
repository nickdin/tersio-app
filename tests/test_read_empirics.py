"""The pilot's reading tool — counting, filtering, and surviving a torn line.

Nothing here touches the real log at ``~/.local/state/tersio/empirics.jsonl``:
every test writes its own file in ``tmp_path`` and passes it in.  That file
holds the text of things Nicklas said out loud and no test may read or write it.
"""

from __future__ import annotations

import json
from pathlib import Path

from scripts import read_empirics


def _entry(**overrides) -> str:
    record = {
        "timestamp": "2026-08-21T10:00:00.000+02:00",
        "mode": "cleaned",
        "outcome": "pasted_cleaned",
        "raw_text": "hej",
        "cleaned_text": "Hej.",
        "target_window": "Namnlös — Kwrite",
        "delivered_window": "Namnlös — Kwrite",
    }
    record.update(overrides)
    return json.dumps(record, ensure_ascii=False) + "\n"


def _write(path: Path, *lines: str) -> Path:
    path.write_text("".join(lines), encoding="utf-8")
    return path


# ----------------------------------------------------------------------
# Reading the file
# ----------------------------------------------------------------------


def test_every_well_formed_line_is_read(tmp_path: Path) -> None:
    log = _write(tmp_path / "e.jsonl", _entry(), _entry(mode="raw", outcome="pasted_raw"))

    entries, skipped = read_empirics.read_log(log)

    assert [e.mode for e in entries] == ["cleaned", "raw"]
    assert skipped == 0


def test_a_torn_last_line_is_skipped_rather_than_fatal(tmp_path: Path) -> None:
    # The daemon appends while running and can be killed mid-write.  One
    # unreadable line must not cost the whole pilot its counts.
    log = _write(tmp_path / "e.jsonl", _entry(), '{"timestamp": "2026-08-2')

    entries, skipped = read_empirics.read_log(log)

    assert len(entries) == 1
    assert skipped == 1


def test_json_without_the_entry_fields_is_not_an_entry(tmp_path: Path) -> None:
    log = _write(tmp_path / "e.jsonl", '{"note": "something else"}\n', _entry())

    entries, skipped = read_empirics.read_log(log)

    assert len(entries) == 1
    assert skipped == 1


def test_since_leaves_out_the_dictations_before_the_pilot(tmp_path: Path) -> None:
    log = _write(
        tmp_path / "e.jsonl",
        _entry(timestamp="2026-08-20T23:12:00.000+02:00"),
        _entry(timestamp="2026-08-21T09:30:00.000+02:00"),
    )

    entries, _ = read_empirics.read_log(log, since="2026-08-21")

    assert [e.timestamp for e in entries] == ["2026-08-21T09:30:00.000+02:00"]


# ----------------------------------------------------------------------
# Naming the application
# ----------------------------------------------------------------------


def test_the_application_is_the_part_after_the_dash() -> None:
    assert read_empirics.app_of("Namnlös * — Kwrite") == "Kwrite"


def test_a_terminal_running_claude_code_is_named_as_claude_code() -> None:
    assert read_empirics.app_of("Tersio : claude — Konsole") == "Claude Code"


def test_obsidian_is_named_whichever_half_of_the_title_says_so() -> None:
    assert read_empirics.app_of("Anteckningar - Obsidian v1.5.3") == "Obsidian"


def test_a_title_with_no_dash_is_kept_as_it_was_logged() -> None:
    assert read_empirics.app_of("krunner") == "krunner"


def test_a_missing_title_is_unknown_rather_than_invented() -> None:
    assert read_empirics.app_of(None) == "unknown"


# ----------------------------------------------------------------------
# The focus guard
# ----------------------------------------------------------------------


def test_two_different_windows_count_as_the_guard_firing(tmp_path: Path) -> None:
    log = _write(tmp_path / "e.jsonl", _entry(delivered_window="krunner"))

    entries, _ = read_empirics.read_log(log)

    assert entries[0].guard_fired is True


def test_an_unknown_window_never_counts_as_a_changed_one(tmp_path: Path) -> None:
    # Unknown is not changed — the rule the guard itself is built on.
    log = _write(tmp_path / "e.jsonl", _entry(delivered_window=None), _entry(target_window=None))

    entries, _ = read_empirics.read_log(log)

    assert [e.guard_fired for e in entries] == [False, False]


# ----------------------------------------------------------------------
# What gets printed
# ----------------------------------------------------------------------


def test_the_summary_counts_modes_outcomes_and_applications(tmp_path: Path) -> None:
    log = _write(
        tmp_path / "e.jsonl",
        _entry(),
        _entry(mode="raw", outcome="pasted_raw", target_window="Tersio : claude — Konsole",
               delivered_window="Tersio : claude — Konsole"),
        _entry(outcome="fallback_raw"),
    )

    entries, _ = read_empirics.read_log(log)
    text = "\n".join(read_empirics.summarise(entries))

    assert "3 dictations" in text
    assert "2  cleaned" in text
    assert "1  raw" in text
    assert "cleaned → pasted_cleaned" in text
    assert "Claude Code" in text


def test_an_empty_selection_says_so_without_pretending_to_count(tmp_path: Path) -> None:
    assert read_empirics.summarise([]) == ["0 dictations"]


def test_the_listing_numbers_each_dictation_and_shows_its_text(tmp_path: Path) -> None:
    log = _write(tmp_path / "e.jsonl", _entry(cleaned_text="Hej på dig."))

    entries, _ = read_empirics.read_log(log)
    lines = read_empirics.listing(entries)

    assert lines[0].startswith("  1. 2026-08-21 10:00:00")
    assert "Hej på dig." in lines[1]


def test_the_listing_falls_back_to_the_raw_text_when_nothing_was_cleaned(tmp_path: Path) -> None:
    log = _write(tmp_path / "e.jsonl", _entry(mode="raw", cleaned_text=None, raw_text="rått"))

    entries, _ = read_empirics.read_log(log)

    assert "rått" in read_empirics.listing(entries)[1]


# ----------------------------------------------------------------------
# The command line
# ----------------------------------------------------------------------


def test_main_reads_the_file_it_is_given(tmp_path: Path, capsys) -> None:
    log = _write(tmp_path / "e.jsonl", _entry())

    assert read_empirics.main(["--path", str(log)]) == 0
    assert "1 dictations" in capsys.readouterr().out


def test_main_fails_loudly_when_there_is_no_log(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "nothing.jsonl"

    assert read_empirics.main(["--path", str(missing)]) == 1
    assert "nothing has been dictated yet" in capsys.readouterr().err


# ----------------------------------------------------------------------
# Verdict lines: the mark, and what it must not be mistaken for
# ----------------------------------------------------------------------


def _verdict(dictation: str, **overrides) -> str:
    record = {
        "timestamp": "2026-08-21T10:00:01.000+02:00",
        "kind": "verdict",
        "dictation": dictation,
        "verdict": "wrong",
        "reason": None,
    }
    record.update(overrides)
    return json.dumps(record, ensure_ascii=False) + "\n"


def test_a_verdict_line_is_not_counted_as_damage(tmp_path: Path) -> None:
    """It has no ``mode`` and no ``outcome``, so the old reader called it torn.

    Reporting a working feature as a damaged file would send a later session
    hunting a corruption that is not there.
    """
    log = _write(tmp_path / "e.jsonl", _entry(), _verdict("2026-08-21T10:00:00.000+02:00"))

    entries, skipped = read_empirics.read_log(log)

    assert skipped == 0
    assert len(entries) == 1, "a verdict is not a dictation"


def test_a_marked_dictation_says_it_was_marked(tmp_path: Path) -> None:
    log = _write(tmp_path / "e.jsonl", _entry(), _verdict("2026-08-21T10:00:00.000+02:00"))

    entries, _ = read_empirics.read_log(log)

    assert entries[0].marked_wrong is True


def test_an_unmarked_dictation_says_it_was_not(tmp_path: Path) -> None:
    log = _write(tmp_path / "e.jsonl", _entry())

    entries, _ = read_empirics.read_log(log)

    assert entries[0].marked_wrong is False


def test_a_mark_reaches_only_the_dictation_it_names(tmp_path: Path) -> None:
    log = _write(
        tmp_path / "e.jsonl",
        _entry(timestamp="2026-08-21T10:00:00.000+02:00"),
        _entry(timestamp="2026-08-21T10:05:00.000+02:00"),
        _verdict("2026-08-21T10:05:00.000+02:00"),
    )

    entries, _ = read_empirics.read_log(log)

    assert [e.marked_wrong for e in entries] == [False, True]


def test_a_mark_survives_a_since_filter_that_keeps_its_dictation(
    tmp_path: Path,
) -> None:
    """``--since`` filters dictations; a verdict is not one and has its own time."""
    log = _write(
        tmp_path / "e.jsonl",
        _entry(timestamp="2026-08-20T09:00:00.000+02:00"),
        _entry(timestamp="2026-08-21T10:00:00.000+02:00"),
        _verdict("2026-08-21T10:00:00.000+02:00"),
    )

    entries, _ = read_empirics.read_log(log, since="2026-08-21")

    assert [e.marked_wrong for e in entries] == [True]


def test_a_torn_verdict_line_is_still_counted_as_damage(tmp_path: Path) -> None:
    """The torn-line guard must not be widened into a catch-all."""
    log = _write(tmp_path / "e.jsonl", _entry(), '{"kind": "verdict", "dicta\n')

    _, skipped = read_empirics.read_log(log)

    assert skipped == 1


def test_the_summary_counts_the_marked_dictations(tmp_path: Path) -> None:
    log = _write(
        tmp_path / "e.jsonl",
        _entry(timestamp="2026-08-21T10:00:00.000+02:00"),
        _entry(timestamp="2026-08-21T10:05:00.000+02:00"),
        _verdict("2026-08-21T10:05:00.000+02:00"),
    )
    entries, _ = read_empirics.read_log(log)

    summary = read_empirics.summarise(entries)
    assert "Marked wrong at the time: 1" in summary


def test_the_summary_does_not_read_no_marks_as_no_problems(tmp_path: Path) -> None:
    """An unbound key and a clean week look identical in the count alone."""
    log = _write(tmp_path / "e.jsonl", _entry())
    entries, _ = read_empirics.read_log(log)

    summary = read_empirics.summarise(entries)

    assert "Marked wrong at the time: 0" in summary
    assert any("nobody pressed the key" in line for line in summary)


def test_the_listing_shows_which_dictations_were_marked(tmp_path: Path) -> None:
    """A mark that can be counted but not found is a count nobody can act on.

    Raised by review 2026-08-23: ``summarise`` gave a total and ``listing`` was
    the only view with the text, so the two could not be joined by eye.
    """
    log = _write(
        tmp_path / "e.jsonl",
        _entry(timestamp="2026-08-21T10:00:00.000+02:00"),
        _entry(timestamp="2026-08-21T10:05:00.000+02:00"),
        _verdict("2026-08-21T10:05:00.000+02:00"),
    )
    entries, _ = read_empirics.read_log(log)

    first, second = read_empirics.listing(entries)[0], read_empirics.listing(entries)[2]

    assert read_empirics.MARKED_FLAG not in first
    assert read_empirics.MARKED_FLAG in second
