"""Telling the user something, when something is worth telling.

**Failures and defied expectations only.**  A dictation that did what was
asked of it says nothing at all: the text appearing in the field is the
feedback, and a notification on top of it would be a program congratulating
itself once per sentence.  What gets a notification is the dictation that went
somewhere the user did not expect — the cleanup that was skipped, the text left
on the clipboard, the transcription that failed.  ``tersio/pipeline.py`` owns
the vocabulary; this module only carries it to the screen.

Route: the **desktop notification service** over D-Bus
(``org.freedesktop.Notifications``), which the desktop's panel serves.
That is the same protocol ``notify-send`` speaks, minus the process.

**Why not ``notify-send``, which the plan named.**  It is not installed here —
it ships in ``libnotify-bin``, and only the library ``libnotify4`` is present
(measured 2026-08-19: ``command -v notify-send`` finds nothing).  Installing it
would need root, which is Nicklas's to give and a poor thing to need for a
notification.  Tersio already holds a session bus connection for the portals,
so speaking the protocol directly costs one method call, adds no package, and
removes a dependency on a program being on ``PATH``.

**One dictation, one statement.**  A notification raised while Tersio's previous
one is still on screen replaces it (the service's own ``replaces_id``), so a
burst cannot stack into a column of cards the user has to dismiss one by one.
Dikta learned this the hard way: one dictation once produced two cards from one
call stack, the second erasing the first before it could be read.

**But only while that card is still there, and getting this wrong cost the
whole channel.**  Measured 2026-08-20, from Nicklas's own use with the network
off: the service measured keeps a notification's id alive after the card has
gone, so ``replaces_id`` pointed at it forever and every later message updated a record
nobody could see.  **Tersio showed one notification per run and was silent for
the rest of it** — six dictations in, he was reduced to dictating "so the
question is whether the notice only comes once" into the very tool that had
stopped speaking to him.  The two swallowed messages that matter most are the
clipboard ones: those are the case where the user has to press Ctrl+V or lose
the text.

So the id is forgotten as soon as the card closes.  The service says so with
``NotificationClosed``, which :meth:`Notifier.start` subscribes to, and there is
a clock-based backstop underneath it — a missed signal then costs one extra card
rather than a lost message, which is the direction to be wrong in.

**One thing deliberately sits outside all of that**, added 2026-08-24 for
GitHub issue #59: :meth:`Notifier.stay`, a card raised with no expiry for news
about the whole run rather than about one dictation.  Tersio started without a
cleanup key was the first case, and a start-up prune that cleared nothing is the
second (GitHub issue #54, 2026-08-26); a six-second card cannot carry either,
because both conditions outlive the card by hours.  Such a card keeps no id, so
the dictation notices above can neither replace it nor be replaced by it.

**A card that stays, raised before the service exists, waits for it for a
while.**  At an Omarchy login Tersio starts before the shell that serves
notifications has claimed the name, and every card of start-up was refused and
lost (GitHub issue #212).  Every start-up card is a :meth:`Notifier.stay` card,
and one refused because *nobody owns the name* now waits for an owner and is
raised again, within one window of :data:`SERVICE_WAIT_S` from the
notifier's construction; past it, or if nobody comes, the log says the card
never reached the screen.  A :meth:`Notifier.say` card never waits — it ends a
dictation, and a slow notification service must not become a slow dictation.
Only that refusal waits: a service that is there and
says no is not going to change its mind.

**Nothing here ever raises.**  A notification that cannot be shown is not a
reason to lose a dictation — it is logged and the dictation carries on.  That
is the same rule the empirics log follows, and for the same reason.
"""
from __future__ import annotations

import asyncio
import logging
import time

from dbus_fast import Message, MessageType, Variant
from dbus_fast.aio import MessageBus

from tersio.busname import NO_OWNER_ERRORS, wait_for_owner
from tersio.card_failure import CardFailure
from tersio.exception_text import exception_text
from tersio.identity import APP_ID

