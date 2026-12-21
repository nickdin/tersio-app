"""What the user made of a dictation, and the one place that is decided.

``~/.local/state/tersio/empirics.jsonl`` records every dictation.  Until GitHub
issue #42 it labelled almost none of them: there was one gesture, *that one was
wrong*, and a dictation nobody pressed it for was indistinguishable from a
dictation nobody had looked at.  Since #42 **every dictation ends in exactly
one of five judgments**, and this module is where which one is decided.

**Several roads reach the user with no box**, and the review of ``4c5af35..HEAD``
is where that was noticed rather than assumed: ``paste_into_focused_window``
replaces the box with a paste; a dictation stranded by a lost release with
pasting on goes straight to the clipboard (GitHub issues #55 and #152); a box
that could not be drawn falls back to the clipboard; and a presenter that
raised leaves the pipeline to put the text there itself (issue #155).  All of
them end with the fifth judgment, below (GitHub issue #102).  **Three endings
get no judgment at all**, because no text reached the user to judge: an empty
dictation, a transcription error, and a cleaned dictation with no key.

The five
--------
:data:`~tersio.emplog.VERDICT_COPIED`
    Copied out of the box unchanged.  That one was right, and it needs no
    interpretation.
:data:`~tersio.emplog.VERDICT_EDITED`
    Changed in the box and then copied — ``GLOSSARY.md``'s *correction*.  The
    sentence is stored.  It is a **candidate** for the right answer and not the
    right answer: an edit has two causes that look identical here, Tersio
    mishearing and the user changing their mind, and only the first is something
    the cleanup could have got right.  Telling them apart is the eval loop's
    job, from the raw text, the cleaned text, the edit and the audio the log
    already holds together.
:data:`~tersio.emplog.VERDICT_WRONG`
    Thumbs-down: wrong, and the user is not going to fix it.  The button on the
    box, or ``Ctrl+Alt+B``.
:data:`~tersio.emplog.VERDICT_UNJUDGED`
    Nobody said anything: a newer dictation replaced the box, or the user threw
    it away with *Dismiss*.  An honest absence, which the eval loop skips.

.. _never_shown:

:data:`~tersio.emplog.VERDICT_NEVER_SHOWN`
    Never put in front of the user to judge — pasted, or put on the clipboard
    by any road (stranded with pasting on, a box that could not be drawn, the
    pipeline's own rescue).  **About the judgment surface, not about delivery**: the user got
    their text and was shown no box to say anything about it.  It is filed
    **late** (:meth:`Marker.never_shown`, :meth:`Marker.flush_never_shown`), when
    a newer dictation is logged or the run ends, so that ``Ctrl+Alt+B`` pressed
    in between still judges the dictation first and it ends in exactly one
    judgment.

There is deliberately **no thumbs-up**.  Copying an unedited sentence already
says it was right, and a second way to say the same thing costs a decision every
single time.

Why it is worth a module of its own
-----------------------------------
A loop that improves itself needs two things in the product — a trace log that
is always on, and a feedback signal that lands next to the trace.  Without the signal the bench is something
somebody runs when they feel like it, and the corpus only grows when a human
remembers a failure and types it in.  GitHub issue #35 built the first half of
this, #42 the rest; #26 is the bench that consumes it.

**Deliberately not part of** :class:`tersio.daemon.Dictation`.  That class
sequences one microphone across two hotkeys and is the part of Tersio that has
to be read most carefully; a judgment has nothing to do with the microphone and
changes for entirely different reasons.

Which dictation is being judged, and why that is one fact
---------------------------------------------------------
Two things can start a judgment and they used to disagree about what they were
judging.  :meth:`Marker.remember` is told every dictation the log writes —
``empty`` and ``transcription_error`` included — while the **box** deliberately
goes on showing the previous dictation through those endings (:mod:`tersio.box`,
:meth:`~tersio.box.BoxPresenter.ended`).  So an accidental empty press while the
user was reading a sentence in the box moved the mark key onto the empty one,
and ``Ctrl+Alt+B`` filed a verdict against a dictation that was not on screen.
Found by the review of GitHub issue #41 and recorded on #42 as the confusion
this ticket is chartered to remove.

The rule now, in one sentence: **judge what the user is looking at, and only
when there is nothing on screen judge the last dictation that was logged.**
There is a third state and it is not a footnote: a box is drawn before its log
line is written, so for the length of one disk write there is a box nobody can
name.  :meth:`box_opening` is what says so, and ``Ctrl+Alt+B`` answers *not yet*
there rather than judging the dictation the box replaced.
:meth:`showing` is the box saying what is up; :meth:`remember` is the daemon
saying what was written.  Both live here, so the two can never be read from
different objects and drift apart.

Claiming, and why a press claims before it writes
-------------------------------------------------
A copy press crosses from the drawing's thread onto Tersio's event loop before
it reaches the clipboard, and a dictation can finish inside that crossing.  The
replaced box's judgment would then be written *first* — as
:data:`~tersio.emplog.VERDICT_UNJUDGED`, because nothing had been recorded yet —
and the copy that the user actually made would arrive to find its dictation
already judged.  So a press **claims** its dictation on the spot
(:meth:`claim`), synchronously and with no I/O, and the replacement then leaves
it alone.  A press that achieved nothing gives the claim back
(:meth:`release`), the same way a failed mark always has.

What it deliberately does not do
--------------------------------
**It never asks why.**  Issue #26's rule, restated by #42 and unchanged by it: a
program that demands an explanation at the moment something annoyed the user is
a program the user stops signalling to.  An unexplained judgment is worth
having; a nagged-for one is not.
:func:`tersio.emplog.write_verdict` accepts a *reason* for a later caller that
has one to offer; nothing here supplies it.

**It reads nothing back.**  The review window and the eval loop are the readers
and both are later milestones.  What this module owes them is a complete,
honest record.
"""
from __future__ import annotations

