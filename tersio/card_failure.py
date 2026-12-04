"""Whether the last message card Tersio tried to show never reached the screen.  One home.

GitHub issue #246.  :class:`tersio.notify.Notifier` used to log that a card
"never reached the screen" and nothing else, so a refused start-up card or a
lost repair message left Tersio looking fine.  This object is the shared fact:
the notifier writes it, and the tray reads it and paints it (a tooltip line and
a greyed menu line), because the tray is the one surface that does not depend
on the notification service.

Passed to both sides rather than copied into either, the way
:class:`tersio.microphone_fallback.MicrophoneFallback` is: two copies would
drift into a tray saying all is well beside a notifier that has been refused
all morning.

**Written from the event loop, read from anywhere.**  A listener is told on
every change and must do no more than hand the news to the tray's repaint.
"""

from __future__ import annotations

import logging
import threading
from typing import Callable

logger = logging.getLogger(__name__)

#: Told on every change.  ``True`` when a line appeared or changed, ``False``
#: when it went.
Listener = Callable[[bool], object]

#: How many words of the lost message the line quotes.
FIRST_WORDS = 10

LINE_PREFIX = "Tersio could not show a message:"


def first_words(message: str) -> str:
    """The first :data:`FIRST_WORDS` words of *message*, with ``…`` if cut."""
    words = message.split()
    if len(words) <= FIRST_WORDS:
        return " ".join(words)
    return " ".join(words[:FIRST_WORDS]) + "…"


def card_failure_label(message: str) -> str:
    """The one sentence every surface says about the lost card."""
    return f"{LINE_PREFIX} {first_words(message)}"


class CardFailure:
    """The newest card that could not be shown, or nothing."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._message: str | None = None
        self._listeners: list[Listener] = []

    @property
    def message(self) -> str | None:
        """The full text of the card that was lost, or ``None``."""
        return self._message

    def listen(self, listener: Listener) -> None:
        """Have *listener* told every time the state changes."""
        self._listeners.append(listener)

    def unlisten(self, listener: Listener) -> None:
        """Stop telling *listener*.  Harmless when it was never added (issue #272)."""
        try:
            self._listeners.remove(listener)
        except ValueError:
            pass

    def report(self, message: str) -> None:
        """Say that the card carrying *message* could not be shown."""
        with self._lock:
            self._message = message
        self._tell(True)

    def clear(self) -> bool:
        """Say that a card was shown.  True when a line was showing."""
        with self._lock:
            was_showing = self._message is not None
            self._message = None
        if was_showing:
            self._tell(False)
        return was_showing

    def _tell(self, is_new: bool) -> None:
        for listener in list(self._listeners):
            try:
                listener(is_new)
            except Exception:  # noqa: BLE001 — a listener never stops a card
                logger.exception("a card-failure listener failed")
