"""What a press in the history does, and what the history remembers (#475).

:mod:`tersio.history` decides what is listed; this module is the history's
**part of the window**: it holds the record as last read, the filter the user
chose and the last thing said, hands the drawing one reading of all three
(:meth:`HistoryPart.snapshot`), and carries out the presses a row has (Copy, Wrong and Play on a fresh row; Copy and Play on an older one).

**A copy puts the row's text on the clipboard through the box's own clipboard
road** (``Delivery.copy``) and says so.  **On a row under an hour old the press
is also a late judgment** (#476, ADR-0014): copying an unjudged row counts as
*copied*, editing the text and then copying as *edited* with the edit kept, and
thumbs-down as *wrong*.  Every one of them goes through the one
:class:`tersio.verdict.Marker` the box and the thumbs-down key share
(:meth:`~tersio.verdict.Marker.judge_late`), so a press here and a press of the
key on the same dictation cannot both write.  **The row's own** ``fresh`` **only
chooses which buttons are drawn; whether a press judges is decided at the press**
by the late rule, on the dictation's own timestamp and a clock read then, and a
row that passed the hour while the window was open copies without judging and
says so.  Older rows stay copy-only, and a copy that failed says so and judges
nothing: the clipboard comes first.  **A dictation whose never-shown note is
still waiting (pasted or put on the clipboard, by any road) is drawn as a never-shown row and can be
thumbed down at once** (#506); Copy on it only copies.  The part needs a marker to judge; without
one (a window built for tests) no judging button is drawn.

**Play plays the recording inside Tersio** (#514), through the one
:class:`tersio.playback.Playback` the daemon owns, and never hands it to another
program or window.  The row being played is :attr:`HistorySnapshot.playing`, so
the drawing shows *Stop* in place of *Play* from one reading; a second press stops
it, another row's *Play* stops the first, and a recording that ends on its own
puts the button back.  A recording that cannot be played is said on its own row with the cause
(gone, unreadable, no output; :attr:`HistorySnapshot.play_failure`), and so is a *Play*
pressed while a dictation records, which plays nothing (#548).  Playback stops when the
history leaves the screen (:meth:`HistoryPart.showing`), and a dictation key's
press stops it before the microphone opens (the daemon).  A recording pruned
since the list was drawn is said to be gone and the row is drawn again, without
the button.

**What runs on the GTK thread, and what does not.**  The drawing calls these
methods from its own thread.  A press on *Copy* goes to Tersio's event loop and the answer is said
when it arrives; playing a recording, and stopping one, are handed to the player, which
reads it, opens its stream and stops the previous one on a thread of its own.  Reading the record
and building the view from it (:meth:`refresh`) is slow on a year of dictating
and is never done on the drawing's thread: it is called by the window's opening
(a worker thread) and by :meth:`showing` and :meth:`logged` (each starts a thread
of its own), and the drawing is not made to wait for it.  Choosing a period,
typing dates or a word only narrows the rows already built, which takes a few
milliseconds on a year of dictating and is done on the thread that asks.

**The record is read again when the history is shown and when a dictation has
ended or been judged while it is shown**, and not at any other time: choosing a
period or typing a word narrows the reading already held.
"""
from __future__ import annotations

import asyncio
import dataclasses
import itertools
import logging
import threading
from collections.abc import Awaitable, Callable, Coroutine
from datetime import datetime
from pathlib import Path

from tersio import emplog, mirror
from tersio.emplog import VERDICT_COPIED, VERDICT_EDITED, VERDICT_NEVER_SHOWN, VERDICT_WRONG
from tersio.exception_text import exception_message, exception_text
from tersio.history import (
    SHOWN_AT_MOST,
    Filter,
    HistoryRow,
    HistoryView,
    Period,
    build,
    on_days,
    parse_date,
    period_days,
    row_matches,
)
from tersio.loop_crossing import why_the_loop_cannot_take_it
from tersio.playback import Playback
from tersio.recording_state import RecordingState
from tersio.verdict import NOT_WRITTEN, TOO_OLD, MarkResult, Marker

logger = logging.getLogger(__name__)

