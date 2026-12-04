"""What the history shows: every past dictation whose text reached the user (#475).

The **history** is the part of Tersio's window, beside the profiles, that lists
past dictations newest first so the user can copy one again or play it back
(``GLOSSARY.md``, ADR-0014).  This module is its **pure view**, the way
:func:`tersio.profile_window.view` is the profile window's: :func:`build` takes
a :class:`tersio.mirror.Record`, the time and a :class:`Filter`, and returns
plain data.  It draws nothing, reads no file but the recordings' directory, and
writes nothing.  The drawing is :mod:`tersio.desktop.profile_window_gtk`, and
what a press does is :mod:`tersio.history_window`.

**The record is read by the mirror's own reader** (:func:`tersio.mirror.read_record`),
never a second parser: the history sees the same dictations, under the same
last judgment, that the mirror counts.

**What is listed.**  A dictation whose text reached the user: not an empty one,
a failed transcription, a cleaned dictation with no key or with the own server
unreachable, and not one the clipboard refused (``Dictation.judged_at_all`` is
the one place that says so).  The text is the one the user ended with: their
edit whenever the record holds one, whatever judgment came last (a late
thumbs-down after an edit keeps it), otherwise the cleaned text for a cleaned
outcome and the heard text for a raw one.  A row whose text is blank has
nothing to copy and is left out.

**Every row carries its current judgment and whether it is *fresh*** so that the
drawing can offer what a fresh row allows (#476): to edit its text and to thumb
it down (:attr:`HistoryRow.can_be_edited`, :attr:`HistoryRow.can_be_thumbed_down`).
*Fresh* is asked of the late rule (:func:`tersio.verdict.late_move`), never decided
here: the window of an hour has one home.  **It is a hint for the drawing, read at
the moment the list was built:** whether a press judges is decided again at the
press (:class:`tersio.history_window.HistoryPart`).

**Periods are calendar days in the clock's own time zone.**  *Today* is today's
date.  *The last seven days* are today and the six dates before it: seven
calendar days, so a dictation from six midnights ago is in and one from seven is
out.  *Two dates* are both ends inclusive, each a whole day.  A dictation whose
time cannot be read has no day to be in, so it is left out and the view says how
many (:attr:`HistoryView.problem`).

**A dictation's day is read in the clock's zone at the dictation's own moment.**
A clock that names a zone (``ZoneInfo``) is used as it is.  The window's clock is
``datetime.now().astimezone()``, which is only a fixed offset (+01:00 in a
Stockholm winter) and knows nothing of summer time; when that offset is the one
this machine's own zone has right now, the machine's zone stands in for it, so a
line stamped ``00:30+02:00`` in July is still on its July day when looked up in
December.  A fixed offset the machine does not have is taken as it is.
"""
from __future__ import annotations

import dataclasses
import enum
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from tersio.emplog import VERDICT_EDITED, VERDICT_UNJUDGED, VERDICT_WRONG
from tersio.mirror import Dictation, Record
from tersio.verdict import late_move

#: How many rows the drawing puts on screen at most.  A year of dictating is
#: tens of thousands of rows and a widget each would freeze the window; the view
#: holds them all (a search or a period reaches any of them) and says how many
#: are not drawn.
SHOWN_AT_MOST = 200

#: How many calendar days *the last seven days* reaches, today included.
LAST_DAYS = 7

#: A row's mode, as the user reads it: what the text *is*.
RAW = "raw"
CLEANED = "cleaned"
TRANSLATED = "translated"

#: The outcomes' endings that say which text was delivered
#: (:data:`tersio.pipeline.OUTCOMES`): ``boxed_cleaned``, ``pasted_cleaned``,
#: ``clipboard_cleaned`` carry the cleaned text; every ``…_raw`` outcome, the
#: fallbacks included, the heard text.
_CLEANED_ENDING = "_cleaned"
_RAW_ENDING = "_raw"

#: What the view says when two dates are in the wrong order.
DATES_REVERSED = "The first date is after the last one, so nothing can be in between."

#: The date format the two dates are typed in.
DATE_HINT = "YYYY-MM-DD"


class Period(enum.Enum):
    """The period the history is narrowed to."""

    ALL = "All"
    TODAY = "Today"
    LAST_SEVEN_DAYS = "Last seven days"
    DATES = "Two dates"


