"""``scripts/propose_cases.py`` — dictations judged wrong become candidate cases (issue #26).

Every test writes its own record into ``tmp_path``; the suite-wide wall keeps the
real one out of reach.  The candidates are read back as Python (the way a
reviewer pastes them), so a wrong field fails instead of passing by coincidence.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from cleanup_checks import check_corpus_shape
from scripts import propose_cases
from tersio.emplog import (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_NEVER_SHOWN,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
)


def _record(path: Path, *dictations: tuple[str, str | None, str | None, str | None, str | None]) -> Path:
    """One dictation line (and its judgment line) per ``(stamp, verdict, raw, cleaned, edited)``."""
    with path.open("w", encoding="utf-8") as fh:
        for stamp, verdict, raw, cleaned, edited in dictations:
            fh.write(json.dumps({
                "timestamp": stamp, "mode": "cleaned" if cleaned else "raw",
                "outcome": "boxed_cleaned", "raw_text": raw, "cleaned_text": cleaned,
                "language": "sv", "cleanup_model": "m" if cleaned else None,
                "audio_peak": 0.4,
            }, ensure_ascii=False) + "\n")
            if verdict:
                fh.write(json.dumps({
                    "timestamp": stamp, "kind": "verdict", "dictation": stamp,
                    "verdict": verdict, "reason": None, "edited_text": edited,
                    "took_part": False,
                }, ensure_ascii=False) + "\n")
    return path


def _run(argv: list[str], bench: Path, capsys) -> tuple[int, str, str]:
    code = propose_cases.main(argv, bench_dir=bench)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _entries(text: str) -> list[dict]:
    return ast.literal_eval(text.split("=", 1)[1].strip())


def test_an_edited_dictation_becomes_a_candidate_carrying_the_sentence_the_user_meant(tmp_path, capsys):
    record = _record(tmp_path / "r.jsonl", (
        "2026-10-01T12:00:01+00:00", VERDICT_EDITED,
        "vi ses halv tre", "Vi ses halv tio.", "Vi ses halv tre.",
    ))
    code, out, _ = _run([str(record)], tmp_path / "bench", capsys)
    (entry,) = _entries(out)
    assert code == 0
    assert (entry["raw"], entry["cleaned"], entry["expected"]) == (
        "vi ses halv tre", "Vi ses halv tio.", "Vi ses halv tre.")
    assert entry["id"] == "cand-20261001T1200010000"


def test_a_thumbs_down_has_no_expected_text_and_its_note_says_the_reviewer_writes_it(tmp_path, capsys):
    record = _record(tmp_path / "r.jsonl", (
        "2026-10-01T12:00:01+00:00", VERDICT_WRONG, "hej på dig", "Hej på dig.", None,
    ))
    _, out, _ = _run([str(record)], tmp_path / "bench", capsys)
    (entry,) = _entries(out)
    assert entry["expected"] is None
    assert "reviewer writes `expected`" in entry["note"]


def test_only_edited_and_wrong_are_proposed(tmp_path, capsys):
    verdicts = [VERDICT_COPIED, VERDICT_EDITED, VERDICT_WRONG, VERDICT_UNJUDGED, VERDICT_NEVER_SHOWN]
    record = _record(tmp_path / "r.jsonl", *(
        (f"2026-10-01T12:00:0{n}+00:00", verdict, "raw " + verdict, "Cleaned.",
         "Edited." if verdict == VERDICT_EDITED else None)
        for n, verdict in enumerate(verdicts)
    ))
    _, out, _ = _run([str(record)], tmp_path / "bench", capsys)
    assert [e["raw"] for e in _entries(out)] == ["raw edited", "raw wrong"]


def test_a_candidate_carries_no_split_and_reuses_no_id_the_corpus_already_has(tmp_path, capsys):
    record = _record(tmp_path / "r.jsonl", (
        "2026-10-01T12:00:01+00:00", VERDICT_EDITED, "a b", "A b.", "A B.",
    ))
    _, out, _ = _run([str(record)], tmp_path / "bench", capsys)
    entries = _entries(out)
    assert entries
    assert all("split" not in entry for entry in entries)
    # The check also audits the suite's fixed subset lists against whatever corpus
    # it is handed; those complaints are about the lists, not about a candidate.
    about_candidates = [f for f in check_corpus_shape(entries) if "cand-" in f]
    assert about_candidates == []


def test_swedish_letters_stay_readable_in_the_output(tmp_path, capsys):
    record = _record(tmp_path / "r.jsonl", (
        "2026-10-01T12:00:01+00:00", VERDICT_WRONG, "åva sööteräksmörgås", "Åva.", None,
    ))
    _, out, _ = _run([str(record)], tmp_path / "bench", capsys)
    assert "åva sööteräksmörgås" in out


def test_a_judged_dictation_the_cleanup_never_ran_on_is_left_out_and_counted(tmp_path, capsys):
    record = _record(tmp_path / "r.jsonl", (
        "2026-10-01T12:00:01+00:00", VERDICT_WRONG, "only raw", None, None,
    ))
    code, out, err = _run([str(record)], tmp_path / "bench", capsys)
    assert code == 0
    assert _entries(out) == []
    assert "1 judged dictation(s) left out" in err


def test_out_under_bench_writes_the_file_and_stdout_stays_empty(tmp_path, capsys):
    record = _record(tmp_path / "r.jsonl", (
        "2026-10-01T12:00:01+00:00", VERDICT_WRONG, "a", "A.", None,
    ))
    bench = tmp_path / "bench"
    target = bench / "candidates.py"
    code, out, _ = _run([str(record), "--out", str(target)], bench, capsys)
    assert (code, out) == (0, "")
    assert len(_entries(target.read_text(encoding="utf-8"))) == 1


@pytest.mark.parametrize("where", ["tests/cleanup_corpus.py", "elsewhere.py", "bench/../tests/x.py"])
def test_out_outside_bench_is_refused_and_nothing_is_written(tmp_path, capsys, where):
    record = _record(tmp_path / "r.jsonl", (
        "2026-10-01T12:00:01+00:00", VERDICT_WRONG, "a", "A.", None,
    ))
    bench = tmp_path / "bench"
    target = tmp_path / where
    target.parent.mkdir(parents=True, exist_ok=True)
    code, _, err = _run([str(record), "--out", str(target)], bench, capsys)
    assert code == 2
    assert "outside" in err
    assert not target.exists()


def test_a_record_that_does_not_exist_ends_the_command_loudly(tmp_path, capsys):
    code, out, err = _run([str(tmp_path / "nope.jsonl")], tmp_path / "bench", capsys)
    assert (code, out) == (2, "")
    assert "No record" in err


def test_the_script_names_no_way_to_commit_or_send():
    source = Path(propose_cases.__file__).read_text(encoding="utf-8")
    code_lines = [l for l in source.splitlines() if not l.lstrip().startswith(("#", '"""'))]
    body = "\n".join(code_lines)
    for forbidden in ("subprocess", "urllib", "httpx", "requests", "socket", "git "):
        assert forbidden not in body
