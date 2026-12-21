"""What the history shows: every past dictation and revision whose text reached
the user (#475, #638).

The **history** is the part of Tersio's window, beside the profiles, that lists
past dictations newest first so the user can copy one again or play it back
(``GLOSSARY.md``, ADR-0014).  This module is its **pure view**, the way
:func:`tersio.profile_window.view` is the profile window's: :func:`build` takes
a :class:`tersio.mirror.Record`, the time and a :class:`Filter`, and returns
plain data.  It draws nothing, reads no file but the recordings' directory, and
writes nothing.  The drawing is :mod:`tersio.desktop.history_page_gtk`, and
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

**A revision is a row too** (#638, spec #624), marked :data:`REVISION`: the
revised text or the user's edit of it, and ``Instruction: `` and the
instruction under it.  Never the picked-up text.  A refusal, a failure and a
revision never shown have no row, but a pasted one does, though it is filed as
never shown (``Revision.reached_the_user`` says so).  It
has no language tag, and the search reads its instruction as it reads a
dictation's heard line.

**What Whisper heard is shown too, when it differs from that text**
(:func:`heard_line`, #573): the row's *heard line*.  The search reads the row's
text and its heard line, and nothing the row does not show, so every row a
word keeps has the word on screen.  That rule has one home, :func:`row_matches`,
which the window's own narrowing asks too (#574).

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
many (:attr:`HistoryView.problem`).  The period's days have one home,
:func:`period_days`, and so does whether a dictation is on them, :func:`on_days`;
the window's own narrowing asks both (#576).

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
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

from tersio.emplog import VERDICT_EDITED, VERDICT_UNJUDGED, VERDICT_WRONG
from tersio.mirror import Dictation, Record, Revision
from tersio.verdict import LATE_WINDOW, late_move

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
#: The mark on a revision's row, where a dictation's says what its text is.
REVISION = "Revision"

#: What a revision row's second line starts with, before the instruction.
INSTRUCTION_PREFIX = "Instruction: "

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

#: What a row's heard line starts with, before what Whisper heard (#573).
HEARD_PREFIX = "Heard: "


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
    ``None`` for an open end.  *words* is matched without regard to case, in a
    row's text or its heard line; an empty one matches everything.
    """

    period: Period = Period.ALL
    first: "date | None" = None
    last: "date | None" = None
    words: str = ""


@dataclasses.dataclass(frozen=True)
class HistoryRow:
    """One past dictation or revision, as the history lists it."""

    #: The dictation's own timestamp: what a press names it by.
    stamp: str
    when: datetime
    #: The text the user ended with.
    text: str
    #: What was heard, or ``sv → en`` for a translation; ``""`` for a revision.
    language: str
    #: :data:`RAW`, :data:`CLEANED` or :data:`TRANSLATED`, by what the text is;
    #: :data:`REVISION` for a revision.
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
    #: What Whisper heard, when it differs from :attr:`text`; ``None`` when the
    #: row shows no heard line (:func:`heard_line`, #573).
    heard: "str | None"
    #: The instruction of a revision; ``None`` for a dictation.
    instruction: "str | None" = None
    #: A revision whose instruction was typed: it never had a recording, so its
    #: row says nothing in *Play*'s place.
    never_recorded: bool = False

    @property
    def under_words(self) -> "str | None":
        """The line under the text: a revision's instruction, otherwise the
        heard line; ``None`` for neither."""
        if self.instruction is not None:
            return INSTRUCTION_PREFIX + self.instruction
        return self.heard_words

    @property
    def searched_under(self) -> "str | None":
        """What of :attr:`under_words` the search reads: all but the prefix."""
        return self.heard if self.instruction is None else self.instruction

    @property
    def heard_words(self) -> "str | None":
        """The heard line as the row shows it, ``Heard: `` and what was heard;
        ``None`` when the row has none."""
        return None if self.heard is None else HEARD_PREFIX + self.heard

    @property
    def when_words(self) -> str:
        """The time as the list shows it: the date and the minute in the offset
        the line itself was written with.  The periods read the day in the
        clock's zone instead (:func:`day_of`), so across a change of summer time
        a row can show another date than the period it was filed under."""
        return self.when.strftime("%Y-%m-%d %H:%M")

    @property
    def deadline_words(self) -> str:
        """What an editable row says about when its text stops being changeable:
        ``Can be changed until HH:MM``, the dictation's own time plus
        :data:`tersio.verdict.LATE_WINDOW`, in the offset the line was written
        with (as :attr:`when_words`), never the clock's zone or the time now.  A
        deadline after midnight shows only its ``HH:MM``."""
        return "Can be changed until " + (self.when + LATE_WINDOW).strftime("%H:%M")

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


def row_matches(text: str, heard: "str | None", words: str) -> bool:
    """Whether a row showing *text*, and *heard* as its heard line, is kept by the
    search for *words* as the user typed them (#573, #574).

    The search's one home: :func:`build` asks it, and so does the window, which
    narrows rows it already built (:func:`tersio.history_window._narrow`).  The
    words are set apart from the spaces round them and matched without regard to
    case, as one piece, in the text or in the heard line: only what the row
    shows, so every row a word keeps has the word on screen.  Empty words match
    every row.
    """
    needle = words.strip().casefold()
    if not needle:
        return True
    return needle in text.casefold() or (heard is not None and needle in heard.casefold())


