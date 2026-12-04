"""The benchmark's bookkeeping — no model is loaded here.

What is worth testing is everything around the measurement: which candidates a
resumed run still has to do, that a corrupt results file stops the run instead
of quietly shortening it, and that the command line refuses what it cannot do.
The measurement itself is one call into faster-whisper and cannot be checked
without loading a model.

The markdown the run renders afterwards is :mod:`tests.test_bench_report`,
beside :mod:`scripts.bench_report` which owns it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from benchrecords import clip, clip_record, heard

from scripts import bench_models
from scripts.bench_candidates import BY_KEY, CANDIDATES


# ----------------------------------------------------------------------
# The results file
# ----------------------------------------------------------------------


def test_results_survive_a_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "results.jsonl"

    bench_models.append_result(path, {"kind": "load", "candidate": "kb-small", "load_seconds": 1.0})
    bench_models.append_result(path, clip_record("kb-small", "clip-01", "hej på dig"))

    records = bench_models.read_results(path)
    assert [r["kind"] for r in records] == ["load", "clip"]
    assert records[1]["text"] == "hej på dig"


def test_a_missing_results_file_is_not_an_error(tmp_path: Path) -> None:
    assert bench_models.read_results(tmp_path / "nothing.jsonl") == []


def test_a_corrupt_line_stops_the_run_rather_than_shortening_it(tmp_path: Path) -> None:
    """This file is the evidence behind a decision; a skipped line is a missing model.

    The first line has to be a *valid* record. It was `{"kind": "load"}` until the
    `/cheap-review` fix made that a rejected record in its own right, which made
    this test pass on line 1 for the wrong reason and never reach line 2.
    """
    path = tmp_path / "results.jsonl"
    path.write_text(
        '{"kind": "load", "candidate": "kb-small", "load_seconds": 1.0}\nnot json\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=r"results\.jsonl:2 is not valid JSON"):
        bench_models.read_results(path)


# ----------------------------------------------------------------------
# Resuming
# ----------------------------------------------------------------------


def test_a_finished_candidate_is_not_run_again() -> None:
    clips = [clip("clip-01"), clip("clip-02")]
    records = [
        {"kind": "load", "candidate": "kb-small", "load_seconds": 1.0},
        clip_record("kb-small", "clip-01", "a"),
        clip_record("kb-small", "clip-02", "b"),
    ]

    todo = bench_models.candidates_to_run(records, list(CANDIDATES), clips, "sv")

    assert "kb-small" not in [c.key for c in todo]


def test_a_candidate_that_loaded_but_was_interrupted_is_run_again() -> None:
    clips = [clip("clip-01"), clip("clip-02")]
    records = [
        {"kind": "load", "candidate": "kb-small", "load_seconds": 1.0},
        clip_record("kb-small", "clip-01", "a"),
    ]

    todo = bench_models.candidates_to_run(records, list(CANDIDATES), clips, "sv")

    assert "kb-small" in [c.key for c in todo]


def test_a_clip_added_after_a_run_reopens_every_candidate() -> None:
    """Results from before a clip existed are incomplete, not done."""
    records = [
        {"kind": "load", "candidate": "kb-small", "load_seconds": 1.0},
        clip_record("kb-small", "clip-01", "a"),
    ]

    todo = bench_models.candidates_to_run(
        records, [BY_KEY["kb-small"]], [clip("clip-01"), clip("clip-02")], "sv"
    )

    assert [c.key for c in todo] == ["kb-small"]


def test_nothing_measured_means_everything_is_still_to_do() -> None:
    todo = bench_models.candidates_to_run(
        [], list(CANDIDATES), [clip("clip-01")], "sv"
    )

    assert [c.key for c in todo] == [c.key for c in CANDIDATES]


def test_changing_the_language_setting_reopens_a_finished_candidate() -> None:
    """A locked measurement and a detected one answer different questions.

    Resuming across the two would let an `--language auto` run skip almost every
    clip and then score detection on the one clip it reached — a `1/1` that
    reads as a finished measurement over the whole set.
    """
    clips = [clip("clip-01"), clip("clip-02")]
    records = [
        {"kind": "load", "candidate": "kb-small", "load_seconds": 1.0},
        heard("kb-small", "clip-01", "a", detected=False) | {"language_setting": "sv"},
        heard("kb-small", "clip-02", "b", detected=False) | {"language_setting": "sv"},
    ]

    assert "kb-small" not in [
        c.key for c in bench_models.candidates_to_run(records, list(CANDIDATES), clips, "sv")
    ]
    assert "kb-small" in [
        c.key for c in bench_models.candidates_to_run(records, list(CANDIDATES), clips, "auto")
    ]


def test_a_record_from_before_the_setting_was_written_down_counts_as_swedish() -> None:
    """The setting was added 2026-08-22; every run before it locked Whisper to Swedish."""
    assert bench_models.language_setting(clip_record("kb-small", "clip-01", "a")) == "sv"
    assert (
        bench_models.language_setting({"language_setting": "auto"}) == "auto"
    )


# ----------------------------------------------------------------------
# The command line
# ----------------------------------------------------------------------


def test_an_unknown_candidate_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    (tmp_path / "clips").mkdir()
    exit_code = bench_models.main(
        ["no-such-model", "--clips", str(tmp_path / "clips"), "--bench-dir", str(tmp_path)]
    )

    assert exit_code == bench_models.EXIT_FAILURE


def test_no_clips_is_a_failure_that_names_the_recorder(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Benchmarking nothing would produce an empty report that looks like a result."""
    (tmp_path / "clips").mkdir()

    exit_code = bench_models.main(
        ["--clips", str(tmp_path / "clips"), "--bench-dir", str(tmp_path)]
    )

    assert exit_code == bench_models.EXIT_FAILURE
    assert "record_clips" in caplog.text


