"""The mirror: one page that shows how often Tersio got it right.

GitHub issue #139, spec #129, ADR-0006.  The record (``empirics.jsonl``,
:mod:`tersio.emplog`) holds every dictation and the judgment the user gave it.
This module reads it and writes **one HTML page** beside it, then hands the
page's path to a page opener.  Nothing is sent anywhere: the page is a file on
the user's own disk and the opener is the desktop's own.

What the page counts
--------------------
Each section — the last :data:`STRETCH_DAYS` days first, the whole record
below — counts **copied, edited, wrong and unjudged**, plus **never shown**
(#102) and **too quiet**, per language, per mode, per cleanup model and per
profile.  **Translations have a row of their own under Language** (``sv → en``,
GitHub issue #298), so the Swedish cleaned row never counts them.

**The rate is copied over copied plus edited plus wrong.**  *Unjudged* means the
user was shown a box and said nothing; *never shown* means no box was there to
say anything to.  Neither is the user's verdict on Tersio's work, so both are
counts beside the rate and never in it.  A row with nothing to divide by shows
no rate rather than a zero, and an empty record shows no numbers at all: a
fresh install is not a bad score.

**A profile that changed is two rows.**  The record stores the five dials and
both additions as they were at each dictation (#133), so a profile is split
where any of the seven changed, in the order the dictations were made — before
and after are two numbers, and a change back is a third row rather than a merge
with the first (#351).  Rows go by the profile's name, so a renamed profile
keeps its old dictations under the old name.  **A profile has an identity that
survives a rename, and a name used again by a different profile starts its own
history** (#385): a history is the pair (name, id), the id only ever splits rows
under one name and never joins rows across names, and a name with two histories
labels them ``Work — profile 1``, ``Work — profile 2``.  A line that lacks a dial
reads as *dials unknown*, which its row says, and never as Standard's dials.

**The page interprets nothing.**  An edit is an edit: it is not called a
correction of Tersio's, because an edit has two causes that look identical in
the record (``GLOSSARY.md``, *Correction*).  The one thing the page adds beside
the counts is which model was measured, read from
:data:`tersio.cleanup.MEASURED_MODEL`, so that a reader knows which of their
numbers rest on a measurement.  The listing of what went wrong (#140) sits
under each section's counts.

Dictations that ended with **nothing to judge** — an empty one, a transcription
error, a cleaned one with no key — get no judgment by design
(:mod:`tersio.verdict`) and are left out of the tables; the page says how many
there were.  A judgment the user did file on one of them (thumbs-down judges the
last logged dictation, whatever its ending) is counted like any other.  They are
still counted for *too quiet*, because a quiet microphone is the reason most of
them are empty.

**Damaged lines are named, never skipped silently.**  A line that is not JSON, a
verdict whose word is not one of the five, or a verdict pointing at no
dictation is counted in a note on the page.

The opener
----------
:func:`xdg_open` is the desktop-neutral page opener, and it deliberately does
**not** go through :mod:`tersio.desktop`: opening a page differs on no desktop.
It is the default of :func:`open_mirror`, whose tests hand it a fake opener, and
the tests of :func:`xdg_open` itself replace the process starter ``_spawn``;
nothing stops a new test from calling the real one, which would open a real
browser, so a test that reaches it must do one of those two.  Like
``wl-copy`` (``docs/internals/delivery-and-startup.md``), the browser it starts would otherwise sit
in Tersio's own control group: quitting Tersio would leave its unit ``active``
and a ``systemctl --user stop`` would close the user's browser.  So it runs in a
scope of its own, whose name must **not** begin with ``app-`` — that prefix is
how the desktop reads an app id out of a unit name (``tersio/identity.py``).
"""
from __future__ import annotations

import html
import itertools
import json
import logging
import os
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Sequence

from tersio import audiostore, emplog
from tersio.cleanup import MEASURED_MODEL, MEASURED_MODEL_OPENROUTER
from tersio.emplog import (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_NEVER_SHOWN,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
)
from tersio.exception_text import exception_message, exception_text

logger = logging.getLogger(__name__)

#: How far back the page's first section reaches.  The spec's own choice — the
#: map said only "the last stretch" (#129).
STRETCH_DAYS = 30

#: The page's file name, in the same directory as the record.
PAGE_NAME = "mirror.html"

#: Outcomes that end with no judgment, on purpose, because no text reached the
#: user to judge (:mod:`tersio.verdict`).  A test reads this against
#: :data:`tersio.pipeline.OUTCOMES` so a rename there cannot leave it stale.
NOTHING_TO_JUDGE = (
    "empty",
    "transcription_error",
    "no_cleanup_key",
    "cleanup_server_unreachable",
)


#: The ending where the clipboard refused the text: nothing reached the user, so
#: nothing was there to judge either.  Kept apart from :data:`NOTHING_TO_JUDGE`
#: because that one is the endings :mod:`tersio.verdict` names.
NOT_DELIVERED = ("undelivered",)


def _quiet_peak() -> float:
    """The peak below which a recording is too quiet (:data:`tersio.pipeline.QUIET_PEAK`).

    Imported when the page is built rather than at the top, because
    :mod:`tersio.pipeline` pulls in the whole dictation path and the mirror needs
    one number from it.
    """
    from tersio.pipeline import QUIET_PEAK  # noqa: PLC0415

    return QUIET_PEAK


#: How long the opener waits for ``xdg-open`` before assuming it has handed the
#: page over and is only waiting on the browser.  Some openers stay until the
#: browser closes; the wait is bounded so the tray is never held by one.
OPEN_WAIT_S = 10.0

