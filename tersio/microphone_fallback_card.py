"""The card that says Tersio is recording from a microphone the user did not choose.

:mod:`tersio.microphone_fallback` holds the fact; this puts it on screen as a
notification that stays, and takes it down again.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from tersio.exception_text import exception_text
from tersio.microphone_fallback import MicrophoneFallback, fallback_words

if TYPE_CHECKING:
    from tersio.notify import Notifier

logger = logging.getLogger(__name__)


def announce_microphone_fallback(
    microphone: MicrophoneFallback,
    notifier: "Notifier",
    loop: asyncio.AbstractEventLoop,
    close_card: Callable[[int], Awaitable[None]] | None = None,
) -> Callable[[], Awaitable[None]]:
    """Put one card that stays on screen for each new microphone fallback.

    GitHub issue #57.  *microphone* tells its listeners from the worker thread
    the recorder opens its stream on, so this only crosses to *loop* with
    ``call_soon_threadsafe`` and does its work there.  A problem that is still
    holding is not new and raises nothing: the tray's lines are the lasting sign.
    A card that cannot be shown is logged and never stops a dictation.

    **The card goes when the problem does** (GitHub issue #253): the id
    :meth:`Notifier.stay` returned is kept, and *close_card* (``CardCloser.close``)
    takes exactly that card down when the chosen microphone opens again, or
    before a fallback for another microphone raises its own.  Without a
    *close_card* nothing is taken down.  The steps run one after another, so a
    clear that arrives while the card is still being raised waits for its id.

    **Returns the shutdown step** (GitHub issue #261): awaiting it stops
    listening and cancels every step still pending, so a step waiting on a slow
    ``stay`` when Tersio quits is ended by the shutdown rather than left for
    asyncio to report as *Task was destroyed but it is pending*.
    """
    card_id: int | None = None
    previous: "asyncio.Future[None] | None" = None
    steps: "set[asyncio.Future[None]]" = set()
    stopped = False

    async def take_down() -> None:
        nonlocal card_id
        if card_id is not None and close_card is not None:
            shown, card_id = card_id, None
            await close_card(shown)

    async def raise_card(name: str) -> None:
        nonlocal card_id
        await take_down()
        card_id = await notifier.stay(fallback_words(name))

    def queue(step: Callable[[], Awaitable[None]]) -> None:
        # On the loop.  Each step waits for the one before it.
        nonlocal previous
        if stopped:  # a hop scheduled before the shutdown step, landing after it
            return
        earlier = previous

        async def run() -> None:
            if earlier is not None:
                await earlier
            try:
                await step()
            except Exception as exc:  # noqa: BLE001 — a card never stops a dictation
                logger.warning(
                    "could not update the microphone fallback card: %s",
                    exception_text(exc),
                )

        previous = asyncio.ensure_future(run())
        steps.add(previous)
        previous.add_done_callback(steps.discard)

    def told(is_new: bool) -> None:
        name = microphone.missing
        if loop.is_closed():
            return
        if not is_new:
            loop.call_soon_threadsafe(lambda: queue(take_down))
        elif name is not None:
            loop.call_soon_threadsafe(lambda: queue(lambda: raise_card(name)))

    async def stop() -> None:
        nonlocal stopped
        stopped = True
        microphone.unlisten(told)
        pending = list(steps)
        for step in pending:
            step.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    microphone.listen(told)
    return stop
