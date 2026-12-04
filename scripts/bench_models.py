"""Measure the candidate Whisper models on this machine, on his own clips.

Run it with::

    .venv/bin/python -m scripts.bench_models              # every candidate
    .venv/bin/python -m scripts.bench_models kb-small kb-medium
    .venv/bin/python -m scripts.bench_models --report     # re-render, measure nothing

Each candidate transcribes every clip in ``clips/`` — the ones
:mod:`scripts.record_clips` recorded — with Tersio's own
:class:`tersio.transcribe.Transcriber` at its real settings, so what is measured
is what a dictation would actually get.  The run writes ``bench/results.jsonl``
and then hands it to :mod:`scripts.bench_report`, which renders
``bench/report.md`` — the numbers as a table and every model's transcription of
every clip side by side underneath, which is what Nicklas reads to make the
choice.  What that report says, and how it scores hearing and language
detection, is that module's to explain; this one measures.

**Three numbers per candidate, and each is a different cost.**

* *load* — paid once when Tersio starts, from the local cache.  It delays the
  first dictation after a start, not the ones after it.
* *transcribe* — paid on every dictation, while he waits with his sentence
  spoken and nothing on screen yet.  This is the one that has to stay small.
* *memory* — paid for the whole time Tersio is running, because the model stays
  warm in RAM by design.  This machine has 16 GB and has been killed by the
  out-of-memory reaper before, so a model that is 3 GB resident all day is a
  real cost even if it never slows a dictation down.

**Each candidate is measured in its own process**, spawned by this script.  A
second model loaded into a process that already holds one would report a load
time helped by a warm allocator and a memory figure that includes its
predecessor.  The subprocess costs a second of startup and buys two honest
numbers.

**The results are resumable.**  A candidate whose clips are all present is
skipped, so a download that fails on the fourth model does not cost the three
already measured.  Delete ``bench/results.jsonl`` to start over.

**Changing ``--language`` reopens every candidate**, because the setting is part
of what a measurement *is* rather than a detail of how it was run: a locked run
and a detecting one answer different questions.  Resuming across the two would
let an ``auto`` run reach one clip and then score detection ``1/1``, which reads
as a finished measurement over the whole set.

``bench/`` is gitignored: it holds transcriptions of his own dictation.
"""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import time
from pathlib import Path

from scripts import benchfile, langscore
from scripts.bench_report import render_report
from scripts.bench_candidates import BY_KEY, CANDIDATES, FIRST_LOAD_S, Candidate
from scripts.clipstore import DEFAULT_CLIPS_DIR, Clip, ClipError, load_clips, read_audio

logger = logging.getLogger("tersio")

EXIT_OK = 0
EXIT_FAILURE = 1

#: Where the raw measurements and the rendered report go.  Beside ``clips/`` in
#: the repo root, and gitignored for the same reason.
DEFAULT_BENCH_DIR = Path(__file__).resolve().parent.parent / "bench"

RESULTS_NAME = "results.jsonl"
REPORT_NAME = "report.md"


# ----------------------------------------------------------------------
# The results file
# ----------------------------------------------------------------------


#: Every record names a candidate, whatever its ``kind`` — the file is a list of
#: measurements and a measurement of nothing is not one.  Checked at the door so
#: the readers below can index rather than guess.
_REQUIRED_KEYS = ("kind", "candidate")


def read_results(path: Path) -> list[dict]:
    """Every record written so far, or an empty list if the file is not there.

    A malformed line is a hard error rather than something to skip: this file
    is the evidence behind a decision, and quietly dropping part of it would
    make the report look complete while being short a model.

    "Malformed" covers a record that is valid JSON but not a measurement — a
    missing ``candidate``, say.  Checking it here rather than where it is read
    is what lets one error message name the file and the line; the readers
    downstream would only be able to raise a bare ``KeyError`` naming neither.
    (Found by ``/cheap-review`` on ``966226a``, where ``candidates_to_run`` did
    exactly that.)

    The reading itself is :func:`scripts.benchfile.read_records`, shared with
    the cleanup bench, which keeps its measurements in the same format for the
    same reason.  This function is that call plus the keys that make a line of
    *this* file a measurement.
    """
    return benchfile.read_records(path, _REQUIRED_KEYS)


def append_result(path: Path, record: dict) -> None:
    """Append one record and flush it, so an interrupted run keeps what it had."""
    benchfile.append_record(path, record)


#: The ``--language`` a record with no ``language_setting`` was measured under.
#: Not a guess: the setting was added on 2026-08-22 and every run before it
#: locked Whisper to Swedish.  Recording it means a resumed run can tell a
#: locked measurement from a detected one instead of mixing the two.
_LEGACY_LANGUAGE_SETTING = "sv"


def language_setting(record: dict) -> str:
    """The ``--language`` value *record* was measured under."""
    return record.get("language_setting", _LEGACY_LANGUAGE_SETTING)