def test_report_only_renders_without_measuring_anything(tmp_path: Path) -> None:
    clips_dir = tmp_path / "clips"
    clips_dir.mkdir()
    import numpy as np

    from scripts.clipstore import write_clip

    write_clip(clips_dir, 1, np.zeros(16_000, dtype=np.float32) + 0.1, said="hej")
    bench_dir = tmp_path / "bench"
    bench_models.append_result(
        bench_dir / bench_models.RESULTS_NAME, clip_record("kb-small", "clip-01", "hej")
    )

    exit_code = bench_models.main(
        ["--report", "--clips", str(clips_dir), "--bench-dir", str(bench_dir)]
    )

    assert exit_code == bench_models.EXIT_OK
    assert "hej" in (bench_dir / bench_models.REPORT_NAME).read_text(encoding="utf-8")


def test_the_language_setting_is_normalised_before_it_is_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """`AUTO` and `auto` ask Whisper the same question, so they must resume each other.

    Comparing them verbatim would make the second spelling a fresh measurement
    and re-run the whole benchmark, model loads and all — which is the slowest
    thing this repo does.
    """
    clips_dir = tmp_path / "clips"
    clips_dir.mkdir()
    import numpy as np

    from scripts.clipstore import write_clip

    write_clip(clips_dir, 1, np.zeros(16_000, dtype=np.float32) + 0.1, said="hej", language="sv")
    bench_dir = tmp_path / "bench"
    results = bench_dir / bench_models.RESULTS_NAME
    bench_models.append_result(
        results, {"kind": "load", "candidate": "kb-small", "load_seconds": 1.0}
    )
    bench_models.append_result(
        results, heard("kb-small", "clip-01", "hej") | {"language_setting": "auto"}
    )

    exit_code = bench_models.main(
        ["kb-small", "--language", "  AUTO ", "--clips", str(clips_dir),
         "--bench-dir", str(bench_dir)]
    )

    assert exit_code == bench_models.EXIT_OK
    assert "already measured, skipping: kb-small" in capsys.readouterr().out


def test_a_record_without_a_candidate_is_refused_where_the_file_can_be_named(
    tmp_path: Path,
) -> None:
    """Found by `/cheap-review` on `966226a`.

    `candidates_to_run` indexed `r["candidate"]` directly and raised a bare
    `KeyError` naming neither the file nor the line — in a file whose other
    malformed-input path was deliberately given both.
    """
    path = tmp_path / "results.jsonl"
    path.write_text('{"kind": "load", "candidate": "kb-small"}\n{"kind": "load"}\n', encoding="utf-8")

    with pytest.raises(ValueError, match=r"results\.jsonl:2 is missing candidate"):
        bench_models.read_results(path)


def test_a_record_missing_its_kind_is_refused_too(tmp_path: Path) -> None:
    path = tmp_path / "results.jsonl"
    path.write_text('{"candidate": "kb-small"}\n', encoding="utf-8")

    with pytest.raises(ValueError, match="is missing kind"):
        bench_models.read_results(path)


def test_a_json_line_that_is_not_a_record_is_refused(tmp_path: Path) -> None:
    """`[1, 2]` is valid JSON and has no keys to be missing."""
    path = tmp_path / "results.jsonl"
    path.write_text("[1, 2]\n", encoding="utf-8")

    with pytest.raises(ValueError, match="is not a record: list"):
        bench_models.read_results(path)
