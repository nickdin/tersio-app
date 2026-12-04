"""The markdown a person reads to choose a Whisper model.

:mod:`scripts.bench_models` makes the measurements and writes them to
``bench/results.jsonl``; this module turns that file and the clips beside it
into ``bench/report.md``.  The two changed for different reasons — which
candidate runs and how a subprocess is spawned on one side, what a table says
and how a caveat is worded on the other — so they are two modules (GitHub issue
#22).  Both import their shared line-up from :mod:`scripts.bench_candidates`.

**It reports two scores, and both have been in since 2026-08-22.**  *Hearing* —
did the model get the words right — is counted against the script beside each
clip by :mod:`scripts.wordscore`, and the transcriptions are still printed side
by side underneath for the judgement a number cannot make.  *Language detection*
— did it work out which language was being spoken — is scored by
:mod:`scripts.langscore` against the ``.lang`` label beside each clip, and only
where the run actually asked for detection.  A run with a fixed ``--language``
makes Whisper skip detection and repeat the setting back, and the report says so
rather than counting the echo as a hit (GitHub issue #16).

**Both scores are broken down where the verdict needs them broken down**
(GitHub issue #17).  Hearing by language, because the question is whether *one*
model serves both and an overall figure hides a model that is excellent in one
and unusable in the other.  Detection by language and by clip length, because
short dictation is the suspected weak spot and a model that hears sentences
correctly and misses every one-word command must not read as middling.

**Nothing here loads a model or touches the audio.**  It reads plain dicts and
:class:`scripts.clipstore.Clip` records.  A field that has been in the results
file since the beginning is read directly — a record missing ``seconds`` or
``text`` is a corrupt file, not an old one, and should say so rather than render
a blank.  The fields that arrived later — everything about the language — are
read with ``.get``, so a file written before they existed still renders.
"""

from __future__ import annotations

import statistics

from scripts import langscore, wordscore
from scripts.bench_candidates import BY_KEY, CANDIDATES, FIRST_LOAD_S
from scripts.clipstore import Clip

#: A clip shorter than this is a one-or-two-word command rather than a
#: sentence, and detection is scored over the two groups separately.  Spec
#: #15 names short dictation as the suspected weak spot for language
#: detection — a second of speech is the least Whisper can be asked to decide
#: a language from — so a model that hears whole sentences correctly and
#: misses every command has to be visible as that, rather than as a middling
#: overall score.
#:
#: Three seconds because the two kinds of script fall either side of it with
#: room to spare.  Measured 2026-08-22 over the thirteen Swedish clips on disk:
#: the shortest is 6.5 s and the longest 16.6 s.  The English command scripts
#: are two or three words, which :data:`scripts.record_clips.MIN_SHORT_SECONDS`
#: puts at 0.4 s and over.  Nothing has yet been recorded between 0.4 and 6.5 s,
#: so where exactly in that gap the line sits does not change any figure — it is
#: chosen to stay right if a slightly longer command is added later.
SHORT_CLIP_SECONDS = 3.0


def _fmt(value: float | None, digits: int = 1) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def _measured(clip_records: list[dict], by_id: dict[str, Clip]) -> list[tuple[Clip, dict]]:
    """Each measurement beside the clip it measured.

    Resolved once, here, because every figure in the report is a question about
    a measurement *and* the clip it was made on — the language it was read in,
    how long it is, what the script said — and each one walking back to the clip
    for itself is the same lookup written five times.

    A record naming a clip that is no longer in the directory is dropped rather
    than carried with a ``None`` beside it: it cannot be scored against anything
    and there is nothing to say about it.
    """
    return [
        (clip, record)
        for record in clip_records
        if (clip := by_id.get(record.get("clip", ""))) is not None
    ]


def _in_language(pairs: list[tuple[Clip, dict]], code: str) -> list[tuple[Clip, dict]]:
    """Only the measurements made on clips read in *code*."""
    return [pair for pair in pairs if pair[0].language == code]


def _shorter_than(pairs: list[tuple[Clip, dict]], seconds: float) -> list[tuple[Clip, dict]]:
    """Only the measurements made on clips under *seconds* of audio."""
    return [pair for pair in pairs if pair[0].seconds < seconds]


