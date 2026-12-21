"""The revision's line in the record (GitHub issue #629, spec #624 § The record).

Every revision that reached the engine leaves one line of its own kind:
``kind: "revision"``, which the record's reader keeps out of the dictations
(#625) and in a list of their own (#638).  Every test writes into its own ``tmp_path``.
"""

from __future__ import annotations

import json
from pathlib import Path

from tersio import emplog, mirror


def _write(**overrides) -> str | None:  # noqa: ANN003
    fields = {
        "source": "marked",
        "text": "The meeting is on Tuesday.",
        "instruction_heard": "make it shorter",
        "instruction_sent": "make it shorter",
        "instruction_by": "spoken",
        "outcome": "revised",
        "revised_text": "Meeting Tuesday.",
        "cleanup_provider": "anthropic",
        "cleanup_model": "claude-haiku",
        "whisper_model": "heard-by-model",
        "language": "en",
        "confidence": 0.97,
        "audio_duration_s": 1.23456,
    }
    fields.update(overrides)
    return emplog.write_revision(**fields)


def test_the_line_carries_its_own_kind_and_everything_the_spec_names(
    tmp_path: Path,
) -> None:
    """Breaks if a field the spec names is missing, or the line is not a revision's kind."""
    stamp = _write()

    (line,) = [
        json.loads(ln)
        for ln in (tmp_path / "empirics.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert line["timestamp"] == stamp
    assert line["kind"] == "revision"
    assert line["source"] == "marked"
    assert line["points_at"] is None
    assert line["text"] == "The meeting is on Tuesday."
    assert line["instruction_heard"] == "make it shorter"
    assert line["instruction_sent"] == "make it shorter"
    assert line["instruction_by"] == "spoken"
    assert line["outcome"] == "revised"
    assert line["revised_text"] == "Meeting Tuesday."
    assert line["refusal_part"] is None
    assert line["failure"] is None
    assert line["cleanup_provider"] == "anthropic"
    assert line["cleanup_model"] == "claude-haiku"
    assert line["whisper_model"] == "heard-by-model"
    assert line["language"] == "en"
    # Three decimals, as a dictation line's duration is.
    assert line["audio_duration_s"] == 1.235


def test_a_revision_line_is_never_read_as_a_dictation(tmp_path: Path) -> None:
    """Breaks if the line's kind is one the record's reader counts as a dictation."""
    _write()

    record = mirror.read_record(tmp_path / "empirics.jsonl")

    assert record.dictations == []
    assert [r.text for r in record.revisions] == ["The meeting is on Tuesday."]
    assert not record.other_kinds


def test_a_write_that_fails_answers_none_and_never_raises(tmp_path: Path) -> None:
    """Breaks if a failed write raises into the revision, or claims a stamp."""
    (tmp_path / "empirics.jsonl").mkdir()

    assert _write() is None
