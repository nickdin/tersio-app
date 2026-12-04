"""Measure what telling Whisper the words to expect is worth — GitHub issue #1.

Run it with::

    .venv/bin/python -m scripts.bench_vocab --clips /path/to/clips --out bench-vocab

Every Swedish clip in *--clips* is transcribed four times by each model: with
no word list, with the list given as Whisper's ``initial_prompt``, with the same
list given as faster-whisper's ``hotwords``, and with a **decoy** list of names
that appear in none of the clips.  Each transcription is scored against the
clip's own script by :mod:`scripts.wordscore`, and the run prints the per-clip
and total word errors that issue #1 asks to have recorded.

The decoy is what makes this a measurement rather than a number — see
:data:`CONTROL_VOCABULARY`.  What it found on 2026-08-27 is written up beside
the seam it uses, in ``tersio/transcribe.py``, and the counts are on issue #1.

**Run it more than once.**  The unprompted column came back identical in all
three runs of 2026-08-27; every prompted column moved by up to three errors
between them.  A single run cannot tell a one-error difference from the
decoder.

Why this script exists beside :mod:`scripts.bench_models`
---------------------------------------------------------
That one compares *models* and only ever grows a roster.  This one compares
*conditions* on a fixed pair of models and answers one question once.  They
change for different reasons, so they are separate files rather than a flag on
the bench: code that changes for different reasons gets different homes.

Three choices this measurement makes, and why
---------------------------------------------
* **Both models are locked to Swedish** (``language="sv"``), which is what
  :mod:`tersio.route` gives the Swedish pass.  ``stock-small`` runs *unlocked*
  in Tersio, because detecting the language is its job — but an unlocked run
  would let a language detection differ between conditions, and the question
  here is what the word list does to the *words*.  So the lock is on for the
  comparison model too, and its numbers are a like-for-like control rather than
  a picture of what Tersio's first pass produces.
* **The transcription goes through Tersio's own** :class:`tersio.transcribe.Transcriber`,
  at its real settings, so a gain measured here is a gain a dictation would get.
* **A Transcriber per condition**, because the word list is fixed when one is
  built.  Each loads its own copy of the weights, which is the cost of measuring
  through the real seam rather than around it; on the two ``small`` models it is
  seconds.

The word list
-------------
:data:`VOCABULARY` — names, product names and jargon that appear in the Swedish
clips, and **no ordinary Swedish word**.  A list holding ordinary words would be
an answer key: it would hand the model the sentence rather than the vocabulary,
and the number it produced would not survive contact with a dictation nobody
wrote a script for.

The nineteen-entry list used by the cleanup-side measurement (issue #25's
thread, 2026-08-23) was never written down anywhere this repository can read, so
this list is rebuilt to the same shape and is written out here instead — which
is what makes this run repeatable.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scripts.clipstore import Clip, load_clips, read_audio
from scripts.wordscore import Score, score, total
from tersio.transcribe import HINTS_AS_HOTWORDS, HINTS_AS_PROMPT, Transcriber

#: The two models measured: the one Tersio routes Swedish to, and the stock
#: model of the same size as the control.  Keys match
#: ``scripts/bench_candidates.py`` so the two benches' tables can be read
#: together; the ids are not imported from there, for the reason that file gives.
MODELS: dict[str, str] = {
    "kb-small": "KBLab/kb-whisper-small",
    "stock-small": "Systran/faster-whisper-small",
}

#: Names, product names and jargon out of the Swedish clips — nineteen entries,
#: no ordinary Swedish word.  See the module docstring for why that matters.
#:
#: **Four entries were swapped on 2026-11-30 (GitHub issue #358)** for the
#: invented names that replaced real ones in :mod:`scripts.clip_corpus`.  Clips
#: recorded before that date still say the old words, so against them those four
#: entries are neither hints nor controls: two are words the audio does not
#: contain, one first name is a single vowel away from the one spoken and may
#: pull the model toward a scored error, and the region shares its first word
#: with the audio.  A result from before that date and one from after are not
#: the same measurement.  Re-record the clips, or read the result with that in
#: mind.  :data:`CONTROL_VOCABULARY` changed the same day, below.
VOCABULARY: list[str] = [
    "Anthropic",
    "Obsidian",
    "KWrite",
    "Konsole",
    "Claude",
    "Tersio",
    "Whisper",
    "Trygghetskassan",
    "Region Sydmark",
    "Åse",
    "Tilda",
    "dry run",
    "race condition",
    "pipeline",
    "deploy",
    "commit",
    "backup",
    "vault",
    "flagga",
]

#: The same shape of list — nineteen names, product names and jargon — made of
#: words that appear in **none** of the clips.  This is the control, and it is
#: what turns the measurement into an answer rather than a number.
#:
#: A word list changes two things at once: it tells the model which rare words
#: to expect, and it puts text in front of the decoder, which nudges the
#: register of everything that follows.  Only the first is what this ticket is
#: about.  If a list of irrelevant names buys the same reduction as the real
#: one, the reduction was the second thing, and a user-editable vocabulary would
#: be sold on a mechanism it does not have.
#:
#: **One entry was swapped on 2026-11-30 (GitHub issue #358):** a real authority
#: became ``Bygglovsverket``.  The real one was itself spoken in a recorded clip
#: (``clip-48`` on the laptop, 2026-11-30), so the old list broke its own rule
#: there; the new word is in no script.  Control results from before and after
#: that date used different lists.
#:
#: **Two more entries were swapped on 2026-11-30 (GitHub issue #359),** because
#: a script in :mod:`scripts.clip_corpus` says part of each: ``Kubernetes``
#: became ``Ansible`` and ``feature flag`` became ``memory leak`` (``flag`` is
#: inside the Swedish *flagga*, and a whole word in an English script).  A
#: result measured with the old list stays as measured: it is not re-run or
#: corrected, and it is not the same measurement as one from the new list.
CONTROL_VOCABULARY: list[str] = [
    "Photoshop",
    "Blender",
    "Inkscape",
    "Nextcloud",
    "Grafana",
    "Ansible",
    "Terraform",
    "Bygglovsverket",
    "Trafikverket",
    "Kronofogden",
    "Björn",
    "Elsa",
    "memory leak",
    "merge conflict",
    "rollback",
    "changelog",
    "sandbox",
    "tarball",
    "Zürich",
]

#: The four conditions, as ``(name, kwargs for Transcriber)``.  ``none`` passes
#: no word list at all, which is the call Tersio made before this ticket, and
#: ``control`` passes :data:`CONTROL_VOCABULARY` by whichever delivery the real
#: list did best under.
CONDITIONS: list[tuple[str, dict]] = [
    ("none", {}),
    ("initial_prompt", {"vocabulary": VOCABULARY, "hints_as": HINTS_AS_PROMPT}),
    ("hotwords", {"vocabulary": VOCABULARY, "hints_as": HINTS_AS_HOTWORDS}),
    ("control", {"vocabulary": CONTROL_VOCABULARY, "hints_as": HINTS_AS_HOTWORDS}),
]

#: Only Swedish clips are measured.  The list is Swedish-clip vocabulary, and
#: the model under test is the one Tersio gives Swedish to.
LANGUAGE = "sv"


def swedish_clips(directory: Path) -> list[Clip]:
    """Every clip in *directory* recorded in Swedish, with a script to score against.

    A clip with no ``.lang`` sidecar is skipped rather than assumed Swedish, and
    so is one with no script: an unscored clip cannot contribute a word error,
    and counting it as zero would flatter every condition equally.
    """
    return [
        clip
        for clip in load_clips(directory)
        if clip.language == LANGUAGE and clip.said is not None
    ]


def measure(clips: list[Clip], model_key: str, model_id: str) -> list[dict]:
    """Transcribe every clip under all four conditions with one model."""
    records: list[dict] = []
    audio = {clip.clip_id: read_audio(clip.wav_path) for clip in clips}
    for condition, kwargs in CONDITIONS:
        print(f"  {model_key} / {condition} …", file=sys.stderr, flush=True)
        transcriber = Transcriber(model_size=model_id, language=LANGUAGE, **kwargs)
        for clip in clips:
            heard = transcriber.transcribe(audio[clip.clip_id]).text
            one = score(clip.said, heard)
            records.append(
                {
                    "model": model_key,
                    "model_id": model_id,
                    "condition": condition,
                    "clip_id": clip.clip_id,
                    "said": clip.said,
                    "heard": heard,
                    "errors": one.errors,
                    "reference_words": one.reference_words,
                }
            )
        del transcriber
    return records


def _score_of(records: list[dict]) -> Score:
    return total([Score(r["errors"], r["reference_words"]) for r in records])


#: What an absent measurement is printed as, in every cell that can hold one.
#: A dash rather than a zero everywhere: a zero in the ``words`` column is a
#: clip with a script nobody counted, and a zero in an errors column is a
#: perfect transcription.  Both are the opposite of "this was not measured"
#: (GitHub issue #92).
ABSENT = "—"


def _reference_words(rows: list[dict], clip_id: str) -> int | None:
    """How many script words *clip_id* has, or ``None`` if no condition recorded it.

    Read from whichever condition happens to have a record, because the script
    is the clip's and the same for all four — :func:`scripts.wordscore.score`
    counts the words of ``said``, which no condition changes.  So this is the
    same number wherever it is read from, and asking every condition for it is
    what stops one missing condition emptying the column.
    """
    for row in rows:
        if row["clip_id"] == clip_id:
            return row["reference_words"]
    return None


def _missing(rows: list[dict], clips: list[Clip]) -> dict[str, int]:
    """How many clips each condition has no record for, conditions with none omitted."""
    gaps: dict[str, int] = {}
    for condition, _kwargs in CONDITIONS:
        measured = {r["clip_id"] for r in rows if r["condition"] == condition}
        absent = sum(1 for clip in clips if clip.clip_id not in measured)
        if absent:
            gaps[condition] = absent
    return gaps


def render(records: list[dict], clips: list[Clip]) -> str:
    """The counts, per clip and total, as issue #1 asks for them.

    **A partial run says it is partial** (GitHub issue #92).  This table is what
    gets posted on a ticket as the evidence, and a run that died halfway used to
    render as a full table with zeroes in it: a clip nothing was measured on
    printed ``0`` words, and the totals row read its word count from the *first*
    condition alone, so a missing ``none`` column claimed **0** words beside
    three columns showing real counts.  Nothing said which of those zeroes was a
    measurement.

    So an absent measurement is :data:`ABSENT` wherever it appears, the totals
    row counts every clip that any condition recorded, and a model whose four
    conditions did not all cover every clip gets a line under its table naming
    what is missing.
    """
    lines: list[str] = []
    conditions = [name for name, _ in CONDITIONS]
    for model_key in MODELS:
        rows = [r for r in records if r["model"] == model_key]
        if not rows:
            continue
        lines.append(f"### {model_key} ({MODELS[model_key]}), locked to Swedish")
        lines.append("")
        lines.append("| clip | words | " + " | ".join(conditions) + " |")
        lines.append("|---|---:|" + "---:|" * len(conditions))
        for clip in clips:
            cells = []
            for condition in conditions:
                hit = [
                    r for r in rows if r["clip_id"] == clip.clip_id and r["condition"] == condition
                ]
                cells.append(str(hit[0]["errors"]) if hit else ABSENT)
            reference = _reference_words(rows, clip.clip_id)
            words = ABSENT if reference is None else str(reference)
            lines.append(f"| {clip.clip_id} | {words} | " + " | ".join(cells) + " |")
        totals = []
        for condition in conditions:
            measured = [r for r in rows if r["condition"] == condition]
            if not measured:
                totals.append(ABSENT)
                continue
            summed = _score_of(measured)
            rate = ABSENT if summed.rate is None else f"{summed.rate:.1%}"
            totals.append(f"**{summed.errors}** ({rate})")
        # Every clip any condition recorded, counted once — never one condition's
        # total, which is empty exactly when that condition is the one that failed.
        total_words = sum(
            found
            for found in (_reference_words(rows, clip.clip_id) for clip in clips)
            if found is not None
        )
        lines.append(f"| **total** | **{total_words}** | " + " | ".join(totals) + " |")
        gaps = _missing(rows, clips)
        if gaps:
            named = ", ".join(
                f"`{condition}` is missing {count} of {len(clips)}"
                for condition, count in gaps.items()
            )
            lines.append("")
            lines.append(
                f"⚠ **Partial run.** {named}. The `words` column counts every clip any "
                "condition recorded; each condition's rate is over its own clips only, so "
                "the columns above are not measured on the same set and their totals "
                "cannot be compared."
            )
        lines.append("")
    return "\n".join(lines)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__ and __doc__.splitlines()[0])
    parser.add_argument(
        "--clips",
        type=Path,
        default=Path("clips"),
        help="directory of recorded clips (read only)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("bench-vocab"),
        help="directory for results.jsonl and report.md",
    )
    parser.add_argument(
        "--models",
        nargs="+",
        choices=list(MODELS),
        default=list(MODELS),
        help="which models to run",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    clips = swedish_clips(args.clips)
    if not clips:
        print(f"no Swedish clips with a script in {args.clips}", file=sys.stderr)
        return 1
    print(f"{len(clips)} Swedish clips, {len(CONDITIONS)} conditions", file=sys.stderr)

    args.out.mkdir(parents=True, exist_ok=True)
    results_path = args.out / "results.jsonl"
    records: list[dict] = []
    for model_key in args.models:
        records.extend(measure(clips, model_key, MODELS[model_key]))
    with results_path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    report = render(records, clips)
    (args.out / "report.md").write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