#: Said when a copy landed.
COPIED = "Copied — it is on the clipboard"
#: Said when the clipboard refused the text; nothing was judged and the list is as it was.
COPY_FAILED = "The clipboard refused the text — try copy again"
#: Said when a copy landed and the press also judged the row.
COPIED_AS_COPIED = "Copied — it is on the clipboard, and counted as copied"
COPIED_AS_EDITED = "Copied — it is on the clipboard, and counted as edited"
#: Said when a copy landed on a row that passed the hour while the window was
#: open: it copies, and says it judged nothing.
COPIED_TOO_OLD = (
    "Copied — it is on the clipboard. That dictation is over an hour old now, "
    "so nothing was judged"
)
#: Said for a copy whose text is empty or only blanks: nothing is copied or
#: judged, because an empty clipboard and an empty *edited* text would both lose
#: the dictation (the history lists no dictation with a blank text).
EMPTY_EDIT = (
    "The text is empty — nothing was copied or judged. Write the text you want, "
    "or press Wrong if the dictation is bad"
)
#: Said when a copy landed and the judgment could not be written.
COPIED_NOT_JUDGED = (
    "Copied — it is on the clipboard, but the judgment could not be written — see the log"
)
#: Said for a thumbs-down on a row no judgment line points at yet and no waiting
#: note stands for: its box may still be up.
NOT_JUDGED_YET = (
    "That dictation has not been judged yet — judge it from its box or with the "
    "thumbs-down key"
)
#: Said for a press that judges, in a part that was given no marker.
CANNOT_JUDGE = "This window cannot judge dictations"
#: Said, and drawn in place of the play button, for a recording that is not there.
RECORDING_GONE = "The recording is gone"
#: Said on a row whose *Play* was pressed while a dictation records (#548).
PLAY_WHILE_RECORDING = "A dictation is recording, so Play waits. Press it again when it is done."
#: Said when a press names a dictation the list no longer has.
ROW_GONE = "That dictation is no longer in the list"
#: Said when the loop that carries the press has stopped or closed (Tersio is quitting).
NOT_RUNNING = "Tersio is closing, so that could not be done"
#: What the list says when the record holds no dictation, and nothing says why.
NOTHING_YET = "No dictation has reached you yet."
NOTHING_MATCHES = "No dictation matches."


def _local_now() -> datetime:
    return datetime.now().astimezone()


def _narrow(everything: HistoryView, now: datetime, narrowed: Filter) -> HistoryView:
    """*everything* (the view built with no filter) narrowed by *narrowed*, with
    the rows and the counts :func:`tersio.history.build` would give for the same
    record, time and filter, without reading or building the record again (#487).

    The period and the day a row is on are asked of :mod:`tersio.history`, the
    rules' one home (:func:`~tersio.history.period_days`,
    :func:`~tersio.history.on_days`, #576), and so is the search
    (:func:`~tersio.history.row_matches`, #574): this function keeps no rule of
    its own.  Two dates in the wrong order list nothing and say so.
    """
    days = period_days(narrowed, now)
    if isinstance(days, str):
        return HistoryView(problem=days)
    kept_by_days = on_days(now, *days)
    rows = []
    for row in everything.rows:
        if not kept_by_days(row.when):
            continue
        if not row_matches(row.text, row.searched_under, narrowed.words):
            continue
        rows.append(row)
    return HistoryView(rows=tuple(rows), total=everything.total, problem=everything.problem)


def _with_the_waiting_note(view: HistoryView, stamp: str) -> HistoryView:
    """*view* with the row stamped *stamp*, if no judgment line points at it yet,
    drawn as *never shown*: the note the marker is holding for it (#506).

    The note is not filed yet: the history never files it on its own.  The next
    dictation or quit files it, unless the thumbs-down key judges the dictation
    first; the history's *Wrong* has the marker file it first, before it writes
    anything else for the dictation.  Until then the row is offered what a
    never-shown row is offered, the late rule's table untouched (:attr:`HistoryRow.judgment`
    is all the row's two questions read).  Only this reading is changed; the
    rows the part holds are not, so a press still sees what the record said.
    """
    if not any(row.stamp == stamp and row.judgment is None for row in view.rows):
        return view
    return dataclasses.replace(
        view,
        rows=tuple(
            dataclasses.replace(row, judgment=VERDICT_NEVER_SHOWN)
            if row.stamp == stamp and row.judgment is None
            else row
            for row in view.rows
        ),
    )


