"""Run cleanup variants over transcriptions that already exist, and score them.

Run it with::

    .venv/bin/python -m scripts.bench_cleanup --dry-run   # count the calls, make none
    .venv/bin/python -m scripts.bench_cleanup             # make them
    .venv/bin/python -m scripts.bench_cleanup --report    # re-render, measure nothing
    .venv/bin/python -m scripts.bench_cleanup --repeats 3 # until every cell has 3 draws

**No model is loaded and no clip is re-transcribed.**  The transcriptions are
already in ``bench/results.jsonl``, put there by :mod:`scripts.bench_models`.
This bench reads them, sends each through one or more cleanup **variants**
(:mod:`scripts.cleanup_variants`), and scores what comes back against the script
Nicklas read from — hearing errors by :mod:`scripts.wordscore`, and the three
kinds of damage a word count cannot see by :mod:`scripts.cleanup_changes`.
:mod:`scripts.bench_cleanup_report` renders it; what the report says, and what
this bench means by a good cleanup, is that module's and
``docs/cleanup-bench.md``'s to explain.  This one measures.

**It costs money, and that shapes four things.**

* Every run says how many API calls it is about to make, *before* it makes any,
  and ``--dry-run`` says the same thing and stops.  A bench that starts
  spending as its first act cannot be pointed at a new variants file safely.
* The resume is by **fingerprint**, not by name.  A variant whose prompt was
  edited by one word is a different variant and is measured again; a variant
  that was only renamed is not.  See
  :meth:`scripts.cleanup_variants.Variant.fingerprint`.
* A run asks for a number of **draws** (``--repeats N``, default 1), and pays
  only for the draws each variant and clip is still missing.  One cleanup per
  cell cannot tell a word invented by the prompt from run-to-run spread
  (GitHub issue #295); the report shows the spread once there is one.
* A cleanup that **failed** is recorded, not retried.  A guard that fired or a
  provider that refused is a result about that variant, and it was paid for
  either way — retrying it on the next run would pay twice for the same
  finding.  ``--retry-failures`` exists for the case where the failure was the
  network rather than the variant.

**A guard that fires is a finding, never something to switch off.**  The
variants go through :meth:`tersio.cleanup.Cleaner.clean_with_prompt`, which
applies :func:`tersio.cleanup._check_output_guards` exactly as a real dictation
does.  A candidate prompt that trips one would trip it for Nicklas too.

**The splits.**  Every clip carries ``tune`` or ``holdout`` beside it
(:mod:`scripts.cleanup_splits`), and the report scores the two columns
separately.  Nothing here writes a split — the bench must not be able to move a
case to the side that flatters it.  Every clip's sidecar is read on every run,
``--report`` included, because the report scores by today's split rather than
the one stored with each result (GitHub issue #292).

``bench/`` and ``clips/`` are gitignored.  Both hold Nicklas's own speech, and
so does everything this bench writes.
"""

from __future__ import annotations

import argparse
import dataclasses
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from scripts import benchfile, cleanup_changes, cleanup_splits, wordscore
from scripts.bench_cases import UnknownCandidate, picked_records, setting_for
from scripts.bench_cleanup_report import FIRST_DRAW, draw_of, render_report
from scripts.bench_models import DEFAULT_BENCH_DIR, RESULTS_NAME, read_results
from scripts.cleanup_variants import (
    VARIANTS_NAME,
    Variant,
    VariantError,
    guard_freedom,
    load_variants,
    system_prompt,
)
from scripts.clipstore import DEFAULT_CLIPS_DIR, Clip, ClipError, load_clips
from tersio import cleanup
from tersio.config import Config

logger = logging.getLogger("tersio")

EXIT_OK = 0
EXIT_FAILURE = 1

#: Where this bench's own measurements go.  Beside the model bench's, in the
#: gitignored ``bench/``, and a separate file: the two hold different records
#: and a resumed cleanup run must not have to read past every transcription.
CLEANUP_RESULTS_NAME = "cleanup-results.jsonl"

#: Where the rendered comparison goes.
CLEANUP_REPORT_NAME = "cleanup-report.md"

