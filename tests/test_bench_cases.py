"""Which transcription the cleanup bench feeds a variant, and what it says when there is none (#303).

A case is the transcription Tersio would really produce for the variant's
candidate: the language-detecting candidates (the ``stock-*`` models and
``turbo``) are fed their ``auto`` run, the Swedish fine-tunes (``kb-*``) their
``sv`` run, because Tersio loads its Swedish model locked to Swedish.  Before
#303 the newest record won whatever its setting, so a later Swedish-locked
re-run of ``stock-small`` hid the English clips' detecting run, ``--language en``
filtered every clip out, and the bench said ``nothing left to measure`` — the
words it also uses for a finished job.

Everything is driven through :func:`scripts.bench_cleanup.cases_for` and
``main``; nothing here calls a provider (``no_provider_reachable`` makes sure).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pytest

from benchrecords import clip, heard
from scripts import bench_cleanup
from scripts.bench_cleanup import calls_to_make, cases_for
from scripts.clipstore import write_clip
from scripts.cleanup_variants import VARIANTS_NAME, expand
from tersio import cleanup
from tersio.config import Config

MODEL = "claude-haiku-4-5"

AUTO = {"language_setting": "auto"}
SWEDISH = {"language_setting": "sv"}


@pytest.fixture(autouse=True)
def no_provider_reachable(monkeypatch: pytest.MonkeyPatch) -> None:
    """A call that leaked through fails here instead of appearing on a bill."""

    def refuse(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("a test reached the cleanup provider")

    monkeypatch.setattr(cleanup, "_import_anthropic", refuse)
    monkeypatch.setattr(cleanup, "_import_httpx", refuse)
    monkeypatch.setattr(bench_cleanup, "build_cleaner", refuse)
    monkeypatch.setattr(Config, "load", classmethod(lambda cls, *a, **k: Config()))


def _variant(candidate: str, name: str = "v"):
    return expand({"name": name, "candidate": candidate}, model=MODEL)[0]


# ----------------------------------------------------------------------
# The rule: which record becomes the case
# ----------------------------------------------------------------------


def test_a_detecting_candidate_is_fed_its_detecting_run_even_when_a_locked_run_is_newer(
    tmp_path: Path,
) -> None:
    """The bug itself: the Swedish-forced re-run came later and hid the English clips."""
    records = [
        heard("stock-small", "clip-14", "see you at half two", language="en") | AUTO,
        heard("stock-small", "clip-14", "se ju at halv två", language="sv") | SWEDISH,
    ]
    cases = cases_for(_variant("stock-small"), records, [clip("clip-14")], tmp_path)
    assert [(case.raw, case.language) for case in cases] == [("see you at half two", "en")]


def test_a_swedish_fine_tune_is_fed_its_locked_run_even_when_a_detecting_run_is_newer(
    tmp_path: Path,
) -> None:
    records = [
        heard("kb-small", "clip-01", "locked text") | SWEDISH,
        heard("kb-small", "clip-01", "detected text") | AUTO,
    ]
    cases = cases_for(_variant("kb-small"), records, [clip("clip-01")], tmp_path)
    assert [case.raw for case in cases] == ["locked text"]


def test_a_record_with_no_setting_counts_as_swedish_for_a_swedish_fine_tune(tmp_path: Path) -> None:
    """The model bench's rule: a run from before the setting existed was locked to Swedish."""
    records = [
        heard("kb-small", "clip-01", "from before the setting existed"),
        heard("kb-small", "clip-01", "detected text") | AUTO,
    ]
    cases = cases_for(_variant("kb-small"), records, [clip("clip-01")], tmp_path)
    assert [case.raw for case in cases] == ["from before the setting existed"]


def test_a_record_with_no_setting_is_not_a_detecting_run(tmp_path: Path) -> None:
    """The mistake a hasty reader makes: reading a missing setting as `auto`."""
    records = [heard("stock-small", "clip-01", "from before the setting existed")]
    assert cases_for(_variant("stock-small"), records, [clip("clip-01")], tmp_path) == []


@pytest.mark.parametrize("candidate", ["stock-base", "stock-small", "stock-medium", "turbo"])
def test_every_detecting_candidate_is_fed_the_detecting_run(candidate: str, tmp_path: Path) -> None:
    records = [
        heard(candidate, "clip-01", "locked") | SWEDISH,
        heard(candidate, "clip-01", "detected") | AUTO,
        heard(candidate, "clip-01", "locked again") | SWEDISH,
    ]
    cases = cases_for(_variant(candidate), records, [clip("clip-01")], tmp_path)
    assert [case.raw for case in cases] == ["detected"]