#: A row's label where the record has no answer.
_UNKNOWN = "unknown"
_RAW_MODEL = "raw mode, no cleanup"
#: A revision's outcome and way of instruction, as the line writes them
#: (:data:`tersio.revision.REVISED`, :data:`tersio.revision.BY_TYPED`); a test
#: holds them equal, so the mirror need not import the revision.
_REVISED = "revised"
_TYPED = "typed"
#: The column a pasted revision is counted in; no judgment word.
_PASTED = "pasted"
#: The column for a revised text that went to the clipboard; no judgment word.
_CLIPBOARD = "clipboard"
_DIALS_UNKNOWN = "dials unknown"

#: The five dials' keys in a line's ``profile`` (:mod:`tersio.emplog`).
_DIAL_NAMES = ("polish", "written_language", "freedom", "structure", "emoji")


#: What :func:`read_record` takes a line with no ``kind`` to be: a dictation.
#: emplog writes no ``kind`` on a dictation line, deliberately — 59 lines were
#: written before judgments existed and cannot grow the field.  A sentinel, not
#: a word, so that no ``kind`` a line could carry reads as a dictation.
_DICTATION_KIND = object()


class MirrorError(RuntimeError):
    """The page could not be opened; the message says what was tried."""


# --------------------------------------------------------------------------
# Reading the record
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Dictation:
    """One dictation line of the record, with the judgment that came to it."""

    stamp: str
    when: datetime | None
    language: str
    mode: str
    model: str
    #: ``None`` for raw mode, which is outside the profile system.
    profile: str | None
    #: The profile's identity as the line stored it (#385); ``None`` when the line
    #: has no ``"id"``, has ``null`` or has something that is not text, and for
    #: raw mode.  With the name it is the key of a profile's history.
    profile_id: str | None
    #: Both additions as they were at this dictation; with :attr:`dials` they are
    #: what the profile split turns on.
    additions: tuple[str, str]
    #: The five dials as the line stored them, each as its JSON text because the
    #: settings file's dials are not checked; ``None`` for one the line lacks.
    dials: tuple[str | None, ...]
    outcome: str
    verdict: str | None
    quiet: bool
    #: What the listing (#140) shows beside the counts.  ``None`` where the
    #: record has no text: raw mode has no cleaned text, and only a dictation the
    #: user edited has an edited one (a late thumbs-down after the edit keeps it).
    raw_text: str | None = None
    cleaned_text: str | None = None
    edited_text: str | None = None
    #: Where the recording would be; the file may have been pruned.
    audio_path: str = ""
    #: The language the delivered text is a translation into, from the record's
    #: ``target_language`` (GitHub issue #298); ``None`` on every line that is not
    #: a translation, including every line written before the field existed.
    target_language: str | None = None
    #: Whether the judgment that stands (the last verdict line) came late, from
    #: its ``late`` field (GitHub issue #474).  ``False`` for a line with no such
    #: field, which is every line written before it existed.
    late: bool = False

    @property
    def language_row(self) -> str:
        """The label of this dictation's row under *Language*.

        A translation gets a row of its own, ``sv → en``, so that the Swedish
        cleaned row never carries dictations whose text was written by a
        different prompt and is judged on different grounds (ADR-0011).  Every
        other dictation keeps the language it was heard as.
        """
        if self.target_language is None:
            return self.language
        return f"{self.language} → {self.target_language}"

    def _beside_translation(self, label: str) -> str:
        """*label* for a cleanup row: a translation gets the direction after it.

        Cleanup model and Profile rows measure the cleanup, and a translation is
        judged on different grounds (ADR-0011, #323), so it is filed on a line
        of its own.  The direction is :attr:`language_row`, never spelled again.
        """
        if self.target_language is None:
            return label
        return f"{label} · {self.language_row}"

    @property
    def judged_at_all(self) -> bool:
        """False for the outcomes that end with no judgment on purpose."""
        return self.outcome not in NOTHING_TO_JUDGE + NOT_DELIVERED


@dataclass(frozen=True)
class Revision:
    """One revision line of the record (GitHub issue #638, spec #624), with the
    judgment that came to it.  Never a dictation, and in none of their counts.

    Every revision that reached the engine has one, a refusal or a failure
    included; only :attr:`reached_the_user` ones can be judged.
    """

    stamp: str
    when: datetime
    #: One of :data:`tersio.revision.OUTCOMES`, as the line says it.
    outcome: str
    #: ``"spoken"`` or ``"typed"``.
    instruction_by: str
    #: The picked-up text, somebody else's as it may be.
    text: str
    #: The instruction as it was sent.
    instruction: str
    revised_text: str | None
    model: str
    #: Where the text came from, and the line it pointed at: the chain.
    source: str
    points_at: str | None
    #: Where a spoken instruction's recording would be; ``""`` for a typed one.
    audio_path: str
    verdict: str | None = None
    edited_text: str | None = None
    late: bool = False
    #: Whether the judgment that stands says the text was pasted over the
    #: marking: its line's ``pasted`` is the JSON ``true``.
    pasted: bool = False
    #: The same for a text the clipboard took because its box could not be
    #: drawn: the line's ``clipboard`` is the JSON ``true``.
    clipboard: bool = False

    @property
    def reached_the_user(self) -> bool:
        """Whether the revised text reached the user: it came back, and the
        record either does not say it was never shown or says it was pasted or
        put on the clipboard."""
        return (
            self.outcome == _REVISED
            and self.revised_text is not None
            and (
                self.verdict != VERDICT_NEVER_SHOWN or self.pasted or self.clipboard
            )
        )