#: What makes a line of the cleanup results file a measurement.  The clip and
#: the fingerprint are what the resume matches on, so a record missing either
#: cannot be resumed from and is a corrupt file rather than an old one.
_REQUIRED_KEYS = ("kind", "variant", "fingerprint", "clip")


# ----------------------------------------------------------------------
# What gets cleaned
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    """One transcription a variant is asked to clean, and its yardsticks.

    Attributes
    ----------
    clip_id:
        Which clip this transcription is of.
    raw:
        What the transcribing candidate heard — the only text the cleanup is
        given, and the yardstick for what may be dropped or invented.
    said:
        The script Nicklas read, or ``None`` if the clip has none.  Word errors
        cannot be scored without it, and a word the cleanup put back is only
        knowably a repair rather than an invention if the script says so.
    language:
        What the transcribing candidate reported.  It picks the cleanup prompt,
        so a case whose language has no prompt is refused by the cleanup rather
        than cleaned by somebody else's.
    split:
        ``tune``, ``holdout``, or ``None`` for a clip with no split recorded.
    draw:
        Which measurement of this variant on this clip the cleanup will be,
        counted from 1 (GitHub issue #295).  Carried on the case rather than
        beside it, so :func:`calls_to_make` still hands out ``(variant, case)``
        pairs and every reader of them is unchanged.
    """

    clip_id: str
    raw: str
    said: str | None
    language: str | None
    split: str | None
    draw: int = FIRST_DRAW


def cases_for(variant: Variant, records: list[dict], clips: list[Clip], clips_dir: Path) -> list[Case]:
    """The transcriptions *variant* consumes, in clip order.

    A variant names one transcribing candidate, and this is where that choice
    takes effect: it is fed that candidate's output and no other.  That is what
    makes "does a repair prompt still help once the model hears well" a
    question this bench can answer — run the same cleanup variant over a weak
    candidate's transcriptions and a strong one's, and compare.

    **Which of a candidate's records becomes the case is decided by
    :mod:`scripts.bench_cases`** (GitHub issue #303): the transcription Tersio
    would really produce for that candidate — a detecting model's ``auto`` run, a
    Swedish fine-tune's ``sv`` run — and the newest of that setting.  A clip with
    no record of it is no case here; :func:`skipped_clips` counts those, so the
    run can say how many it left out.
    """
    newest = picked_records(records, variant.candidate)
    cases: list[Case] = []
    for clip in clips:
        record = newest.get(clip.clip_id)
        if record is None or not (record.get("text") or "").strip():
            continue
        cases.append(
            Case(
                clip_id=clip.clip_id,
                raw=record["text"],
                said=clip.said,
                language=record.get("language") or clip.language,
                split=cleanup_splits.clip_split(clip.clip_id, clips_dir),
            )
        )
    return cases


def skipped_clips(
    variant: Variant, records: list[dict], clips: list[Clip], language: str | None = None
) -> list[str]:
    """The clips *variant* has no case for because its candidate has no record of the right setting.

    A clip whose own recorded language is known and is not *language* is not
    counted: it was never going to be in that run, and counting it would bury
    the clips that matter under every clip of the other language.  A clip with
    no recorded language is counted — it might have been in the run.  A clip
    whose record of the right setting heard nothing is not skipped: it was
    transcribed, there was just nothing to clean.
    """
    picked = picked_records(records, variant.candidate)
    return [
        clip.clip_id
        for clip in clips
        if clip.clip_id not in picked
        and (language is None or clip.language is None or in_language(clip.language, language))
    ]


def done(results: list[dict]) -> set[tuple[str, str, int]]:
    """The ``(fingerprint, clip, draw)`` triples already measured — successes and failures alike.

    A failure counts as done because it was paid for: the call was made and the
    guard fired, or the provider refused after taking the request.  Counting it
    as unfinished would make every resumed run re-pay for the same finding, and
    a variant that fails everywhere would be billed once per resume for ever.
    The rule holds per draw: a failed second draw is that draw's result.

    A record with no draw is draw 1 (:func:`scripts.bench_cleanup_report.draw_of`).
    """
    return {(r["fingerprint"], r["clip"], draw_of(r)) for r in results if r.get("kind") == "cleanup"}