def heard_line(dictation: Dictation, text: str) -> "str | None":
    """What Whisper heard for *dictation*, when the row showing *text* should say it (#573).

    The raw text, when there is one with something in it and it differs from
    *text* once the spaces and line breaks around both are set aside (and given
    without them): a cleaned
    dictation the cleanup changed, a translation (the Swedish that was heard),
    a raw dictation the user edited.  ``None`` otherwise, so a raw dictation
    nobody edited, or one the cleanup left as it was, shows its text once.
    """
    if dictation.raw_text is None:
        return None
    heard = dictation.raw_text.strip()
    if not heard or heard == text.strip():
        return None
    return heard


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
    return _day_reader(now)(moment)


def _day_reader(now: datetime) -> "Callable[[datetime], date]":
    """:func:`day_of` for the clock *now*, with the zone decided once, so a
    list of thousands of rows does not decide it again for each (#487)."""
    zone = now.tzinfo
    if isinstance(zone, timezone) and now.astimezone().utcoffset() == now.utcoffset():
        return lambda moment: moment.astimezone().date()
    return lambda moment: moment.astimezone(zone).date()


def period_days(narrowed: Filter, now: datetime) -> "tuple[date | None, date | None] | str":
    """The first and last date *narrowed*'s period reaches at *now*, ends
    inclusive and either one ``None`` for an open end, or :data:`DATES_REVERSED`
    when the two dates are in the wrong order.

    The period rule's one home: :func:`build` asks it, and so does the window,
    which narrows rows it already built (:func:`tersio.history_window._narrow`,
    #576).  *Today* is :func:`day_of` *now* itself.
    """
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


def on_days(
    now: datetime, first: "date | None", last: "date | None"
) -> "Callable[[datetime], bool]":
    """The test a dictation's moment passes when :func:`day_of` at *now* puts it
    between *first* and *last*, both inclusive; a ``None`` end is open.

    The day rule's one home, beside :func:`period_days`: :func:`build` and the
    window's narrowing both ask it (#576).  It is built once per list, because
    the clock's zone is decided once.
    """
    if first is None and last is None:
        return lambda moment: True
    day_of_moment = _day_reader(now)

    def kept(moment: datetime) -> bool:
        day = day_of_moment(moment)
        return (first is None or day >= first) and (last is None or day <= last)

    return kept


def _recordings_in(directory: str, kept: "dict[str, frozenset[str]]") -> "frozenset[str]":
    """The file names in *directory*, listed once however many rows ask."""
    if directory not in kept:
        try:
            # A bare file name sits in the working directory, which listdir
            # does not accept as "".
            kept[directory] = frozenset(os.listdir(directory or os.curdir))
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
    days = period_days(narrowed, now)
    if isinstance(days, str):
        return HistoryView(problem=days)
    kept_by_days = on_days(now, *days)

    listed = 0
    unknown_ending = 0
    kept: "list[tuple[Dictation | Revision, str, str | None]]" = []
    for revision in reversed(record.revisions):
        if not revision.reached_the_user:
            continue
        text = revision.edited_text
        if text is None:
            text = revision.revised_text
        if not text.strip():
            continue
        listed += 1
        if kept_by_days(revision.when) and row_matches(
            text, revision.instruction, narrowed.words
        ):
            kept.append((revision, text, None))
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
        listed += 1
        if not kept_by_days(dictation.when):
            continue
        heard = heard_line(dictation, text)
        if not row_matches(text, heard, narrowed.words):
            continue
        kept.append((dictation, text, heard))
    kept.sort(key=lambda entry: entry[0].when, reverse=True)

    present: "dict[str, frozenset[str]]" = {}
    rows = []
    for item, text, heard in kept:
        revised = isinstance(item, Revision)
        directory, name = os.path.split(item.audio_path)
        age = now - item.when
        rows.append(
            HistoryRow(
                stamp=item.stamp,
                when=item.when,
                text=text,
                language="" if revised else item.language_row,
                mode=REVISION if revised else mode_of(item),
                instruction=item.instruction if revised else None,
                never_recorded=revised and not item.audio_path,
                judgment=item.verdict,
                # The rule's own answer, never a comparison of ours: could a
                # dictation of this age still be thumbed down?  Whatever it
                # holds, the table lets every judgment but a final one move to
                # that, so the answer is the age's alone.
                fresh=late_move(VERDICT_UNJUDGED, VERDICT_WRONG, age).allowed,
                late=item.late,
                audio_path=item.audio_path,
                # A typed instruction has no recording and no path to one.
                recording=bool(name) and name in _recordings_in(directory, present),
                heard=heard,
            )
        )

    notes = []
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
    "HEARD_PREFIX",
    "INSTRUCTION_PREFIX",
    "LAST_DAYS",
    "RAW",
    "REVISION",
    "SHOWN_AT_MOST",
    "TRANSLATED",
    "Filter",
    "HistoryRow",
    "HistoryView",
    "Period",
    "build",
    "day_of",
    "delivered_text",
    "heard_line",
    "mode_of",
    "on_days",
    "parse_date",
    "period_days",
    "row_matches",
]