@dataclass
class Record:
    """What was read: the dictations in file order, and what was wrong with the file."""

    dictations: list[Dictation] = field(default_factory=list)
    #: The revisions in file order, never among :attr:`dictations` (#638).
    revisions: list[Revision] = field(default_factory=list)
    #: Sentences for the page's note, one per kind of damage.
    problems: list[str] = field(default_factory=list)
    #: Lines that are neither a dictation nor a judgment, by their ``kind``
    #: (GitHub issue #625).  Left out of every count, and not damage: a newer
    #: Tersio may write kinds this reader does not read.
    other_kinds: Counter[str] = field(default_factory=Counter)
    #: Set when the file could not be read at all; the page then says so
    #: instead of claiming the record is empty.
    unreadable: str | None = None

    def notes(self) -> list[str]:
        """Every sentence a reader of the record should be told: the damage in
        :attr:`problems`, then the lines of another kind that were left out."""
        left_out = left_out_note(self)
        return self.problems + ([left_out] if left_out is not None else [])


def read_record(path: Path) -> Record:
    """Read *path* into a :class:`Record`.  Never raises.

    A record that does not exist is an empty one — nothing has been dictated —
    and a record that cannot be read is a page that says why, because an empty
    page would tell the user their dictations are gone.

    A line's ``kind`` decides what it is: none is a dictation, ``"verdict"`` a
    judgment, ``"revision"`` a revision (:attr:`Record.revisions`, #638), any
    other text a line of another kind, counted in
    :attr:`Record.other_kinds` and never as a dictation (GitHub issue #625);
    a ``kind`` that is not text is a damaged line.
    """
    record = Record()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return record
    except (OSError, UnicodeDecodeError) as exc:
        logger.error(
            "the mirror could not read the record %s: %s", path, exception_text(exc)
        )
        record.unreadable = f"{path} could not be read: {exception_message(exc)}"
        return record

    peak_limit = _quiet_peak()
    verdicts: dict[str, str] = {}
    edited_texts: dict[str, str | None] = {}
    late_flags: dict[str, bool] = {}
    pasted_flags: dict[str, bool] = {}
    clipboard_flags: dict[str, bool] = {}
    bad_lines = 0
    unknown_words: Counter[str] = Counter()
    entries: list[tuple[str, datetime, dict]] = []
    revision_entries: list[tuple[str, datetime, dict]] = []
    damaged_stamps: set[str] = set()  # so their verdicts are not also called orphans
    other_stamps: set[str] = set()  # likewise for lines of another kind

    # Not splitlines(): it also cuts at U+2028, U+2029 and U+0085, which emplog
    # writes unescaped inside a text, and half a line does not parse.
    for raw in text.split("\n"):
        if not raw.strip():
            continue
        try:
            entry = json.loads(raw)
        except json.JSONDecodeError:
            bad_lines += 1
            continue
        if not isinstance(entry, dict):
            bad_lines += 1
            continue
        kind = entry.get("kind", _DICTATION_KIND)
        if kind == "verdict":
            target, word = entry.get("dictation"), entry.get("verdict")
            if not isinstance(target, str) or not isinstance(word, str):
                bad_lines += 1
                continue
            verdicts[target] = word  # the last one for a dictation stands
            edited = entry.get("edited_text")
            if isinstance(edited, str):
                # A newer edit replaces the old one; a line with none (a late
                # thumbs-down) judges the result and leaves the user's edit be.
                edited_texts[target] = edited
            # Only a real ``true`` is late; anything else reads as not late.
            late_flags[target] = entry.get("late") is True
            pasted_flags[target] = entry.get("pasted") is True
            clipboard_flags[target] = entry.get("clipboard") is True
            continue
        if kind not in (_DICTATION_KIND, emplog.KIND_REVISION):
            # A line of another kind (one a newer Tersio writes) is not a
            # dictation however much it looks like one: counted apart, never
            # as damage.  Its stamp is one a judgment may point at.
            stamp = entry.get("timestamp")
            if not isinstance(kind, str):
                bad_lines += 1
                if isinstance(stamp, str):
                    damaged_stamps.add(stamp)
                continue
            record.other_kinds[kind] += 1
            # One with no stamp is still counted here; a judgment cannot name
            # it, so one that tries is an orphan, as for a dictation line.
            if isinstance(stamp, str):
                other_stamps.add(stamp)
            continue
        stamp = entry.get("timestamp")
        if not isinstance(stamp, str):
            bad_lines += 1
            continue
        when = _parse_time(stamp)
        if when is None or when.tzinfo is None:
            # emplog writes aware times only: a naive one cannot be compared
            # with the page's own clock, and a stamp that is no time at all has
            # no recording to point at (the audio store refuses it), so either
            # way the line counts as damaged.
            bad_lines += 1
            damaged_stamps.add(stamp)
            continue
        (entries if kind is _DICTATION_KIND else revision_entries).append(
            (stamp, when, entry)
        )

    known = {stamp for stamp, _, _ in entries} | damaged_stamps | other_stamps
    known |= {stamp for stamp, _, _ in revision_entries}
    orphans = sum(1 for target in verdicts if target not in known)

    # Beside the record it was handed, not audiostore.audio_dir(): the mirror
    # reads an arbitrary record path, and audio_dir() answers only for the live one.
    # Text once, then joined as text: a Path per dictation is a large part of
    # what reading a long record costs.
    audio_directory = str(path.parent / audiostore.AUDIO_DIRNAME)
    for stamp, when, entry in entries:
        word = verdicts.get(stamp)
        if word is not None and word not in emplog.JUDGMENTS:
            unknown_words[word] += 1
            word = VERDICT_UNJUDGED  # read as nobody-answered; named in the note below
        peak = entry.get("audio_peak")
        profile = entry.get("profile") if isinstance(entry.get("profile"), dict) else None
        record.dictations.append(
            Dictation(
                stamp=stamp,
                when=when,
                language=_text(entry.get("language")) or _UNKNOWN,
                mode=_text(entry.get("mode")) or _UNKNOWN,
                model=_text(entry.get("cleanup_model")) or _RAW_MODEL,
                profile=_text(profile.get("name")) if profile else None,
                profile_id=_optional_text(profile.get("id")) if profile else None,
                additions=(
                    _text(profile.get("addition_swedish")) if profile else "",
                    _text(profile.get("addition_english")) if profile else "",
                ),
                dials=_dials(profile),
                outcome=_text(entry.get("outcome")),
                verdict=word,
                quiet=isinstance(peak, (int, float)) and peak < peak_limit,
                raw_text=_optional_text(entry.get("raw_text")),
                cleaned_text=_optional_text(entry.get("cleaned_text")),
                edited_text=edited_texts.get(stamp),
                audio_path=os.path.join(
                    audio_directory, audiostore.file_name_for_moment(when)
                ),
                target_language=_optional_text(entry.get("target_language")),
                late=late_flags.get(stamp, False),
            )
        )

    unknown_revision_words: Counter[str] = Counter()
    for stamp, when, entry in revision_entries:
        word = verdicts.get(stamp)
        if word is not None and word not in emplog.JUDGMENTS:
            unknown_revision_words[word] += 1
            word = VERDICT_UNJUDGED
        spoken = entry.get("instruction_by") != _TYPED
        record.revisions.append(
            Revision(
                stamp=stamp,
                when=when,
                outcome=_text(entry.get("outcome")) or _UNKNOWN,
                instruction_by=_text(entry.get("instruction_by")) or _UNKNOWN,
                text=_text(entry.get("text")),
                instruction=_text(entry.get("instruction_sent")),
                revised_text=_optional_text(entry.get("revised_text")),
                model=_text(entry.get("cleanup_model")) or _UNKNOWN,
                source=_text(entry.get("source")) or _UNKNOWN,
                points_at=_optional_text(entry.get("points_at")),
                audio_path=(
                    os.path.join(audio_directory, audiostore.file_name_for_moment(when))
                    if spoken
                    else ""
                ),
                verdict=word,
                edited_text=edited_texts.get(stamp),
                late=late_flags.get(stamp, False),
                pasted=pasted_flags.get(stamp, False),
                clipboard=clipboard_flags.get(stamp, False),
            )
        )

    if bad_lines:
        record.problems.append(
            f"{bad_lines} line(s) of the record could not be read and are not counted."
        )
    if unknown_words:
        named = ", ".join(f"“{w}”" for w in sorted(unknown_words))
        record.problems.append(
            f"{sum(unknown_words.values())} judgment(s) used a word this page does not "
            f"know ({named}); those dictations are counted as unjudged."
        )
    if unknown_revision_words:
        named = ", ".join(f"“{w}”" for w in sorted(unknown_revision_words))
        record.problems.append(
            f"{sum(unknown_revision_words.values())} judgment(s) on a revision used a "
            f"word this page does not know ({named}); those revisions are counted as "
            f"unjudged."
        )
    if orphans:
        record.problems.append(
            f"{orphans} judgment(s) point at a dictation that is not in the record and "
            f"are not counted."
        )
    return record