def failed(results: list[dict]) -> set[tuple[str, str, int]]:
    """The ``(fingerprint, clip, draw)`` triples whose measurement ended in an error."""
    return {
        (r["fingerprint"], r["clip"], draw_of(r))
        for r in results
        if r.get("kind") == "cleanup" and r.get("error")
    }


def in_language(heard: str | None, language: str) -> bool:
    """Whether a clip heard as *heard* belongs to a run for *language*.

    A clip with no language belongs to none: *unknown is not English*, the
    asymmetry the cleanup itself runs on (:func:`tersio.cleanup.build_system_prompt`).
    """
    return heard is not None and heard.strip().lower() == language.strip().lower()


def wanted_cases(
    variant: Variant,
    records: list[dict],
    clips: list[Clip],
    clips_dir: Path,
    language: str | None = None,
) -> list[Case]:
    """*variant*'s cases that belong to a run for *language* — every one when none is given.

    The count of these is what tells "there is nothing to measure" from
    "everything is already measured" (:func:`refusals`), so it and
    :func:`calls_to_make` read the same list.
    """
    return [
        case
        for case in cases_for(variant, records, clips, clips_dir)
        if language is None or in_language(case.language, language)
    ]


def _empty_variants(
    variants: list[Variant],
    records: list[dict],
    clips: list[Clip],
    clips_dir: Path,
    language: str | None,
) -> tuple[list[Variant], list[Variant]]:
    """The variants with no case, split by why: ``(emptied by --language, no transcription)``.

    **The one place that tells the two apart** (GitHub issue #307), so
    :func:`refusals`, :func:`language_skips`, ``--dry-run`` and the real run
    cannot disagree.  A variant is *emptied by the language filter* when its
    candidate has cases and ``--language`` removed every one of them — a ``kb-*``
    candidate is fed its ``sv`` run, so under ``--language en`` it always is.  A
    variant with no case even before the filter has no record of the setting it
    needs: that is the failure #303 decided to refuse.
    """
    emptied: list[Variant] = []
    missing: list[Variant] = []
    for variant in variants:
        if wanted_cases(variant, records, clips, clips_dir, language):
            continue
        if language is not None and cases_for(variant, records, clips, clips_dir):
            emptied.append(variant)
        else:
            missing.append(variant)
    return emptied, missing


def _no_case_sentence(variant: Variant, language: str | None) -> str:
    setting = setting_for(variant.candidate)
    asked = f", --language {language}" if language is not None else ""
    return (
        f"variant {variant.name!r} has no case to measure: candidate "
        f"{variant.candidate!r}, looked for language_setting {setting!r}{asked}"
    )


def refusals(
    variants: list[Variant],
    records: list[dict],
    clips: list[Clip],
    clips_dir: Path,
    language: str | None = None,
) -> list[str]:
    """One sentence per variant the run refuses over, empty when the run may go on.

    **Not the same as having nothing left to pay for.**  A variant whose cases
    all exist and are all measured is finished, and the announcement says so; a
    variant with no case at all measured nothing and would read as finished in
    the same words (GitHub issue #303).  Each sentence names the variant, its
    candidate, the language asked for and the setting looked for.

    The run refuses over a variant whose candidate has no record of the setting
    it needs, and, when *no* variant has a case, over every variant.  A variant
    that only ``--language`` emptied is not a refusal while another variant has
    cases: it is skipped and named (:func:`language_skips`, issue #307).
    """
    emptied, missing = _empty_variants(variants, records, clips, clips_dir, language)
    if len(emptied) + len(missing) < len(variants):
        refused = missing
    else:
        refused = [v for v in variants if v in emptied or v in missing]
    return [_no_case_sentence(variant, language) for variant in refused]


def language_skips(
    variants: list[Variant],
    records: list[dict],
    clips: list[Clip],
    clips_dir: Path,
    language: str | None = None,
) -> dict[str, str]:
    """Per variant name, the sentence saying ``--language`` left it out of the run (issue #307).

    Empty unless the run goes on (:func:`refusals` is empty) — a refused run
    announces nothing.  The sentence names the language and the setting looked
    for, beside the variant line :func:`_announce` already prints.
    """
    if refusals(variants, records, clips, clips_dir, language):
        return {}
    emptied, _missing = _empty_variants(variants, records, clips, clips_dir, language)
    return {
        variant.name: (
            f"skipped for --language {language}: no case in that language "
            f"(candidate {variant.candidate!r}, looked for language_setting "
            f"{setting_for(variant.candidate)!r})"
        )
        for variant in emptied
    }


