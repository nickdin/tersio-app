"""Ticket #602: only a newline ends a line of the record.

The record is one JSON object per line, written without escaping what is not
ASCII.  Three characters that can stand inside a text are line ends to
``str.splitlines()`` and not to JSON: U+2028 (line separator), U+2029 (paragraph
separator) and U+0085 (next line).  A reader that cuts there breaks a good line
into two halves that do not parse.

The test writes its record into its own ``tmp_path``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tersio import emplog, mirror


@pytest.mark.parametrize(
    "character",
    [chr(0x2028), chr(0x2029), chr(0x0085)],
    ids=["U+2028", "U+2029", "U+0085"],
)
def test_a_unicode_line_separator_in_a_dictation_or_an_edit_is_read_back(
    tmp_path: Path, character: str
) -> None:
    """Breaks if ``read_record`` cuts the record with ``str.splitlines()``: the
    dictation's line and its judgment's line each fall into pieces that do not
    parse, so the dictation is missing and the pieces are called unreadable."""
    path = tmp_path / "empirics.jsonl"
    stamp = emplog.write_entry(
        mode="cleaned",
        outcome="boxed_cleaned",
        raw_text=f"heard{character}words",
        cleaned_text=f"cleaned{character}words",
        whisper_model="w",
        language="en",
        path=path,
    )
    assert emplog.write_verdict(
        dictation=stamp,
        verdict=emplog.VERDICT_EDITED,
        edited_text=f"my own{character}words",
        path=path,
    )
    # The character itself is in the file: escaped, it could not break a line.
    assert path.read_text(encoding="utf-8").count(character) == 3

    read = mirror.read_record(path)

    assert read.problems == []
    (row,) = read.dictations
    assert (row.raw_text, row.cleaned_text, row.verdict, row.edited_text) == (
        f"heard{character}words",
        f"cleaned{character}words",
        emplog.VERDICT_EDITED,
        f"my own{character}words",
    )
