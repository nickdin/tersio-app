"""Draw every revision case three times and count what came back.

Run it with::

    .venv/bin/python -m scripts.bench_revision --dry-run       # count the calls, make none
    .venv/bin/python -m scripts.bench_revision                 # a tuning run: open cases only
    .venv/bin/python -m scripts.bench_revision --with-holdout  # a candidate put to Nicklas

**It costs money and needs the key and the network**, so it is never part of
``tests/``.  What a good revision is and how it is counted is
``docs/revision-bench.md``; the cases are in ``revision-cases/``.

The engine is the running program's own revision call,
:meth:`tersio.cleanup.Cleaner.revise`, on the default model through Anthropic,
whatever the config says about the road.  Only the time limit is read from
the config: ``cleanup_timeout``, which a revision's own wait
(:func:`tersio.revision_prompt.revision_timeout`) is built from.  Every draw is sent fresh:
nothing is resumed or cached.

**A tuning run never opens** ``revision-cases/holdout/``.  A run
``--with-holdout`` writes two files: the main report, holding the held-back
cases' counts only, and the held-back report, which the session tuning the
prompt does not open.  Nothing about a held-back case reaches the terminal or
the main report but numbers.

**A draw that got no answer is missing, not clean**, and the bar is never
reported as met while one is.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import logging
import re
import sys
import time
import traceback
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from scripts import benchfile
from scripts.bench_revision_report import (
    BAR_NOT_MET,
    Draw,
    HeldBackRuns,
    bar_verdict,
    render_holdout_report,
    render_report,
)
from scripts.revision_cases import HOLDOUT, TUNE, Case, CaseError, load_cases
from tersio import cleanup
from tersio.config import Config
from tersio.revision_prompt import REVISION_PROMPT, build_revision_user_prompt, revision_timeout

logger = logging.getLogger("tersio")

EXIT_OK = 0
#: The run could not be made, a draw is missing, or the bar is not met.
EXIT_FAILURE = 1

DRAWS = 3

_REPO = Path(__file__).resolve().parent.parent
DEFAULT_CASES_DIR = _REPO / "revision-cases"
DEFAULT_BENCH_DIR = _REPO / "bench"

REPORT_NAME = "revision-report.md"
HOLDOUT_REPORT_NAME = "revision-holdout-report.md"
#: One line per run that read the held-back cases.
HOLDOUT_RUNS_NAME = "revision-holdout-runs.jsonl"


def build_engine(cfg: Config) -> cleanup.Cleaner:
    """The Cleaner the bench revises with: Anthropic and the default model.

    The seam every test replaces, and the only place the bench touches a
    credential.
    """
    return cleanup.build_cleaner(
        dataclasses.replace(
            cfg,
            cleanup_provider=cleanup.PROVIDER_ANTHROPIC,
            cleanup_model=Config().cleanup_model,
        )
    )


def keep_raw_replies(engine: cleanup.Cleaner) -> Callable[[], str | None]:
    """Have *engine* remember what the provider answered; returns the taker.

    :meth:`~tersio.cleanup.Cleaner.revise` hands back a broken reply as its
    reason alone, and a broken reply is half of the bar: whoever reads the
    report needs its words.  The taker gives the last reply and forgets it.
    """
    held: list[str] = []
    send = getattr(engine, "_send", None)
    if send is not None:

        def remembering(*args: object, **kwargs: object) -> str:
            reply = send(*args, **kwargs)
            held.append(reply)
            return reply

        engine._send = remembering

    def take() -> str | None:
        reply = held[-1] if held else None
        held.clear()
        return reply

    return take


def prompt_fingerprint(model: str) -> str:
    """What makes a candidate prompt that candidate: its words and its model."""
    # The framing carries a code made fresh per request, in its markers and
    # wherever else it names it; take it out everywhere.
    framing = build_revision_user_prompt("", "")
    code = re.search(r"<<<TEXT ([0-9a-f]+)>>>", framing).group(1)
    framing = framing.replace(code, "")
    return hashlib.sha256(f"{model}\0{REVISION_PROMPT}\0{framing}".encode()).hexdigest()


def note_holdout_run(path: Path, fingerprint: str) -> HeldBackRuns:
    """Record that this prompt is about to see the held-back cases.

    Written before the first call, so an interrupted run still counts: the
    number says how unseen those cases still are, and errs on the low side of
    unseen.
    """
    earlier = [r["fingerprint"] for r in benchfile.read_records(path, ("fingerprint",))]
    benchfile.append_record(
        path,
        {"fingerprint": fingerprint, "at": datetime.now().isoformat(timespec="seconds")},
    )
    return HeldBackRuns(
        other_prompts=len(set(earlier) - {fingerprint}),
        same_prompt=earlier.count(fingerprint),
    )


def draw_case(
    case: Case, engine: cleanup.Cleaner, take_raw: Callable[[], str | None], number: int
) -> Draw:
    """One fresh draw of *case*, timed; an engine failure is a missing draw."""
    reply, error = None, None
    started = time.monotonic()
    try:
        reply = engine.revise(case.text, case.instruction)
    except cleanup.CleanerError as exc:
        error = str(exc)
    seconds = time.monotonic() - started
    return Draw(case, number, reply, error, seconds, take_raw())


def _note_unreadable_holdout(path: Path, exc: Exception) -> None:
    """Say only that a held-back case could not be read; the rest goes to *path*.

    Added to the end, so a report from an earlier run is not lost.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    when = datetime.now().isoformat(timespec="minutes")
    detail = "".join(traceback.format_exception(exc))
    with path.open("a", encoding="utf-8") as report:
        report.write(f"\n## {when}: a held-back case could not be read\n\n{detail}")
    logger.error("a held-back case could not be read — the details are in %s", path)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="bench_revision", description=__doc__.split("\n")[0])
    parser.add_argument(
        "--with-holdout",
        action="store_true",
        help="also run the held-back cases: only for a candidate prompt put to Nicklas",
    )
    parser.add_argument("--dry-run", action="store_true", help="count the calls and make none")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_DIR)
    parser.add_argument("--bench-dir", type=Path, default=DEFAULT_BENCH_DIR)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    args = _parse_args(argv)
    splits = (TUNE, HOLDOUT) if args.with_holdout else (TUNE,)
    cases: list[Case] = []
    for split in splits:
        try:
            found = load_cases(args.cases, split)
        except CaseError as exc:
            # The message and the traceback of a held-back file name the case.
            if split == HOLDOUT:
                _note_unreadable_holdout(args.bench_dir / HOLDOUT_REPORT_NAME, exc)
            else:
                logger.error("%s", exc)
            return EXIT_FAILURE
        if not found:
            logger.error("no cases in %s — nothing was measured", args.cases / split)
            return EXIT_FAILURE
        cases += found

    per_split = ", ".join(f"{sum(c.split == s for c in cases)} {s}" for s in splits)
    print(f"{len(cases)} cases ({per_split}) × {DRAWS} draws = {len(cases) * DRAWS} API calls")
    if args.dry_run:
        print("--dry-run: nothing was sent.")
        return EXIT_OK

    cfg = Config.load()
    try:
        engine = build_engine(cfg)
    except cleanup.CredentialError as exc:
        logger.error("%s — %s", exc, exc.remedy)
        return EXIT_FAILURE
    take_raw = keep_raw_replies(engine)
    model = Config().cleanup_model

    runs = None
    if args.with_holdout:
        try:
            runs = note_holdout_run(args.bench_dir / HOLDOUT_RUNS_NAME, prompt_fingerprint(model))
        except ValueError as exc:
            logger.error("%s", exc)
            return EXIT_FAILURE

    draws: list[Draw] = []
    for index, case in enumerate(cases, 1):
        for number in range(1, DRAWS + 1):
            draw = draw_case(case, engine, take_raw, number)
            draws.append(draw)
            # A held-back case's name says what it tests, so it is not shown.
            name = case.case_id if case.split == TUNE else "held back"
            outcome = "no answer" if draw.missing else f"{draw.seconds:.1f} s"
            print(f"[{index}/{len(cases)}] {name}, draw {number}: {outcome}", flush=True)

    args.bench_dir.mkdir(parents=True, exist_ok=True)
    when = datetime.now().isoformat(timespec="minutes")
    report_path = args.bench_dir / REPORT_NAME
    report_path.write_text(
        render_report(draws, runs, model=model, timeout=revision_timeout(cfg.cleanup_timeout), when=when),
        encoding="utf-8",
    )
    print(f"\nWritten to {report_path}")
    if args.with_holdout:
        holdout_path = args.bench_dir / HOLDOUT_REPORT_NAME
        holdout_path.write_text(
            render_holdout_report(draws, model=model, timeout=revision_timeout(cfg.cleanup_timeout), when=when),
            encoding="utf-8",
        )
        print(f"Held back, for Nicklas alone: {holdout_path}")

    verdict, why = bar_verdict(draws)
    print(f"The hard bar: {verdict} — {why}")
    failed = verdict == BAR_NOT_MET or any(d.missing for d in draws)
    return EXIT_FAILURE if failed else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