def calls_to_make(
    variants: list[Variant],
    records: list[dict],
    clips: list[Clip],
    clips_dir: Path,
    already: set[tuple[str, str, int]],
    repeats: int = 1,
    language: str | None = None,
) -> list[tuple[Variant, Case]]:
    """Every cleanup this run would pay for, in the order it would make them.

    This is what ``--dry-run`` counts and what the real run iterates, from the
    same function — so the number announced before a run is the number of calls
    the run then makes, rather than two counts that can disagree.

    *repeats* is how many draws each variant and clip should have when the run
    is over (GitHub issue #295).  Only the missing ones are paid for: asking for
    5 after a run of 3 makes 2 more per cell, asking for 3 after 5 makes none.
    **The draw is not part of the fingerprint**, which still answers "is this
    the same prompt?" — a repeat that changed it would hide every draw but the
    newest from the report.

    *language*, when given, keeps only the clips heard in it (GitHub issue
    #297, which measures the English dial sentences on the English clips and
    has no reason to pay for the Swedish ones).
    """
    todo: list[tuple[Variant, Case]] = []
    for variant in variants:
        for case in wanted_cases(variant, records, clips, clips_dir, language):
            for draw in range(FIRST_DRAW, FIRST_DRAW + repeats):
                if (variant.fingerprint(), case.clip_id, draw) not in already:
                    todo.append((variant, dataclasses.replace(case, draw=draw)))
    return todo


# ----------------------------------------------------------------------
# Making one measurement
# ----------------------------------------------------------------------


def build_cleaner(model: str, cfg: Config) -> cleanup.Cleaner:
    """A :class:`tersio.cleanup.Cleaner` for *model*, on the configured provider.

    A seam as much as a constructor: every test replaces this function, which
    is how nothing in ``tests/`` reaches the network.  It is the only place in
    the bench that touches a credential, and it builds through
    :func:`tersio.cleanup.build_cleaner` -- the daemon's own road -- so an
    own-server config benches against its address.  The credential comes from
    the environment or the secret store the way it does for the daemon,
    never a file in the repo (``CLAUDE.md`` § The API key).
    """
    return cleanup.build_cleaner(dataclasses.replace(cfg, cleanup_model=model))


def measure_one(variant: Variant, case: Case, cleaner: cleanup.Cleaner) -> dict:
    """Clean one case with one variant and return the record to append.

    A failure is a record with an ``error`` and no ``cleaned`` text, not an
    exception: it is a result about the variant, and the report counts the
    failures per variant beside the scores.  A variant that only scores well
    because half its cases never came back is the shape that would otherwise
    read as a win.
    """
    record = {
        "kind": "cleanup",
        "variant": variant.name,
        "fingerprint": variant.fingerprint(),
        "candidate": variant.candidate,
        "clip": case.clip_id,
        "draw": case.draw,
        "split": case.split,
        "language": case.language,
        "profile": variant.profile.name,
        "prompt": variant.prompt_name,
        "word_list": variant.word_list_name,
        "model": variant.model,
        "raw": case.raw,
    }
    started = time.perf_counter()
    try:
        cleaned = cleaner.clean_with_prompt(
            case.raw,
            system_prompt(variant, case.language),
            language=case.language,
            guard_freedom=guard_freedom(variant),
        )
    except cleanup.CleanerError as exc:
        return record | {
            "seconds": round(time.perf_counter() - started, 3),
            "cleaned": None,
            "error": str(exc),
        }
    return record | {
        "seconds": round(time.perf_counter() - started, 3),
        "cleaned": cleaned,
        "error": None,
    }