@dataclasses.dataclass(frozen=True)
class Filter:
    """What the user has chosen to narrow the history by.

    *first* and *last* are read only for :attr:`Period.DATES`; either may be
    ``None`` for an open end.  *words* is matched without regard to case; an
    empty one matches everything.
    """

    period: Period = Period.ALL
    first: "date | None" = None
    last: "date | None" = None
    words: str = ""


@dataclasses.dataclass(frozen=True)
class HistoryRow:
    """One past dictation, as the history lists it."""

    #: The dictation's own timestamp: what a press names it by.
    stamp: str
    when: datetime
    #: The text the user ended with.
    text: str
    #: What was heard, or ``sv → en`` for a translation.
    language: str
    #: :data:`RAW`, :data:`CLEANED` or :data:`TRANSLATED`, by what the text is.
    mode: str
    #: The judgment that stands, as the record has it; ``None`` when no
    #: judgment line points at the dictation yet.
    judgment: "str | None"
    #: Whether the dictation is young enough for a late judgment: its age
    #: alone, asked of :func:`tersio.verdict.late_move` with an unjudged
    #: dictation moving to *wrong*.  It says nothing of the judgment that
    #: stands, so an already-wrong row is fresh too.  Set when the list is built;
    #: a press decides again (#476).
    fresh: bool
    #: Whether the judgment that stands came late.
    late: bool
    #: Where the recording would be, and whether it is still there.
    audio_path: str
    recording: bool

    @property
    def when_words(self) -> str:
        """The time as the list shows it: the date and the minute in the offset
        the line itself was written with.  The periods read the day in the
        clock's zone instead (:func:`day_of`), so across a change of summer time
        a row can show another date than the period it was filed under."""
        return self.when.strftime("%Y-%m-%d %H:%M")

    @property
    def can_be_edited(self) -> bool:
        """Whether the drawing offers this row's text for editing: it is fresh
        and the rule lets its judgment move to *edited* (a thumbed-down or
        never-shown row cannot, and neither can a row no judgment line points at
        yet).  Asked of :func:`tersio.verdict.late_move` with no age, so the
        table has one home; the press asks again with the real age."""
        return self.fresh and late_move(self.judgment, VERDICT_EDITED, timedelta(0)).allowed

    @property
    def can_be_thumbed_down(self) -> bool:
        """Whether the drawing offers thumbs-down on this row: it is fresh and
        the rule lets its judgment move to *wrong*.  Never-shown rows can; a row
        already thumbed down cannot, and neither can one with no judgment line
        yet."""
        return self.fresh and late_move(self.judgment, VERDICT_WRONG, timedelta(0)).allowed


@dataclasses.dataclass(frozen=True)
class HistoryView:
    """The whole history: the rows that match, newest first, and what to say.

    *total* is how many dictations the history lists before the filter, so an
    empty answer can say whether there is nothing at all or nothing that matches.
    """

    rows: "tuple[HistoryRow, ...]" = ()
    total: int = 0
    #: A line about what the record could not give, or what the filter cannot
    #: mean; ``None`` when there is nothing to say.
    problem: "str | None" = None

    @property
    def shown(self) -> "tuple[HistoryRow, ...]":
        """The rows the drawing puts on screen: the newest :data:`SHOWN_AT_MOST`."""
        return self.rows[:SHOWN_AT_MOST]

    @property
    def hidden(self) -> int:
        """How many matching rows are not drawn."""
        return max(0, len(self.rows) - SHOWN_AT_MOST)


def parse_date(words: str) -> "date | None":
    """The date typed as ``YYYY-MM-DD``, ``None`` for nothing typed.

    Raises :class:`ValueError` for anything else, so the caller can say that the
    date was not understood rather than read it as an open end.
    """
    words = words.strip()
    if not words:
        return None
    try:
        return date.fromisoformat(words)
    except ValueError as exc:
        raise ValueError(f"{words!r} is not a date; write it as {DATE_HINT}") from exc


def delivered_text(dictation: Dictation) -> "str | None":
    """The text that reached the user for *dictation*, their edit if they made one.

    ``None`` when the dictation's outcome names neither text.
    """
    if dictation.edited_text is not None:
        return dictation.edited_text
    if dictation.outcome.endswith(_CLEANED_ENDING):
        return dictation.cleaned_text
    if dictation.outcome.endswith(_RAW_ENDING):
        return dictation.raw_text
    return None


def mode_of(dictation: Dictation) -> str:
    """What the delivered text is: a translation, a cleaned text or the raw one."""
    if dictation.target_language is not None:
        return TRANSLATED
    return CLEANED if dictation.outcome.endswith(_CLEANED_ENDING) else RAW