def _at_least(pairs: list[tuple[Clip, dict]], seconds: float) -> list[tuple[Clip, dict]]:
    """Only the measurements made on clips of *seconds* or longer."""
    return [pair for pair in pairs if pair[0].seconds >= seconds]


def _hearing_score(pairs: list[tuple[Clip, dict]]) -> wordscore.Score:
    """How many words this candidate got wrong, over the clips that had a script.

    A clip recorded without its script is left out of both halves of the
    fraction rather than counted as a run of perfect words: it has no yardstick,
    and including it would flatter every candidate by exactly as much as the
    clip is long.
    """
    return wordscore.total(
        [wordscore.score(clip.said, record.get("text")) for clip, record in pairs if clip.said]
    )


def _hearing_cell(score: wordscore.Score) -> str:
    """One word-error figure as a table cell, or ``—`` when nothing was scorable."""
    if score.rate is None:
        return "—"
    return f"{score.errors} of {score.reference_words} ({score.rate:.1%})"


def _detection_cell(score: langscore.DetectionScore) -> str:
    """One detection figure as a table cell.

    ``—`` where the question could not be asked at all — no clip in this group,
    or a locked run — because a ``0/0`` reads as a detection that failed and a
    bare ``0`` reads as one that failed everywhere.
    """
    return f"{score.hits}/{score.scored}" if score.scored else "—"


def _clip_languages(clips: list[Clip]) -> list[str]:
    """The languages the clips were read in, in the order they first appear.

    First appearance rather than alphabetical, so the columns keep the order
    the recording sessions happened in and a report does not silently reorder
    itself when a language is added.
    """
    seen: list[str] = []
    for clip in clips:
        if clip.language and clip.language not in seen:
            seen.append(clip.language)
    return seen


def _setting_heading(setting: str) -> str:
    """The heading that says which ``--language`` a section was measured under.

    Says what the setting *means* as well as what it is called, because the
    word ``auto`` alone does not tell a reader that the language was detected,
    and ``sv`` alone does not tell them it was not.
    """
    if setting == "auto":
        return f"## Setting `{setting}` — language detected by the model (`--language auto`)"
    return (
        f"## Setting `{setting}` — language locked to **{setting}** "
        f"(`--language {setting}`), detection not asked for"
    )


def _setting_order(settings: set[str]) -> list[str]:
    """Detecting first, then the locked settings alphabetically.

    ``auto`` leads because it is the only setting that measures what the
    detecting model is there for; the rest follow in a fixed order so the report
    does not reshuffle itself when a setting is added.
    """
    return (["auto"] if "auto" in settings else []) + sorted(settings - {"auto"})