def score_record(record: dict, said: str | None) -> dict:
    """The four numbers a record earns, added to it for the report to read.

    Scored here rather than in the report so the numbers are written down beside
    the text they came from: a later change to a scorer then shows up as a
    difference against a stored figure instead of silently restating history.
    The report scores as well, from the same functions, for records written
    before a scorer existed.
    """
    cleaned = record.get("cleaned")
    if cleaned is None:
        return {}
    hearing = wordscore.score(said, cleaned)
    changed = cleanup_changes.changes(record.get("raw", ""), cleaned, said)
    return {
        "word_errors": hearing.errors,
        "reference_words": hearing.reference_words,
        "quantities_changed": changed.quantities_changed,
        "quantities_lost": changed.quantities_lost,
        "quantities_gained": changed.quantities_gained,
        "invented": changed.invented,
        "dropped": changed.dropped,
        "dropped_clauses": changed.dropped_clauses,
    }


# ----------------------------------------------------------------------
# Command line
# ----------------------------------------------------------------------


def _draw_count(text: str) -> int:
    """``--repeats``'s value: a whole number of draws, one or more."""
    try:
        count = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number") from None
    if count < 1:
        raise argparse.ArgumentTypeError(f"{count} draws measures nothing; ask for 1 or more")
    return count


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scripts.bench_cleanup",
        description="Run cleanup variants over already-recorded transcriptions.",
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
        "--variants",
        type=Path,
        default=None,
        help=f"the variants file (default: <bench-dir>/{VARIANTS_NAME})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="say how many API calls a real run would make, and make none",
    )
    parser.add_argument(
        "--retry-failures",
        action="store_true",
        help="measure again the cases that ended in an error — for a failure that "
        "was the network rather than the variant. It pays for them a second time.",
    )
    parser.add_argument(
        "--repeats",
        type=_draw_count,
        default=1,
        metavar="N",
        help="measure each variant on each clip until it has N draws (default: 1). "
        "Only the missing draws are paid for; the report shows the spread across them.",
    )
    parser.add_argument(
        "--language",
        default=None,
        metavar="CODE",
        help="measure and report only the clips heard in this language, e.g. en "
        "(default: every clip). A record with no language belongs to none.",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="re-render the report from what is already measured, and measure nothing",
    )
    return parser.parse_args(argv)


