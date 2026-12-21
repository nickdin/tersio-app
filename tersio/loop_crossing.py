"""The question asked before a press crosses to Tersio's event loop.

The box and the history are drawn on a thread of their own and hand their
presses to the loop; both ask this first.  Toolkit-free, so either can import it.
"""
from __future__ import annotations

import asyncio


def why_the_loop_cannot_take_it(loop: asyncio.AbstractEventLoop) -> str | None:
    """Name the reason Tersio's event loop would not run this, or ``None``.

    Two states, and the second is the one that was invisible until GitHub issue
    #83.  ``run_coroutine_threadsafe`` refuses a **closed** loop loudly, with a
    ``RuntimeError`` — but a loop that has been *stopped* and not yet closed
    accepts the work and simply never runs it.  Measured on Python 3.13:
    ``accepted, no RuntimeError, done=False``.  During Quit that window is where
    a press disappears without a sound.

    Asked from the drawing's thread while the loop runs on another, so the
    answer is a moment old by the time it is used.  That is why a caller still
    catches ``RuntimeError`` as well: this narrows the silence, it does not
    close it.
    """
    if loop.is_closed():
        return "Tersio's event loop is closed"
    if not loop.is_running():
        return "Tersio's event loop has stopped"
    return None