def _parse_time(stamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp)
    except ValueError:
        return None


def _dials(profile: dict | None) -> tuple[str | None, ...]:
    """The five dials of a line's ``profile``; a missing one is never filled in."""
    stored = profile or {}
    return tuple(
        _json_text(stored[name]) if name in stored else None for name in _DIAL_NAMES
    )


def _json_text(value: object) -> str:
    """*value* as ``json.dumps(value, sort_keys=True)`` writes it, without the
    cost of the call for a plain whole number.  ``type`` and not ``isinstance``:
    ``True`` is an ``int`` too, and JSON writes it ``true``."""
    if type(value) is int:
        return str(value)
    return json.dumps(value, sort_keys=True)


def _optional_text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


# --------------------------------------------------------------------------
# Counting
# --------------------------------------------------------------------------


@dataclass
class Tally:
    """The counts for one row."""

    copied: int = 0
    edited: int = 0
    wrong: int = 0
    unjudged: int = 0
    never_shown: int = 0
    #: No judgment line at all: the box may still be up, or the line is filed
    #: late.  Not a verdict, so never in the rate (#191).
    not_yet: int = 0
    quiet: int = 0
    #: How many of the counted judgments came late (#474).  Beside the counts,
    #: not a column of its own: a dictation is counted once, under the judgment
    #: that stands, and this says how many of those stood late.
    late: int = 0

    def add(self, dictation: Dictation) -> None:
        verdict = dictation.verdict
        if dictation.late and verdict is not None:
            self.late += 1
        if verdict == VERDICT_COPIED:
            self.copied += 1
        elif verdict == VERDICT_EDITED:
            self.edited += 1
        elif verdict == VERDICT_WRONG:
            self.wrong += 1
        elif verdict == VERDICT_NEVER_SHOWN:
            self.never_shown += 1
        elif verdict == VERDICT_UNJUDGED:
            self.unjudged += 1
        else:
            self.not_yet += 1
        if dictation.quiet:
            self.quiet += 1

    @property
    def judged(self) -> int:
        """What the rate divides by: the user's own three verdicts."""
        return self.copied + self.edited + self.wrong

    @property
    def rate(self) -> float | None:
        """Copied over copied plus edited plus wrong; ``None`` with nothing to divide."""
        return None if self.judged == 0 else self.copied / self.judged