def _announce(
    todo: list[tuple[Variant, Case]],
    variants: list[Variant],
    repeats: int,
    skipped: dict[str, int] | None = None,
    settings: dict[str, str] | None = None,
    language_skipped: dict[str, str] | None = None,
) -> None:
    """Say what the run is about to cost, per variant and in total.

    Before the first call, always — not only under ``--dry-run``.  The number
    is calls, not money: what a call costs depends on the model and the length
    of the dictation, and a figure in kronor invented here would be the kind of
    unmeasured reassurance this repo does not print.

    *skipped* is, per variant name, how many clips it has no case for because its
    candidate has no record of the setting it needs (GitHub issue #303); a
    variant that skipped none says nothing about it.  ``nothing left to measure``
    means every case exists and is measured — a variant with no case at all never
    gets this far (:func:`refusals`).  *language_skipped* is, per variant name,
    the sentence for a variant ``--language`` emptied while others have cases
    (:func:`language_skips`, issue #307): it is printed instead of
    ``nothing left to measure``, which a skipped variant has not earned.
    """
    per_variant: dict[str, int] = {}
    for variant, _case in todo:
        per_variant[variant.name] = per_variant.get(variant.name, 0) + 1
    print(f"{len(todo)} API call(s) across {len(variants)} variant(s):")
    if repeats > 1:
        print(f"  (until each variant has {repeats} draws on each clip)")
    for variant in variants:
        count = per_variant.get(variant.name, 0)
        if variant.name in (language_skipped or {}):
            print(f"  - {variant.name} [{variant.fingerprint()}] — {language_skipped[variant.name]}")
            continue
        state = f"{count} call(s)" if count else "nothing left to measure"
        left_out = (skipped or {}).get(variant.name, 0)
        if left_out:
            setting = (settings or {}).get(variant.name, "the right")
            state += (
                f"; {left_out} clip(s) skipped (no {setting!r} transcription "
                f"from {variant.candidate})"
            )
        print(f"  - {variant.name} [{variant.fingerprint()}] — {state}")


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    args = _parse_args(argv)
    results_path = args.bench_dir / CLEANUP_RESULTS_NAME
    report_path = args.bench_dir / CLEANUP_REPORT_NAME
    variants_path = args.variants or (args.bench_dir / VARIANTS_NAME)

    try:
        clips = load_clips(args.clips)
    except ClipError as exc:
        logger.error("%s", exc)
        return EXIT_FAILURE

    cfg = Config.load()
    try:
        variants = load_variants(variants_path, model=cfg.cleanup_model)
    except VariantError as exc:
        logger.error("%s", exc)
        return EXIT_FAILURE

    try:
        transcriptions = read_results(args.bench_dir / RESULTS_NAME)
        results = benchfile.read_records(results_path, _REQUIRED_KEYS)
    except ValueError as exc:
        logger.error("%s", exc)
        return EXIT_FAILURE

    if not transcriptions:
        logger.error(
            "no transcriptions in %s — run the model bench first: "
            ".venv/bin/python -m scripts.bench_models",
            args.bench_dir / RESULTS_NAME,
        )
        return EXIT_FAILURE

    by_id = {clip.clip_id: clip for clip in clips}
    try:
        # A mistyped `.split` sidecar. The message names the file and the two
        # words it accepts, and it is only worth writing that carefully if the
        # person reading it gets the message rather than a stack trace (GitHub
        # issue #87). Read for every clip on both paths, because the report
        # scores by today's sidecars (#292): the last thing that can refuse
        # the run before it starts spending, and before `--report` renders.
        splits = {clip_id: cleanup_splits.clip_split(clip_id, args.clips) for clip_id in by_id}
        if not args.report:
            already = done(results) - (failed(results) if args.retry_failures else set())
            empty = refusals(variants, transcriptions, clips, args.clips, args.language)
            language_skipped = language_skips(
                variants, transcriptions, clips, args.clips, args.language
            )
            todo = calls_to_make(
                variants,
                transcriptions,
                clips,
                args.clips,
                already,
                repeats=args.repeats,
                language=args.language,
            )
            skipped = {
                variant.name: len(skipped_clips(variant, transcriptions, clips, args.language))
                for variant in variants
            }
            settings = {variant.name: setting_for(variant.candidate) for variant in variants}
    except (cleanup_splits.SplitError, UnknownCandidate) as exc:
        logger.error("%s", exc)
        return EXIT_FAILURE

    if not args.report:
        # Before the announcement and before any call, `--dry-run` included: a
        # variant with no case at all would otherwise print the words a finished
        # job prints, and the run would exit 0 having measured nothing (#303).
        if empty:
            for sentence in empty:
                logger.error("%s", sentence)
            return EXIT_FAILURE
        _announce(todo, variants, args.repeats, skipped, settings, language_skipped)
        if args.dry_run:
            print("--dry-run: nothing was sent.")
            return EXIT_OK

        cleaners: dict[str, cleanup.Cleaner] = {}
        for variant, case in todo:
            try:
                if variant.model not in cleaners:
                    cleaners[variant.model] = build_cleaner(variant.model, cfg)
            except cleanup.CredentialError as exc:
                logger.error("%s — %s", exc, exc.remedy)
                return EXIT_FAILURE
            record = measure_one(variant, case, cleaners[variant.model])
            record |= score_record(record, by_id[case.clip_id].said)
            benchfile.append_record(results_path, record)
            outcome = record.get("error") or f"{record.get('word_errors', '—')} word error(s)"
            drawn = f" (draw {case.draw})" if case.draw > FIRST_DRAW else ""
            print(f"[{variant.name}] {case.clip_id}{drawn}: {outcome}", flush=True)
        results = benchfile.read_records(results_path, _REQUIRED_KEYS)

    if args.language is not None:
        # The report reads every record in the file, so a run for one language
        # narrows them here or its table would mix in the other's clips.
        results = [
            record
            for record in results
            if record.get("kind") != "cleanup" or in_language(record.get("language"), args.language)
        ]
    report = render_report(results, clips, variants, splits, transcriptions=transcriptions)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    print(f"\nWritten to {report_path}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
