"""Turn dictations judged wrong into candidate cleanup-corpus entries, for review.

Run it with::

    .venv/bin/python -m scripts.propose_cases ~/.local/state/tersio/empirics.jsonl
    .venv/bin/python -m scripts.propose_cases RECORD --out bench/candidates.py

GitHub issue #26's last open box: real failures are supposed to become new
cases without anybody remembering to type them in.  Every dictation now ends in
a judgment (:mod:`tersio.verdict`); this reads a record file and, for each one
judged ``edited`` or ``wrong``, prints an entry shaped like the ones in
``tests/cleanup_corpus.py`` for a person to look at.

**It proposes and never decides.**

* It writes to standard output, or to a file **under ``bench/``** (gitignored,
  because it holds model transcriptions of Nicklas's own voice).  Any other ``--out`` is
  refused before anything is opened, so a candidate can never land in
  ``tests/`` by a slip of the path.
* It never commits, and it sends nothing anywhere.  It reads a file and prints.
* **A candidate carries no** ``split``.  Which side of the tune/holdout line a
  case sits on is a person's commit (``docs/cleanup-bench.md`` § The splits);
  a script that chose would be the bench moving its own standard.

**What a candidate holds.**  ``raw`` is what Whisper heard, ``cleaned`` is what
the cleanup returned, and ``expected`` is the sentence the user meant.  An
``edited`` dictation carries that sentence in the record, so ``expected`` is
filled — as a *candidate* for the right answer, not the right answer: an edit
is either a mishearing or a change of mind, and only the first is something the
cleanup could have got right (``tersio/verdict.py``).  A ``wrong`` dictation
carries none, because the user only said *not this*; its ``expected`` is
``None`` and its note says the reviewer has to write it.  ``expected`` is not a
key the corpus reads today: it is what a reviewer turns into ``checks`` and
``must_keep``/``forbidden``, and deleting it before committing is part of that.

**Only dictations the cleanup ran on are proposed.**  This is a corpus of
cleanup cases.  A dictation delivered raw, or whose cleanup failed, has no
cleaned text; judging it wrong says Whisper misheard, which the cleanup could
not have fixed.  They are counted and left out, with the count on stderr.

**The reading is** :func:`tersio.mirror.read_record`, the same reader the mirror
page uses, so a judgment that page counts as ``edited`` is one this proposes.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Sequence

from tersio import emplog, mirror

#: The judgments that become candidates.  ``copied`` was right, ``unjudged`` and
#: ``never_shown`` carry no opinion.
PROPOSED = (emplog.VERDICT_EDITED, emplog.VERDICT_WRONG)

_CATEGORY = {
    emplog.VERDICT_EDITED: "Candidate · edited by the user",
    emplog.VERDICT_WRONG: "Candidate · thumbs-down",
}

#: Where ``--out`` may write.  Gitignored; ``tests/`` is never a destination.
BENCH_DIR = Path(__file__).resolve().parent.parent / "bench"


class ProposalError(RuntimeError):
    """The command cannot run; the message says why."""


def candidates(record: mirror.Record) -> tuple[list[dict], int]:
    """Candidate entries for *record*, in file order, and how many were left out.

    A dictation is left out when it was judged ``edited`` or ``wrong`` but the
    cleanup did not run on it (no raw or no cleaned text in the record).  A
    translated dictation (``target_language`` set) is skipped without being
    counted: it is not a Swedish cleanup case.
    """
    entries: list[dict] = []
    left_out = 0
    for dictation in record.dictations:
        if dictation.verdict not in PROPOSED:
            continue
        # A translation has a Swedish raw text and an English cleaned one; the
        # corpus is the Swedish cleanup's bench standard (#298, ADR-0011), so a
        # translated dictation is never a candidate. Not counted as left out:
        # nothing was missing from it.
        if dictation.target_language is not None:
            continue
        if not dictation.raw_text or dictation.cleaned_text is None:
            left_out += 1
            continue
        entries.append(_entry(dictation))
    return entries, left_out


def _entry(dictation: mirror.Dictation) -> dict:
    edited = dictation.verdict == emplog.VERDICT_EDITED
    expected = dictation.edited_text if edited else None
    if expected is not None:
        note = (
            f"Proposed from the dictation at {dictation.stamp} (heard as "
            f"{dictation.language}): the user edited the cleaned text. `expected` is "
            f"their sentence, a candidate for the right answer; it may be a change of "
            f"mind rather than a mishearing."
        )
    else:
        why = "the user gave a thumbs-down" if not edited else "the edit was not recorded"
        note = (
            f"Proposed from the dictation at {dictation.stamp} (heard as "
            f"{dictation.language}): {why}, so there is no expected text. "
            f"The reviewer writes `expected` before this becomes a case."
        )
    return {
        "id": "cand-" + re.sub(r"[^0-9A-Za-z]+", "", dictation.stamp),
        "category": _CATEGORY[dictation.verdict],
        "raw": dictation.raw_text,
        "cleaned": dictation.cleaned_text,
        "expected": expected,
        "checks": [],
        "note": note,
    }


def render(entries: Sequence[dict]) -> str:
    """The entries as Python source, indented the way ``tests/cleanup_corpus.py`` is.

    Strings go through ``json.dumps`` with ``ensure_ascii=False``: a JSON string
    is a valid Python string literal, and å/ä/ö stay readable.
    """
    lines = ["CANDIDATES: list[dict] = ["]
    for entry in entries:
        lines.append("    {")
        for key, value in entry.items():
            lines.append(f"        {json.dumps(key)}: {_literal(value)},")
        lines.append("    },")
    lines.append("]")
    return "\n".join(lines) + "\n"


def _literal(value: object) -> str:
    if value is None:
        return "None"
    return json.dumps(value, ensure_ascii=False)


def check_destination(out: Path, bench_dir: Path) -> Path:
    """*out* resolved, or a :class:`ProposalError` when it is not under *bench_dir*."""
    resolved = out.resolve()
    root = bench_dir.resolve()
    if root not in resolved.parents:
        raise ProposalError(
            f"{out} is outside {root} (or is bench/ itself, not a file in it). Candidates are written to standard output or "
            f"to a file under bench/ (gitignored), never into tests/ or anywhere a commit would find them."
        )
    return resolved


def main(argv: Sequence[str] | None = None, bench_dir: Path = BENCH_DIR) -> int:
    parser = argparse.ArgumentParser(
        prog="propose_cases",
        description=(
            "Print candidate cleanup-corpus entries from the dictations judged edited or "
            "wrong. Reads the record; commits and sends nothing."
        ),
    )
    parser.add_argument("record", type=Path, help="The empirics.jsonl file to read.")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Write to this file, which must sit under bench/, instead of standard output.",
    )
    args = parser.parse_args(argv)

    try:
        destination = check_destination(args.out, bench_dir) if args.out else None
        if not args.record.is_file():
            raise ProposalError(f"No record at {args.record} — nothing to propose from.")
        record = mirror.read_record(args.record)
        if record.unreadable:
            raise ProposalError(record.unreadable)
    except ProposalError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    for problem in record.problems:
        print(problem.replace("this page", "this command"), file=sys.stderr)
    entries, left_out = candidates(record)
    text = render(entries)
    if destination is None:
        sys.stdout.write(text)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
        print(f"{len(entries)} candidate(s) written to {destination}", file=sys.stderr)
    if left_out:
        print(
            f"{left_out} judged dictation(s) left out: the cleanup did not run on them.",
            file=sys.stderr,
        )
    if not entries and not left_out:
        print("No dictation was judged edited or wrong: nothing to propose.", file=sys.stderr)
    return 0


if __name__ == "__main__":  # pragma: no cover — exercised by running the script
    raise SystemExit(main())