def profile_labels(dictations: Sequence[Dictation]) -> dict[str, str]:
    """Give each dictation a profile label, splitting a profile where it changed.

    Returns ``stamp -> label``.  Only dictations that have a profile appear.

    **A profile's history is the pair (name, id)** (#385), ``None`` being an id
    like any other: lines with no ``"id"`` and lines with ``"id": null`` are one
    history.  The id only ever splits rows under one name; it never joins rows
    across names, so a renamed profile keeps its old dictations under the old
    name (ADR-0012).

    Within a history, a profile whose dials and additions never changed keeps
    its plain name; one that did gets a row per unchanged stretch, in the order
    the dictations were made, each labelled with its version and the date it
    began.  A row whose lines lack a dial says *dials unknown*, also when it is
    the only one.

    A name with more than one history numbers them in the order their first
    dictations were made, and its labels always carry the number
    (``Work — profile 2, from …``), so that two histories never share a label:
    :func:`count` keys the Profile table by label, and a shared one would add
    them together again.
    """
    # (name, id) -> one (settings, start date) per version, in order
    versions: dict[tuple[str, str | None], list[tuple[tuple, str]]] = {}
    # name -> its histories' ids in the order their first dictations were made
    histories: dict[str, list[str | None]] = {}
    seen: list[tuple[str, int, str, str | None]] = []  # (stamp, version, name, id)
    for d in dictations:
        if d.profile is None:
            continue
        key = (d.profile, d.profile_id)
        if key not in versions:
            histories.setdefault(d.profile, []).append(d.profile_id)
        runs = versions.setdefault(key, [])
        settings = (d.dials, d.additions)
        if not runs or runs[-1][0] != settings:
            runs.append((settings, d.stamp[:10]))
        seen.append((d.stamp, len(runs), d.profile, d.profile_id))
    labels: dict[str, str] = {}
    for stamp, number, name, profile_id in seen:
        runs = versions[(name, profile_id)]
        (dials, _), began = runs[number - 1]
        tail = f", {_DIALS_UNKNOWN}" if None in dials else ""
        if len(histories[name]) > 1:
            which = f"profile {histories[name].index(profile_id) + 1}"
            if len(runs) > 1:
                which += f", version {number}"
            labels[stamp] = f"{name} — {which}, from {began}{tail}"
        elif len(runs) == 1:
            labels[stamp] = f"{name} — {_DIALS_UNKNOWN}" if tail else name
        else:
            labels[stamp] = f"{name} — version {number}, from {began}{tail}"
    return labels


@dataclass
class Section:
    """One stretch of the record, counted."""

    title: str
    total: int
    nothing_to_judge: int
    quiet_all: int
    overall: Tally
    not_judged_yet: int
    #: dimension title -> row label -> tally, in the order rows should be shown.
    tables: dict[str, dict[str, Tally]]


def count(dictations: Iterable[Dictation], labels: dict[str, str], title: str) -> Section:
    """Count *dictations* into a :class:`Section`.

    *labels* is :func:`profile_labels` of the **whole** record, so a profile's
    rows read the same in the recent stretch as in the whole record.
    """
    items = list(dictations)
    overall = Tally()
    tables: dict[str, dict[str, Tally]] = {
        "Language": {},
        "Mode": {},
        "Cleanup model": {},
        "Profile": {},
    }
    nothing = 0
    for d in items:
        # A judgment the user filed counts wherever it landed: the thumbs-down
        # key judges the last logged dictation, an empty one included (#186).
        if not d.judged_at_all and d.verdict is None:
            nothing += 1
            continue
        overall.add(d)
        tables["Language"].setdefault(d.language_row, Tally()).add(d)
        tables["Mode"].setdefault(d.mode, Tally()).add(d)
        tables["Cleanup model"].setdefault(d._beside_translation(d.model), Tally()).add(d)
        if d.stamp in labels:
            tables["Profile"].setdefault(d._beside_translation(labels[d.stamp]), Tally()).add(d)
    return Section(
        title=title,
        total=len(items),
        nothing_to_judge=nothing,
        quiet_all=sum(1 for d in items if d.quiet),
        overall=overall,
        not_judged_yet=overall.not_yet,
        # Profile rows keep the order the dictations were made in, as
        # profile_labels promises; sorting them as text put version 10 before 2.
        tables={
            name: rows if name == "Profile" else dict(sorted(rows.items()))
            for name, rows in tables.items()
        },
    )


# --------------------------------------------------------------------------
# The listing of what went wrong (#140)
# --------------------------------------------------------------------------

#: The judgments whose dictations are listed: the two where the user said the
#: text was not right as it came.  Copied and unjudged ones are not.
LISTED_VERDICTS = (VERDICT_EDITED, VERDICT_WRONG)


def went_wrong(dictations: Iterable[Dictation]) -> list[Dictation]:
    """The edited and thumbed-down dictations among *dictations*, in record order."""
    return [d for d in dictations if d.verdict in LISTED_VERDICTS]


def _listing(items: Sequence[Dictation]) -> str:
    """The listing under a section's counts: text side by side, and the recording's path.

    The page interprets nothing here either: it says *edited* or *thumbs-down*
    and shows what each stage produced.  A column with nothing to show (a
    thumbs-down raw dictation has no cleaned text; only a dictation the user
    edited has edited text, even if a late thumbs-down came after the edit)
    is left empty rather than filled with a word.
    """
    if not items:
        return ""
    head = "".join(
        f"<th>{h}</th>"
        for h in ("when", "judgment", "raw", "cleaned", "edited", "recording")
    )
    rows = "".join(
        "<tr>"
        f"<td>{html.escape(d.stamp)}</td>"
        f"<td>{'edited' if d.verdict == VERDICT_EDITED else 'thumbs-down'}"
        f"{', judged late' if d.late else ''}</td>"
        f"<td>{html.escape(d.raw_text or '')}</td>"
        f"<td>{html.escape(d.cleaned_text or '')}</td>"
        f"<td>{html.escape(d.edited_text or '')}</td>"
        f"<td><code>{html.escape(d.audio_path)}</code></td>"
        "</tr>"
        for d in items
    )
    return (
        "<h3>Edited and thumbed down</h3>"
        f'<table class="listing"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>'
    )


# --------------------------------------------------------------------------
# The page
# --------------------------------------------------------------------------