@pytest.mark.parametrize("candidate", ["kb-base", "kb-small", "kb-medium", "kb-large"])
def test_every_swedish_fine_tune_is_fed_the_locked_run(candidate: str, tmp_path: Path) -> None:
    records = [
        heard(candidate, "clip-01", "detected") | AUTO,
        heard(candidate, "clip-01", "locked") | SWEDISH,
        heard(candidate, "clip-01", "detected again") | AUTO,
    ]
    cases = cases_for(_variant(candidate), records, [clip("clip-01")], tmp_path)
    assert [case.raw for case in cases] == ["locked"]


def test_a_clip_with_no_record_of_the_setting_its_candidate_needs_is_no_case(tmp_path: Path) -> None:
    records = [heard("stock-small", "clip-01", "only locked") | SWEDISH]
    assert cases_for(_variant("stock-small"), records, [clip("clip-01")], tmp_path) == []


def test_a_candidate_the_lineup_does_not_know_is_refused_by_name(tmp_path: Path) -> None:
    """Which setting it needs is unknowable, and a guess is the silent failure this ticket removed."""
    with pytest.raises(ValueError, match="mystery"):
        cases_for(_variant("mystery"), [], [clip("clip-01")], tmp_path)


# ----------------------------------------------------------------------
# The run: counting skipped clips, and refusing instead of "nothing left"
# ----------------------------------------------------------------------


def _bench(tmp_path: Path, records: list[dict], clips: list[tuple[str, str]]) -> tuple[Path, Path]:
    """A bench folder holding *records* and a clips folder holding *clips* (script, language)."""
    bench = tmp_path / "bench"
    bench.mkdir()
    (bench / "results.jsonl").write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )
    folder = tmp_path / "clips"
    folder.mkdir()
    for number, (said, language) in enumerate(clips, start=1):
        write_clip(folder, number, np.zeros(16000, dtype=np.float32), said, language=language)
        (folder / f"clip-{number:02d}.split").write_text("tune", encoding="utf-8")
    return bench, folder


def _argv(bench: Path, folder: Path, *extra: str) -> list[str]:
    return ["--bench-dir", str(bench), "--clips", str(folder), *extra]


