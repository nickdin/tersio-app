"""Whether a recording is running right now, or a dictation is beginning.  One home.

GitHub issue #279.  The tray's menu offers *Finish the dictation* exactly while
a recording runs, so the tray has to know that without owning it.
:class:`tersio.daemon.Dictation` is the only writer: it sets the flag where the
microphone becomes the recording's and clears it where the recording is closed.
The tray reads it and draws; the History's part (``HistoryPart`` in
:mod:`tersio.history_window`) listens too, to drop a *Play* refusal that the
recording caused (#554).

**What is being recorded is kept here too** (#639): a dictation, or a
revision's instruction (:attr:`instruction`), which the tray names in other
words.  It is written in the same call as the flag, so the two never disagree.

Passed to both sides rather than copied into either, the way
:class:`tersio.tray.Pause` and :class:`tersio.card_failure.CardFailure` are: two
copies of this fact drift into a menu that offers to finish a dictation that is
over, or hides the one way out of a dictation whose key has gone silent.

**A dictation is also *beginning* (#550).**  From the moment
:meth:`tersio.daemon.Dictation._begin_locked` starts, before it stops the
History's player, until the microphone is open and the recording is running, or
the start failed, :attr:`beginning` is true.  The History's *Play* refuses on
:attr:`busy`, beginning or running, so a recording is never played into a
microphone that is opening.  :attr:`running` keeps its meaning and is all the
tray reads: the tray's picture and menu do not change for a beginning.

**Written on the event loop, read from anywhere.**  A listener is told on every
change, with the new value, and must do no more than hand the news on: the
tray's listener to its repaint; the History part's listener takes the part's
lock, clears a held *Play* refusal, and tells its window.
"""

from __future__ import annotations

import logging
from typing import Callable

logger = logging.getLogger(__name__)

#: Told on every change, with the new value of the flag it listens to: whether a
#: recording is running (:meth:`RecordingState.listen`) or a dictation is
#: beginning (:meth:`RecordingState.listen_beginning`).
Listener = Callable[[bool], object]


class RecordingState:
    """Whether a recording is running, and whether a dictation is beginning."""

    def __init__(self) -> None:
        self._running = False
        self._instruction = False
        self._beginning = False
        self._listeners: list[Listener] = []
        self._beginning_listeners: list[Listener] = []

    @property
    def running(self) -> bool:
        """Whether a recording is running right now."""
        return self._running

    @property
    def instruction(self) -> bool:
        """Whether the running recording is a revision's instruction rather
        than a dictation.  False whenever nothing is recording."""
        return self._instruction

    @property
    def beginning(self) -> bool:
        """Whether a dictation is beginning right now: raised before the
        player is stopped, lowered when the recording runs or the start failed."""
        return self._beginning

    @property
    def busy(self) -> bool:
        """Whether a dictation is beginning or a recording is running: the
        microphone is, or is about to be, open."""
        return self._beginning or self._running

    def listen_beginning(self, listener: Listener) -> None:
        """Have *listener* told every time :attr:`beginning` changes, with its
        new value.  The tray does not use this."""
        self._beginning_listeners.append(listener)

    def listen(self, listener: Listener) -> None:
        """Have *listener* told every time the flag changes."""
        self._listeners.append(listener)

    def unlisten(self, listener: Listener) -> None:
        """Stop telling *listener*.  Harmless when it was never added."""
        try:
            self._listeners.remove(listener)
        except ValueError:
            pass

    def set_running(self, running: bool, *, instruction: bool = False) -> bool:
        """Record the newest answer.  True when it differed from the last.

        *instruction* says the recording is a revision's instruction; it is
        taken only with the start of a recording and cleared with its end,
        before any listener is told.
        """
        if running == self._running:
            return False
        self._running = running
        self._instruction = running and instruction
        for listener in list(self._listeners):
            try:
                listener(running)
            except Exception:  # noqa: BLE001 — a listener never stops a recording
                logger.exception("a recording-state listener failed")
        return True

    def set_beginning(self, beginning: bool) -> bool:
        """Record whether a dictation is beginning.  True when it differed from
        the last answer.  Never touches :attr:`running` or its listeners."""
        if beginning == self._beginning:
            return False
        self._beginning = beginning
        for listener in list(self._beginning_listeners):
            try:
                listener(beginning)
            except Exception:  # noqa: BLE001 — a listener never stops a dictation
                logger.exception("a recording-state listener failed")
        return True