def render_report(records: list[dict], clips: list[Clip]) -> str:
    """The markdown a person reads to choose a model.

    Two halves, and the second is the one that decides it.  The table is
    latency and memory, which are facts.  The transcriptions underneath are
    accuracy, which is a judgement — his — and needs the clips side by side to
    be makeable at all.

    **One section per ``--language`` setting the file holds** (issue #304).  A
    locked run and a detecting run are different measurements — a locked one
    cannot say whether the model detects — so neither may stand in for the
    other: a later ``--language sv`` re-run used to bury the ``auto`` records
    that carry the detection score.  Inside one setting a clip measured twice is
    reported once, as the newest of the two (the file is only ever appended to,
    so later wins), because keeping both would put a stale line in the report
    and count its seconds twice.  The setting comes from
    :func:`scripts.bench_models.language_setting`, which also decides that a
    record with no setting counts as ``sv``.  Load and peak-memory records carry
    no setting, so each section's table repeats the candidate's single figure.
    """
    # Imported here because bench_models imports this module at its top: the
    # setting rule has one home there, and a module-level import would be a cycle.
    from scripts.bench_models import language_setting

    # Keyed by setting, candidate *and* clip.
    newest: dict[tuple[str, str, str], dict] = {}
    load: dict[str, float] = {}
    memory: dict[str, float] = {}
    models: dict[str, str] = {}
    for record in records:
        kind = record.get("kind")
        key = record.get("candidate", "")
        if kind == "clip":
            newest[(language_setting(record), key, record.get("clip", ""))] = record
            models.setdefault(key, record.get("model", ""))
        elif kind == "load":
            load[key] = record["load_seconds"]
            models.setdefault(key, record.get("model", ""))
        elif kind == "memory":
            memory[key] = record["peak_rss_mb"]

    by_setting: dict[str, dict[str, list[dict]]] = {}
    for (setting, key, _clip_id), record in newest.items():
        by_setting.setdefault(setting, {}).setdefault(key, []).append(record)

    lines: list[str] = ["# Whisper candidates, measured on this machine", ""]
    reported = {key for group in by_setting.values() for key in group}
    # A candidate that loaded but measured no clip belongs to no setting; it
    # still appears, in a section of its own, so a model that loaded and then
    # failed is not made to look like one that was never tried.
    loaded_only = sorted(key for key in load if key not in reported)
    if not reported and not loaded_only:
        lines += ["Nothing has been measured yet.", ""]
        return "\n".join(lines)

    by_id = {clip.clip_id: clip for clip in clips}
    speech_total = sum(clip.seconds for clip in clips)
    lines += [
        f"{len(clips)} clip(s), {speech_total:.1f} s of speech in total. "
        "`transcribe` is the wall time one dictation waits; `load` is paid once "
        "at startup; `peak RAM` is the whole process at its high-water mark — "
        "interpreter, libraries and model together, which is what the machine has "
        "to find and then hold for as long as Tersio runs.",
        "",
    ]
    unlabelled = [clip.clip_id for clip in clips if not clip.language]
    if unlabelled:
        lines += [
            f"{len(unlabelled)} clip(s) carry no language label, so no detection is "
            "scored against them: "
            f"{', '.join(f'`{clip_id}`' for clip_id in unlabelled)}. "
            "`record_clips.py` writes the label; a clip recorded before it did needs "
            "one written by hand, e.g. `printf 'sv\\n' > clips/clip-01.lang`.",
            "",
        ]

    explained_words = False
    sections = [(s, by_setting[s]) for s in _setting_order(set(by_setting))]
    if loaded_only:
        sections.append(("", {}))
    for setting, by_candidate in sections:
        lines.append(_setting_heading(setting) if setting else "## Loaded, no clip measured")
        lines.append("")
        explained_words = _render_section(
            lines, by_candidate, loaded_only if not setting else [], load, memory, models,
            clips, by_id, explained_words,
        )

    missing = [c.key for c in CANDIDATES if c.key not in reported and c.key not in load]
    if missing:
        lines += [
            "## Not measured",
            "",
            "These candidates produced no results — the run was interrupted, or the "
            "model would not load. Their absence is not a verdict on them.",
            "",
        ]
        lines += [f"- `{key}` — {BY_KEY[key].model_id}" for key in missing]
        lines.append("")
    return "\n".join(lines)