import collections
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from tersio.emplog import (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_NEVER_SHOWN,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
    write_verdict,
)
from tersio.exception_text import exception_text

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)

#: How many dictations' judgments :class:`Marker` keeps in mind.  An hour of
#: dictating is far fewer; the bound is only so the dictionary cannot grow.
_REMEMBERED = 64

#: How many claims before the newest :class:`Marker` remembers (GitHub issue #678).
CLAIMS_REMEMBERED = 64


def _local_now() -> datetime:
    return datetime.now().astimezone()

#: Said when the mark was written.  Short, because it is a confirmation and not
#: news: the user already knows what they pressed.
MARKED = "Marked as wrong"

#: Said when there is nothing to mark yet in this run.
NOTHING_YET = "No dictation to mark yet"

#: Said when this dictation already carries a judgment.
ALREADY = "That one is already judged"

#: Said when the latest dictation is past :data:`LATE_WINDOW` and so can no longer
#: be judged.  Names the reason, because the key that answers it did nothing and
#: a press that does nothing without saying why reads as a key that is broken.
TOO_OLD = "That dictation is over an hour old, so it can no longer be judged"

#: Said when a late judgment landed that is not a thumbs-down: the history's
#: copy and edit (:meth:`Marker.judge_late`).  The key's own thumbs-down says
#: :data:`MARKED`.
LATE_JUDGED = "Judgment updated"

#: Said when nothing could be written: the log refused the write, or the late
#: road could not read the dictation's stamp as a time and so wrote nothing (no
#: write was tried).  It names the failure rather than staying quiet: a user who believes a mark landed stops pressing the key, and
#: the signal dies without anyone noticing.
NOT_WRITTEN = "The mark could not be written — see the log"

# ----------------------------------------------------------------------
# The late move: what may still change, and for how long
# ----------------------------------------------------------------------

#: How long after a dictation its judgment may still be given or changed.  **One
#: constant, measured from the dictation's own timestamp** in the record and
#: never from when its box closed (ADR-0014): a dictation judged late is judged
#: while the user still knows what it should have been, and an hour is as far as
#: that reaches.  The thumbs-down key uses this value and so does the history
#: (#476, through :meth:`Marker.judge_late` and, for a waiting note,
#: :meth:`Marker.judge_wrong_filing_waiting_note`); there is no second copy of it.
LATE_WINDOW = timedelta(minutes=60)


class LateRefusal(Enum):
    """Why a late move is refused."""

    #: The dictation is :data:`LATE_WINDOW` old or older.
    TOO_OLD = "too old"
    #: A thumbs-down is final: nothing moves it (ADR-0014).
    FINAL = "final"
    #: The move is not one the current judgment allows, or the current judgment
    #: is not one a late move starts from.
    NOT_A_MOVE = "not a move"


@dataclass(frozen=True)
class LateMove:
    """The answer to "may this dictation's judgment move to that one now?".

    ``allowed`` and ``refusal`` are two views of one fact: a refusal exists
    exactly when the move is not allowed.
    """

    allowed: bool
    refusal: LateRefusal | None = None


#: What each current judgment may move to late.  *edited* to *edited* is Nicklas's
#: decision of 2026-12-02: a newer edit replaces the older one in the mirror, and
#: both stay in the record.  *wrong* has no row because it moves nowhere.
LATE_MOVES: dict[str, frozenset[str]] = {
    VERDICT_COPIED: frozenset({VERDICT_EDITED, VERDICT_WRONG}),
    VERDICT_EDITED: frozenset({VERDICT_EDITED, VERDICT_WRONG}),
    VERDICT_UNJUDGED: frozenset({VERDICT_COPIED, VERDICT_EDITED, VERDICT_WRONG}),
    VERDICT_NEVER_SHOWN: frozenset({VERDICT_WRONG}),
}


