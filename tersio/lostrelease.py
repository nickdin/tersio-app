"""Finishing a dictation whose key release never arrived (GitHub issue #55).

Not a desktop capability: the screen lock is announced by an ordinary
session-bus service, and the fallback is a timer.  It subscribes on the
connection the desktop layer already holds — one bus, one place that knows how
to listen on it — which is why it is handed that layer's *signals* rather than
opening a connection of its own.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING

from dbus_fast import Message, MessageType

from tersio.exception_text import exception_text

if TYPE_CHECKING:
    from tersio.desktop import Signals

logger = logging.getLogger(__name__)

#: The member every screen-lock interface a desktop names emits (the desktop
#: layer's ``Desktop.screen_lock_interfaces``).  Its body is one boolean: true when
#: the screen has just locked, false when it has just been unlocked.  Only true
#: means anything here.
SCREEN_LOCK_MEMBER = "ActiveChanged"

#: What the log says when the lock signal is what ended a dictation.
SCREEN_LOCKED = "the screen locked"

#: How long a recording may run before Tersio finishes it unasked.
#:
#: **What this number is for.**  The screen lock above is the one cause that
#: announces itself where Tersio can hear it.  The others do not.  A suspend
#: and a session switch are announced by ``systemd-logind`` on the *system*
#: bus, which would mean a second connection — deliberately not opened, because
#: one bus is one thing to keep working and the fallback below covers those
#: cases anyway.  A portal that restarts mid-press announces nothing at all.
#: So there has to be an ending that needs no announcement, and this is it.
#:
#: **Why it is longer than the recording cap rather than shorter.**  The
#: obvious reading is that a release ought to arrive within a minute or two, so
#: a short timeout would finish a stranded dictation sooner.  It would also cut
#: off dictations people meant to make: tapping a hotkey starts a recording
#: with no key held at all, and speaking for five minutes is an ordinary thing
#: to do.  Nothing here can tell those apart — whether the key is still
#: physically down is the gesture machine's knowledge, not this module's — so
#: a short number would be a guess that costs sentences.
#:
#: The number is therefore tied to ``tersio.audio.MAX_RECORDING_S``, the point
#: at which the recording stops growing: ten minutes, plus thirty seconds.
#:
#: **Since GitHub issue #241 the cap ends the dictation itself**, and this
#: timer is the backstop behind it.  A recording that reaches ten minutes is
#: ended there by the daemon (``Dictation.end_at_cap``), so for any recording
#: whose microphone is still delivering, the cap's ending always comes first
#: and this timer later fires at a recording that is already over — which
#: ends nothing, as after every ordinary dictation.  Sitting above the cap is
#: what keeps it that way: a timeout at or below it would end long
#: dictations by a lost-release ending, with the wrong words in the log.
#:
#: **What it is still for** is a recording that never reaches the cap because
#: its audio stopped arriving: the cap is counted in the samples the sound
#: card delivered, not in seconds, so a card that stalls mid-recording never
#: reaches it (inferred from ``tersio/audio.py``'s callback; no such stall has
#: been measured).  Such a recording is ended here, half a minute past the cap's moment, and
#: is handed over like any stranded one: never pasted, because the key may
#: still be held.  A capped dictation is never ended twice by the two: both
#: name the recording they are about, and the daemon ends one only while it is
#: still the one recording.
#:
#: It is a number here rather than an import of ``tersio.audio``, because this
#: module talks to D-Bus and knows nothing about microphones;
#: ``tests/test_lost_release.py`` is what holds it above the cap so the two
#: cannot drift apart.
LOST_RELEASE_TIMEOUT_S = 630.0


#: What a caller is told when a release has gone missing: the cause in plain
#: words, and — for a timer, never for a signal — which recording it was armed
#: for.  See :meth:`LostReleaseWatch.start`.
LostRelease = Callable[[str, "str | None", "float | None"], Awaitable[None]]


def overdue(after_s: float) -> str:
    """What the log says when the timeout is what ended a dictation."""
    return f"no release arrived in {after_s:.0f} s"


class LostReleaseWatch:
    """Finishes a dictation whose key release the desktop lost, unasked.

    A hotkey's release can go missing — the screen locks with the key held, the
    machine suspends, the portal restarts mid-press.  Until GitHub issue #55
    exactly one thing woke such a dictation: the user pressing that key again.
    Nobody who does not know that is what is needed will do it, and until they
    do there is no delivery, no line in ``empirics.jsonl`` and no kept
    recording.

    So this watch gives the dictation two other ways to end, and the caller
    turns either of them into the same ending the user's own press would have
    produced.

    **The signals, and what each costs.**

    * **The screen locking** — the desktop's ``screen_lock_interfaces``, on the session
      bus Tersio is already connected to.  It is the cause Nicklas actually
      hit on 2026-08-24, and it is exact: the dictation ends at the moment the
      release was lost rather than some interval later.  What it costs is that
      a *deliberate* lock ends a dictation too — lock the screen mid-sentence
      to fetch a coffee and the recording is finished, transcribed and put on
      the clipboard rather than still running when you come back.  That is the
      right trade here, because on this desktop the lock is what loses the
      release in the first place: the recording would not have survived the
      lock in any useful sense, and nothing recorded is thrown away.
    * **Time passing** — :data:`LOST_RELEASE_TIMEOUT_S`, whose own comment says
      what it is for, why it is longer than the recording cap rather than
      shorter, and what a long dictation loses when it hits it.

    **What was deliberately not subscribed to.**  A suspend and a session
    switch are announced by ``systemd-logind`` on the *system* bus, and hearing
    them would mean a second bus connection.  The timeout covers both without
    one.  A desktop configured to lock the screen when it suspends or switches
    user would raise the signal above on the way, and get the exact ending
    rather than the slow one — but whether this desktop is configured that way
    has not been checked, so nothing here counts on it.  The portal's own
    ``Session.Closed`` — the
    portal restarting — is not subscribed to either: that signal belongs to the
    shortcuts session in :mod:`tersio.desktop`, and a portal restart takes the
    hotkeys with it, which is a larger question than this one.

    **Nothing here is undone at shutdown, on purpose.**  The message handler and
    the two match rules are wanted for the whole life of the process, exactly
    like :class:`~tersio.desktop.Hotkeys` listener's; and the timers are
    :meth:`asyncio.loop.call_later` handles, which cost nothing to leave
    pending and are not tasks a closing loop can complain about.
    """

    def __init__(
        self,
        portal: "Signals",
        *,
        interfaces: "Sequence[str]",
        after_s: float = LOST_RELEASE_TIMEOUT_S,
    ) -> None:
        #: The bus connection is the portal's, never a second one of our own.
        self._portal = portal
        #: Which interfaces announce a screen lock is the desktop's to say
        #: (:attr:`tersio.desktop.Desktop.screen_lock_interfaces`), so it is
        #: required rather than defaulted: a default here would be this module
        #: naming a desktop.
        self._interfaces = tuple(interfaces)
        self._after_s = after_s
        self._when_lost: LostRelease | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        # Held onto until they finish: asyncio keeps only a weak reference to a
        # running task, so one that is not stored can be collected mid-flight.
        self._tasks: set[asyncio.Task] = set()

    async def start(self, when_lost: LostRelease) -> None:
        """Listen for the lock signal, and remember who to tell.

        *when_lost* is awaited with ``(cause, shortcut_id, started_at)`` every
        time something says a release has been lost.  The last two are ``None``
        for a signal, which speaks about whatever is recording now, and are
        filled in for a timer, which speaks about one particular recording and
        must not end a later one that happens to be on the same key.

        The callback is given here rather than to ``__init__`` because the
        object that answers it — the daemon's ``Dictation`` — needs this watch
        in order to be built.
        """
        self._when_lost = when_lost
        self._loop = asyncio.get_running_loop()
        self._portal.bus.add_message_handler(self._on_message)
        for interface in self._interfaces:
            await self._portal.add_match(
                f"type='signal',interface='{interface}',"
                f"member='{SCREEN_LOCK_MEMBER}'"
            )

    def arm(self, shortcut_id: str, started_at: float) -> None:
        """Start the fallback timer for one recording.

        *started_at* identifies the recording, and comes back untouched when
        the timer fires, so the caller can tell its own recording from a later
        one on the same key.

        **There is deliberately no way to cancel it.**  A timer that has to be
        disarmed is a timer that can be left armed by a path nobody thought
        about, and the failure then is a dictation ended in the middle of
        itself.  Left to fire, the worst that happens is one callback that
        looks at a recording that is over and does nothing — which is what
        happens after every ordinary dictation.
        """
        if self._when_lost is None:
            # Built and never started.  Arming would schedule a callback with
            # nobody to tell, so say so once rather than fire into nothing.
            logger.debug(
                "no fallback timer for %s: this watch was never started",
                shortcut_id,
            )
            return
        asyncio.get_running_loop().call_later(
            self._after_s, self._tell, overdue(self._after_s), shortcut_id, started_at
        )

    def _on_message(self, msg: Message) -> None:
        """Turn a screen-lock signal into one ending, and ignore the unlock."""
        if (
            msg.message_type is MessageType.SIGNAL
            and msg.interface in self._interfaces
            and msg.member == SCREEN_LOCK_MEMBER
            and msg.body
            and bool(msg.body[0])
        ):
            self._tell(SCREEN_LOCKED, None, None)
        # Never claims the message: other handlers on this bus — the portal's
        # own answers, the hotkey signals — have to see it too.
        return None

    def _tell(
        self,
        cause: str,
        shortcut_id: "str | None",
        started_at: "float | None",
    ) -> None:
        """Hand one lost release to the caller, as its own task.

        Synchronous because both callers are: a D-Bus message handler and a
        timer callback.  The work itself takes a whole pipeline — seconds — so
        it cannot be done here without stopping the loop that serves the bus.
        """
        if self._when_lost is None or self._loop is None:
            return
        task = self._loop.create_task(self._when_lost(cause, shortcut_id, started_at))
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: "asyncio.Task") -> None:
        """Drop a finished task, and never let one fail quietly.

        Nothing awaits these, so an unexpected exception would otherwise
        surface only as asyncio's "Task exception was never retrieved" at
        collection time, if at all — a dictation lost with no explanation.
        """
        self._tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error(
                "finishing a dictation whose release was lost failed: %s",
                exception_text(exc),
                exc_info=exc,
            )
