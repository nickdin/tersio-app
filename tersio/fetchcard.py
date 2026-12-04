"""The model download, said on a card that stays (GitHub issue #138, ADR-0005).

A Whisper model missing from the cache is downloaded on the first start, and
that is a connection Tersio makes without a key press (the other is the
own-server check, ADR-0005's 2026-11-30 amendment).  A log line alone
reaches nobody when Tersio was started at login, so this module puts the same
news on the screen: one card before the download names the model, and one when
it is finished — or when it failed.

It is a :class:`tersio.transcribe.FetchReporter`, the seam the download reports
through.  ``tersio/transcribe.py`` decides *when* to say it (only for a model
that is not on disk); this module decides only *where*.

**The reporter is called from the thread that loads the model**, because the
load is slow and blocks whatever runs it, so ``tersio/daemon.py`` runs it off
the event loop.  A card is an event-loop thing.  So each call hands its card to
the loop and **waits for it to be sent**: the news that a download is starting
must be on screen before the download is, not queued behind it.  The wait is
bounded, and a card that could not be raised is a log line — announcing must
never cost the model.

The cards are ``Notifier.stay`` cards, like every other start-up news: they
outlive the moment.  The *downloading* card promises news ("Tersio will say when
it is done"), so once the download has ended — done or failed — it is taken
down, and only that card: ``Notifier.stay`` hands back the id of the card it
raised and the reporter closes exactly that one through a
:class:`tersio.notify.CardCloser`.  The missing-key card and the missing-hotkey
card are ``stay`` cards too, and nothing here can reach them (finding #187).
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Awaitable, Callable

from tersio.exception_text import exception_text
from tersio.transcribe import LogFetchReporter

if TYPE_CHECKING:
    from tersio.notify import Notifier

logger = logging.getLogger(__name__)

#: How long one card may take to reach the notification service before the
#: download goes ahead without it.  The service normally answers in
#: milliseconds; this bound is for one that is not answering at all.
CARD_WAIT_S = 5.0


def downloading_card(model_id: str) -> str:
    """The card raised before the download."""
    return (
        f"Downloading the speech model {model_id} from huggingface.co. This "
        "happens once and takes a while (several hundred megabytes); Tersio "
        "will say when it is done."
    )


def downloaded_card(model_id: str) -> str:
    """The card raised when the download is done."""
    return f"The speech model {model_id} is downloaded."


def failed_card(model_id: str, reason: str) -> str:
    """The card raised when the download failed."""
    return (
        f"The speech model {model_id} could not be downloaded or loaded: "
        f"{reason}. Tersio has stopped. Fix what that says (a connection that "
        "is down, a model name that does not exist, a full disk) and start it "
        "again."
    )


class CardFetchReporter:
    """Puts each step of a model download on a card that stays.

    Parameters
    ----------
    notifier:
        Anything with ``async stay(message)``.  Its ``stay`` never raises, but
        this class does not rely on that.
    loop:
        The event loop the notifier lives on.  The reporter is called from a
        worker thread and hands every card to this loop.
    wait_s:
        How long to wait for one card to be sent.  Tests shorten it.
    close_card:
        Takes a card down by id (:meth:`tersio.notify.CardCloser.close`).  When
        given, the *downloading* card is closed once the download has ended.
    """

    def __init__(
        self,
        notifier: "Notifier",
        loop: asyncio.AbstractEventLoop,
        *,
        wait_s: float = CARD_WAIT_S,
        close_card: Callable[[int], Awaitable[None]] | None = None,
    ) -> None:
        self._notifier = notifier
        self._loop = loop
        self._wait_s = wait_s
        self._close_card = close_card
        # The id of the *downloading* card, the only one this class may close.
        self._downloading: int | None = None
        # The card is in addition to the log line, never instead of it: the
        # download is a connection Tersio makes without a key press, and
        # the log is the record of when it happened (finding #188).
        self._log = LogFetchReporter()

    def fetching(self, model_id: str) -> None:
        self._log.fetching(model_id)
        self._downloading = self._card(downloading_card(model_id))

    def fetched(self, model_id: str) -> None:
        self._log.fetched(model_id)
        self._card(downloaded_card(model_id))
        self._take_down_the_downloading_card()

    def failed(self, model_id: str, reason: str) -> None:
        self._log.failed(model_id, reason)
        self._card(failed_card(model_id, reason))
        self._take_down_the_downloading_card()

    def _take_down_the_downloading_card(self) -> None:
        """Close the card that promised news, now that the news has come."""
        card_id, self._downloading = self._downloading, None
        if card_id is None or self._close_card is None:
            return
        self._cross(self._close_card(card_id), f"close card {card_id}")

    def _card(self, message: str) -> int | None:
        """Raise one card and return its id, or ``None`` when there is none."""
        return self._cross(
            self._notifier.stay(message), f"put {message!r} on screen"
        )

    def _cross(self, coroutine, what: str):  # noqa: ANN001, ANN202
        """Run *coroutine* on the loop and wait for it; a failure is a log line."""
        future = None
        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
            result = future.result(timeout=self._wait_s)
        except Exception as exc:  # noqa: BLE001 — a card that fails is a log line
            if future is None:
                # The loop refused the crossing, so the coroutine never started
                # and nothing else will ever run it; an unrun coroutine warns
                # when it is collected, and closing it says it is abandoned.
                coroutine.close()
            else:
                # The task is live on the loop, so closing its coroutine from
                # this thread would throw into a frame the loop is running.
                # Cancelling asks the loop to end it itself (finding #192).
                future.cancel()
            logger.warning("could not %s: %s", what, exception_text(exc))
            return None
        return result if isinstance(result, int) else None


__all__ = [
    "CARD_WAIT_S",
    "CardFetchReporter",
    "downloaded_card",
    "downloading_card",
    "failed_card",
]