def _render_section(
    lines: list[str],
    by_candidate: dict[str, list[dict]],
    loaded_only: list[str],
    load: dict[str, float],
    memory: dict[str, float],
    models: dict[str, str],
    clips: list[Clip],
    by_id: dict[str, Clip],
    explained_words: bool,
) -> bool:
    """Append one setting's table and breakdowns to *lines*.

    *by_candidate* holds that setting's records only, so every figure below is a
    statement about one ``--language`` setting.  Returns whether the long note
    on how word errors are counted has been written, so it appears once in the
    report and not once per section.
    """
    # Report order follows CANDIDATES, then anything else the file holds, so a
    # candidate measured by hand still appears instead of vanishing.
    present = set(by_candidate) | set(loaded_only)
    order = [c.key for c in CANDIDATES if c.key in present]
    order += sorted(k for k in present if k not in order)

    lines += [
        "| candidate | model | load (s) | transcribe, total (s) | median per clip (s) | "
        "× realtime | peak RAM (MB) | word errors | language right |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    labelled = sum(1 for clip in clips if clip.language)
    # Whether detection was asked for *anywhere* in this section, decided before
    # the table so each line can be read against it. It separates the two
    # reasons a `language right` cell is empty: nobody asked for detection at
    # all, which the note under the table covers once, or this candidate alone
    # was last measured without it while others were detected — which needs
    # saying per candidate, because a lone `—` in a column of scores reads as a
    # detection that failed.
    measured = [r for rs in by_candidate.values() for r in rs if "language" in r]
    any_detected = any(r.get("detected") for r in measured)
    slow_loads = False
    scored_any_words = False
    short_scores: list[str] = []
    for key in order:
        clip_records = by_candidate.get(key, [])
        times = [r["seconds"] for r in clip_records]
        total = sum(times) if times else None
        median = statistics.median(times) if times else None
        covered = sum(r.get("speech_seconds", 0.0) for r in clip_records)
        realtime = (covered / total) if total else None
        seconds_to_load = load.get(key)
        # A first load downloaded the model as well as loading it. Marking it
        # is not decoration: an unmarked 273 s in a startup-cost column would
        # rule out a model on a number that has nothing to do with startup.
        mark = " ⚠ first load" if seconds_to_load and seconds_to_load > FIRST_LOAD_S else ""
        slow_loads = slow_loads or bool(mark)
        pairs = _measured(clip_records, by_id)
        detection = langscore.score(pairs)
        scored = detection.scored
        hearing = _hearing_score(pairs)
        scored_any_words = scored_any_words or hearing.reference_words > 0
        # A score is only as wide as the clips it was measured on. `1/1` and
        # `13/13` both read as a perfect result, and the first one is a resumed
        # run that reached a single clip — so a short denominator is named
        # under the table rather than left for the reader to notice. `0 of 4`
        # belongs in the same sentence: in a section where detection ran for
        # some candidates, one whose records here carry no detection scores
        # nothing, and that is the one case the note under the table cannot
        # explain, because detection did happen for the others beside it. (A
        # run with the language locked is a section of its own since #304, so
        # it never sits beside a detecting one.)
        if labelled and scored < labelled and (scored or any_detected):
            short_scores.append(f"`{key}` on {scored} of {labelled}")
        lines.append(
            f"| `{key}` | `{models.get(key, '')}` | {_fmt(seconds_to_load)}{mark} | "
            f"{_fmt(total)} | {_fmt(median, 2)} | {_fmt(realtime)}× | "
            f"{_fmt(memory.get(key), 0)} | {_hearing_cell(hearing)} | "
            f"{_detection_cell(detection)} |"
        )
    if slow_loads:
        lines += [
            "",
            f"⚠ A load over {FIRST_LOAD_S:.0f} s downloaded the model as well as loading "
            "it. That figure is a download speed, not what a Tersio start costs — "
            "delete that candidate's records and run it again now the files are cached.",
        ]

    # Said under the table rather than only per clip, because a column of `—`
    # invites the reading "detection failed" when what happened is that nobody
    # asked for it.
    if measured and not any_detected:
        lines += [
            "",
            "Every measurement here ran with the language fixed by the `--language` "
            "setting, so `language right` is empty and each line below shows a locked "
            "language rather than a detected one. Whisper skips detection entirely "
            "when it is given a language, and answers with a probability of 1.0 "
            "whatever was said — a number this report refuses to print. Detection is "
            "measured by a run with `--language auto`, which has no results in this "
            "section.",
        ]

    if short_scores:
        lines += [
            "",
            f"⚠ `language right` covers fewer clips than are labelled: "
            f"{', '.join(short_scores)}. The rest have no measurement under this "
            "setting, or were measured before the language was recorded, and are not "
            "scored. Run the bench again with this `--language` setting to fill them in.",
        ]

    if scored_any_words and not explained_words:
        explained_words = True
        lines += [
            "",
            "`word errors` counts **words**, not characters: a word the model got wrong "
            "costs the same reread whether it is three letters or twelve. Capitals and "
            "punctuation are not errors — Whisper decides both for itself. **A number "
            "heard correctly but written as digits is**: `22 500` for "
            "*tjugotvåtusen femhundra* is scored wrong, because teaching the count "
            "otherwise means a number-word expander per language, which is its own place "
            "for a verdict to go quietly wrong. So the figure is an upper bound on the "
            "errors rather than the errors.",
            "",
            "That penalty lands on the clips whose script spells a number out, and it "
            "does not land equally in each language, because the two scripts spell the "
            "same amount in different numbers of words. Measured on the number script of "
            "each set against the digit spelling every model produced: 5 errors of 20 "
            "words in Swedish, 6 of 27 in English — 25.0% against 22.2%, so it is worth "
            "about three points on that one clip and a fraction of a point over a whole "
            "language. Each model's line under *What each model heard* carries its own "
            "count, so the clip can be found and discounted rather than argued about.",
        ]

    languages = _clip_languages(clips)
    if scored_any_words and len(languages) > 1:
        lines += [
            "",
            "### Hearing, by language",
            "",
            "The verdict this stretch turns on is whether **one** model serves both "
            "languages, and an overall figure cannot answer it: a model can be excellent "
            "in one language and unusable in the other and still look middling added "
            "together.",
            "",
            "| candidate | " + " | ".join(f"`{code}`" for code in languages) + " |",
            "|---" * (len(languages) + 1) + "|",
        ]
        for key in order:
            pairs = _measured(by_candidate.get(key, []), by_id)
            cells = [
                _hearing_cell(_hearing_score(_in_language(pairs, code))) for code in languages
            ]
            lines.append(f"| `{key}` | " + " | ".join(cells) + " |")
        lines += [
            "",
            "`—` means no clip in that language carried a script to score against.",
        ]

    if any_detected:
        # The per-language columns only where there is more than one language:
        # with a single one they repeat `overall` exactly, and a column that is
        # always a copy of another invites the reader to look for the difference.
        split_languages = languages if len(languages) > 1 else []
        length_headers = [
            f"under {SHORT_CLIP_SECONDS:.0f} s",
            f"{SHORT_CLIP_SECONDS:.0f} s and over",
        ]
        lines += [
            "",
            "### Language detection",
            "",
            "How often the model's own guess at the language matched the label beside "
            "the clip. Split by language because detection can be sound in one and blind "
            "in the other, and split by length because short dictation is the suspected "
            "weak spot (spec #15) — a model that hears whole sentences correctly and "
            "misses every one-word command has to be visible as that.",
            "",
            "| candidate | "
            + " | ".join([f"`{code}`" for code in split_languages] + length_headers)
            + " | overall |",
            "|---" * (len(split_languages) + 4) + "|",
        ]
        for key in order:
            pairs = _measured(by_candidate.get(key, []), by_id)
            groups = [_in_language(pairs, code) for code in split_languages]
            groups.append(_shorter_than(pairs, SHORT_CLIP_SECONDS))
            groups.append(_at_least(pairs, SHORT_CLIP_SECONDS))
            groups.append(pairs)
            cells = [_detection_cell(langscore.score(group)) for group in groups]
            lines.append(f"| `{key}` | " + " | ".join(cells) + " |")
        short_languages = sorted(
            {clip.language for clip in clips if clip.seconds < SHORT_CLIP_SECONDS and clip.language}
        )
        lines += [
            "",
            "`—` means the question could not be asked of that group: no clip fell in it, "
            "or none of the ones that did was measured with detection on.",
        ]
        if short_languages and len(languages) > 1 and len(short_languages) < len(languages):
            # The two splits are never crossed, so a length column silently
            # becomes a language column when only one language has clips that
            # short. Naming it stops the column being read as a comparison
            # between the languages when it holds only one of them.
            lines += [
                "",
                f"⚠ The clips under {SHORT_CLIP_SECONDS:.0f} s are "
                f"{', '.join(f'`{code}`' for code in short_languages)} only, so that "
                "column says nothing about the other language. Reading it as a "
                "comparison between them would be reading one language against nothing.",
            ]

    lines += ["", "### What each model heard", ""]
    for clip in clips:
        read_in = f"read in {clip.language}" if clip.language else "language not recorded"
        lines += [f"#### {clip.clip_id} — {clip.seconds:.1f} s, {read_in}", ""]
        lines.append(
            f"**Script he read:** {clip.said}"
            if clip.said
            else "**Script he read:** *(no script stored with this clip)*"
        )
        lines.append("")
        for key in order:
            heard = next(
                (r for r in by_candidate.get(key, []) if r["clip"] == clip.clip_id), None
            )
            if heard is None:
                lines.append(f"- **`{key}`** — *(not measured)*")
                continue
            text = heard["text"] or "*(nothing was heard)*"
            # The clip's own word count, so a reader who wants to know where a
            # candidate's errors came from can see it here instead of rereading
            # every transcription — which is the reading the count replaced.
            wrong = _hearing_cell(_hearing_score([(clip, heard)])) if clip.said else ""
            errors = f" — {wrong} wrong" if wrong and wrong != "—" else ""
            lines.append(
                f"- **`{key}`** — {langscore.note(heard, clip)}{errors} — {text}"
            )
        lines.append("")

    return explained_words