def clips_done(records: list[dict], candidate: str, language: str) -> set[str]:
    """Which clip ids *candidate* has been measured on **under *language***.

    The setting is part of what makes a measurement, not a detail of how it was
    run: ``--language sv`` locks Whisper and reports no detection, ``auto``
    detects.  Counting a locked measurement as done would let an ``auto`` run
    skip almost every clip and then score detection on the one clip it did
    reach — a fraction like ``1/1`` that reads as a finished measurement over
    the whole set.
    """
    return {
        r["clip"]
        for r in records
        if r.get("kind") == "clip"
        and r.get("candidate") == candidate
        and language_setting(r) == language
    }


def candidates_to_run(
    records: list[dict], wanted: list[Candidate], clips: list[Clip], language: str
) -> list[Candidate]:
    """The candidates that still have work under *language*, in order.

    A candidate counts as finished when it has a transcription for every clip
    *and* a load measurement — a results file from before a clip was added is
    incomplete, not done.  Changing ``--language`` reopens every candidate, for
    the reason :func:`clips_done` gives.
    """
    wanted_ids = {clip.clip_id for clip in clips}
    loaded = {r["candidate"] for r in records if r.get("kind") == "load"}
    return [
        c
        for c in wanted
        if c.key not in loaded or not wanted_ids.issubset(clips_done(records, c.key, language))
    ]


# ----------------------------------------------------------------------
# Measuring one candidate — this is what runs in the spawned process
# ----------------------------------------------------------------------


def peak_rss_mb() -> float | None:
    """This process's high-water memory in MB, or ``None`` if it cannot be read.

    ``VmHWM`` in ``/proc/self/status`` is the peak resident set size — the most
    physical memory this process has held at once.  Peak rather than current,
    because loading a model allocates more than it keeps and the machine has to
    survive the peak.  Linux-only, which this repo is.
    """
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) / 1024.0
    except (OSError, ValueError, IndexError):
        return None
    return None


def measure(candidate: Candidate, clips: list[Clip], results_path: Path, language: str) -> int:
    """Load *candidate* and transcribe every clip, appending each result.

    Returns a process exit code.  A model that will not load fails this
    candidate and nothing else — the caller runs the others.
    """
    # Imported here rather than at module level so that `--report` and the
    # tests never pull in faster-whisper at all.
    from tersio.transcribe import Transcriber, TranscriberError  # noqa: PLC0415

    try:
        already = clips_done(read_results(results_path), candidate.key, language)
    except ValueError as exc:
        logger.error("%s", exc)
        return EXIT_FAILURE

    print(f"[{candidate.key}] loading {candidate.model_id}", flush=True)
    load_started = time.perf_counter()
    try:
        transcriber = Transcriber(model_size=candidate.model_id, language=language)
    except TranscriberError as exc:
        logger.error("[%s] %s", candidate.key, exc)
        return EXIT_FAILURE
    load_seconds = time.perf_counter() - load_started

    append_result(
        results_path,
        {
            "kind": "load",
            "candidate": candidate.key,
            "model": candidate.model_id,
            "load_seconds": round(load_seconds, 3),
        },
    )
    print(f"[{candidate.key}] loaded in {load_seconds:.1f} s", flush=True)
    if load_seconds > FIRST_LOAD_S:
        # Said here rather than only in the report, because the person watching
        # the run is the one who can act on it — rerun this candidate once the
        # download is on disk and the number becomes the one that matters.
        logger.warning(
            "[%s] that %.0f s is a first load: it downloaded the model as well as "
            "loading it, and is not what a Tersio start would cost. Delete this "
            "candidate's records and run it again for the cached number.",
            candidate.key,
            load_seconds,
        )

    for clip in clips:
        if clip.clip_id in already:
            continue
        try:
            audio = read_audio(clip.wav_path)
        except ClipError as exc:
            logger.error("[%s] %s", candidate.key, exc)
            return EXIT_FAILURE

        started = time.perf_counter()
        try:
            heard = transcriber.transcribe(audio)
        except TranscriberError as exc:
            logger.error("[%s] %s on %s", candidate.key, exc, clip.clip_id)
            return EXIT_FAILURE
        seconds = time.perf_counter() - started

        record = {
            "kind": "clip",
            "candidate": candidate.key,
            "model": candidate.model_id,
            "clip": clip.clip_id,
            "speech_seconds": round(clip.seconds, 2),
            "seconds": round(seconds, 3),
            "text": heard.text,
            # All three, always, and never the confidence on its own: it is a
            # measurement only where `detected` is true. A fixed language makes
            # Whisper answer 1.0 whatever was said, which `tersio.transcribe`
            # already drops to None — recording the flag beside it means a
            # reader of this file can tell a real 1.0 from a missing one without
            # knowing which setting the run used.
            "language": heard.language,
            "confidence": heard.confidence,
            "detected": heard.detected,
            # Which question this measurement answered. Without it a later run
            # cannot tell a locked transcription from a detected one, and would
            # resume across the two as though they were the same measurement.
            "language_setting": language,
        }
        append_result(results_path, record)
        # The same wording the report will use, from the same function, so the
        # person watching the run and the person reading the report afterwards
        # are told the same thing.
        print(
            f"[{candidate.key}] {clip.clip_id}: {seconds:.1f} s, "
            f"{langscore.note(record, clip, emphasis='')}",
            flush=True,
        )

    # Written last, so it covers the loading and every transcription. Its own
    # record rather than a field on the load record, because that one is
    # already on disk by now and this file is only ever appended to.
    rss = peak_rss_mb()
    if rss is not None:
        append_result(
            results_path,
            {"kind": "memory", "candidate": candidate.key, "peak_rss_mb": round(rss, 1)},
        )
        print(f"[{candidate.key}] peak memory {rss:.0f} MB", flush=True)
    return EXIT_OK