def late_move(current: str | None, requested: str, age: timedelta) -> LateMove:
    """Whether a dictation judged *current*, *age* old, may now be judged *requested*.

    The one home of the rule (GitHub issue #474, ADR-0014); the thumbs-down key
    asks here, and so does the history (#476, through :meth:`Marker.judge_late` and
    :meth:`Marker.judge_wrong_filing_waiting_note`;
    its drawing asks with no age to choose its buttons).  The mirror does not
    ask: it reads the ``late`` field the lines carry.  Pure: it reads nothing and
    writes nothing.

    Refusals are given in an order that tells the user the most useful thing: a
    thumbs-down is :attr:`LateRefusal.FINAL` however old it is, a move the table
    does not have is :attr:`LateRefusal.NOT_A_MOVE`, and only a move the table
    would allow can be :attr:`LateRefusal.TOO_OLD`.  A dictation exactly
    :data:`LATE_WINDOW` old is too old: the window is "under an hour".  A
    negative *age* (a clock that moved back) is fresh, since nothing says it is
    old.
    """
    if current == VERDICT_WRONG:
        return LateMove(False, LateRefusal.FINAL)
    if requested not in LATE_MOVES.get(current or "", frozenset()):
        return LateMove(False, LateRefusal.NOT_A_MOVE)
    if age >= LATE_WINDOW:
        return LateMove(False, LateRefusal.TOO_OLD)
    return LateMove(True)


def dictation_age(dictation: str, now: datetime) -> timedelta:
    """How old the dictation stamped *dictation* is at *now*.

    *dictation* is the timestamp :func:`tersio.emplog.write_entry` returned.  A
    stamp that is not an ISO time raises :class:`ValueError`: the record wrote
    it, so a stamp that cannot be read is damage, and is said so rather than
    read as fresh or as old.  A stamp with no zone is read as local time.
    """
    when = datetime.fromisoformat(dictation).astimezone()
    return now - when


@dataclass(frozen=True)
class MarkResult:
    """What one press of the mark key did.

    Attributes
    ----------
    written:
        Whether a line reached the log.  The caller needs this separately from
        *message* so it can tell a refusal from a failure without reading text.
    message:
        One short sentence for the user, always present.  Every path says
        something, including the ones that wrote nothing — a gesture that
        answers only sometimes reads as a gesture that works only sometimes.
    """

    written: bool
    message: str