def day_of(moment: datetime, now: datetime) -> date:
    """The calendar day *moment* falls on, in the clock *now*'s zone at *moment*.

    See the module docstring: a fixed-offset clock that is this machine's own
    offset right now stands for the machine's zone.
    """
    zone = now.tzinfo
    if isinstance(zone, timezone) and now.astimezone().utcoffset() == now.utcoffset():
        return moment.astimezone().date()
    return moment.astimezone(zone).date()


def _days(narrowed: Filter, now: datetime) -> "tuple[date | None, date | None] | str":
    """The first and last date the filter reaches, ends inclusive, or the words
    saying the dates make no sense."""
    today = day_of(now, now)
    if narrowed.period is Period.TODAY:
        return today, today
    if narrowed.period is Period.LAST_SEVEN_DAYS:
        return today - timedelta(days=LAST_DAYS - 1), today
    if narrowed.period is Period.DATES:
        if (
            narrowed.first is not None
            and narrowed.last is not None
            and narrowed.first > narrowed.last
        ):
            return DATES_REVERSED
        return narrowed.first, narrowed.last
    return None, None


def _recordings_in(directory: Path, kept: "dict[Path, frozenset[str]]") -> "frozenset[str]":
    """The file names in *directory*, listed once however many rows ask."""
    if directory not in kept:
        try:
            kept[directory] = frozenset(os.listdir(directory))
        except FileNotFoundError:
            kept[directory] = frozenset()
    return kept[directory]


def build(
    record: Record, now: datetime, narrowed: "Filter | None" = None
) -> HistoryView:
    """The history for *record* at *now*, narrowed by *narrowed*.

    *now* must carry a time zone: the days are its days.  Never raises for what
    the record holds; a line it could not read is the record's own note, which
    the mirror page says and this view does not repeat.
    """
    narrowed = narrowed if narrowed is not None else Filter()
    days = _days(narrowed, now)
    if isinstance(days, str):
        return HistoryView(problem=days)
    first, last = days
    needle = narrowed.words.strip().casefold()

    listed = 0
    unreadable_time = 0
    unknown_ending = 0
    kept: "list[tuple[Dictation, str]]" = []
    # Newest first, and for two with one time the later line of the file first:
    # the sort below is stable, so it keeps the order it is given.
    for dictation in reversed(record.dictations):
        if not dictation.judged_at_all:
            continue
        text = delivered_text(dictation)
        if text is None:
            unknown_ending += 1
            continue
        if not text.strip():
            continue
        if dictation.when is None:
            unreadable_time += 1
            continue
        listed += 1
        if first is not None or last is not None:
            day = day_of(dictation.when, now)
            if (first is not None and day < first) or (last is not None and day > last):
                continue
        if needle and needle not in text.casefold():
            continue
        kept.append((dictation, text))
    kept.sort(key=lambda pair: pair[0].when, reverse=True)

    present: "dict[Path, frozenset[str]]" = {}
    rows = []
    for dictation, text in kept:
        audio = Path(dictation.audio_path)
        age = now - dictation.when
        rows.append(
            HistoryRow(
                stamp=dictation.stamp,
                when=dictation.when,
                text=text,
                language=dictation.language_row,
                mode=mode_of(dictation),
                judgment=dictation.verdict,
                # The rule's own answer, never a comparison of ours: could a
                # dictation of this age still be thumbed down?  Whatever it
                # holds, the table lets every judgment but a final one move to
                # that, so the answer is the age's alone.
                fresh=late_move(VERDICT_UNJUDGED, VERDICT_WRONG, age).allowed,
                late=dictation.late,
                audio_path=str(audio),
                recording=audio.name in _recordings_in(audio.parent, present),
            )
        )

    notes = []
    if unreadable_time:
        notes.append(
            f"{unreadable_time} dictation(s) have a time that could not be read and "
            "are not listed."
        )
    if unknown_ending:
        notes.append(
            f"{unknown_ending} dictation(s) ended in a way this list does not know "
            "and are not listed."
        )
    return HistoryView(
        rows=tuple(rows), total=listed, problem=" ".join(notes) or None
    )


__all__ = [
    "CLEANED",
    "DATES_REVERSED",
    "DATE_HINT",
    "LAST_DAYS",
    "RAW",
    "SHOWN_AT_MOST",
    "TRANSLATED",
    "Filter",
    "HistoryRow",
    "HistoryView",
    "Period",
    "build",
    "day_of",
    "delivered_text",
    "mode_of",
    "parse_date",
]