_STYLE = """
/* Tersio — the mirror page. Drop-in replacement for _STYLE in tersio/mirror.py;
   it styles the markup the page writes today. */
:root { color-scheme: light dark;
  --bg: #fdfdfb; --fg: #1d1d1b; --muted: #6b6b66; --line: #d9d9d3;
  --accent: #2f6f62; --caution: #8a5a00; --failure: #b42318; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #1b1b1a; --fg: #ecece8; --muted: #9a9a94; --line: #3a3a37;
    --accent: #8fc1b5; --caution: #ffcc66; --failure: #ff8a80; }
}
body { background: var(--bg); color: var(--fg); font: 16px/1.5 system-ui, sans-serif;
       max-width: 52rem; margin: 2.5rem auto 4rem; padding: 0 1rem; }
h1 { font-size: 1.75rem; line-height: 1.25; font-weight: 650; margin: 0 0 .5rem; }
h2 { font-size: 1.25rem; line-height: 1.3; font-weight: 650; margin: 2.5rem 0 .5rem; }
h3 { font-size: 1rem; line-height: 1.4; font-weight: 650; margin: 1.5rem 0 .25rem; }
a { color: var(--accent); }
a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
table { border-collapse: collapse; width: 100%; margin-bottom: 1rem;
        font-size: .875rem; line-height: 1.45; font-variant-numeric: tabular-nums; }
th { font-size: .75rem; font-weight: 600; color: var(--muted); white-space: nowrap; }
th, td { text-align: right; padding: .4rem .5rem; border-bottom: 1px solid var(--line); }
th:first-child, td:first-child { text-align: left; }
.muted { color: var(--muted); font-size: .75rem; }
.listing td, .listing th { text-align: left; vertical-align: top; }
"""

_HEADERS = ("copied", "edited", "wrong", "unjudged", "never shown", "too quiet", "rate")


def _rate_cell(tally: Tally) -> str:
    """The rate's cell as HTML: the percentage, then the count smaller and muted.

    Only numbers and fixed text go in, so nothing needs escaping.
    """
    rate = tally.rate
    if rate is None:
        return '<span class="muted">no rate</span>'
    return f'{rate * 100:.0f}% <span class="muted">{tally.copied} of {tally.judged}</span>'


def _row(label: str, tally: Tally, note: str = "") -> str:
    cells = (
        tally.copied,
        tally.edited,
        tally.wrong,
        tally.unjudged,
        tally.never_shown,
        tally.quiet,
    )
    tail = f' <span class="muted">{html.escape(note)}</span>' if note else ""
    return (
        f"<tr><td>{html.escape(label)}{tail}</td>"
        + "".join(f"<td>{n}</td>" for n in cells)
        + f"<td>{_rate_cell(tally)}</td></tr>"
    )


def _table(title: str, rows: dict[str, Tally], measured_note: bool = False) -> str:
    head = "".join(f"<th>{h}</th>" for h in _HEADERS)
    body = "".join(
        _row(
            label,
            tally,
            "measured" if measured_note and label in (MEASURED_MODEL, MEASURED_MODEL_OPENROUTER) else "",
        )
        for label, tally in rows.items()
    )
    return (
        f"<h3>{html.escape(title)}</h3>"
        f"<table><thead><tr><th>{html.escape(title)}</th>{head}</tr></thead>"
        f"<tbody>{body}</tbody></table>"
    )


def _late_sentence(late: int) -> str:
    """What the summary says about late judgments; nothing when there were none.

    A record with no late judgment reads exactly as it did before they existed
    (#474), so the sentence is absent rather than saying zero.
    """
    if late == 0:
        return ""
    return f" {late} of the counted judgments came late (given after the first one, within the hour)."


def _section(section: Section, empty_line: str, listed: Sequence[Dictation] = ()) -> str:
    out = [f"<h2>{html.escape(section.title)}</h2>"]
    if section.total == 0:
        out.append(f"<p>{html.escape(empty_line)}</p>")
        return "".join(out)
    out.append(
        f"<p>{section.total} dictation(s), of which {section.nothing_to_judge} ended with "
        f"nothing to judge (empty, a transcription error, no cleanup key, or text the clipboard refused) and are left "
        f"out of the tables. {section.not_judged_yet} not judged yet (no judgment "
        f"has been filed for them) and left out of the rate. "
        f"{section.quiet_all} recording(s) were too quiet."
        f"{_late_sentence(section.overall.late)}</p>"
    )
    out.append("".join(_table(name, rows, measured_note=name == "Cleanup model")
                       for name, rows in section.tables.items() if rows))
    out.append(_listing(listed))
    return "".join(out)


# --------------------------------------------------------------------------
# The revisions' own section (#638, spec #624)
# --------------------------------------------------------------------------

#: Only on a page that has the section, so a record with no revision gives the
#: page it gave before.  The texts keep their line breaks.
_REVISION_STYLE = (
    "<style>.revisions td:nth-child(n+4) { white-space: pre-wrap; "
    "overflow-wrap: anywhere; }</style>"
)

#: The refusals' names, in the order they are listed.  *Nothing to change* is
#: counted among them: nothing was changed and the user was told so.
_REFUSAL_NAMES = {
    "does_not_fit": "does not fit the text",
    "two_readings": "can be read two ways",
    "one_part": "one part could not be done",
    "question": "a question",
    "new_text": "a new text asked for",
    "empty_result": "would leave no text",
    "nothing_to_change": "nothing to change",
}
_FAILURE_NAMES = {
    "engine_unreachable": "the engine could not be reached",
    "unusable_answer": "the engine's answer could not be used",
}

_REVISION_HEADERS = (
    "model", "instruction", "copied", "edited", "thumbs-down", "unjudged",
    "pasted", "clipboard", "never shown", "not judged yet",
)