class Marker:
    """Holds which dictation is being judged, and writes the judgment.

    Parameters
    ----------
    path:
        Override for the log location; defaults to
        :func:`tersio.emplog.log_path`.  Tests always pass one — the real file
        holds the text of things the user said out loud.
    """

    def __init__(
        self,
        path: Path | None = None,
        *,
        clock: "Callable[[], datetime] | None" = None,
    ) -> None:
        self._path = path
        #: What time it is, for the age of a dictation.  Injected by tests; none
        #: waits on real time.
        self._clock = clock if clock is not None else _local_now
        #: The judgment each recent dictation holds, by its timestamp: what the
        #: late rule needs and the one thing :attr:`_claimed` does not say.
        #: Set when a line is written or, for a late move, when it is claimed.
        #: Bounded to the last :data:`_REMEMBERED` so it never grows for the
        #: life of the process; a restart forgets it, and the history reads the
        #: record instead.
        self._judgments: dict[str, str] = {}
        #: The timestamp of the most recently written dictation line.  ``None``
        #: until one has been written.  It is the fallback target: what
        #: ``Ctrl+Alt+B`` judges when there is no box on screen.
        self._last: str | None = None
        #: The timestamp of the dictation the box is showing, or ``None`` when
        #: no box is up.  It **outranks** :attr:`_last` — see "Which dictation
        #: is being judged" in the module docstring.
        self._showing: str | None = None
        #: Whether a box is on screen whose log line does not exist yet.  A
        #: third state, because ``_showing is None`` used to mean both "no box"
        #: and "a box nobody can name yet" and the two want opposite answers:
        #: with no box the fallback to :attr:`_last` is right, and with a box
        #: it points ``Ctrl+Alt+B`` at the dictation this one *replaced*.  That
        #: window is real — the box is drawn before its line is written — and
        #: it is the exact divergence GitHub issue #42 exists to close.  Found
        #: by the spec review of ``4c5af35..HEAD``.
        self._unnamed_box = False
        #: How to take that box down, or ``None``.  Set by the box together
        #: with :attr:`_showing`, so a thumbs-down from the hotkey closes the
        #: box the same way the button does.  Called outside the lock.
        self._close: "Callable[[], None] | None" = None
        #: The dictation a judgment has been claimed or written for most
        #: recently.  Older claims are kept in :attr:`_claimed_before`, a
        #: bounded memory: judgments no longer arrive in the order the
        #: dictations did, because a text under a revision's box is judged when
        #: it is really gone (GitHub issue #678), while a set of every stamp in
        #: a run would grow for the life of the process.
        self._claimed: str | None = None
        #: What :attr:`_last` was before it was last replaced, for :meth:`forget`.
        self._before_last: str | None = None
        #: The claims before the newest one, oldest first, at most
        #: :data:`CLAIMS_REMEMBERED`.
        self._claimed_before: "collections.deque[str]" = collections.deque(
            maxlen=CLAIMS_REMEMBERED
        )
        #: The dictation a **selection** was copied out of, if any.  Carried
        #: onto whatever judgment is written for it, because taking a piece is
        #: not a judgment and does not end the box (GitHub issue #42's
        #: amendment).
        self._part_of: str | None = None
        #: A dictation nobody was shown a box for, waiting to be filed as
        #: :data:`~tersio.emplog.VERDICT_NEVER_SHOWN`.  One slot for the reason
        #: :attr:`_claimed` is one: a newer dictation settles the older one, so
        #: there is never more than one waiting.
        self._never_shown: str | None = None
        #: The revisions pasted over their marking: their never-shown line says
        #: so, whenever and however it is filed, so a reader can tell it from a
        #: revision the user never got.  Kept rather than emptied, because a
        #: failed write puts the note back to wait.
        self._pasted: set[str] = set()
        #: The revisions whose box could not be drawn and whose text the
        #: clipboard took, marked the same way and kept for the same reason.
        self._on_clipboard: set[str] = set()
        #: The dictation whose waiting note a flush has taken and is writing
        #: right now, or ``None``.  Between the flush taking the note and its
        #: line being remembered, nothing yet says the dictation is judged, so a
        #: late press that arrived then would find "no judgment" and be dropped
        #: as *already judged*.  It waits on :attr:`_filed` instead (#506).
        self._filing: str | None = None
        #: Set by :meth:`settle_at_shutdown`.  From then on nobody is coming to
        #: flush, so a dictation noted as never shown is filed at once instead
        #: of waiting (GitHub issue #156).
        self._closed = False
        #: Guards every field above.  **They are read and written from three
        #: threads** — :meth:`remember` from the pipeline's worker thread,
        #: :meth:`mark` from a thread of its own, and the box's presses from
        #: the drawing's thread and the event loop — and the window between a
        #: claim and its write is a whole disk write wide.  Found by review
        #: 2026-08-23; :meth:`mark` has the two failures it allowed.
        self._lock = threading.Lock()
        #: Woken when a flush has finished writing the note it took
        #: (:attr:`_filing`).  Built on :attr:`_lock`, so waiting on it gives
        #: the lock up and takes it back.
        self._filed = threading.Condition(self._lock)

    # ------------------------------------------------------------------
    # Being told what could be judged
    # ------------------------------------------------------------------

    def remember(self, dictation: str | None) -> None:
        """Note the dictation the log has just written.

        *dictation* is whatever :func:`tersio.emplog.write_entry` returned —
        the timestamp of the line it wrote, or ``None`` if the write failed.
        **A ``None`` is remembered as a ``None``**, not skipped: it means the
        newest dictation has no line to point at, and quietly leaving the
        previous one in place would let a judgment land on the wrong dictation.

        This is the **fallback** target only.  A box on screen outranks it, and
        that is the whole of the divergence GitHub issue #42 closes: this
        method is called for endings the box never shows.

        Called from the pipeline's worker thread.
        """
        with self._lock:
            if self._last != dictation:
                self._before_last = self._last
            self._last = dictation
        # A newer dictation was logged, so the last one's chance of being
        # judged with the mark key is over: nothing points at it any more.
        # Runs on the worker thread that wrote the line, which is allowed a
        # disk write; a failed one is logged by :func:`write_verdict`.
        self.flush_never_shown(unless=dictation)

    def forget(self, dictation: str | None) -> None:
        """Give back what :meth:`remember` took: *dictation* is not what the
        thumbs-down key means after all, because it was never seen (GitHub
        issue #682).  Only if it is still the newest."""
        with self._lock:
            if dictation is not None and self._last == dictation:
                self._last = self._before_last

    def never_shown(
        self, dictation: str | None, *, pasted: bool = False, clipboard: bool = False
    ) -> None:
        """Note that *dictation* reached the user without a box to judge.

        *pasted* is for a revision pasted over the marking, and nothing else:
        its never-shown line carries ``pasted: true``.  *clipboard* is for a
        revised text the clipboard took because its box could not be drawn: the
        line carries ``clipboard: true``.

        Not written yet, and that is the design: ``Ctrl+Alt+B`` may still judge
        it, and a dictation ends in exactly one judgment.  It is filed by the
        next :meth:`remember`, or by :meth:`flush_never_shown` at shutdown.
        ``None`` — a dictation whose log line was never written — has nothing to
        point at and is ignored.  No I/O while the run is going, so it is safe
        on the event loop.

        **After** :meth:`settle_at_shutdown` no flush is coming, so the note is
        filed on the spot: a Quit landing between a paste and the log line still
        ends the dictation, once (:meth:`judge` refuses a dictation that already
        has a judgment).  That one write is a single small append, on a process
        that is leaving.
        """
        if dictation is None:
            return
        with self._lock:
            if pasted:
                self._pasted.add(dictation)
            if clipboard:
                self._on_clipboard.add(dictation)
            if self._closed:
                closed = True
            else:
                closed = False
                self._never_shown = dictation
        if closed:
            self.judge(dictation, VERDICT_NEVER_SHOWN)

    def settle_at_shutdown(self) -> None:
        """Quit: file the waiting note, and file any later one as it arrives."""
        with self._lock:
            self._closed = True
        self.flush_never_shown()

    def flush_never_shown(self, *, unless: str | None = None) -> None:
        """File the waiting :data:`~tersio.emplog.VERDICT_NEVER_SHOWN`, if any.

        *unless* names the dictation just logged: the pipeline tells
        :meth:`remember` about a dictation before its presenter says
        :meth:`never_shown`, so a note for the dictation being remembered is
        that dictation's own and is left waiting.  Answers nothing; a dictation
        already judged by the mark key is left exactly as it is.
        """
        with self._lock:
            waiting = self._never_shown
            if waiting is None or waiting == unless:
                return
            self._never_shown = None
            self._filing = waiting
        try:
            self.judge(waiting, VERDICT_NEVER_SHOWN)
        finally:
            with self._lock:
                self._filing = None
                self._filed.notify_all()

    def _judged(self, dictation: str) -> bool:
        with self._lock:
            return dictation in self._judgments

    def waiting_never_shown(self) -> str | None:
        """The dictation whose never-shown note is waiting to be filed, or ``None``.

        What the history asks to know which row to offer *Wrong* on at once
        (#506).  A dictation the mark key has judged, or whose note a press is
        filing, is not waiting any more.
        """
        with self._lock:
            waiting = self._never_shown
            if waiting is None or waiting == self._claimed or waiting in self._judgments:
                return None
            return waiting

    def judge_wrong_filing_waiting_note(self, dictation: str | None) -> MarkResult | None:
        """The history's *Wrong*: file *dictation*'s waiting note, then a late ``wrong``.

        **One claim under the lock** (#506): when *dictation*'s never-shown note is
        waiting, the late rule is asked with *never shown* as the judgment it
        moves from, and if it allows the move the note is taken out of the
        waiting slot, the dictation claimed and its judgment remembered as
        ``wrong`` before the lock is let go.  Then the note is written as an
        ordinary line and the ``wrong`` after it as a late one.  Nothing else
        writes for the dictation meanwhile: the next dictation's flush finds the
        slot empty, and the mark key finds it claimed and judged.

        A note a flush is writing right now is waited for (:attr:`_filing`), then
        the press goes the late road from *never shown*.  A dictation this object
        has already seen judged goes that road too.  Answers ``None`` for one it
        knows nothing about, which is not this method's to judge.  A write that
        fails says :data:`NOT_WRITTEN` and puts things back as they were: a note
        that did not reach the disk waits again, one that did stays filed.
        """
        if dictation is None:
            return None
        took_part = False
        with self._lock:
            while self._filing == dictation:
                self._filed.wait()
            # Waiting means: the note is in the slot and nobody has judged the
            # dictation (a mark key press leaves the slot set but claims it).
            waiting = (
                self._never_shown == dictation
                and self._claimed != dictation
                and dictation not in self._judgments
            )
            if waiting:
                refusal, _ = self._begin_late_locked(dictation, VERDICT_WRONG, VERDICT_NEVER_SHOWN)
                if refusal is not None:
                    return refusal
                self._never_shown = None
                self._set_claimed_locked(dictation)
                took_part = self._part_of == dictation
            elif self._claimed != dictation and dictation not in self._judgments:
                return None
        if not waiting:
            # Judged here already (the flush's note, or the key's write in
            # flight): what this object remembers decides, and a claim with no
            # remembered judgment yet is "already judged" and nothing more.
            return self.judge_late(dictation, VERDICT_WRONG)
        if not self._put(dictation, VERDICT_NEVER_SHOWN, None, took_part):
            with self._lock:
                self._judgments.pop(dictation, None)
                if self._claimed == dictation:
                    self._claimed = None
                # Put back to wait only where a flush will still read it: an
                # empty slot on a marker that is not closed.  A newer dictation's
                # note in the slot, or a shutdown during the write, means no
                # flush will come for this one, so it is filed here (#541).
                wait_again = self._never_shown is None and not self._closed
                if wait_again:
                    self._never_shown = dictation
            if not wait_again and not self.judge(dictation, VERDICT_NEVER_SHOWN) and not self._judged(dictation):
                logger.error(
                    "the never-shown note for %s could not be filed after its "
                    "first write failed; the dictation has no judgment line",
                    dictation,
                )
            return MarkResult(False, NOT_WRITTEN)
        return self._finish_late(dictation, VERDICT_WRONG, None, VERDICT_NEVER_SHOWN, None)

    def showing(
        self, dictation: str | None, *, close: "Callable[[], None] | None" = None
    ) -> None:
        """The box is showing *dictation*, or ``None`` when no box is up.

        *close* is how to take that box down.  It is handed over with the
        dictation rather than reached for, so that a thumbs-down arriving on
        ``Ctrl+Alt+B`` ends the box exactly as the button does — one gesture,
        one outcome, whichever way it was made.

        Called from Tersio's event loop when a box appears
        (:meth:`tersio.box.BoxPresenter.recorded`) and from wherever a box goes
        down, which includes the drawing's own thread.
        """
        with self._lock:
            self._showing = dictation
            self._close = close if dictation is not None else None
            # Naming the box ends the unnamed window; there is nothing left to
            # wait for.  ``showing(None)`` on the way *down* also clears it,
            # and that is right: no box is no box.  Only :meth:`box_opening`
            # sets it.
            self._unnamed_box = False

    def box_opening(self) -> None:
        """A box has appeared and its log line does not exist yet.

        The box is drawn the moment the text is ready, and the line it will be
        judged against is written afterwards — so between those two there is a
        box on screen that nothing can name.  Without this, ``Ctrl+Alt+B``
        pressed in that window fell through to :attr:`_last` and filed
        ``wrong`` against the dictation this box **replaced**: a good dictation
        into the corpus labelled bad, which the module docstring calls the one
        error a corpus cannot survive.

        The box's own buttons never had this problem — they hold the press and
        write it the moment the line exists.  The key had no counterpart, and
        this is it: :meth:`mark` answers :data:`NOTHING_YET` instead of judging
        the wrong dictation.  Answering "not yet" for the fraction of a second
        a log write takes is the honest price; the ticket's own worked example
        is somebody reacting to a box the instant it appears.

        Called from :meth:`tersio.box.BoxPresenter.present`, on the event loop.
        """
        with self._lock:
            self._showing = None
            self._close = None
            self._unnamed_box = True

    def took_part(self, dictation: str | None) -> None:
        """A selection was copied out of *dictation*'s box.

        Not a judgment, and it does not end anything: the user took a piece and
        is not finished.  It rides onto whatever judgment is written for that
        dictation later, so a dictation used in pieces and then replaced is not
        counted as plain inattention (GitHub issue #42's amendment, ``§3``).
        """
        if dictation is None:
            return
        with self._lock:
            self._part_of = dictation

    # ------------------------------------------------------------------
    # Claiming and writing a judgment
    # ------------------------------------------------------------------

    def claim(self, dictation: str | None) -> bool:
        """Reserve *dictation* for a judgment nobody else may make.

        Synchronous and free of I/O on purpose: the copy button calls it on the
        drawing's own thread, before the press crosses onto the event loop,
        because a dictation finishing inside that crossing would otherwise get
        its box's judgment in first.  See "Claiming" in the module docstring.

        Answers ``False`` for a dictation with no line to point at, and for one
        claimed already among the last :data:`CLAIMS_REMEMBERED`.  Judgments do
        not arrive in the order the dictations did: a text under a revision's
        box is judged when it is really gone, after the revision's own line may
        have been (GitHub issue #678).  A claim older than that many is
        forgotten, so the memory does not grow with the run (GitHub issue #107);
        no gap that wide is reachable, since a text is let go of within one
        revision.
        """
        if dictation is None:
            return False
        with self._lock:
            if self._claimed == dictation or dictation in self._claimed_before:
                return False
            self._set_claimed_locked(dictation)
            return True

    def _set_claimed_locked(self, dictation: str) -> None:
        """Make *dictation* the newest claim, keeping the one it replaces."""
        if self._claimed is not None and self._claimed != dictation:
            self._claimed_before.append(self._claimed)
        self._claimed = dictation

    def release(self, dictation: str | None) -> None:
        """Give a claim back, because the judgment did not happen after all.

        Only if it is still this caller's: a dictation that arrived meanwhile
        owns the slot now, and its claim is not this call's to move.
        """
        with self._lock:
            if self._claimed == dictation:
                self._claimed = None
            elif dictation in self._claimed_before:
                self._claimed_before.remove(dictation)

    def write(
        self,
        dictation: str | None,
        verdict: str,
        *,
        edited_text: str | None = None,
    ) -> bool:
        """Put one already-claimed judgment on disk.

        The write is a disk write and blocks, so every caller reaches it off
        Tersio's event loop — through ``asyncio.to_thread``, the same rule
        :meth:`tersio.daemon.Dictation._log_dictation` states for the line
        beside it.

        A write that fails gives the claim back, so the gesture can be made
        again once a full disk is cleared.
        """
        if dictation is None:
            logger.warning("asked to judge a dictation, but none was named")
            return False
        with self._lock:
            took_part = self._part_of == dictation
        if not self._put(dictation, verdict, edited_text, took_part):
            self.release(dictation)
            return False
        self._remember_judgment(dictation, verdict)
        return True

    def judge(
        self,
        dictation: str | None,
        verdict: str,
        *,
        edited_text: str | None = None,
    ) -> bool:
        """Claim *dictation* and write *verdict* for it, in one call.

        What every judgment except a copy press uses: the copy is the only one
        that has to claim on one thread and write on another.  Answers ``False``
        without writing when the dictation is already judged, which is what
        stops a replaced box filing :data:`~tersio.emplog.VERDICT_UNJUDGED` over
        a copy the user really made.
        """
        if not self.claim(dictation):
            logger.debug("%s is already judged — %r is not written", dictation, verdict)
            return False
        return self.write(dictation, verdict, edited_text=edited_text)

    def _put(
        self,
        dictation: str,
        verdict: str,
        edited_text: str | None,
        took_part: bool,
        late: bool = False,
    ) -> bool:
        """The one call to the log.  A seam, so the tests can interrupt it."""
        with self._lock:
            pasted = verdict == VERDICT_NEVER_SHOWN and dictation in self._pasted
            clipboard = (
                verdict == VERDICT_NEVER_SHOWN and dictation in self._on_clipboard
            )
        return write_verdict(
            dictation=dictation,
            verdict=verdict,
            edited_text=edited_text,
            took_part=took_part,
            late=late,
            pasted=pasted,
            clipboard=clipboard,
            path=self._path,
        )

    def _remember_judgment(self, dictation: str, verdict: str) -> None:
        with self._lock:
            self._set_judgment_locked(dictation, verdict)

    def _set_judgment_locked(self, dictation: str, verdict: str) -> None:
        self._judgments.pop(dictation, None)  # re-insert last, so eviction is oldest-first
        self._judgments[dictation] = verdict
        while len(self._judgments) > _REMEMBERED:
            del self._judgments[next(iter(self._judgments))]

    # ------------------------------------------------------------------
    # The late road
    # ------------------------------------------------------------------

    def judge_late(
        self,
        dictation: str | None,
        verdict: str,
        *,
        current: str | None = None,
        edited_text: str | None = None,
    ) -> MarkResult:
        """Give or change *dictation*'s judgment after the first one, if the rule allows.

        The late counterpart of :meth:`judge`, which stays once per dictation.
        It asks :func:`late_move` and, when the move is allowed, writes a **second
        verdict line with** ``late: true`` through the same writer; the first line
        is never touched.  **It claims before it writes**, as every judgment does:
        the move is recorded in memory under the lock, so a second press (the key
        and the history share this object) finds the dictation already moved and
        is refused by the rule, and a failed write puts the old judgment back.

        *current* is the judgment the caller read from the record, used only for
        a dictation this object has not itself seen judged (after a restart, or
        one the history lists from long ago); what this object remembers is newer
        than the record and wins.  With neither, nothing says what the dictation
        holds, so nothing is written.
        """
        if dictation is None:
            logger.warning("asked to judge a dictation late, but none was named")
            return MarkResult(False, NOTHING_YET)
        with self._lock:
            while self._filing == dictation:
                # A flush is writing this dictation's never-shown note: its line
                # is not there yet, and a press that read "no judgment" now would
                # be dropped as *already judged* (#506).  Waiting gives the lock
                # up.  Only the history's road waits; the mark key's does not.
                self._filed.wait()
            refusal, previous = self._begin_late_locked(dictation, verdict, current)
        if refusal is not None:
            return refusal
        return self._finish_late(dictation, verdict, edited_text, previous, None)

    def _begin_late_locked(
        self, dictation: str, verdict: str, current: str | None
    ) -> tuple[MarkResult | None, str | None]:
        """Decide a late move and, if allowed, claim it.  The caller holds the lock.

        Returns the refusal to hand back (``None`` when the move is allowed) and
        the judgment to restore if the write fails.
        """
        held = self._judgments.get(dictation, current)
        if held is None:
            logger.info("%s has no known judgment to move from", dictation)
            return MarkResult(False, ALREADY), None
        try:
            age = dictation_age(dictation, self._clock())
        except ValueError as exc:
            logger.error(
                "the dictation stamp %r cannot be read as a time: %s",
                dictation,
                exception_text(exc),
            )
            return MarkResult(False, NOT_WRITTEN), None
        move = late_move(held, verdict, age)
        if not move.allowed:
            logger.info(
                "%s judged %r cannot move to %r now: %s",
                dictation,
                held,
                verdict,
                move.refusal.value if move.refusal else "?",
            )
            if move.refusal is LateRefusal.TOO_OLD:
                return MarkResult(False, TOO_OLD), None
            return MarkResult(False, ALREADY), None
        self._set_judgment_locked(dictation, verdict)
        return None, held

    def _finish_late(
        self,
        dictation: str,
        verdict: str,
        edited_text: str | None,
        previous: str | None,
        closer: "Callable[[], None] | None",
    ) -> MarkResult:
        with self._lock:
            took_part = self._part_of == dictation
        if not self._put(dictation, verdict, edited_text, took_part, True):
            # Not the user's doing: put the old judgment back so pressing again
            # after a full disk is cleared will work.
            with self._lock:
                if previous is None:
                    self._judgments.pop(dictation, None)
                else:
                    self._set_judgment_locked(dictation, previous)
            return MarkResult(False, NOT_WRITTEN)
        if closer is not None:
            try:
                closer()
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "the judged box could not be taken down: %s", exception_text(exc)
                )
        return MarkResult(True, MARKED if verdict == VERDICT_WRONG else LATE_JUDGED)

    def _write(self, dictation: str) -> bool:
        """Thumbs-down on *dictation*.  Kept as the seam the tests interrupt.

        The mark key's own road to :meth:`_put`, unchanged in shape since
        GitHub issue #35 so that the two-thread tests written against it still
        drive the case they were written for.
        """
        with self._lock:
            took_part = self._part_of == dictation
        if not self._put(dictation, VERDICT_WRONG, None, took_part):
            return False
        self._remember_judgment(dictation, VERDICT_WRONG)
        return True

    # ------------------------------------------------------------------
    # The mark key
    # ------------------------------------------------------------------

    def mark(self) -> MarkResult:
        """Thumbs-down, from ``Ctrl+Alt+B``.

        **What it judges is the box when there is one**, and the last logged
        dictation only when there is not — the rule GitHub issue #42 repoints
        this key onto, and the reason the module docstring gives for it.

        **Which dictation is decided once, under the lock, and then held.**  The
        write takes long enough for the next dictation to finish and call
        :meth:`remember`, and reading the field again afterwards produced two
        distinct failures before this was fixed:

        * the verdict was written against the *newer* dictation, putting a good
          one into the corpus labelled wrong — the one error a corpus cannot
          survive, because it teaches the opposite of the truth;
        * the already-judged flag was set after the newer dictation had cleared
          it, so that dictation could never be judged at all and every press
          answered "already".

        So the dictation is claimed before the lock is released, and the claim
        is only given back if it is still the one this call is holding.

        **The box comes down afterwards, outside the lock.**  Taking it down
        re-enters :meth:`showing`, which takes the same lock; and it happens
        after the write rather than before so that a thumbs-down that could not
        be recorded does not also take the sentence off the screen.
        """
        previous: str | None = None
        with self._lock:
            if self._showing is None and self._unnamed_box:
                # A box is on screen and its line does not exist yet. Judging
                # ``_last`` here would judge the dictation this box replaced.
                logger.info("mark pressed before the box's line existed")
                return MarkResult(False, NOTHING_YET)
            target = self._showing if self._showing is not None else self._last
            if target is None:
                logger.info("mark pressed with no dictation to judge")
                return MarkResult(False, NOTHING_YET)
            if self._claimed == target:
                # Already judged: ask the rule rather than answer "already".
                # A copy still crossing onto the event loop has no remembered
                # judgment yet, and that answers "already" as it always did.
                logger.info("mark pressed again for %s — asking the late rule", target)
                refusal, previous = self._begin_late_locked(target, VERDICT_WRONG, None)
                if refusal is not None:
                    return refusal
                closer = self._close if target == self._showing else None
                late_target = True
            else:
                # First judgment of this dictation.  Nothing may be judged an
                # hour or more after it was said, judged yet or not (#480,
                # ADR-0014: "never after"); a waiting never-shown note files
                # as it always did.
                try:
                    too_old = dictation_age(target, self._clock()) >= LATE_WINDOW
                except ValueError as exc:
                    # Nothing says it is old, and unknown is not old: the press
                    # goes ahead as it did before #474, and the log says so.
                    logger.warning(
                        "the dictation stamp %r cannot be read as a time, so its age "
                        "is unknown and the press is judged as fresh: %s",
                        target,
                        exception_text(exc),
                    )
                    too_old = False
                if too_old:
                    logger.info("mark pressed for %s, over an hour old — not written", target)
                    return MarkResult(False, TOO_OLD)
                self._set_claimed_locked(target)
                closer = self._close if target == self._showing else None
                late_target = False

        if late_target:
            return self._finish_late(target, VERDICT_WRONG, None, previous, closer)

        if not self._write(target):
            # The write failing is not the user's doing, so the claim is given
            # back and pressing again after a full disk is cleared will work.
            self.release(target)
            return MarkResult(False, NOT_WRITTEN)

        if closer is not None:
            try:
                closer()
            except Exception as exc:  # noqa: BLE001
                # The judgment is on disk; a box that will not close is the
                # lesser of the two things and is said out loud rather than
                # swallowed.
                logger.error(
                    "the judged box could not be taken down: %s", exception_text(exc)
                )
        return MarkResult(True, MARKED)


__all__ = [
    "ALREADY",
    "LATE_JUDGED",
    "LATE_MOVES",
    "LATE_WINDOW",
    "MARKED",
    "NOTHING_YET",
    "NOT_WRITTEN",
    "TOO_OLD",
    "VERDICT_COPIED",
    "VERDICT_EDITED",
    "VERDICT_NEVER_SHOWN",
    "VERDICT_UNJUDGED",
    "VERDICT_WRONG",
    "LateMove",
    "LateRefusal",
    "MarkResult",
    "Marker",
    "dictation_age",
    "late_move",
]