def test_the_run_counts_the_skipped_clips_per_variant(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """stock-small has a detecting record for one clip of two; kb-small for both."""
    bench, folder = _bench(
        tmp_path,
        [
            heard("stock-small", "clip-01", "one", language="sv") | AUTO,
            heard("stock-small", "clip-02", "two", language="sv") | SWEDISH,
            heard("kb-small", "clip-01", "one") | SWEDISH,
            heard("kb-small", "clip-02", "two") | SWEDISH,
        ],
        [("one", "sv"), ("two", "sv")],
    )
    (bench / VARIANTS_NAME).write_text(
        json.dumps({"variants": [{"name": "m", "candidate": ["stock-small", "kb-small"]}]}),
        encoding="utf-8",
    )

    assert bench_cleanup.main(_argv(bench, folder, "--dry-run")) == 0

    lines = {
        line.split("[")[0].strip(" -"): line for line in capsys.readouterr().out.splitlines() if "[" in line
    }
    assert "1 clip(s) skipped" in lines["m · candidate=stock-small"]
    assert "skipped" not in lines["m · candidate=kb-small"]


def test_a_language_that_leaves_a_variant_no_case_refuses_the_run_before_any_call(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    bench, folder = _bench(
        tmp_path,
        [heard("stock-small", "clip-01", "vi ses", language="sv") | AUTO],
        [("vi ses", "sv")],
    )

    with caplog.at_level(logging.ERROR, logger="tersio"):
        code = bench_cleanup.main(_argv(bench, folder, "--language", "en", "--dry-run"))

    assert code == bench_cleanup.EXIT_FAILURE
    refusal = " ".join(record.getMessage() for record in caplog.records)
    for must_name in ("baseline", "stock-small", "en", "auto"):
        assert must_name in refusal
    assert "API call(s)" not in capsys.readouterr().out
    assert not (bench / "cleanup-results.jsonl").exists()


def test_the_refusal_comes_before_any_call_in_a_real_run_too(tmp_path: Path) -> None:
    """`build_cleaner` raises in the autouse fixture, so a call before the refusal fails loudly."""
    bench, folder = _bench(
        tmp_path,
        [heard("stock-small", "clip-01", "vi ses", language="sv") | AUTO],
        [("vi ses", "sv")],
    )
    assert bench_cleanup.main(_argv(bench, folder, "--language", "en")) == bench_cleanup.EXIT_FAILURE
    assert not (bench / "cleanup-results.jsonl").exists()


def test_a_variant_with_no_transcription_of_its_candidate_refuses_the_run_without_a_language(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Zero cases is zero cases: no `--language` is needed to make 'nothing left' a lie."""
    bench, folder = _bench(
        tmp_path, [heard("kb-small", "clip-01", "vi ses") | SWEDISH], [("vi ses", "sv")]
    )
    with caplog.at_level(logging.ERROR, logger="tersio"):
        code = bench_cleanup.main(_argv(bench, folder, "--dry-run"))
    assert code == bench_cleanup.EXIT_FAILURE
    refusal = " ".join(record.getMessage() for record in caplog.records)
    assert "stock-small" in refusal and "auto" in refusal


def _mixed_bench(tmp_path: Path) -> tuple[Path, Path]:
    """One detecting variant with an English case, one ``kb-*`` variant with only a Swedish one (#307)."""
    bench, folder = _bench(
        tmp_path,
        [
            heard("stock-small", "clip-01", "see you", language="en") | AUTO,
            heard("kb-small", "clip-01", "vi ses", language="sv") | SWEDISH,
        ],
        [("see you", "en")],
    )
    (bench / VARIANTS_NAME).write_text(
        json.dumps({"variants": [{"name": "m", "candidate": ["stock-small", "kb-small"]}]}),
        encoding="utf-8",
    )
    return bench, folder


def _announced(printed: str, candidate: str) -> str:
    """The announcement's line for the variant on *candidate*."""
    (line,) = [
        line for line in printed.splitlines() if f"m · candidate={candidate} [" in line
    ]
    return line


def test_a_mixed_variants_file_under_a_language_measures_the_variant_that_has_cases_dry_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Issue #307: the `kb-*` variant has no English case; the detecting one has, and is measured."""
    bench, folder = _mixed_bench(tmp_path)

    assert bench_cleanup.main(_argv(bench, folder, "--language", "en", "--dry-run")) == 0

    printed = capsys.readouterr().out
    assert "1 API call(s) across 2 variant(s)" in printed
    assert "1 call(s)" in _announced(printed, "stock-small")
    skipped = _announced(printed, "kb-small")
    for must_name in ("skipped", "en", "kb-small", "sv"):
        assert must_name in skipped
    assert "nothing left to measure" not in printed


def test_a_mixed_variants_file_under_a_language_measures_the_variant_that_has_cases_for_real(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real run agrees with the dry run: one call, for the detecting variant only."""
    asked: list[str] = []

    class Cleaner:
        def clean_with_prompt(self, text: str, system_prompt: str, **_kwargs: object) -> str:
            asked.append(text)
            return text.capitalize() + "."

    monkeypatch.setattr(bench_cleanup, "build_cleaner", lambda *_a, **_k: Cleaner())
    bench, folder = _mixed_bench(tmp_path)

    assert bench_cleanup.main(_argv(bench, folder, "--language", "en")) == 0

    assert asked == ["see you"]
    written = [
        json.loads(line)
        for line in (bench / "cleanup-results.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [record["candidate"] for record in written] == ["stock-small"]
    assert "skipped" in _announced(capsys.readouterr().out, "kb-small")


def test_a_mixed_variants_file_where_no_variant_has_a_case_still_refuses_naming_each(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Guard: the refusal stays when the skip would leave nothing to measure."""
    bench, folder = _bench(
        tmp_path,
        [
            heard("stock-small", "clip-01", "vi ses", language="sv") | AUTO,
            heard("kb-small", "clip-01", "vi ses", language="sv") | SWEDISH,
        ],
        [("vi ses", "sv")],
    )
    (bench / VARIANTS_NAME).write_text(
        json.dumps({"variants": [{"name": "m", "candidate": ["stock-small", "kb-small"]}]}),
        encoding="utf-8",
    )
    with caplog.at_level(logging.ERROR, logger="tersio"):
        code = bench_cleanup.main(_argv(bench, folder, "--language", "en", "--dry-run"))
    assert code == bench_cleanup.EXIT_FAILURE
    refusal = " ".join(record.getMessage() for record in caplog.records)
    for must_name in ("m · candidate=kb-small", "m · candidate=stock-small", "en", "auto", "sv"):
        assert must_name in refusal


def test_a_variant_with_no_record_of_its_setting_still_refuses_beside_one_that_has_cases(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Only a variant the language filter emptied is skipped; a missing transcription is #303's refusal."""
    bench, folder = _bench(
        tmp_path,
        [heard("stock-small", "clip-01", "see you", language="en") | AUTO],
        [("see you", "en")],
    )
    (bench / VARIANTS_NAME).write_text(
        json.dumps({"variants": [{"name": "m", "candidate": ["stock-small", "kb-small"]}]}),
        encoding="utf-8",
    )
    for extra in ((), ("--language", "en")):
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger="tersio"):
            code = bench_cleanup.main(_argv(bench, folder, *extra, "--dry-run"))
        assert code == bench_cleanup.EXIT_FAILURE
        refusal = " ".join(record.getMessage() for record in caplog.records)
        assert "m · candidate=kb-small" in refusal
        assert "m · candidate=stock-small" not in refusal


def test_the_tickets_own_case_an_english_run_over_a_swedish_forced_rerun_finds_its_clips(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Issue #303 as reported: the newest stock-small records say `sv`, the older ones `auto`."""
    bench, folder = _bench(
        tmp_path,
        [
            heard("stock-small", "clip-01", "see you at half two", language="en") | AUTO,
            heard("stock-small", "clip-02", "call me back", language="en") | AUTO,
            heard("stock-small", "clip-01", "se ju at halv två", language="sv") | SWEDISH,
            heard("stock-small", "clip-02", "kol mi back", language="sv") | SWEDISH,
        ],
        [("see you at half two", "en"), ("call me back", "en")],
    )

    assert bench_cleanup.main(_argv(bench, folder, "--language", "en", "--dry-run")) == 0

    printed = capsys.readouterr().out
    assert "2 API call(s) across 1 variant(s)" in printed
    assert "nothing left to measure" not in printed


def test_a_variant_whose_cases_are_all_measured_still_says_nothing_left_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench, folder = _bench(
        tmp_path,
        [heard("stock-small", "clip-01", "vi ses halv tre", language="sv") | AUTO],
        [("vi ses halv tre", "sv")],
    )
    variant = _variant("stock-small", "baseline")
    (bench / "cleanup-results.jsonl").write_text(
        json.dumps(
            {
                "kind": "cleanup",
                "variant": variant.name,
                "fingerprint": variant.fingerprint(),
                "clip": "clip-01",
                "error": None,
                "raw": "vi ses halv tre",
                "cleaned": "Vi ses halv tre.",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    assert bench_cleanup.main(_argv(bench, folder, "--dry-run")) == 0
    assert "nothing left to measure" in capsys.readouterr().out


def test_calls_to_make_follows_the_same_rule_as_the_cases(tmp_path: Path) -> None:
    """The dry run, the real run and the report agree because they ask one function."""
    records = [
        heard("stock-small", "clip-01", "see you", language="en") | AUTO,
        heard("stock-small", "clip-01", "se ju", language="sv") | SWEDISH,
    ]
    todo = calls_to_make([_variant("stock-small")], records, [clip("clip-01")], tmp_path, set(), language="en")
    assert [case.raw for _variant_, case in todo] == ["see you"]


def test_a_report_only_run_is_not_refused_for_a_variant_with_no_cases(tmp_path: Path) -> None:
    """`--report` measures nothing, so there is nothing to refuse before spending."""
    bench, folder = _bench(
        tmp_path, [heard("kb-small", "clip-01", "vi ses") | SWEDISH], [("vi ses", "sv")]
    )
    assert bench_cleanup.main(_argv(bench, folder, "--report")) == 0


# ----------------------------------------------------------------------
# Which candidate detects has one home
# ----------------------------------------------------------------------


def test_the_detecting_candidates_are_the_stock_models_and_turbo() -> None:
    from scripts.bench_candidates import CANDIDATES  # noqa: PLC0415 — only this test needs it

    detecting = {c.key for c in CANDIDATES if c.detects_language}
    assert detecting == {"stock-base", "stock-small", "stock-medium", "turbo"}


def test_no_script_decides_which_candidate_detects_by_matching_its_name() -> None:
    """The rule reads `Candidate.detects_language`; a name match in a second file would drift from it."""
    import re  # noqa: PLC0415

    scripts = Path(__file__).resolve().parent.parent / "scripts"
    pattern = re.compile(r"""startswith\(\s*["'](kb|stock|turbo)""")
    offenders = [
        path.name for path in sorted(scripts.glob("*.py")) if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
