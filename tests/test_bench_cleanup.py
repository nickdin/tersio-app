"""The measuring half of the cleanup bench — and the promise that it never calls out.

**No test in this file may reach the API**, and that is enforced rather than
intended: :func:`no_provider_reachable` replaces both of
:mod:`tersio.cleanup`'s provider seams with functions that raise, so a call
that leaked through would fail this suite loudly instead of appearing on a
bill.  Everything else is fed a fake cleaner that answers from a table.

The measurements that matter here are the ones about **money**: the resume
skips what was already paid for, a failure is not re-paid on the next run, and
``--dry-run`` announces the count and sends nothing.

Nothing here writes into ``~/.local/state/tersio/``, loads a model, or reads
Nicklas's own ``clips/`` — every path is a ``tmp_path``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from benchrecords import clip, heard
from scripts import bench_cleanup
from scripts.bench_cleanup import Case, calls_to_make, cases_for, done, failed, measure_one
from scripts.cleanup_variants import expand
from tersio import cleanup
from tersio.config import Config

MODEL = "claude-haiku-4-5"

#: The repository root, for the file-reading guard at the bottom.
_REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def no_provider_reachable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both provider seams raise, so a leaked call fails here rather than costing money."""

    def refuse(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("a test reached the cleanup provider")

    monkeypatch.setattr(cleanup, "_import_anthropic", refuse)
    monkeypatch.setattr(cleanup, "_import_httpx", refuse)
    monkeypatch.setattr(
        bench_cleanup,
        "build_cleaner",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("a test built a real Cleaner")),
    )


