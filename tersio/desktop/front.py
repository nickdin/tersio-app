"""Bring a window to the front, and wait until focus is on it (GitHub issue #710).

The two steps a Paste press needs after the box has closed (#693, steps 3 and
4): put the window the press read in front of the others, switching workspace
when it is on another, and then wait — with a bound — until that window really
has focus.  Each desktop implements :meth:`Focus.bring_forward` itself; the wait
is the same on every desktop, so it lives here, once.

**Three answers, never an exception.**  Each step answers a :class:`FrontResult`:

* ``DONE`` — the window was brought forward, or focus is on it.
* ``NOTHING_TO_DO`` — there was no window to act on.  **Unknown is not a
  failure** (*never guard on a missing fact*): a press whose window could not be
  read has nothing to bring forward and goes on to paste into whatever has focus.
* ``FAILED`` — there was a window and the desktop did not do it, or did not do it
  in time.  ``reason`` says which, in words a log line can carry.

Nothing here names a desktop.
"""
from __future__ import annotations

import asyncio
import enum
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tersio.desktop import Window

logger = logging.getLogger(__name__)

#: The longest the wait for focus lasts, in seconds.  Bringing a window forward
#: is a compositor round trip of a few milliseconds, and even a workspace switch
#: with an animation settles well within a second; a window still not focused
#: after this has refused, and the caller is told so instead of waiting on.
FOCUS_WAIT_S = 1.0

#: How long to leave between two readings of the focused window.
FOCUS_POLL_S = 0.02


class FrontOutcome(enum.Enum):
    """What one step did."""

    DONE = "done"
    NOTHING_TO_DO = "nothing to do"
    FAILED = "failed"


@dataclass(frozen=True)
class FrontResult:
    """One step's answer: what happened, and why when it did not work."""

    outcome: FrontOutcome
    #: Words for the log.  Empty on ``DONE`` and on ``NOTHING_TO_DO``.
    reason: str = ""

    @property
    def done(self) -> bool:
        return self.outcome is FrontOutcome.DONE

    @property
    def nothing_to_do(self) -> bool:
        return self.outcome is FrontOutcome.NOTHING_TO_DO

    @property
    def failed(self) -> bool:
        return self.outcome is FrontOutcome.FAILED


def done() -> FrontResult:
    return FrontResult(FrontOutcome.DONE)


def nothing_to_do() -> FrontResult:
    """There was no window: not a failure."""
    return FrontResult(FrontOutcome.NOTHING_TO_DO)


def failed(reason: str) -> FrontResult:
    return FrontResult(FrontOutcome.FAILED, reason)


async def wait_until_focused(
    current: "Callable[[], Awaitable[Window | None]]",
    window: "Window | None",
    *,
    timeout: float = FOCUS_WAIT_S,
    interval: float = FOCUS_POLL_S,
) -> FrontResult:
    """Wait until *current* answers *window*, for at most *timeout* seconds.

    No window is ``NOTHING_TO_DO`` at once and asks nothing.  The whole wait is
    bounded, not only each reading, so a desktop whose reading hangs costs one
    *timeout* — plus, on KDE, the up to one second its cancelled reading's
    unload can still take.  A reading that cannot be had (``None``) is no
    answer: the wait goes on, and if it never gets one the failure says so
    rather than claiming another window had focus.
    """
    if not window:
        return nothing_to_do()
    seen: "Window | None" = None

    async def poll() -> None:
        nonlocal seen
        while True:
            reading = await current()
            if reading is not None:
                seen = reading
                if reading == window:
                    return
            await asyncio.sleep(interval)

    started = time.monotonic()
    try:
        await asyncio.wait_for(poll(), timeout=timeout)
    except asyncio.TimeoutError:
        waited = time.monotonic() - started
        if seen is not None:
            return failed(
                f"focus did not reach {window.describe()!r} within {waited:.1f} s "
                f"(it is on {seen.describe()!r})"
            )
        return failed(
            f"focus could not be read within {waited:.1f} s, so it is not known "
            f"to be on {window.describe()!r}"
        )
    return done()


__all__ = [
    "FOCUS_POLL_S",
    "FOCUS_WAIT_S",
    "FrontOutcome",
    "FrontResult",
    "done",
    "failed",
    "nothing_to_do",
    "wait_until_focused",
]