@dataclasses.dataclass(frozen=True)
class HistorySnapshot:
    """One reading of everything the drawing needs, so the list, the filter and
    the line under it are of one moment."""

    view: HistoryView
    filter: Filter
    #: What the last press said, or ``None``.
    notice: "str | None"
    #: The lines above the list: a record that could not be read, dates that
    #: were not understood, what the view could not list.  ``None`` for none.
    problem: "str | None"
    #: Whether the part can judge a fresh row (it was given a marker), so the
    #: drawing offers editing and thumbs-down; ``False`` offers copy and play only.
    judging: bool = False
    #: The stamp of the row whose recording is playing, or ``None``; the drawing
    #: shows *Stop* on that row and *Play* on the others.
    playing: "str | None" = None
    #: ``(stamp, words)`` of the row whose recording could not be played, and why;
    #: the drawing says it on that row (#544).  ``None`` for none.
    play_failure: "tuple[str, str] | None" = None

    @property
    def more_line(self) -> "str | None":
        """What the list says under its last row when it holds more than it
        draws, ``None`` when it draws them all."""
        if not self.view.hidden:
            return None
        return (
            f"Showing the newest {SHOWN_AT_MOST} of {len(self.view.rows)} — "
            "narrow the period or search for a word to see the others."
        )

    @property
    def empty_line(self) -> "str | None":
        """What the list says when it has no row, ``None`` when it has some.

        ``None`` too for an empty list that says why in :attr:`problem` (a record
        that could not be read, two dates in the wrong order, dictations that
        are not listed): it does not also say that nothing has arrived (#488).
        """
        if self.view.rows:
            return None
        if self.view.total == 0:
            return None if self.problem else NOTHING_YET
        return NOTHING_MATCHES