@dataclass
class FakeCleaner:
    """A cleaner that answers from a table, and records what it was asked.

    It answers the one method the bench uses.  A fake that quietly lacked it
    would not fail the test — :func:`measure_one` catches ``CleanerError`` and
    an ``AttributeError`` would escape as a hard error, which is the loud
    direction and is why this fake is small enough to read.
    """

    answers: dict[str, str | Exception]
    calls: list[tuple[str, str]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.calls = []

    def clean_with_prompt(
        self, text: str, system_prompt: str, *, language: str | None, guard_freedom: int
    ) -> str:
        del language, guard_freedom
        self.calls.append((text, system_prompt))
        answer = self.answers.get(text, text)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _variant(**spec: object):
    return expand({"name": "v", **spec}, model=MODEL)[0]


def _split(directory: Path, clip_id: str, split: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{clip_id}.split").write_text(split, encoding="utf-8")


# ----------------------------------------------------------------------
# Which transcriptions a variant is fed
# ----------------------------------------------------------------------


def test_a_variant_is_fed_only_its_own_candidates_transcriptions(tmp_path: Path) -> None:
    """The axis that makes "does repair help a good model too" answerable."""
    records = [
        heard("kb-small", "clip-01", "kb heard this"),
        heard("stock-small", "clip-01", "stock heard this") | {"language_setting": "auto"},
    ]
    clips = [clip("clip-01", said="the script")]
    cases = cases_for(_variant(candidate="stock-small"), records, clips, tmp_path)
    assert [case.raw for case in cases] == ["stock heard this"]


def test_a_clip_measured_twice_under_its_setting_is_taken_as_the_newest(tmp_path: Path) -> None:
    """Newest still wins, but only among the records of the setting the candidate needs (#303)."""
    records = [
        heard("stock-small", "clip-01", "the first detecting run") | {"language_setting": "auto"},
        heard("stock-small", "clip-01", "the detecting run") | {"language_setting": "auto"},
    ]
    cases = cases_for(_variant(), records, [clip("clip-01")], tmp_path)
    assert [case.raw for case in cases] == ["the detecting run"]


def test_a_clip_the_candidate_heard_nothing_on_is_not_a_case(tmp_path: Path) -> None:
    """There is nothing to clean, and an empty cleanup would score as a perfect one."""
    records = [heard("stock-small", "clip-01", "   ") | {"language_setting": "auto"}]
    assert cases_for(_variant(), records, [clip("clip-01")], tmp_path) == []


def test_a_case_carries_the_split_recorded_beside_its_clip(tmp_path: Path) -> None:
    _split(tmp_path, "clip-01", "holdout")
    records = [heard("stock-small", "clip-01", "heard") | {"language_setting": "auto"}]
    cases = cases_for(_variant(), records, [clip("clip-01")], tmp_path)
    assert cases[0].split == "holdout"


def test_a_clip_with_no_sidecar_has_no_split(tmp_path: Path) -> None:
    records = [heard("stock-small", "clip-01", "heard") | {"language_setting": "auto"}]
    assert cases_for(_variant(), records, [clip("clip-01")], tmp_path)[0].split is None


# ----------------------------------------------------------------------
# The resume — what a run does not pay for twice
# ----------------------------------------------------------------------


def _measured(variant, clip_id: str, *, error: str | None = None) -> dict:
    return {
        "kind": "cleanup",
        "variant": variant.name,
        "fingerprint": variant.fingerprint(),
        "clip": clip_id,
        "error": error,
    }


def test_an_interrupted_run_does_not_re_pay_for_what_it_finished(tmp_path: Path) -> None:
    variant = _variant()
    records = [heard("stock-small", "clip-01", "a") | {"language_setting": "auto"}, heard("stock-small", "clip-02", "b") | {"language_setting": "auto"}]
    clips = [clip("clip-01"), clip("clip-02")]
    already = done([_measured(variant, "clip-01")])
    todo = calls_to_make([variant], records, clips, tmp_path, already)
    assert [case.clip_id for _v, case in todo] == ["clip-02"]


def test_a_failure_is_not_re_paid_for_by_default(tmp_path: Path) -> None:
    """The call was made and the guard fired: that is the result, not an unfinished job."""
    variant = _variant()
    records = [heard("stock-small", "clip-01", "a") | {"language_setting": "auto"}]
    already = done([_measured(variant, "clip-01", error="a guard fired")])
    assert calls_to_make([variant], records, [clip("clip-01")], tmp_path, already) == []


def test_retry_failures_reopens_exactly_the_failures(tmp_path: Path) -> None:
    variant = _variant()
    results = [_measured(variant, "clip-01"), _measured(variant, "clip-02", error="timed out")]
    records = [heard("stock-small", "clip-01", "a") | {"language_setting": "auto"}, heard("stock-small", "clip-02", "b") | {"language_setting": "auto"}]
    clips = [clip("clip-01"), clip("clip-02")]
    already = done(results) - failed(results)
    todo = calls_to_make([variant], records, clips, tmp_path, already)
    assert [case.clip_id for _v, case in todo] == ["clip-02"]


def test_editing_a_prompt_reopens_the_variant(tmp_path: Path) -> None:
    """The resume is by fingerprint, so an edited prompt is measured again."""
    first = expand({"name": "v", "prompt": "r"}, prompts={"r": "ETT"}, model=MODEL)[0]
    second = expand({"name": "v", "prompt": "r"}, prompts={"r": "TVÅ"}, model=MODEL)[0]
    records = [heard("stock-small", "clip-01", "a") | {"language_setting": "auto"}]
    already = done([_measured(first, "clip-01")])
    todo = calls_to_make([second], records, [clip("clip-01")], tmp_path, already)
    assert len(todo) == 1


def test_renaming_a_variant_does_not_reopen_it(tmp_path: Path) -> None:
    before = expand({"name": "old"}, model=MODEL)[0]
    after = expand({"name": "new"}, model=MODEL)[0]
    records = [heard("stock-small", "clip-01", "a") | {"language_setting": "auto"}]
    already = done([_measured(before, "clip-01")])
    assert calls_to_make([after], records, [clip("clip-01")], tmp_path, already) == []


def _drawn(variant, clip_id: str, draw: int, *, error: str | None = None) -> dict:
    return _measured(variant, clip_id, error=error) | {"draw": draw}


def test_repeats_over_single_draw_results_pay_only_for_the_draws_missing(tmp_path: Path) -> None:
    """#25's records carry no draw: they are draw 1 of every cell, and not paid for again."""
    variant = _variant()
    records = [heard("stock-small", "clip-01", "a") | {"language_setting": "auto"}, heard("stock-small", "clip-02", "b") | {"language_setting": "auto"}]
    clips = [clip("clip-01"), clip("clip-02")]
    already = done([_measured(variant, "clip-01"), _measured(variant, "clip-02")])
    todo = calls_to_make([variant], records, clips, tmp_path, already, repeats=3)
    assert [(case.clip_id, case.draw) for _v, case in todo] == [
        ("clip-01", 2), ("clip-01", 3), ("clip-02", 2), ("clip-02", 3),
    ]


def test_asking_for_fewer_draws_than_were_made_pays_for_nothing(tmp_path: Path) -> None:
    variant = _variant()
    records = [heard("stock-small", "clip-01", "a") | {"language_setting": "auto"}]
    already = done([_drawn(variant, "clip-01", draw) for draw in range(1, 6)])
    assert calls_to_make([variant], records, [clip("clip-01")], tmp_path, already, repeats=3) == []


def test_a_failed_draw_is_done_and_retry_failures_reopens_only_that_draw(tmp_path: Path) -> None:
    variant = _variant()
    records = [heard("stock-small", "clip-01", "a") | {"language_setting": "auto"}]
    results = [_drawn(variant, "clip-01", 1), _drawn(variant, "clip-01", 2, error="timed out")]
    assert calls_to_make([variant], records, [clip("clip-01")], tmp_path, done(results), repeats=2) == []
    reopened = calls_to_make(
        [variant], records, [clip("clip-01")], tmp_path, done(results) - failed(results), repeats=2
    )
    assert [case.draw for _v, case in reopened] == [2]


def test_one_run_with_no_repeats_asked_makes_one_draw(tmp_path: Path) -> None:
    todo = calls_to_make([_variant()], [heard("stock-small", "clip-01", "a") | {"language_setting": "auto"}], [clip("clip-01")], tmp_path, set())
    assert [case.draw for _v, case in todo] == [1]


# ----------------------------------------------------------------------
# Making one measurement
# ----------------------------------------------------------------------


def _case(raw: str = "vi ses halv tre", said: str | None = "vi ses halv tre") -> Case:
    return Case(clip_id="clip-01", raw=raw, said=said, language="sv", split="tune")


def test_a_measurement_records_the_text_and_everything_that_made_it() -> None:
    cleaner = FakeCleaner({"vi ses halv tre": "Vi ses halv tre."})
    record = measure_one(_variant(), _case(), cleaner)
    assert record["cleaned"] == "Vi ses halv tre."
    assert record["error"] is None
    assert record["raw"] == "vi ses halv tre"
    assert record["split"] == "tune"
    assert record["prompt"] == "shipped"


def test_a_measurement_carries_its_draw_and_two_draws_share_one_fingerprint() -> None:
    """The draw is not part of the fingerprint: the fingerprint answers "is this the same prompt?"."""
    cleaner = FakeCleaner({})
    first = measure_one(_variant(), _case(), cleaner)
    third = measure_one(_variant(), replace(_case(), draw=3), cleaner)
    assert (first["draw"], third["draw"]) == (1, 3)
    assert first["fingerprint"] == third["fingerprint"]


def test_a_guard_that_fires_is_recorded_as_a_result_not_raised() -> None:
    """A candidate prompt that trips a guard is a finding about that prompt."""
    cleaner = FakeCleaner({"vi ses halv tre": cleanup.CleanerError("output guard: ALL CAPS")})
    record = measure_one(_variant(), _case(), cleaner)
    assert record["cleaned"] is None
    assert "ALL CAPS" in record["error"]


def test_the_variants_own_system_prompt_is_what_gets_sent() -> None:
    cleaner = FakeCleaner({})
    variant = expand({"name": "v", "prompt": "r"}, prompts={"r": "REPARERA"}, model=MODEL)[0]
    measure_one(variant, _case(), cleaner)
    assert cleaner.calls[0][1] == "REPARERA"


def test_a_measurement_is_scored_where_it_is_made() -> None:
    record = measure_one(_variant(), _case(), FakeCleaner({"vi ses halv tre": "Vi ses halv tio."}))
    scored = record | bench_cleanup.score_record(record, "vi ses halv tre")
    assert scored["quantities_changed"] == 1
    assert scored["quantities_lost"] == ["3"]
    assert scored["quantities_gained"] == ["10"]


def test_a_failed_measurement_earns_no_scores() -> None:
    """A zero here would read as a variant that damaged nothing."""
    record = measure_one(
        _variant(), _case(), FakeCleaner({"vi ses halv tre": cleanup.CleanerError("nope")})
    )
    assert bench_cleanup.score_record(record, "vi ses halv tre") == {}


# ----------------------------------------------------------------------
# The command line
# ----------------------------------------------------------------------


def _bench_dir(tmp_path: Path) -> Path:
    bench = tmp_path / "bench"
    bench.mkdir()
    (bench / "results.jsonl").write_text(
        json.dumps(heard("stock-small", "clip-01", "vi ses halv tre") | {"language_setting": "auto"}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return bench


def _clips_dir(tmp_path: Path) -> Path:
    from scripts.clipstore import write_clip  # noqa: PLC0415 — only this test needs it

    import numpy as np  # noqa: PLC0415

    clips = tmp_path / "clips"
    clips.mkdir()
    write_clip(clips, 1, np.zeros(16000, dtype=np.float32), "vi ses halv tre", language="sv")
    (clips / "clip-01.split").write_text("tune", encoding="utf-8")
    return clips


def test_a_dry_run_says_how_many_calls_it_would_make_and_makes_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The acceptance criterion, and the reason ``build_cleaner`` is a seam."""
    monkeypatch.setattr(Config, "load", classmethod(lambda cls, *a, **k: Config()))
    exit_code = bench_cleanup.main(
        [
            "--bench-dir", str(_bench_dir(tmp_path)),
            "--clips", str(_clips_dir(tmp_path)),
            "--dry-run",
        ]
    )
    printed = capsys.readouterr().out
    assert exit_code == 0
    assert "1 API call(s) across 1 variant(s)" in printed
    assert "nothing was sent" in printed
    assert not (tmp_path / "bench" / "cleanup-results.jsonl").exists()


def test_repeats_announce_and_make_exactly_the_missing_draws_then_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A results file of draw-less records is draw 1; ``--repeats 3`` pays for 2 more, once."""
    monkeypatch.setattr(Config, "load", classmethod(lambda cls, *a, **k: Config()))
    cleaner = FakeCleaner({"vi ses halv tre": "Vi ses halv tre."})
    monkeypatch.setattr(bench_cleanup, "build_cleaner", lambda *_a, **_k: cleaner)
    bench = _bench_dir(tmp_path)
    clips = _clips_dir(tmp_path)
    variant = expand({"name": "baseline"}, model=Config().cleanup_model)[0]
    results = bench / "cleanup-results.jsonl"
    results.write_text(
        json.dumps(
            _measured(variant, "clip-01")
            | {"split": "tune", "raw": "vi ses halv tre", "cleaned": "Vi ses halv tre."},
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    argv = ["--bench-dir", str(bench), "--clips", str(clips), "--repeats", "3"]

    assert bench_cleanup.main([*argv, "--dry-run"]) == 0
    assert "2 API call(s) across 1 variant(s)" in capsys.readouterr().out
    assert cleaner.calls == []

    assert bench_cleanup.main(argv) == 0
    assert "2 API call(s) across 1 variant(s)" in capsys.readouterr().out
    assert len(cleaner.calls) == 2
    written = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines()]
    assert [record.get("draw") for record in written] == [None, 2, 3]

    assert bench_cleanup.main(argv) == 0
    assert "0 API call(s) across 1 variant(s)" in capsys.readouterr().out
    assert len(cleaner.calls) == 2


def test_a_language_narrows_the_calls_to_the_clips_heard_in_it(tmp_path: Path) -> None:
    """GitHub issue #297 measures the English clips only; Swedish ones cost nothing."""
    records = [
        heard("stock-small", "clip-01", "vi ses halv tre", language="sv") | {"language_setting": "auto"},
        heard("stock-small", "clip-02", "see you at half two", language="en") | {"language_setting": "auto"},
    ]
    clips = [clip("clip-01"), clip("clip-02")]

    todo = calls_to_make([_variant()], records, clips, tmp_path, set(), language="en")

    assert [case.clip_id for _variant_, case in todo] == ["clip-02"]
    assert len(calls_to_make([_variant()], records, clips, tmp_path, set())) == 2


def _two_language_bench(tmp_path: Path) -> tuple[Path, Path]:
    from scripts.clipstore import write_clip  # noqa: PLC0415 — only these tests need it

    import numpy as np  # noqa: PLC0415

    bench = tmp_path / "bench"
    bench.mkdir()
    (bench / "results.jsonl").write_text(
        json.dumps(heard("stock-small", "clip-01", "vi ses halv tre", language="sv") | {"language_setting": "auto"}, ensure_ascii=False)
        + "\n"
        + json.dumps(heard("stock-small", "clip-02", "see you at half two", language="en") | {"language_setting": "auto"})
        + "\n",
        encoding="utf-8",
    )
    clips = tmp_path / "clips"
    clips.mkdir()
    write_clip(clips, 1, np.zeros(16000, dtype=np.float32), "vi ses halv tre", language="sv")
    write_clip(clips, 2, np.zeros(16000, dtype=np.float32), "see you at half two", language="en")
    for clip_id in ("clip-01", "clip-02"):
        (clips / f"{clip_id}.split").write_text("tune", encoding="utf-8")
    return bench, clips


def test_a_run_for_one_language_measures_and_reports_only_its_clips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Config, "load", classmethod(lambda cls, *a, **k: Config()))
    cleaner = FakeCleaner({"see you at half two": "See you at half two."})
    monkeypatch.setattr(bench_cleanup, "build_cleaner", lambda *_a, **_k: cleaner)
    bench, clips = _two_language_bench(tmp_path)
    variant = expand({"name": "baseline"}, model=Config().cleanup_model)[0]
    (bench / "cleanup-results.jsonl").write_text(
        json.dumps(
            _measured(variant, "clip-01")
            | {"split": "tune", "language": "sv", "raw": "vi ses halv tre", "cleaned": "Vi ses HALV tre."},
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    assert bench_cleanup.main(["--bench-dir", str(bench), "--clips", str(clips), "--language", "en"]) == 0

    assert [text for text, _prompt in cleaner.calls] == ["see you at half two"]
    report = (bench / "cleanup-report.md").read_text(encoding="utf-8")
    assert "See you at half two." in report
    assert "Vi ses HALV tre." not in report


def test_fewer_than_one_repeat_is_refused_before_anything_is_read(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as refused:
        bench_cleanup.main(["--bench-dir", str(tmp_path), "--repeats", "0", "--dry-run"])
    assert refused.value.code == 2


def test_a_run_with_no_transcriptions_says_what_to_run_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Config, "load", classmethod(lambda cls, *a, **k: Config()))
    bench = tmp_path / "bench"
    bench.mkdir()
    assert bench_cleanup.main(
        ["--bench-dir", str(bench), "--clips", str(_clips_dir(tmp_path)), "--dry-run"]
    ) == 1


def test_report_only_renders_without_measuring_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Config, "load", classmethod(lambda cls, *a, **k: Config()))
    bench = _bench_dir(tmp_path)
    variant = _variant()
    (bench / "cleanup-results.jsonl").write_text(
        json.dumps(
            _measured(variant, "clip-01")
            | {"split": "tune", "raw": "vi ses halv tre", "cleaned": "Vi ses halv tre."},
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    exit_code = bench_cleanup.main(
        ["--bench-dir", str(bench), "--clips", str(_clips_dir(tmp_path)), "--report"]
    )
    assert exit_code == 0
    assert "Cleanup variants" in (bench / "cleanup-report.md").read_text(encoding="utf-8")


def test_a_mistyped_split_sidecar_is_a_message_and_not_a_stack_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """GitHub issue #87: the split is read inside the call the run is planned from.

    :func:`scripts.cleanup_splits.normalise` writes the message carefully — it
    names the file and the two words it accepts — and the message was reaching
    the person as a traceback, because ``calls_to_make`` sits outside every
    handler in ``main``. Driven here at the ``main`` seam rather than at
    ``clip_split``, because the seam is the whole finding: the raise was always
    correct and the catch was missing.
    """
    monkeypatch.setattr(Config, "load", classmethod(lambda cls, *a, **k: Config()))
    clips = _clips_dir(tmp_path)
    (clips / "clip-01.split").write_text("hold-out", encoding="utf-8")

    with caplog.at_level("ERROR"):
        exit_code = bench_cleanup.main(
            ["--bench-dir", str(_bench_dir(tmp_path)), "--clips", str(clips), "--dry-run"]
        )

    assert exit_code == bench_cleanup.EXIT_FAILURE
    assert "clip-01.split" in caplog.text
    assert "hold-out" in caplog.text
    assert "tune or holdout" in caplog.text


def _one_measured_clip(bench: Path, stored_split: str | None) -> None:
    (bench / "cleanup-results.jsonl").write_text(
        json.dumps(
            _measured(_variant(), "clip-01")
            | {"split": stored_split, "raw": "vi ses halv tre", "cleaned": "Vi ses halv tre."},
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )


def test_report_only_refuses_a_mistyped_split_sidecar_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """GitHub issue #292: ``--report`` reads the sidecars now, so it owes #87's message too."""
    monkeypatch.setattr(Config, "load", classmethod(lambda cls, *a, **k: Config()))
    bench = _bench_dir(tmp_path)
    _one_measured_clip(bench, "tune")
    clips = _clips_dir(tmp_path)
    (clips / "clip-01.split").write_text("hold-out", encoding="utf-8")

    with caplog.at_level("ERROR"):
        exit_code = bench_cleanup.main(
            ["--bench-dir", str(bench), "--clips", str(clips), "--report"]
        )

    assert exit_code == bench_cleanup.EXIT_FAILURE
    assert "clip-01.split" in caplog.text
    assert "tune or holdout" in caplog.text
    assert not (bench / "cleanup-report.md").exists()


def test_report_only_scores_a_clip_by_the_split_beside_it_today(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A split written after measuring counts at the next ``--report``, with nothing re-measured."""
    monkeypatch.setattr(Config, "load", classmethod(lambda cls, *a, **k: Config()))
    bench = _bench_dir(tmp_path)
    _one_measured_clip(bench, None)
    clips = _clips_dir(tmp_path)  # writes `tune` beside clip-01

    assert bench_cleanup.main(["--bench-dir", str(bench), "--clips", str(clips), "--report"]) == 0
    report = (bench / "cleanup-report.md").read_text(encoding="utf-8")
    assert "`clips/`: 1 tuning, 0 held out, 0 with no split recorded." in report
    assert "- `clip-01`: measured with no split, scored as `tune` now." in report


# ----------------------------------------------------------------------
# Nothing in tests/ reaches the network
# ----------------------------------------------------------------------


#: The modules that could carry a request out of this machine.  Named rather
#: than pattern-matched, because the assertion is about *these* and a looser
#: pattern would start failing on an unrelated word.
_NETWORK_MODULES = ("anthropic", "httpx", "requests", "urllib.request", "socket")


def test_no_test_file_imports_anything_that_could_reach_the_network() -> None:
    """An acceptance criterion of GitHub issue #26, read off the files themselves.

    The provider seams exist to be replaced and every test replaces them, but a
    fixture only protects the file it is in. This reads every test module as
    text, so a new file that imported a client directly fails here rather than
    on a bill. Text rather than import, so no test module is executed.
    """
    offenders: list[str] = []
    for path in sorted((_REPO / "tests").glob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if not (stripped.startswith("import ") or stripped.startswith("from ")):
                continue
            if any(f" {module}" in f" {stripped} " for module in _NETWORK_MODULES):
                offenders.append(f"{path.name}:{number}: {stripped}")
    assert offenders == [], "a test file imports a network client:\n" + "\n".join(offenders)
