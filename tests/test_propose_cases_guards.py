"""Evidence that propose_cases's guarantees can fail (issues #208 and #211, against #26).

Three promises, each with a test that goes red when the code breaks it: a
thumbs-down never gets expected text, ``--out`` never escapes ``bench/`` through
a symlink, and ``--out`` naming ``bench/`` itself is refused rather than crashing.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from scripts import propose_cases
from tersio.emplog import VERDICT_WRONG


def _wrong_record(path: Path, *, edited_text: str | None) -> Path:
    stamp = "2026-10-01T12:00:01+00:00"
    with path.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "timestamp": stamp, "mode": "cleaned", "outcome": "boxed_cleaned",
            "raw_text": "hej på dig", "cleaned_text": "Hej på dig.", "language": "sv",
            "cleanup_model": "m", "audio_peak": 0.4,
        }, ensure_ascii=False) + "\n")
        fh.write(json.dumps({
            "timestamp": stamp, "kind": "verdict", "dictation": stamp,
            "verdict": VERDICT_WRONG, "reason": None, "edited_text": edited_text,
            "took_part": False,
        }, ensure_ascii=False) + "\n")
    return path


def _run(argv: list[str], bench: Path, capsys) -> tuple[int, str, str]:
    code = propose_cases.main(argv, bench_dir=bench)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_a_thumbs_down_gets_no_expected_text_even_when_the_record_carries_edited_text(tmp_path, capsys):
    record = _wrong_record(tmp_path / "r.jsonl", edited_text="Något helt annat.")
    _, out, _ = _run([str(record)], tmp_path / "bench", capsys)
    (entry,) = ast.literal_eval(out.split("=", 1)[1].strip())
    assert entry["expected"] is None
    assert "Något helt annat" not in out


def test_out_through_a_symlink_into_tests_is_refused_and_nothing_is_written(tmp_path, capsys):
    record = _wrong_record(tmp_path / "r.jsonl", edited_text=None)
    bench = tmp_path / "bench"
    bench.mkdir()
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (bench / "link").symlink_to(tests_dir, target_is_directory=True)
    code, _, err = _run([str(record), "--out", str(bench / "link" / "x.py")], bench, capsys)
    assert code == 2
    assert "outside" in err
    assert list(tests_dir.iterdir()) == []


@pytest.mark.parametrize("spelling", ["bench", "bench/."])
def test_out_naming_bench_itself_is_refused_with_one_line_and_nothing_written(tmp_path, capsys, spelling):
    record = _wrong_record(tmp_path / "r.jsonl", edited_text=None)
    bench = tmp_path / "bench"
    bench.mkdir()
    code, out, err = _run([str(record), "--out", str(tmp_path / spelling)], bench, capsys)
    assert code == 2
    assert out == ""
    assert len(err.strip().splitlines()) == 1
    assert list(bench.iterdir()) == []


def test_when_every_judged_dictation_was_left_out_the_command_does_not_also_say_none_was_judged(tmp_path, capsys):
    record = tmp_path / "r.jsonl"
    stamp = "2026-10-01T12:00:01+00:00"
    record.write_text(
        json.dumps({"timestamp": stamp, "mode": "raw", "outcome": "boxed_raw",
                    "raw_text": "only raw", "cleaned_text": None, "language": "sv"}) + "\n"
        + json.dumps({"timestamp": stamp, "kind": "verdict", "dictation": stamp,
                      "verdict": VERDICT_WRONG, "reason": None, "edited_text": None,
                      "took_part": False}) + "\n",
        encoding="utf-8")
    _, _, err = _run([str(record)], tmp_path / "bench", capsys)
    assert "left out" in err
    assert "No dictation was judged" not in err


def test_the_records_problems_are_worded_for_a_command_not_a_page(tmp_path, capsys):
    record = tmp_path / "r.jsonl"
    stamp = "2026-10-01T12:00:01+00:00"
    record.write_text(
        json.dumps({"timestamp": stamp, "mode": "raw", "outcome": "boxed_raw",
                    "raw_text": "x", "cleaned_text": None, "language": "sv"}) + "\n"
        + json.dumps({"timestamp": stamp, "kind": "verdict", "dictation": stamp,
                      "verdict": "no_such_word", "reason": None, "edited_text": None,
                      "took_part": False}) + "\n",
        encoding="utf-8")
    _, _, err = _run([str(record)], tmp_path / "bench", capsys)
    assert "used a word" in err
    assert "this page" not in err


def test_lines_of_another_kind_are_named_and_never_proposed(tmp_path, capsys):
    """Ticket #625.  Breaks if the command drops the record's left-out note
    (prints only ``record.problems``): a line of another kind would then vanish
    from the proposal without a word.  Also breaks if such a line is proposed as
    a case, which is the dictation count inflated by an unknown kind."""
    record = tmp_path / "r.jsonl"
    stamp = "2026-10-01T12:00:01+00:00"
    record.write_text(
        json.dumps({"timestamp": stamp, "kind": "newer-kind", "mode": "cleaned",
                    "outcome": "boxed_cleaned", "raw_text": "hej på dig",
                    "cleaned_text": "Hej på dig.", "language": "sv"}) + "\n"
        + json.dumps({"timestamp": stamp, "kind": "verdict", "dictation": stamp,
                      "verdict": VERDICT_WRONG, "reason": None, "edited_text": None,
                      "took_part": False}) + "\n",
        encoding="utf-8")
    _, out, err = _run([str(record)], tmp_path / "bench", capsys)
    assert "1 line(s) of a kind this command does not read (“newer-kind”)" in err
    assert "hej på dig" not in out