logger = logging.getLogger(__name__)

NOTIFICATIONS_BUS = "org.freedesktop.Notifications"
NOTIFICATIONS_PATH = "/org/freedesktop/Notifications"

#: What the notification is filed under on the desktop.  It is what the user
#: sees in System Settings -> Notifications if they ever want to silence it.
APP_NAME = "Tersio"

#: How long a card stays on screen, in milliseconds.  Long enough to read a
#: short sentence while looking somewhere else, short enough that it is gone
#: before the next dictation.
EXPIRE_MS = 6000

#: The expiry the notification specification defines as *never*: the card stays
#: until the user dismisses it.  What it is for is a condition that lasts the
#: whole run rather than one dictation -- a Tersio started with no cleanup key
#: (GitHub issue #59), or one whose start-up prune cleared nothing (GitHub issue
#: #54).  See :meth:`Notifier.stay`.  A six-second card cannot carry that news,
#: because the news outlives the card by hours.
#:
#: **Inferred, not measured here.**  The value is the specification's, and no
#: test in this repository can watch a real desktop honour it; what a card
#: raised this way actually does on a given desktop is a hand-drive.
NEVER_EXPIRES_MS = 0

#: The notification specification's ``urgency`` hint for *critical*, a byte.
#: :meth:`Notifier.stay` raises its card at this urgency as well as with
#: :data:`NEVER_EXPIRES_MS`, because an expiry of *never* is not honoured
#: everywhere.  Omarchy's notification server, which is its own shell, floors a
#: Low or Normal card's expiry to eight seconds and caps it at thirty whatever
#: the card asks for, and never expires a Critical one — verified in source,
#: ``basecamp/omarchy`` ``shell/plugins/notifications/Service.qml``
#: ``durationFor``, read at commit ``9c5482c`` on 2026-09-17 (GitHub issue
#: #100).  Without it every card meant to stay vanished there with nothing said.
#:
#: **What it costs elsewhere is inferred, not measured.**  The specification
#: says a critical notification should not expire on its own, which is what the
#: card was asking for already; some servers also show a critical card through
#: do-not-disturb.  Omarchy's does not, unless the sender is ``notify-send``.
CRITICAL_URGENCY = 2

#: How long to wait for the notification service to answer.  Short: the user is
#: mid-dictation and a slow notification service must not become a slow
#: dictation.  Exceeding it costs the message, never the text.
_CALL_TIMEOUT_S = 2.0

#: How long after raising a card Tersio still believes it may be on screen, if
#: no ``NotificationClosed`` has arrived to say otherwise.  The expiry plus a
#: margin: past this, a new card is made rather than an old id updated.  This is
#: the backstop, not the mechanism — the signal is — and it errs towards an
#: extra card, because the failure it exists to prevent is a silent one.
_ASSUME_CLOSED_AFTER_S = EXPIRE_MS / 1000.0 + 2.0

#: How long after a :class:`Notifier` is built a card refused because nobody
#: owns the service's name waits for somebody to take it (GitHub issue #212).
#: At an Omarchy login Tersio starts before the shell that serves notifications
#: has claimed the name — measured 2026-10-01: started a second before Tersio
#: and still without it three seconds later — so a card raised during start-up,
#: #108's refusal card the one measured, was refused and lost.
#:
#: **One window for the whole notifier, not one wait per card.**  Start-up
#: raises several cards in a row, and on a desktop with no notification service
#: at all each waiting its own thirty seconds would multiply what that desktop
#: costs.  Past the window a refused card is logged at once.
#:
#: **Thirty seconds is inferred, not measured.**  The laptop's journal does not
#: say when the shell claimed the name; the hand-drive on issue #212 does.
SERVICE_WAIT_S = 30.0


def _nobody_owns_the_service(reply: Message | None) -> bool:
    """Whether *reply* says nobody owns the notification service's name."""
    return (
        reply is not None
        and reply.message_type is MessageType.ERROR
        and reply.error_name in NO_OWNER_ERRORS
    )


