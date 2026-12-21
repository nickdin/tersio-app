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


# ----------------------------------------------------------------------
# Lines of another kind: neither a dictation nor damage (GitHub issue #641)
# ----------------------------------------------------------------------


def _revision(**overrides) -> str:
    record = {
        "timestamp": "2026-08-21T10:01:00.000+02:00",
        "kind": "revision",
    }
    record.update(overrides)
    return json.dumps(record, ensure_ascii=False) + "\n"


def test_a_line_of_another_kind_is_left_out_and_named(tmp_path: Path) -> None:
    """A revision line is counted apart, by its kind, and never as a dictation.

    The break this catches: an unknown kind read as a dictation (the revision
    line carrying ``mode`` and ``outcome`` used to pass as one) or as damage
    (the one without them used to be reported as a torn line).
    """
    dictation = "2026-08-21T10:00:00.000+02:00"
    log = _write(
        tmp_path / "e.jsonl",
        _entry(timestamp=dictation),
        _verdict(dictation, verdict="copied"),
        _revision(mode="cleaned", outcome="pasted_cleaned"),
        _revision(),
    )

    reading = read_empirics.read_log_with_kinds(log)

    assert [entry.timestamp for entry in reading.entries] == [dictation]
    assert reading.skipped == 0
    assert dict(reading.other_kinds) == {"revision": 2}

    entries, skipped = read_empirics.read_log(log)
    assert len(entries) == 1
    assert skipped == 0


def test_a_kind_that_is_not_text_is_a_damaged_line(tmp_path: Path) -> None:
    """A number or a ``null`` in ``kind`` is damage, as in the mirror's reader.

    The break this catches: such a line, carrying ``mode`` and ``outcome``,
    read as a dictation, or counted as a left-out kind, which is to say left
    out without a word about damage.
    """
    log = _write(
        tmp_path / "e.jsonl",
        _entry(),
        _entry(timestamp="2026-08-21T10:02:00.000+02:00", kind=7),
        _entry(timestamp="2026-08-21T10:03:00.000+02:00", kind=None),
    )

    reading = read_empirics.read_log_with_kinds(log)

    assert [entry.timestamp for entry in reading.entries] == ["2026-08-21T10:00:00.000+02:00"]
    assert reading.skipped == 2
    assert not reading.other_kinds


def test_a_judgment_that_names_no_dictation_is_damage_not_a_left_out_kind(
    tmp_path: Path,
) -> None:
    """A well-formed ``"verdict"`` line with no ``dictation`` is a damaged line.

    The break this catches: the judgment's own kind counted among the other
    kinds once its line cannot be read as a judgment, so the damage is said as
    a harmless left-out line.  (The torn-verdict test above never reaches the
    kind at all, being torn JSON.)
    """
    nameless = json.dumps({"timestamp": "2026-08-21T10:00:01.000+02:00", "kind": "verdict", "verdict": "wrong"}) + "\n"
    log = _write(tmp_path / "e.jsonl", _entry(), nameless)

    reading = read_empirics.read_log_with_kinds(log)

    assert len(reading.entries) == 1
    assert reading.skipped == 1
    assert not reading.other_kinds


def test_a_line_of_another_kind_is_counted_whatever_since_says(tmp_path: Path) -> None:
    """The ``since`` filter chooses dictations; it never hides a left-out kind.

    The break this catches: the filter applied to lines of another kind, which
    need not carry a timestamp, so one stamped early (or not at all) would
    vanish from the note.
    """
    log = _write(
        tmp_path / "e.jsonl",
        _revision(timestamp="2026-08-01T09:00:00.000+02:00"),
        _revision(timestamp=None),
        _entry(timestamp="2026-08-21T10:00:00.000+02:00"),
    )

    reading = read_empirics.read_log_with_kinds(log, since="2026-08-21")

    assert len(reading.entries) == 1
    assert dict(reading.other_kinds) == {"revision": 2}


def test_parse_line_refuses_any_line_that_carries_a_kind() -> None:
    """A dictation line carries no ``kind``; any line that does is something else.

    The break this catches: ``parse_line`` refusing only ``"verdict"``, so a
    revision line carrying ``mode`` and ``outcome`` came back as an entry.
    """
    line = _revision(mode="cleaned", outcome="pasted_cleaned")

    assert read_empirics.parse_line(line) is None


def test_main_names_the_left_out_kind_and_reports_no_damage(tmp_path: Path, capsys) -> None:
    """The person running the script hears about the revision lines, apart from damage.

    The break this catches: ``main`` reading through ``read_log`` alone, so the
    left-out lines go unmentioned, or reporting them in the damaged-lines
    sentence, which would send someone hunting a corruption that is not there.
    """
    log = _write(
        tmp_path / "e.jsonl",
        _entry(),
        _revision(mode="cleaned", outcome="pasted_cleaned"),
    )

    assert read_empirics.main(["--path", str(log)]) == 0
    captured = capsys.readouterr()

    assert "1 dictations" in captured.out
    assert (
        "1 line(s) of a kind this script does not read (“revision”) are not "
        "dictations and are left out of the counts."
    ) in captured.err
    assert "could not be read" not in captured.err
