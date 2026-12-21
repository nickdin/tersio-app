"""Saying something on a card from a worker thread.

The record writer (:mod:`tersio.emplog`) and the recording keeper
(:mod:`tersio.audiostore`) run in worker threads and are handed a plain
callable to announce their first failure in a run.  The notifier is async and
lives on the event loop, so this module hands the message back to the loop.
Both a dictation (:mod:`tersio.pipeline`) and a revision
(:mod:`tersio.revision`) announce a lost line or recording through it, so
neither fails more quietly than the other.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from tersio.exception_text import exception_text

if TYPE_CHECKING:
    from tersio.notify import Notifier

logger = logging.getLogger(__name__)


def notify_from_thread(notifier: "Notifier") -> Callable[[str], None]:
    """A plain callable that says a message through *notifier* from any thread.

    Must be called on the event loop: the loop it finds there is where each
    message is said.  The writers it is handed to fire at most once per run, on
    their first failure, so scheduling one coroutine back onto the loop is the
    whole of what it needs to do.  A loop that has already stopped means Tersio
    is shutting down, and a card about a lost line is not worth reviving it
    for: that is logged instead.
    """
    loop = asyncio.get_running_loop()

    def say(message: str) -> None:
        try:
            asyncio.run_coroutine_threadsafe(notifier.say(message), loop)
        except RuntimeError as exc:
            logger.warning(
                "could not show %r: the event loop is gone (%s)",
                message,
                exception_text(exc),
            )

    return say


__all__ = ["notify_from_thread"]