def _plain_table(headers: Sequence[str], rows: Iterable[Sequence[str]], css: str = "") -> str:
    """A table of text cells, every one of them escaped here."""
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in row) + "</tr>"
        for row in rows
    )
    opening = f'<table class="{css}">' if css else "<table>"
    return f"{opening}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _judgment_rows(revisions: Sequence[Revision]) -> list[list[str]]:
    """One row per model and way of giving the instruction, over the revisions
    that got a revised text."""
    tallies: dict[tuple[str, str], Counter[str | None]] = {}
    for r in revisions:
        if r.outcome == _REVISED:
            # A pasted one, and one the clipboard took, is filed as never shown
            # and counted as what it is.
            word = r.verdict
            if word == VERDICT_NEVER_SHOWN and r.pasted:
                word = _PASTED
            elif word == VERDICT_NEVER_SHOWN and r.clipboard:
                word = _CLIPBOARD
            tallies.setdefault((r.model, r.instruction_by), Counter())[word] += 1
    words = (
        VERDICT_COPIED, VERDICT_EDITED, VERDICT_WRONG, VERDICT_UNJUDGED,
        _PASTED, _CLIPBOARD, VERDICT_NEVER_SHOWN, None,
    )
    return [
        [model, by, *(str(tally[word]) for word in words)]
        for (model, by), tally in sorted(tallies.items())
    ]


def _revision_listing(revisions: Sequence[Revision]) -> str:
    listed = [r for r in revisions if r.verdict in LISTED_VERDICTS]
    if not listed:
        return ""
    rows = [
        [
            r.stamp,
            ("edited" if r.verdict == VERDICT_EDITED else "thumbs-down")
            + (", judged late" if r.late else ""),
            r.instruction_by,
            r.text,
            r.instruction,
            r.revised_text or "",
            r.edited_text or "",
            r.audio_path,
        ]
        for r in listed
    ]
    headers = (
        "when", "judgment", "instruction by", "picked up", "instruction",
        "revised", "edited", "recording",
    )
    return "<h3>Edited and thumbed down</h3>" + _plain_table(headers, rows, "listing revisions")


def _revision_section(revisions: Sequence[Revision]) -> str:
    """The section, over the whole record; ``""`` with no revision in it."""
    if not revisions:
        return ""
    endings = Counter(r.outcome for r in revisions)
    refusals = [[name, str(endings[case])] for case, name in _REFUSAL_NAMES.items() if endings[case]]
    # Every other ending is a failure, one this page does not know under its
    # own name: dropped, it would be a revision nobody can see.
    failures = [[name, str(endings[case])] for case, name in _FAILURE_NAMES.items() if endings[case]]
    failures += [
        [case, str(n)]
        for case, n in sorted(endings.items())
        if case != _REVISED and case not in _REFUSAL_NAMES and case not in _FAILURE_NAMES
    ]
    out = [
        "<h2>Revisions</h2>",
        _REVISION_STYLE,
        f"<p>{len(revisions)} revision(s) sent to the engine, in the whole record. "
        "They are counted here only, never among the dictations.</p>",
    ]
    judgments = _judgment_rows(revisions)
    if judgments:
        out.append("<h3>Judgments</h3>" + _plain_table(_REVISION_HEADERS, judgments))
    if refusals:
        out.append("<h3>Refusals</h3>" + _plain_table(("refusal", "count"), refusals))
    if failures:
        out.append("<h3>Failures</h3>" + _plain_table(("failure", "count"), failures))
    out.append(_revision_listing(revisions))
    return "".join(out)


def _wrap(body: str) -> str:
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Tersio mirror</title><style>{_STYLE}</style></head><body>{body}</body></html>"
    )


def _intro() -> str:
    return (
        "<h1>How often Tersio got it right</h1>"
        "<p>The rate is copied ÷ (copied + edited + wrong). Unjudged and never shown "
        "dictations are counted beside it and left out of it. An edit is counted as an "
        "edit; this page does not say why you made it.</p>"
        f"<p>The one measured cleanup model is <strong>{html.escape(MEASURED_MODEL)}</strong> "
        f"(<strong>{html.escape(MEASURED_MODEL_OPENROUTER)}</strong> on OpenRouter). "
        "Numbers for any other model rest on nothing but this page.</p>"
    )


def render(record: Record, now: datetime) -> str:
    """The page for *record*, as HTML, with *now* deciding what "the last 30 days" is."""
    if record.unreadable is not None:
        return _wrap(
            "<h1>The record could not be read</h1>"
            f"<p>{html.escape(record.unreadable)}</p>"
            "<p>Nothing was counted. This is not an empty record.</p>"
        )
    if not record.dictations and not record.revisions and record.problems:
        # Lines were there and none could be read: that is not a fresh install.
        return _wrap(
            "<h1>The record could not be read</h1>"
            "<p>The record has lines, but none of them could be read as a dictation.</p>"
            "<p>Nothing was counted. This is not an empty record.</p>"
            + _notes(record)
        )
    if not record.dictations and not record.revisions:
        return _wrap(
            "<h1>The record is empty</h1>"
            "<p>Nothing has been dictated yet, so there is no rate to show. "
            "Dictate something, copy it out of the box, and open this page again.</p>"
            + _notes(record)
        )

    labels = profile_labels(record.dictations)
    since = now - timedelta(days=STRETCH_DAYS)
    recent = [d for d in record.dictations if d.when is not None and d.when >= since]
    recent_section = count(recent, labels, f"The last {STRETCH_DAYS} days")
    whole_section = count(record.dictations, labels, "The whole record")
    return _wrap(
        _intro()
        + _notes(record)
        + _section(
            recent_section, f"Nothing was dictated in the last {STRETCH_DAYS} days.", went_wrong(recent)
        )
        + _section(
            whole_section,
            "Nothing has been dictated." if record.revisions else "The record is empty.",
            went_wrong(record.dictations),
        )
        + _revision_section(record.revisions)
    )