class HistoryPart:
    """The history, as one part of the window.

    Parameters
    ----------
    loop:
        Tersio's event loop, which carries the clipboard.
    copy:
        Puts text on the clipboard and raises when it is refused
        (``Delivery.copy``).
    record:
        Where the record is, asked at every reading.
    clock:
        The time, for the periods and for which rows are fresh.  Injected by
        tests; none waits on real time.
    player:
        Plays a recording inside Tersio (:class:`tersio.playback.Playback`).
        The daemon hands over the one it also stops at a dictation key's press.
        ``None`` builds one of the part's own, for a window built for tests.
    marker:
        **The one** :class:`tersio.verdict.Marker` the box and the thumbs-down
        key write through (#476).  Never a marker of the history's own: two
        markers could both write a judgment for one dictation.  ``None`` for a
        part that only copies and plays.
    recording:
        **The one** :class:`tersio.recording_state.RecordingState` the daemon's
        dictation writes and the tray reads (#548); never a state of the part's
        own.  While it says a dictation records, *Play* plays nothing and says so
        on the row.  ``None`` for a part that is never told (a window built for
        tests): *Play* is then never refused.
    """

    def __init__(
        self,
        *,
        loop: asyncio.AbstractEventLoop,
        copy: "Callable[[str], Awaitable[None]]",
        record: "Callable[[], Path] | None" = None,
        clock: "Callable[[], datetime]" = _local_now,
        player: "Playback | None" = None,
        marker: "Marker | None" = None,
        recording: "RecordingState | None" = None,
    ) -> None:
        self._loop = loop
        self._recording = recording
        self._marker = marker
        self._copy = copy
        # Looked up at each reading, never bound when this module is imported:
        # where the record is can be changed after that (the test suite's wall
        # around the real log does so).
        self._record_path = record if record is not None else (lambda: emplog.log_path())
        self._clock = clock
        self._player = player if player is not None else Playback()
        # Which row plays is the player's own fact (``Playback.playing``), read
        # at each snapshot and never copied here: a stop that comes from the
        # dictation's road reaches the drawing through ``Playback.watch`` (#542).
        self._player.watch(self._changed)
        self._record = mirror.Record()
        self._filter = Filter()
        #: The whole history as last built, with no filter; :attr:`_view` is this
        #: narrowed by :attr:`_filter`.
        self._everything = HistoryView()
        self._view = HistoryView()
        self._notice: "str | None" = None
        #: ``(stamp, words)``: the row a *Play* failed on and why; guarded by
        #: :attr:`_lock`.  Cleared by the next *Play* press; the refusal
        #: :data:`PLAY_WHILE_RECORDING` is also cleared when the recording that
        #: caused it ends, or the dictation's beginning fails (#554, #550), and
        #: no other failure is.
        self._play_failure: "tuple[str, str] | None" = None
        self._typed_problem: "str | None" = None
        self._showing = False
        #: The window's opening has just read the record, which is the read of
        #: the history coming in front; the next ``showing(True)`` does not read
        #: it a second time (#492).
        self._read_by_the_opening = False
        self._listeners: "list[Callable[[], None]]" = []
        #: Guards everything above.  Read by the drawing's thread, written by
        #: the thread that refreshes and by the loop's thread when an answer
        #: arrives.
        self._lock = threading.Lock()
        #: Two refreshes may overlap; the one that began last wins even if it
        #: finishes first.
        self._tickets = itertools.count(1)
        self._applied = 0
        # One part per run, so the listener is never taken off (#554).
        if recording is not None:
            recording.listen(self._recording_changed)
            recording.listen_beginning(self._recording_changed)

    def _recording_changed(self, _now: bool) -> None:
        """The recording, or a dictation's beginning, turned on or off.  When the
        microphone is neither open nor opening, a *Play* refused because of it is
        no longer true, so the row stops saying it (#554, #550).  Runs on the
        event loop: takes the lock to clear one field and hands the news to the
        drawing, no more.  The one place the refusal is cleared, for both."""
        with self._lock:
            if self._recording is not None and self._recording.busy:
                return
            failure = self._play_failure
            if failure is None or failure[1] != PLAY_WHILE_RECORDING:
                return
            self._play_failure = None
        self._changed()

    # ------------------------------------------------------------------
    # Being watched, and being read
    # ------------------------------------------------------------------

    def watch(self, listener: "Callable[[], None]") -> None:
        """Call *listener*, from any thread, whenever :meth:`snapshot` would
        answer differently."""
        self._listeners.append(listener)

    def _changed(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception as exc:  # noqa: BLE001 — one drawing's failure is said, not passed on
                logger.error(
                    "the history's window could not be told of a change: %s",
                    exception_text(exc),
                )

    def snapshot(self) -> HistorySnapshot:
        """The view, the filter, the notice and the problem line, of one moment."""
        # Asked of the marker before this part's lock is taken: the two never
        # hold each other's lock at once.
        waiting = self._marker.waiting_never_shown() if self._marker is not None else None
        with self._lock:
            lines = [
                line
                for line in (
                    self._record.unreadable,
                    self._typed_problem,
                    self._view.problem,
                )
                if line
            ]
            return HistorySnapshot(
                view=self._view if waiting is None else _with_the_waiting_note(self._view, waiting),
                filter=self._filter,
                notice=self._notice,
                problem=" ".join(lines) or None,
                judging=self._marker is not None,
                playing=self._player.playing,
                play_failure=self._play_failure,
            )

    def refresh(self) -> None:
        """Read the record again and build the view from it.  Blocks, so call
        it off the GTK thread.  Never raises: a record that cannot be read is a
        line in the snapshot (:func:`tersio.mirror.read_record`).

        The reading and the building are done **outside the lock**, so a
        snapshot asked for meanwhile is answered from the last view at once
        (#487)."""
        ticket = next(self._tickets)
        record = mirror.read_record(self._record_path())
        now = self._clock()
        everything = build(record, now)
        with self._lock:
            if ticket < self._applied:
                return
            self._applied = ticket
            self._record = record
            self._everything = everything
            self._view = _narrow(everything, now, self._filter)
        self._changed()

    def _narrow_held(self) -> None:
        """:attr:`_view` again from the view held, for a filter that changed.
        The caller holds :attr:`_lock`."""
        self._view = _narrow(self._everything, self._clock(), self._filter)

    def refresh_for_opening(self) -> None:
        """:meth:`refresh`, for the window being opened at the history: the
        record is read here, on the caller's thread, so the first drawing is
        current, and that read is the one the history's coming in front would
        have made (#492).  When the history is already in front there is no
        coming in front, and nothing is held back for it."""
        self.refresh()
        with self._lock:
            self._read_by_the_opening = not self._showing

    def showing(self, shown: bool) -> None:
        """The drawing says whether the history is in front of the user.  Becoming
        so reads the record again, on a thread of its own, unless the opening
        has just read it (:meth:`refresh_for_opening`)."""
        with self._lock:
            was, self._showing = self._showing, shown
            read_already = self._read_by_the_opening
            self._read_by_the_opening = False
        if was and not shown:
            # The window closed or the page left History: what plays goes quiet.
            self.stop_playing()
        if shown and not was and not read_already:
            self._in_the_background(self.refresh)

    def logged(self, _stamp: "str | None" = None) -> None:
        """A dictation has just been logged.  While the history is in front of
        the user the list is read again; while it is not, nothing is read."""
        with self._lock:
            shown = self._showing
        if shown:
            self._in_the_background(self.refresh)

    @staticmethod
    def _in_the_background(work: "Callable[[], None]") -> None:
        threading.Thread(target=work, name="tersio-history-refresh", daemon=True).start()

    # ------------------------------------------------------------------
    # Narrowing
    # ------------------------------------------------------------------

    def set_period(self, period: Period) -> None:
        """Narrow the list to *period*."""
        with self._lock:
            self._filter = dataclasses.replace(self._filter, period=period)
            self._typed_problem = None
            self._narrow_held()
        self._changed()

    def set_dates(self, first: str, last: str) -> None:
        """The two dates, as typed.  One that is not a date is said and the
        list stays as it was; an empty one is an open end."""
        try:
            parsed = (parse_date(first), parse_date(last))
        except ValueError as exc:
            with self._lock:
                self._typed_problem = exception_message(exc)
            self._changed()
            return
        with self._lock:
            self._filter = dataclasses.replace(
                self._filter, first=parsed[0], last=parsed[1]
            )
            self._typed_problem = None
            self._narrow_held()
        self._changed()

    def set_words(self, words: str) -> None:
        """Narrow the list to the dictations whose text holds *words*."""
        with self._lock:
            self._filter = dataclasses.replace(self._filter, words=words)
            self._narrow_held()
        self._changed()

    # ------------------------------------------------------------------
    # The presses a row has: Copy, Wrong and Play
    # ------------------------------------------------------------------

    def _recording_is_gone(self, stamp: str) -> None:
        """Mark the row stamped *stamp* as having no recording, in the view held,
        without listing the recordings' folder again."""
        with self._lock:
            self._everything = dataclasses.replace(
                self._everything,
                rows=tuple(
                    dataclasses.replace(row, recording=False) if row.stamp == stamp else row
                    for row in self._everything.rows
                ),
            )
            self._narrow_held()

    def _no_longer_fresh(self, stamp: str) -> None:
        """Mark the row stamped *stamp* as past the hour, in the view held, so the
        drawing stops offering what a fresh row offers."""
        with self._lock:
            self._everything = dataclasses.replace(
                self._everything,
                rows=tuple(
                    dataclasses.replace(row, fresh=False) if row.stamp == stamp else row
                    for row in self._everything.rows
                ),
            )
            self._narrow_held()

    def _judged(self, stamp: str, verdict: str, edited_text: "str | None" = None) -> None:
        """Patch the row stamped *stamp*, in the view held, to what a landed late
        judgment made it: that judgment, late, and for an edit the edited text.
        A press that comes before the record is read again then compares with
        what the dictation now holds, not with the list as it was read (#508)."""
        with self._lock:
            self._everything = dataclasses.replace(
                self._everything,
                rows=tuple(
                    dataclasses.replace(
                        row,
                        judgment=verdict,
                        late=True,
                        text=row.text if edited_text is None else edited_text,
                    )
                    if row.stamp == stamp
                    else row
                    for row in self._everything.rows
                ),
            )
            self._narrow_held()

    def _row(self, stamp: str) -> "HistoryRow | None":
        with self._lock:
            return next((row for row in self._view.rows if row.stamp == stamp), None)

    def _say(self, words: "str | None") -> None:
        with self._lock:
            self._notice = words
        self._changed()

    def _on_the_loop(
        self,
        make_work: "Callable[[], Coroutine[object, object, None]]",
        done: "Callable[[BaseException | None], None]",
    ) -> None:
        """Run what *make_work* makes on Tersio's loop and call *done* with what
        it raised (``None`` for nothing), on whichever thread finishes it.  A
        loop found stopped or closed is said, never waited on, and no coroutine
        is made for it."""
        gone = why_the_loop_cannot_take_it(self._loop)
        if gone is not None:
            logger.error("the history could not reach Tersio's loop: %s", gone)
            self._say(NOT_RUNNING)
            return
        coroutine = make_work()
        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        except RuntimeError as exc:
            # The loop closed between the question above and this line.
            coroutine.close()
            logger.error("the history could not reach Tersio's loop: %s", exception_text(exc))
            self._say(NOT_RUNNING)
            return

        def finished(finished_future) -> None:  # noqa: ANN001
            if finished_future.cancelled():
                done(RuntimeError("it was cancelled, because Tersio is closing"))
            else:
                done(finished_future.exception())

        future.add_done_callback(finished)

    def copy(self, stamp: str, text: "str | None" = None) -> None:
        """Put the text of the row stamped *stamp* on the clipboard, and on a row
        under an hour old judge it (#476).  Returns at once; the answer is said
        when the clipboard and the marker have given theirs.

        *text* is what the drawing's field holds when the user edited the row's
        text first; ``None`` copies the row's own.  What goes on the clipboard is
        the text handed in, as the box does: the user pressed copy looking at the
        sentence they had just edited.

        **The clipboard comes first and a copy that failed judges nothing.**
        A landed copy then asks :meth:`tersio.verdict.Marker.judge_late` for
        *copied*, or for *edited* with the text when it differs from the row's:
        the rule, the clock and the shared marker decide, here and now, whether
        that writes.  A row that was not fresh when the list was drawn is never
        offered to the marker, and a row with no judgment line yet (its box may
        be up) is only copied.  **An empty text (or only blanks) is neither
        copied nor judged** and says so (#509)."""
        row = self._row(stamp)
        if row is None:
            self._say(ROW_GONE)
            return
        copied = row.text if text is None else text
        if not copied.strip():
            self._say(EMPTY_EDIT)
            return
        edited = copied != row.text
        outcome: "list[MarkResult]" = []

        async def copy_then_judge() -> None:
            await self._copy(copied)
            if self._marker is None or not row.fresh or row.judgment is None:
                return
            try:
                outcome.append(
                    await asyncio.to_thread(
                        self._marker.judge_late,
                        stamp,
                        VERDICT_EDITED if edited else VERDICT_COPIED,
                        current=row.judgment,
                        edited_text=copied if edited else None,
                    )
                )
            except Exception as exc:  # noqa: BLE001 — said and logged, never lost
                logger.error(
                    "the history could not judge a copied dictation: %s", exception_text(exc)
                )
                outcome.append(MarkResult(False, NOT_WRITTEN))

        def done(failure: "BaseException | None") -> None:
            if failure is not None:
                logger.error(
                    "the clipboard refused a text copied from the history: %s",
                    exception_text(failure),
                )
                self._say(COPY_FAILED)
                return
            logger.info("%d characters copied from the history", len(copied))
            self._say(self._copy_words(stamp, outcome, edited, copied))

        self._on_the_loop(copy_then_judge, done)

    def _copy_words(
        self, stamp: str, outcome: "list[MarkResult]", edited: bool, copied: str
    ) -> str:
        """What a landed copy says, from what the marker answered (nothing, for a
        row that was not offered to it)."""
        if not outcome:
            return COPIED
        (result,) = outcome
        if result.written:
            if edited:
                self._judged(stamp, VERDICT_EDITED, copied)
                return COPIED_AS_EDITED
            self._judged(stamp, VERDICT_COPIED)
            return COPIED_AS_COPIED
        if result.message == TOO_OLD:
            self._no_longer_fresh(stamp)
            return COPIED_TOO_OLD
        if result.message == NOT_WRITTEN:
            return COPIED_NOT_JUDGED
        # Already judged that way, or a judgment that cannot move there: the copy
        # stands and there is nothing more to say.
        return COPIED

    def thumbs_down(self, stamp: str) -> None:
        """Judge the row stamped *stamp* as wrong, late, if the rule allows it
        (#476).  The marker decides at this press, on the dictation's own
        timestamp and a clock read now; it says "already judged" for a row
        thumbed down, and says so when the hour has passed.  Returns at once.

        **The dictation whose never-shown note is waiting is judged at once** (#506): a row no judgment
        line points at, whose never-shown note the marker is holding, is drawn as
        *never shown* (:meth:`snapshot`), and *Wrong* on it asks the marker to file
        that note and then the late *wrong* in one claim
        (:meth:`tersio.verdict.Marker.judge_wrong_filing_waiting_note`).  A row with
        no line and no waiting note (its box may be up) says it has not been judged
        yet."""
        row = self._row(stamp)
        if row is None:
            self._say(ROW_GONE)
            return
        if self._marker is None:
            self._say(CANNOT_JUDGE)
            return
        marker = self._marker
        answer: "list[MarkResult | None]" = []

        async def judge() -> None:
            if row.judgment is None:
                # No judgment line yet.  The marker says whether it holds this
                # dictation's never-shown note (a pasted one, #506): then it
                # files the note and judges late in one claim.  If it knows
                # nothing of the dictation, its box may still be up.
                answer.append(
                    await asyncio.to_thread(marker.judge_wrong_filing_waiting_note, stamp)
                )
                return
            answer.append(
                await asyncio.to_thread(
                    marker.judge_late, stamp, VERDICT_WRONG, current=row.judgment
                )
            )

        def done(failure: "BaseException | None") -> None:
            if failure is not None:
                logger.error(
                    "the history could not mark a dictation as wrong: %s",
                    exception_text(failure),
                )
                self._say(NOT_WRITTEN)
                return
            (result,) = answer
            if result is None:
                self._say(NOT_JUDGED_YET)
                return
            if result.written:
                self._judged(stamp, VERDICT_WRONG)
            elif result.message == TOO_OLD:
                self._no_longer_fresh(stamp)
            self._say(result.message)

        self._on_the_loop(judge, done)

    def stop_playing(self) -> None:
        """Stop the recording playing, if one is, and put its button back."""
        # Not waited for: this runs on the drawing's thread, and a real card's
        # stop waits for its buffers (#543).
        self._player.stop(wait=False)

    def play(self, stamp: str) -> None:
        """Play the recording of the row stamped *stamp* inside Tersio, or stop it
        when it is the one playing.  Another row's recording is stopped by the
        player.  A recording that is no longer there is said, and the row is drawn
        again without its button."""
        row = self._row(stamp)
        if row is None:
            self._say(ROW_GONE)
            return
        if self._player.playing == stamp:
            self.stop_playing()
            return
        # Played now, the microphone would hear it (#548): refuse, on the row.
        # The check is inside the lock that sets the refusal: a recording that
        # ends between the two would otherwise leave the sentence stuck, because
        # the listener (#554) found nothing to clear.  ``set_running`` and
        # ``set_beginning`` write their flag before they tell listeners, so the
        # two cannot interleave that way.
        with self._lock:
            refused = self._recording is not None and self._recording.busy
            if refused:
                self._notice = None
                self._play_failure = (stamp, PLAY_WHILE_RECORDING)
        if refused:
            self._changed()
            return
        if not Path(row.audio_path).exists():
            self._recording_is_gone(stamp)
            self._say(RECORDING_GONE)
            return
        with self._lock:
            self._notice = None
            self._play_failure = None
        # The player marks the row as playing before it opens anything, so a
        # recording that fails at once is not drawn as playing after it has said why.
        self._player.play(stamp, Path(row.audio_path), self._playback_ended)
        self._changed()

    def _playback_ended(self, stamp: str, words: "str | None") -> None:
        """The player's word that *stamp*'s recording ended (``words`` is ``None``)
        or could not be played (``words`` says why).  Runs on the player's thread."""
        with self._lock:
            if words is not None:
                self._play_failure = (stamp, f"The recording could not be played — {words}")
        if words is not None:
            logger.error("a recording could not be played from the history: %s", words)
        self._changed()


__all__ = [
    "CANNOT_JUDGE",
    "COPIED",
    "COPIED_AS_COPIED",
    "COPIED_AS_EDITED",
    "COPIED_NOT_JUDGED",
    "COPIED_TOO_OLD",
    "EMPTY_EDIT",
    "NOT_JUDGED_YET",
    "COPY_FAILED",
    "NOTHING_MATCHES",
    "NOTHING_YET",
    "NOT_RUNNING",
    "PLAY_WHILE_RECORDING",
    "RECORDING_GONE",
    "ROW_GONE",
    "HistoryPart",
    "HistorySnapshot",
]
