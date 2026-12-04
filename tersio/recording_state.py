"""Whether a recording is running right now.  One flag, one home.

GitHub issue #279.  The tray's menu offers *Finish the dictation* exactly while
a recording runs, so the tray has to know that without owning it.
:class:`tersio.daemon.Dictation` is the only writer: it sets the flag where the
microphone becomes the recording's and clears it where the recording is closed.
The tray reads it and draws.

Passed to both sides rather than copied into either, the way
:class:`tersio.tray.Pause` and :class:`tersio.card_failure.CardFailure` are: two
copies of this fact drift into a menu that offers to finish a dictation that is
over, or hides the one way out of a dictation whose key has gone silent.

**Written on the event loop, read from anywhere.**  A listener is told on every
change, with the new value, and must do no more than hand the news to the tray's
repaint.
"""

from __future__ import annotations

import logging
from typing import Callable

logger = logging.getLogger(__name__)

#: Told on every change, with whether a recording is running now.
Listener = Callable[[bool], object]


class RecordingState:
    """Whether a recording is running."""

    def __init__(self) -> None:
        self._running = False
        self._listeners: list[Listener] = []

    @property
    def running(self) -> bool:
        """Whether a recording is running right now."""
        return self._running

    def listen(self, listener: Listener) -> None:
        """Have *listener* told every time the flag changes."""
        self._listeners.append(listener)

    def unlisten(self, listener: Listener) -> None:
        """Stop telling *listener*.  Harmless when it was never added."""
        try:
            self._listeners.remove(listener)
        except ValueError:
            pass

    def set_running(self, running: bool) -> bool:
        """Record the newest answer.  True when it differed from the last."""
        if running == self._running:
            return False
        self._running = running
        for listener in list(self._listeners):
            try:
                listener(running)
            except Exception:  # noqa: BLE001 — a listener never stops a recording
                logger.exception("a recording-state listener failed")
        return True