def left_out_note(record: Record) -> str | None:
    """The sentence naming the lines of another kind *record* left out, or ``None``.

    Not one of :attr:`Record.problems`: such a line is not damage, and a record
    of only such lines is empty of dictations, not unreadable (GitHub issue #625).
    """
    if not record.other_kinds:
        return None
    named = ", ".join(f"“{kind}”" for kind in sorted(record.other_kinds))
    return (
        f"{sum(record.other_kinds.values())} line(s) of a kind this page does not "
        f"read ({named}) are not dictations and are left out of the counts."
    )


def _notes(record: Record) -> str:
    notes = record.notes()
    if not notes:
        return ""
    items = "".join(f"<li>{html.escape(p)}</li>" for p in notes)
    return f"<h2>Notes on the record</h2><ul>{items}</ul>"


# --------------------------------------------------------------------------
# Writing and opening
# --------------------------------------------------------------------------


def page_path(record: Path | None = None) -> Path:
    """Where the page goes: Tersio's state directory, beside the record."""
    return (record if record is not None else emplog.log_path()).parent / PAGE_NAME


def build_page(
    *, record: Path | None = None, page: Path | None = None, now: datetime | None = None
) -> Path:
    """Read the record, write the page, and return the page's path.

    Besides its counts the page holds text of things the user said: the raw,
    cleaned and edited text of every edited and thumbed-down dictation it lists
    (:func:`went_wrong`), and the picked-up text, instruction and revised text
    of every edited and thumbed-down revision.  So it is written mode 600, in a directory made mode
    700, for the reason the record is.
    """
    source = record if record is not None else emplog.log_path()
    target = page if page is not None else page_path(source)
    html_text = render(
        read_record(source), now if now is not None else datetime.now().astimezone()
    )
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        os.fchmod(fh.fileno(), 0o600)
        fh.write(html_text)
    return target


#: Makes each scope name unique inside one run.
_scope_serial = itertools.count()

_SCOPE_LAUNCHER = ("systemd-run", "--user", "--scope", "--quiet", "--collect")

#: What starts the opener's process.  A seam, replaced in every test: nothing in
#: ``tests/`` may start a real ``xdg-open``, which would open a real browser.
_spawn = subprocess.Popen


def scope_name(pid: int, serial: int) -> str:
    """The transient scope the opener runs in.  **Never** begins with ``app-``."""
    return f"tersio-mirror-{pid}-{serial}"


def _scope_available() -> bool:
    """Whether systemd can make a scope here: a harmless command run in one.

    ``xdg-open`` cannot ask this question, because systemd refusing the scope
    and ``xdg-open`` failing after it opened the page both end as a non-zero
    exit.  A probe that does not start, is refused, or is still running when the
    wait ends counts as no scope: the caller then runs a plain ``xdg-open``.
    """
    probe = [
        *_SCOPE_LAUNCHER,
        f"--unit={scope_name(os.getpid(), next(_scope_serial))}",
        "--",
        "true",
    ]
    try:
        return _run(probe) == 0
    except FileNotFoundError:
        return False


def xdg_open(page: Path) -> None:
    """Open *page* with the desktop's own opener, in a control group of its own.

    **Blocking, up to** :data:`OPEN_WAIT_S`, so call it off the event loop
    (:meth:`tersio.tray.Tray.clicked` does).  Raises :class:`MirrorError` when
    nothing could open the page; the page is on disk either way and the message
    says where.

    **Exactly one** ``xdg-open`` runs per call, on every road (issue #195).
    ``xdg-open`` can exit non-zero after it has already opened the page, so its
    exit code is never a reason to run it again: a second tab is worse than a
    click that has to be repeated.  Whether a scope can be made is asked first,
    by :func:`_scope_available`.  Where it cannot, ``xdg-open`` runs plain with
    a warning saying what was given up, the way ``wl-copy`` does
    (``docs/internals/delivery-and-startup.md``): a page that opens beats a unit systemd miscounts.
    """
    if _scope_available():
        argv = [
            *_SCOPE_LAUNCHER,
            f"--unit={scope_name(os.getpid(), next(_scope_serial))}",
            "--",
            "xdg-open",
            str(page),
        ]
    else:
        logger.warning(
            "systemd could not make a scope, so xdg-open is being run without a control "
            "group of its own: the browser it starts stays in Tersio's unit."
        )
        argv = ["xdg-open", str(page)]
    try:
        code = _run(argv)
    except FileNotFoundError as exc:
        raise MirrorError(
            f"xdg-open is not installed, so the mirror was not opened. "
            f"The page is at {page}."
        ) from exc
    if code not in (0, None):
        raise MirrorError(
            f"xdg-open exited {code}, so the mirror was not opened. The page is at {page}."
        )


def _run(argv: Sequence[str]) -> int | None:
    """Start *argv* and wait for it; ``None`` means it was still running when the wait ended."""
    proc = _spawn(
        list(argv),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        return proc.wait(timeout=OPEN_WAIT_S)
    except subprocess.TimeoutExpired:
        logger.debug("xdg-open is still running after %.0f s; leaving it", OPEN_WAIT_S)
        return None


def open_mirror(
    opener: Callable[[Path], None] | None = None,
    *,
    record: Path | None = None,
    page: Path | None = None,
    now: datetime | None = None,
) -> Path:
    """Build the page and hand its path to *opener* (default :func:`xdg_open`).

    The one call the tray's menu item makes.  Blocking, so it runs on a thread.
    """
    built = build_page(record=record, page=page, now=now)
    (opener if opener is not None else xdg_open)(built)
    return built


__all__ = [
    "LISTED_VERDICTS",
    "NOTHING_TO_JUDGE",
    "PAGE_NAME",
    "STRETCH_DAYS",
    "MirrorError",
    "Record",
    "Revision",
    "build_page",
    "open_mirror",
    "page_path",
    "read_record",
    "render",
    "went_wrong",
    "xdg_open",
]