# ----------------------------------------------------------------------
# Command line
# ----------------------------------------------------------------------


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scripts.bench_models",
        description="Transcribe the recorded clips with every candidate model.",
    )
    parser.add_argument(
        "candidates",
        nargs="*",
        help=f"which candidates to run (default: all — {', '.join(BY_KEY)})",
    )
    parser.add_argument(
        "--clips",
        type=Path,
        default=DEFAULT_CLIPS_DIR,
        help=f"directory holding the recorded clips (default: {DEFAULT_CLIPS_DIR})",
    )
    parser.add_argument(
        "--bench-dir",
        type=Path,
        default=DEFAULT_BENCH_DIR,
        help=f"where results and the report go (default: {DEFAULT_BENCH_DIR})",
    )
    parser.add_argument(
        "--language",
        default="sv",
        help='language code passed to Whisper, or "auto" to let it detect '
        'the language of each clip (default: sv)',
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="re-render the report from what is already measured, and measure nothing",
    )
    parser.add_argument(
        "--worker",
        default="",
        help=argparse.SUPPRESS,  # internal: measure one candidate in this process
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    args = _parse_args(argv)
    # Normalised once, here, so the value written into the results file and the
    # value compared against it are always the same string.  `--language AUTO`
    # and `--language auto` ask Whisper the identical question —
    # ``tersio.transcribe._whisper_language`` strips and lower-cases before
    # deciding — but :func:`clips_done` compares the stored setting verbatim, so
    # without this the second spelling counts as a different measurement and
    # re-runs the whole benchmark, model loads and all.
    # ``scripts.record_clips`` normalises in the same place for the same reason.
    args.language = args.language.strip().lower()
    results_path = args.bench_dir / RESULTS_NAME
    report_path = args.bench_dir / REPORT_NAME

    try:
        clips = load_clips(args.clips)
    except ClipError as exc:
        logger.error("%s", exc)
        return EXIT_FAILURE
    if not clips:
        logger.error(
            "no clips in %s — record some first: "
            ".venv/bin/python -m scripts.record_clips",
            args.clips,
        )
        return EXIT_FAILURE

    if args.worker:
        candidate = BY_KEY.get(args.worker)
        if candidate is None:
            logger.error("unknown candidate %r", args.worker)
            return EXIT_FAILURE
        return measure(candidate, clips, results_path, args.language)

    unknown = [name for name in args.candidates if name not in BY_KEY]
    if unknown:
        logger.error("unknown candidate(s) %s; known: %s", unknown, list(BY_KEY))
        return EXIT_FAILURE
    wanted = [BY_KEY[name] for name in args.candidates] or list(CANDIDATES)

    failed: list[str] = []
    if not args.report:
        try:
            records = read_results(results_path)
        except ValueError as exc:
            logger.error("%s", exc)
            return EXIT_FAILURE
        todo = candidates_to_run(records, wanted, clips, args.language)
        skipped = [c.key for c in wanted if c not in todo]
        if skipped:
            print(f"already measured, skipping: {', '.join(skipped)}")

        for candidate in todo:
            print(f"\n=== {candidate.key} — {candidate.why}")
            completed = subprocess.run(  # noqa: S603 — fixed argv, no shell
                [
                    sys.executable,
                    "-m",
                    "scripts.bench_models",
                    "--worker",
                    candidate.key,
                    "--clips",
                    str(args.clips),
                    "--bench-dir",
                    str(args.bench_dir),
                    "--language",
                    args.language,
                ],
                cwd=Path(__file__).resolve().parent.parent,
                check=False,
            )
            if completed.returncode != EXIT_OK:
                failed.append(candidate.key)
                logger.error(
                    "[%s] measurement failed (exit %d) — carrying on with the rest",
                    candidate.key,
                    completed.returncode,
                )

    try:
        records = read_results(results_path)
    except ValueError as exc:
        logger.error("%s", exc)
        return EXIT_FAILURE
    report = render_report(records, clips)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    print(f"\n{report}\n\nWritten to {report_path}")

    if failed:
        logger.error("these candidates produced no measurement: %s", ", ".join(failed))
        return EXIT_FAILURE
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
