"""#727: a window reading that times out never delays the microphone or the box.

#711's criterion: "A reading that fails carries *unknown*, never a guess, and
never delays or refuses the dictation."  The desk here answers ``None`` only
after two seconds, as a desktop that is slow to answer does; the recorder, and
the revision's own box, must be there within a fraction of that, and the text
still reaches the box, carrying *unknown*.
"""

from __future__ import annotations

import asyncio
import time

from test_cap_ends_dictation import _settle, _until
from test_revision_key import REVISE
from test_window_read_at_every_press import KATE, RAW, Desk, _wired

SLOW_S = 2.0
#: The recorder starts within this of the press (the ticket's number).
START_WITHIN_S = 0.2
#: The whole press, to the revision's own box and to the finished text.
BOX_WITHIN_S = 1.2


class SlowDesk(Desk):
    """A reading that answers ``None`` after :data:`SLOW_S`, or the window at once."""

    def __init__(self, delay: float) -> None:
        super().__init__()
        self.delay = delay

    async def current(self):  # noqa: ANN202
        answer = await super().current()
        if self.delay:
            await asyncio.sleep(self.delay)
            return None
        return answer

    async def start(self) -> bool:
        return await super().start()

    async def close(self) -> None:
        return await super().close()

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        return await super().bring_forward(window)

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        return await super().wait_for_focus(window, timeout=timeout)


def test_a_slow_reading_does_not_delay_the_recording_and_the_text_carries_unknown() -> None:
    """Breaks if the press waits for the reading before the microphone opens
    (the recorder then starts after ~2.0 s, not within 0.2 s), or if a reading
    that never answers in time carries a guessed window instead of ``None``."""
    parts, desk = _wired(desk=SlowDesk(SLOW_S))
    started: "list[float]" = []
    start = parts.recorder.start

    def noting_start(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        started.append(time.monotonic())
        return start(*args, **kwargs)

    parts.recorder.start = noting_start  # type: ignore[method-assign]
    pressed: "list[float]" = []

    async def go() -> None:
        pressed.append(time.monotonic())
        await parts.tap(RAW, 1.0)
        await parts.tap(RAW, 3.0)
        await _until(lambda: bool(parts.drawing.shown), timeout=10)
        await _settle()

    asyncio.run(go())

    assert started and started[0] - pressed[0] < START_WITHIN_S, (
        f"the microphone opened {started[0] - pressed[0]:.2f} s after the press"
    )
    assert time.monotonic() - pressed[0] < SLOW_S + 2
    assert parts.drawing.shown, "the dictation still reached the box"
    assert parts.box.window_carried() is None


def test_a_reading_that_answers_at_once_is_still_carried() -> None:
    """Breaks if reading beside the recording loses the answer: a reading that
    comes back at once must still reach the box, as before."""
    parts, desk = _wired(desk=SlowDesk(0))

    async def go() -> None:
        await parts.tap(RAW, 1.0)
        await parts.tap(RAW, 3.0)
        await _until(lambda: bool(parts.drawing.shown))
        await _settle()

    asyncio.run(go())

    assert parts.box.window_carried() == KATE


def test_a_slow_reading_does_not_delay_the_revisions_box() -> None:
    """Breaks if the revision key waits out a reading that is slow before it
    draws its box and opens the microphone for the instruction: the box then
    comes up after ~2 s and the revised text carries the guess, not ``None``."""
    parts, desk = _wired(desk=SlowDesk(SLOW_S))
    pressed: "list[float]" = []
    seen: "list[float]" = []

    async def go() -> None:
        pressed.append(time.monotonic())
        tapping = asyncio.ensure_future(parts.tap(REVISE, 1.0))
        await _until(lambda: bool(parts.drawing.shown), timeout=10)
        seen.append(time.monotonic())
        await tapping
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2, timeout=10)
        await _settle()

    asyncio.run(go())

    assert seen[0] - pressed[0] < BOX_WITHIN_S, (
        f"the revision's box came up {seen[0] - pressed[0]:.2f} s after the press"
    )
    assert parts.box.window_carried() is None