class Notifier:
    """Puts one short message on screen, replacing whatever it said last.

    Parameters
    ----------
    bus:
        The session bus Tersio already holds for the portals.  Reused rather
        than opened again: one connection is one thing to disconnect cleanly.
    card_failure:
        Told when a card could not be shown and when one was, so the tray can
        say so (GitHub issue #246).  ``None`` is a notifier nobody reads.
    """

    def __init__(
        self, bus: MessageBus, card_failure: CardFailure | None = None
    ) -> None:
        self._bus = bus
        self.card_failure = card_failure
        # The id of the card believed to be on screen, so the next message
        # replaces it rather than piling on top.  0 means "no card of ours is
        # up", which the specification defines as "make a new one" — and it is
        # what this is reset to the moment the card closes.
        self._last_id = 0
        # When that card was raised, for the backstop in :meth:`say`.
        self._raised_at = 0.0
        # Until when a card refused for want of a service waits for one.
        self._wait_until = time.monotonic() + SERVICE_WAIT_S

    async def start(self) -> None:
        """Listen for Tersio's own cards closing.  Never raises.

        Without this the id of a card that has expired off screen is reused
        forever, and every message after the first updates a record nobody can
        see (see the module docstring).  A service that will not let us
        subscribe leaves the clock-based backstop, which is worse but not
        silent, so this is a warning rather than a failure.
        """
        try:
            self._bus.add_message_handler(self._on_signal)
            await asyncio.wait_for(
                self._bus.call(
                    Message(
                        destination="org.freedesktop.DBus",
                        path="/org/freedesktop/DBus",
                        interface="org.freedesktop.DBus",
                        member="AddMatch",
                        signature="s",
                        body=[
                            f"type='signal',interface='{NOTIFICATIONS_BUS}',"
                            f"member='NotificationClosed'"
                        ],
                    )
                ),
                timeout=_CALL_TIMEOUT_S,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "could not subscribe to notification-closed events (%s) — falling "
                "back to assuming a card is gone %.0f s after it was shown",
                exception_text(exc),
                _ASSUME_CLOSED_AFTER_S,
            )

    def _on_signal(self, msg: Message) -> None:
        """Forget our card's id as soon as the service says it has closed."""
        if (
            msg.message_type is not MessageType.SIGNAL
            or msg.interface != NOTIFICATIONS_BUS
            or msg.member != "NotificationClosed"
            or not msg.body
        ):
            return None
        if msg.body[0] == self._last_id:
            logger.debug("our notification %d closed — the next one is a new card",
                         self._last_id)
            self._last_id = 0
        return None

    async def _raise_card(
        self,
        message: str,
        *,
        replaces: int,
        expire_ms: int,
        hints: dict,
        may_wait: bool,
    ) -> int | None:
        """Ask the service for one card and return its id.  Never raises.

        The one place this module speaks to the notification service.  Both
        :meth:`say` and :meth:`stay` come through here, so the two cannot drift
        into filing themselves under different names or different icons; what
        they disagree about is exactly the four arguments — whether an
        existing card is being replaced, whether this one expires, how urgent
        it is, and whether it may wait for a service that is not there yet.

        Returns ``None`` when nothing was shown, for any reason.  A
        notification service that is missing, slow or angry is logged and
        otherwise ignored.

        **A card that may wait, waits for a service that is not there yet**,
        within the start-up window (:data:`SERVICE_WAIT_S`, GitHub issue
        #212), and is raised again the moment the name has an owner.  Only
        :meth:`stay` may: :meth:`say` ends a dictation and is awaited before
        that dictation's log line is written, so a wait there would hold the
        record of a dictation the user already has.  Every card refused for
        want of a service, waited for or not, ends in one line saying it never
        reached the screen — the line to look for when a card never came.
        """
        shown = await self._try_card(
            message,
            replaces=replaces,
            expire_ms=expire_ms,
            hints=hints,
            may_wait=may_wait,
        )
        if self.card_failure is not None:
            if shown is None:
                self.card_failure.report(message)
            else:
                self.card_failure.clear()
        return shown

    async def _try_card(
        self,
        message: str,
        *,
        replaces: int,
        expire_ms: int,
        hints: dict,
        may_wait: bool,
    ) -> int | None:
        """:meth:`_raise_card` without the tray's line: the card's id or ``None``."""
        reply = await self._notify(message, replaces, expire_ms, hints)
        if not _nobody_owns_the_service(reply):
            return self._card_id(message, reply)
        if may_wait and await self._wait_for_the_service(message):
            shown = self._card_id(
                message, await self._notify(message, replaces, expire_ms, hints)
            )
            if shown is not None:
                return shown
        logger.warning(
            "the card %r never reached the screen: there was no notification "
            "service to show it",
            message,
        )
        return None

    @staticmethod
    def _card_id(message: str, reply: Message | None) -> int | None:
        """The id in *reply*, or ``None`` — with the refusal logged."""
        if reply is None:
            return None
        if reply.message_type is MessageType.ERROR:
            logger.warning(
                "the notification service refused %r: %s", message, reply.error_name
            )
            return None
        return reply.body[0] if reply.body else None

    async def _wait_for_the_service(self, message: str) -> bool:
        """Wait what is left of the window for the service.  Never raises.

        ``True`` once somebody owns its name, ``False`` when the window has
        closed or the bus would not say.  A wait that ran out closes the
        window, so the next card is not held for a service that did not come.
        """
        remaining = self._wait_until - time.monotonic()
        if remaining <= 0:
            return False
        logger.info(
            "no notification service yet — holding %r for up to %.0f s",
            message,
            remaining,
        )
        try:
            if await wait_for_owner(self._bus, NOTIFICATIONS_BUS, timeout=remaining):
                return True
        except Exception as exc:  # noqa: BLE001 — the card's own line follows
            logger.warning(
                "could not wait for the notification service: %s", exception_text(exc)
            )
        self._wait_until = 0.0
        return False

    async def _notify(
        self, message: str, replaces: int, expire_ms: int, hints: dict
    ) -> Message | None:
        """One ``Notify`` call; the reply, or ``None`` if it could not be made."""
        try:
            reply = await asyncio.wait_for(
                self._bus.call(
                    Message(
                        destination=NOTIFICATIONS_BUS,
                        path=NOTIFICATIONS_PATH,
                        interface=NOTIFICATIONS_BUS,
                        member="Notify",
                        signature="susssasa{sv}i",
                        body=[
                            APP_NAME,
                            replaces,
                            # Tersio's own picture, by the icon name both install
                            # roads file it under (GitHub issue #687).  A generic
                            # theme name was drawn by each theme its own way, a
                            # green music note on the laptop.  The notification
                            # specification (section 5, Icons and Images) says
                            # only that this is a URI or an icon-theme name; it
                            # defines no error and no fallback for a name the
                            # theme does not hold, so a card for an icon that is
                            # not installed is still shown, with whatever
                            # picture the desktop gives an unknown name.
                            APP_ID,
                            APP_NAME,
                            message,
                            [],  # no action buttons: there is nothing to click
                            # ``desktop-entry`` names the same id, so the service
                            # can match the card to Tersio's desktop entry.
                            {**hints, "desktop-entry": Variant("s", APP_ID)},
                            expire_ms,
                        ],
                    )
                ),
                timeout=_CALL_TIMEOUT_S,
            )
        except Exception as exc:  # noqa: BLE001
            # Deliberately broad, and deliberately not re-raised.  It is still
            # logged, because a desktop that has stopped showing notifications
            # is worth knowing about before the day a dictation needs to say
            # something.
            logger.warning(
                "could not show the notification %r: %s", message, exception_text(exc)
            )
            return None
        return reply

    async def say(self, message: str) -> None:
        """Show *message*, replacing Tersio's previous notification.

        Never raises.  A notification service that is missing, slow or angry is
        logged and otherwise ignored — the dictation is what matters, and it
        has already happened by the time anything here is called.
        """
        if (
            self._last_id
            and time.monotonic() - self._raised_at > _ASSUME_CLOSED_AFTER_S
        ):
            # No close signal arrived, but the card cannot still be up.  Replacing
            # it would update a record nobody can see, which is the silence this
            # backstop exists to prevent.
            logger.debug(
                "no close signal for notification %d, and it is long past its "
                "expiry — making a new card",
                self._last_id,
            )
            self._last_id = 0

        shown = await self._raise_card(
            message,
            replaces=self._last_id,
            expire_ms=EXPIRE_MS,
            hints={},
            may_wait=False,
        )
        if shown is not None:
            self._last_id = shown
            self._raised_at = time.monotonic()

    async def stay(self, message: str) -> int | None:
        """Show a card that does not go away by itself.  Never raises.

        Returns the card's id, or ``None`` when nothing was shown, so a caller
        that knows its news has ended can take exactly that card down with
        :class:`CardCloser` (GitHub issue #138, finding #187).  The id is not
        remembered here: no other message may replace or close the card.

        For news that outlives a dictation: something about this whole run of
        Tersio that the user will still need to know about in an hour.  Two
        things are: a start with no cleanup key (GitHub issue #59), and a
        start-up prune that could clear nothing, which means both of the kept
        audio's disk bounds have stopped holding (GitHub issue #54).  For each
        of them this card is the only route to the screen until the tray icon
        of GitHub issue #43 exists.

        **It stands outside the replace-the-last-card discipline, on purpose.**
        Its id is never remembered, so no later dictation notice can replace it
        and erase it — which is precisely what the discipline in :meth:`say`
        would do to it, and would be worse than saying nothing at all, because
        the message would be gone with nothing in its place.  It also never
        replaces a card of :meth:`say`'s: a dictation's own news and this run's
        news are two different pieces of news and both are worth reading.

        **It is raised at Critical urgency** (:data:`CRITICAL_URGENCY`, GitHub
        issue #100), because a server that clamps expiry keeps nothing else up.
        """
        return await self._raise_card(
            message,
            replaces=0,
            expire_ms=NEVER_EXPIRES_MS,
            hints={"urgency": Variant("y", CRITICAL_URGENCY)},
            may_wait=True,
        )


