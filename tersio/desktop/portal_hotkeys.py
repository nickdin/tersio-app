"""Claiming Tersio's hotkeys through the GlobalShortcuts portal.

Shared by every desktop whose portal implements GlobalShortcuts — KDE's and
Hyprland's both do (ADR-0003), differently enough that each desktop wraps this
listener with its own words and checks, and the same call works for both.

The portal reports the key going down (``Activated``) and coming back up
(``Deactivated``) as separate signals, which :class:`tersio.shortcuts.Gesture`
turns into tap and hold.  All five shortcuts are registered in one portal
session (``BindShortcuts`` takes a list).

**The traps written below were measured on KDE**, where the portal attaches a
key and reports it; they are kept for KDE and cost nothing where the portal
attaches none.  **On Hyprland** a fresh session's ``ListShortcuts`` names only
what *that* session bound (``xdg-desktop-portal-hyprland``
``src/portals/GlobalShortcuts.cpp``, read 2026-09-17), so :meth:`start` binds
on every run there — which opens no window, because that portal has none.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence

from dbus_fast import Message, MessageType
from dbus_fast.aio import MessageBus

from tersio.desktop.portal import Portal, make_token, v
from tersio.exception_text import exception_text
from tersio.shortcuts import (
    HOLD_THRESHOLD_S,
    PRESS,
    HOLD_SECONDS,
    START_GENERATION,
    Gesture,
    Shortcut,
    default_shortcuts,
)

logger = logging.getLogger(__name__)

INTERFACE = "org.freedesktop.portal.GlobalShortcuts"


class HotkeyListener:
    """Binds Tersio's shortcuts and turns their flanks into gesture actions.

    *on_gesture* is awaited with ``(shortcut id, action)`` every time a gesture
    means something — the action being one of :class:`Gesture`'s constants.  It
    runs as its own task, so a slow action never delays the next key event.

    Each shortcut carries its own :class:`Gesture`, because they are separate
    keys and a press on one says nothing about the state of the other.  What
    stops the two from starting two overlapping dictations is the caller, which
    is where the microphone lives; :meth:`reset` is how it tells a gesture that
    the start it reported was refused.
    """

    def __init__(
        self,
        bus: MessageBus,
        portal: Portal,
        on_gesture: Callable[..., Awaitable[None]],
        shortcuts: "Sequence[Shortcut] | None" = None,
        hold_threshold_s: float = HOLD_THRESHOLD_S,
        *,
        binding_note: str = "",
    ) -> None:
        self._bus = bus
        #: What registering means on this desktop, in words for the log —
        #: a settings window on KDE, a line to paste on Hyprland.
        self._binding_note = binding_note
        self._portal = portal
        self._on_gesture = on_gesture
        self._shortcuts = tuple(shortcuts) if shortcuts is not None else default_shortcuts()
        if not self._shortcuts:
            raise ValueError("a HotkeyListener with no shortcuts would never do anything")
        # Only the keys that can be held get a tap-versus-hold machine.  A key
        # without one is not "a gesture machine that does nothing" — it takes a
        # different path through _on_signal, because a state machine asked to
        # model a stateless press invents states nobody wanted.
        self._gestures = {
            s.id: Gesture(hold_threshold_s, shortcut_id=s.id)
            for s in self._shortcuts
            if s.holdable
        }
        self._by_id = {s.id: s for s in self._shortcuts}
        self._session: str | None = None
        # Tasks are held onto until they finish: asyncio only keeps a weak
        # reference to a running task, so one that is not stored can be
        # garbage-collected mid-flight.
        self._tasks: set[asyncio.Task] = set()

    @property
    def shortcuts(self) -> "tuple[Shortcut, ...]":
        """Every shortcut this listener registers, in registration order."""
        return self._shortcuts

    def held(self, shortcut_id: str) -> bool:
        """Whether the key is down now (:attr:`~tersio.shortcuts.Gesture.held`)."""
        gesture = self._gestures.get(shortcut_id)
        return gesture is not None and gesture.held

    def release_loss_modifiers(self, shortcut_id: str) -> frozenset[str]:
        """None: the portal delivers a key's release whatever comes up first."""
        return frozenset()

    def reset(self, shortcut_id: str, generation: "int | None" = None) -> bool:
        """Tell one shortcut's gesture that a dictation it reported is over.

        Five callers.  A refused start — the microphone would not open, or
        Tersio is paused — whose dictation never began: without the reset that
        gesture would think one is running and read the user's next press as
        the tap that ends it.  A stranded ending, whose dictation did begin.
        A recording finished from elsewhere (``FinishedElsewhere``, GitHub issue
        #279) — by the other dictation key, which also needs its own reset
        because its press started nothing, or by the tray menu.  The box of
        a cap-ended dictation leaving the screen (``BoxLeft``), which only
        forgets that key's pending swallow.  And a cap-ended dictation that
        turned out empty (``HeardNothing``, GitHub issue #290), which forgets
        it the same way.  Never called to end a recording the caller means to
        keep (GitHub issue #70), except by a ``HoldWasATap``, which takes a
        short silent hold back so the recording goes on (GitHub issue #694).
        Returns whether the gesture applied it: ``False`` when a later start
        had been reported (GitHub issue #733).

        *generation* is the one this listener passed to the caller with the
        start being reset (see :meth:`_dispatch`); a later start makes the reset
        do nothing (GitHub issues #206, #209).  ``None`` resets whatever is
        there.
        """
        gesture = self._gestures.get(shortcut_id)
        return gesture is not None and gesture.reset(generation)

    async def start(self) -> None:
        """Open a shortcuts session and bind the key combination.

        Raises :class:`~tersio.desktop.portal.PortalError` if the desktop refuses.
        """
        # The handler and the match rule stay for the life of the process:
        # the shortcut is meant to work until Tersio is stopped.
        self._bus.add_message_handler(self._on_signal)
        await self._portal.add_match(f"type='signal',interface='{INTERFACE}'")

        token = make_token("gs")
        _, res = await self._portal.request(
            INTERFACE,
            "CreateSession",
            "a{sv}",
            [{
                "handle_token": v("s", token),
                "session_handle_token": v("s", make_token("gssess")),
            }],
            handle_token=token,
            what="a session for the global hotkey",
        )
        self._session = res["session_handle"].value

        registered = await self._already_registered()
        missing = [s for s in self._shortcuts if s.id not in registered]
        if not missing:
            # Nothing to do, and doing nothing is the point: see _bind().
            logger.debug(
                "every shortcut (%s) is already registered from an earlier run — "
                "not re-binding",
                ", ".join(s.id for s in self._shortcuts),
            )
        else:
            # ALL of them, never only the missing ones.  Measured 2026-08-19:
            # BindShortcuts *replaces* this component's whole shortcut set, so a
            # call naming one id silently deletes every other id the component
            # holds — from the portal's own list and from KDE's file alike.  It
            # reports nothing about having done so.  Binding one of Tersio's two
            # therefore destroys the other, which is what happened when this
            # bound `missing`: the raw hotkey registered fine, took the cleaned
            # one with it, and the next start registered the cleaned one and
            # took the raw one back.  Neither run said anything was wrong.
            logger.info(
                "registering %s, which this session does not hold yet — every "
                "Tersio shortcut is registered together, because KDE replaces "
                "the whole set rather than adding to it",
                ", ".join(s.id for s in missing),
            )
            await self._bind(self._shortcuts)

        # The portal's own reply is deliberately not reported here.  It claims
        # success whether or not a key was attached, so repeating it would be
        # reassurance the desktop never gave.  Nothing else is reported either:
        # the desktop's own record cannot say which of its entries belongs to
        # this run, so the announcement that used to read it here got live and
        # dead wrong in both directions and was removed (GitHub issue #4).
        # Whether the hotkeys answer is the tray's to say (GitHub issue #43).

    async def _already_registered(self) -> set[str]:
        """Return the ids the desktop already holds for this program.

        **On KDE**, measured 2026-08-19: a *fresh* session sees shortcuts bound
        by earlier runs, and — the part that matters — those shortcuts deliver
        their presses to that fresh session without being bound again.  So there
        this is a real answer to "has this already been set up?".  **On
        Hyprland** a fresh session lists only what it bound itself (see the
        module docstring), so the answer is always "nothing" and every start
        binds — which is what that portal needs.

        Only the ids are used.  The triggers this call reports are the same
        optimistic fiction ``BindShortcuts`` tells, and are ignored.
        """
        token = make_token("gs")
        _, res = await self._portal.request(
            INTERFACE,
            "ListShortcuts",
            "oa{sv}",
            [self._session, {"handle_token": v("s", token)}],
            handle_token=token,
            what="the list of shortcuts already registered",
        )
        return {sid for sid, _ in res.get("shortcuts", v("a(sa{sv})", [])).value}

    async def _bind(self, shortcuts: "Sequence[Shortcut]") -> None:
        """Register *shortcuts* with the desktop — once per machine on KDE, every start on Hyprland.

        **On KDE this call opens the Shortcuts settings window**, every single time,
        measured 2026-08-19: ``BindShortcuts`` at 14:49:56, System Settings
        launched at 14:49:57.  That is KDE showing the user what was just
        claimed, and it is reasonable once — it is intolerable on every start,
        which is what happened while Tersio called this unconditionally.  Hence
        the check in :meth:`start`.

        **On KDE it also replaces the component's whole shortcut set**, measured
        2026-08-19.  Binding ``[tersio-dictate-raw]`` alone,
        with ``tersio-dictate`` present and holding Ctrl+Space, left the portal
        listing only the raw one and left ``kglobalshortcutsrc`` holding only
        the raw one: the other shortcut was deleted, from both, with no error
        and nothing in any log.  So *shortcuts* is always every shortcut Tersio
        has, never the subset that happens to be missing — and this is the third
        thing this portal reports success for while doing something else
        (``docs/wayland-input.md``).
        """
        triggers = ", ".join(s.trigger for s in shortcuts)
        logger.info("registering the hotkey(s) %s. %s", triggers, self._binding_note)
        token = make_token("gs")
        await self._portal.request(
            INTERFACE,
            "BindShortcuts",
            "oa(sa{sv})sa{sv}",
            [
                self._session,
                [
                    (s.id, {
                        "description": v("s", s.description),
                        "preferred_trigger": v("s", s.trigger),
                    })
                    for s in shortcuts
                ],
                "",  # parent window — none, Tersio has no window
                {"handle_token": v("s", token)},
            ],
            handle_token=token,
            what=f"the global hotkey(s) {triggers}",
        )

    def _on_signal(self, msg: Message) -> None:
        """Turn an incoming shortcut signal into a gesture action."""
        if (
            msg.message_type is not MessageType.SIGNAL
            or msg.interface != INTERFACE
            or msg.member not in ("Activated", "Deactivated")
        ):
            return None

        # Signature is `osta{sv}`: session handle, shortcut id, timestamp, options.
        session, shortcut_id = msg.body[0], msg.body[1]
        shortcut = self._by_id.get(shortcut_id)
        if session != self._session or shortcut is None:
            return None

        # A key that cannot be held: the press is the whole meaning, and the
        # release says nothing.  Reporting the release too would make a mark
        # land twice for one press.
        if not shortcut.holdable:
            if msg.member == "Activated":
                self._dispatch(shortcut_id, PRESS)
            return None

        gesture = self._gestures[shortcut_id]

        # The portal supplies its own timestamp, but the clock it is measured
        # against is not documented per-desktop.  Our own arrival time is the
        # one thing we can be sure about, and the gap between the two is far
        # below the 300 ms this decision turns on.
        now = time.monotonic()
        action = (
            gesture.pressed(now)
            if msg.member == "Activated"
            else gesture.released(now)
        )
        if action is not None:
            self._dispatch(
                shortcut_id,
                action,
                gesture.generation if action == Gesture.START else None,
                gesture.last_hold_s if action == Gesture.STOP_HOLD else None,
            )
        return None

    def _dispatch(
        self,
        shortcut_id: str,
        action: str,
        generation: "int | None" = None,
        hold_s: "float | None" = None,
    ) -> None:
        """Run the caller's handler as its own task, and keep hold of it.

        A ``START`` carries the gesture's :attr:`~Gesture.generation`, read
        here — synchronously, in the same step that changed the gesture — in
        :data:`~tersio.shortcuts.START_GENERATION`, so the handler can later say
        *which* start a reset is about.  A ``STOP_HOLD`` carries how long the key
        was down, in :data:`~tersio.shortcuts.HOLD_SECONDS`, so the daemon can
        tell a hold that is nearly a tap from a real one (GitHub issue #694).

        Held onto until it finishes: asyncio keeps only a weak reference to a
        running task, so one that is not stored can be collected mid-flight.
        """
        # A task copies the context it is created in, so the generation is
        # visible to the handler without a third argument every handler would
        # have to accept.
        token = START_GENERATION.set(generation)
        hold_token = HOLD_SECONDS.set(hold_s)
        try:
            task = asyncio.get_running_loop().create_task(
                self._on_gesture(shortcut_id, action)
            )
        finally:
            HOLD_SECONDS.reset(hold_token)
            START_GENERATION.reset(token)
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task) -> None:
        """Drop a finished gesture task, and never let it fail quietly.

        Nothing awaits these tasks, so an exception the callback did not expect
        would otherwise surface only as asyncio's "Task exception was never
        retrieved" at garbage-collection time, if at all — a dictation lost with
        no explanation.
        """
        self._tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error(
                "the gesture handler failed: %s", exception_text(exc), exc_info=exc
            )