class CardCloser:
    """Takes one card down by the id :meth:`Notifier.stay` returned for it.

    **Deliberately not a method of** :class:`Notifier`.  That class is a
    surface every fake and wrapper in the suite must answer whole, and a card
    that stays until its news has ended is needed by exactly one caller, the
    model-download reporter (:mod:`tersio.fetchcard`).  A separate object also
    cannot close a card by accident: it acts only on an id it is handed, so the
    missing-key card and the missing-hotkey card, whose ids nobody keeps, stay
    where they are.

    Never raises: a card that cannot be closed is a card the user dismisses.
    """

    def __init__(self, bus: MessageBus) -> None:
        self._bus = bus

    async def close(self, card_id: int) -> None:
        try:
            await asyncio.wait_for(
                self._bus.call(
                    Message(
                        destination=NOTIFICATIONS_BUS,
                        path=NOTIFICATIONS_PATH,
                        interface=NOTIFICATIONS_BUS,
                        member="CloseNotification",
                        signature="u",
                        body=[card_id],
                    )
                ),
                timeout=_CALL_TIMEOUT_S,
            )
        except Exception as exc:  # noqa: BLE001 — a card left up is cosmetic
            logger.warning(
                "could not close the notification %d: %s", card_id, exception_text(exc)
            )


__all__ = [
    "APP_NAME",
    "CRITICAL_URGENCY",
    "CardCloser",
    "EXPIRE_MS",
    "NEVER_EXPIRES_MS",
    "Notifier",
]
