"""Which window had focus when the dictation started, and which has it now.

**The hazard this exists for.**  Text is delivered by putting it on the
clipboard and sending Ctrl+V (``tersio/desktop/kde/deliver.py``).  Ctrl+V goes to whatever
window has focus *at that moment* — and between pressing the hotkey and the
text being ready there is a transcription and, in cleaned mode, a network call.
A user who alt-tabs during those seconds gets their dictation pasted into
someone else's document.  Dikta guards this on Windows with a foreground-window
handle; this is the same guard, built the way this desktop allows.

How it works
------------
KWin knows which window is focused and will not say so over D-Bus — its one
method for it, ``queryWindowInfo``, asks the *user* to click a window.  But
KWin will run a script of ours inside itself, and inside a KWin script
``workspace.activeWindow`` is simply available.  So :meth:`FocusGuard.current`
loads ``kwin_focus.js`` into KWin, which calls straight back into this process
over D-Bus with the focused window's uuid, and then unloads it again.

Measured 2026-08-19 on this machine: **8-9 ms** per reading, three readings in
a row.  That is cheap enough to do twice per dictation and is why this is a
question asked on demand rather than a script left running.

What it costs to be wrong
-------------------------
**Never guard on a missing fact.**  An unknown window — the reading failed, no
window was focused, KWin refused the script — means *paste normally*, never
*withhold*.  The asymmetry is deliberate and is Dikta's: pasting into the wrong
window can destroy someone's work, while an unnecessary clipboard-only delivery
costs one keystroke.  Every failure path here therefore returns ``None``, and
``None`` disables the guard for that delivery.

The name
--------
This process owns the D-Bus name ``org.tersio.FocusGuard`` for as long as the
guard is on; the script calls back to that name.  A second Tersio cannot take
it, and since GitHub issue #11 that is no longer an accident to make the best
of: the name is claimed at start-up by :func:`tersio.single_instance.claim`,
and a Tersio that finds it taken stops rather than running with the guard off
beside the one that has it.  :meth:`FocusGuard.start` still asks for the name
itself and still handles being refused — it is asked for on the same
connection, so the ordinary answer here is ``ALREADY_OWNER``, and the refusal
below is what is left for the roads that reach it anyway: a claim the bus could
not answer, and any caller that is not the daemon.
"""
import asyncio
import logging
from pathlib import Path

from dbus_fast import Message, MessageType, NameFlag, RequestNameReply
from dbus_fast.aio import MessageBus
from dbus_fast.service import ServiceInterface, method

from tersio.desktop import Window
from tersio.exception_text import exception_text
from tersio.single_instance import SERVICE_NAME

logger = logging.getLogger(__name__)

KWIN_BUS = "org.kde.KWin"
KWIN_SCRIPTING_PATH = "/Scripting"
KWIN_SCRIPTING_INTERFACE = "org.kde.kwin.Scripting"

#: The name this process claims so the KWin script can call back into it, and
#: the object it calls.  Both are spelled again inside ``kwin_focus.js``; they
#: are the two halves of one handshake and have to match.
#:
#: **The name is not this module's.**  It is Tersio's single-instance lock
#: (:data:`tersio.single_instance.SERVICE_NAME`, where it is defined and why it
#: can never be renamed), and this guard only borrows it as its call-back
#: address.  A focus guard written for another desktop must not take it along.
SERVICE_PATH = "/org/tersio/FocusGuard"

#: What KWin files the loaded script under.  Unloaded before every load, so a
#: Tersio that died mid-reading leaves nothing behind that the next one trips
#: over.
PLUGIN_NAME = "tersio-focus"

#: The script KWin runs.  It ships beside this module.
SCRIPT_PATH = Path(__file__).with_name("kwin_focus.js")

#: How long to wait for KWin to run the script and call back.  A reading takes
#: about 9 ms, so this is two orders of magnitude of headroom; exceeding it
#: means KWin is not going to answer, and the delivery goes ahead unguarded.
_READING_TIMEOUT_S = 1.5

#: How long to wait for any one D-Bus call to KWin.  Separate from the reading
#: budget above because a wedged KWin should not hold a dictation for the whole
#: of it.
_CALL_TIMEOUT_S = 1.0


class _Callback(ServiceInterface):
    """The object the KWin script calls.  One method, one job.

    The reading is handed to whichever :class:`asyncio.Future` is waiting.  A
    report arriving with nobody waiting is a stale answer from a reading that
    already timed out; it is dropped rather than kept, because the next reading
    must not be served last reading's window.
    """

    def __init__(self) -> None:
        super().__init__(SERVICE_NAME)
        self.pending: asyncio.Future[tuple[str, str, str]] | None = None

    # No ``from __future__ import annotations`` in this module, and this method
    # is why: dbus-fast reads the D-Bus type signature out of these annotations
    # at decoration time, so under PEP 563 it would be handed the string ``"'s'"``
    # rather than the type ``s`` and refuse to build the interface.  The return
    # annotation is absent for the same reason — an annotated ``None`` is not a
    # signature dbus-fast knows.
    @method()
    def Report(self, uuid: "s", resource_class: "s", caption: "s"):  # noqa: N802,F821,ANN201
        if self.pending is None or self.pending.done():
            logger.debug("focus reading arrived with nobody waiting — dropped")
            return
        self.pending.set_result((uuid, resource_class, caption))


class FocusGuard:
    """Reads the focused window from KWin, on demand.

    Off until :meth:`start` succeeds, and off for good if it does not.  While
    it is off, :meth:`current` returns ``None`` and every delivery pastes
    normally — see the module docstring on why that is the safe direction.
    """

    def __init__(self, bus: MessageBus, script_path: Path = SCRIPT_PATH) -> None:
        self._bus = bus
        self._script_path = script_path
        self._callback = _Callback()
        self._enabled = False
        # One reading at a time: two overlapping loads would both be filed
        # under PLUGIN_NAME and each would unload the other's script.
        self._lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        """Whether readings are actually available."""
        return self._enabled

    async def start(self) -> bool:
        """Claim the D-Bus name and prove the route works with one reading.

        Returns whether the guard is on.  Never raises: a desktop that will not
        run the script is a Tersio without a focus guard, not a Tersio that
        refuses to dictate.  It says so loudly either way, because a guard
        silently absent is worse than one openly missing.
        """
        if not self._script_path.is_file():
            logger.warning(
                "the focus guard is OFF: %s is missing, so KWin has nothing to run. "
                "Dictations will paste into whatever window has focus when the text "
                "is ready.",
                self._script_path,
            )
            return False

        try:
            self._bus.export(SERVICE_PATH, self._callback)
            # DO_NOT_QUEUE, and the reply is checked: `request_name` does NOT
            # raise when the name is already owned — it answers `IN_QUEUE` and
            # leaves this process waiting to inherit the name later.  Discarding
            # that reply is what the Phase 5 review found: a second Tersio
            # believed it owned the name, and its very first act as a "working"
            # guard is to unload the KWin script the FIRST one is using, under
            # the same plugin name.  It then blamed KWin for the silence.
            reply = await asyncio.wait_for(
                self._bus.request_name(SERVICE_NAME, NameFlag.DO_NOT_QUEUE),
                timeout=_CALL_TIMEOUT_S,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "the focus guard is OFF: could not claim the bus name %s (%s). "
                "Dictations will paste into whatever window has focus when the "
                "text is ready.",
                SERVICE_NAME,
                exception_text(exc),
            )
            return False

        if reply not in (RequestNameReply.PRIMARY_OWNER, RequestNameReply.ALREADY_OWNER):
            logger.warning(
                "the focus guard is OFF: the bus name %s is already taken (%s), which "
                "means another Tersio is running. Only one of them can guard, and "
                "this one will paste into whatever window has focus when the text is "
                "ready. Stop the other Tersio — two of them share one microphone.",
                SERVICE_NAME,
                reply.name,
            )
            return False

        # Enabled before the trial reading, because `_read` refuses to run while
        # disabled.  Turned back off below if KWin does not answer.
        self._enabled = True
        reading = await self._read(raw=True)
        if reading is None:
            self._enabled = False
            logger.warning(
                "the focus guard is OFF: KWin did not answer a trial reading. "
                "Dictations will paste into whatever window has focus when the text "
                "is ready — check the wrong-window risk in GitHub issue #13.",
            )
            return False

        # An answer naming no window is a success, not a failure: it means
        # nothing had focus at that instant, which is a real and momentary state
        # during any window switch.  Turning the guard off over it would leave a
        # Tersio started at exactly the wrong moment unguarded for the whole day.
        logger.info(
            "focus guard on — a dictation delivers only into the window it was "
            "spoken into (now: %s)",
            reading.describe() if reading else "nothing focused",
        )
        return True

    async def current(self) -> "Window | None":
        """The window with focus right now, or ``None`` if that is unknown.

        ``None`` covers every way the answer can fail to arrive — the guard is
        off, KWin refused the script, the reply never came, or no window is
        focused at all.  All of them mean the same thing to the caller: deliver
        normally, because a guard that fires on a missing fact is worse than no
        guard.
        """
        return await self._read()

    async def _read(self, raw: bool = False) -> "Window | None":
        """One reading, with the guard's enabled check and all its timeouts.

        *raw* is for :meth:`start`, which has to tell *KWin did not answer*
        apart from *KWin answered that nothing has focus*.  Both are ``None`` to
        an ordinary caller and only the first means the route is broken, so with
        *raw* set the second comes back as an empty :class:`Window` instead.
        """
        if not self._enabled:
            return None

        async with self._lock:
            loop = asyncio.get_running_loop()
            self._callback.pending = loop.create_future()
            try:
                # Unload first: a previous reading that died between load and
                # unload would otherwise leave KWin refusing the new one.  A
                # failure here is expected in the ordinary case (nothing is
                # loaded) and is not worth a word.
                await self._call("unloadScript", "s", [PLUGIN_NAME], quiet=True)
                if await self._call(
                    "loadScript", "ss", [str(self._script_path), PLUGIN_NAME]
                ) is None:
                    return None
                if await self._call("start", "", []) is None:
                    return None
                uuid, resource_class, caption = await asyncio.wait_for(
                    self._callback.pending, timeout=_READING_TIMEOUT_S
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "KWin did not report the focused window within %.1f s — this "
                    "delivery goes ahead without the focus guard",
                    _READING_TIMEOUT_S,
                )
                return None
            finally:
                self._callback.pending = None
                await self._call("unloadScript", "s", [PLUGIN_NAME], quiet=True)

        if not uuid:
            # No window focused at all — a real state, and a brief one during
            # any window switch.  Unknown, not different.
            logger.debug("no window has focus — the guard has nothing to compare")
            return Window("") if raw else None
        return Window(uuid, resource_class, caption)

    async def close(self) -> None:
        """Leave nothing of ours loaded in KWin.  Idempotent, never raises."""
        if not self._enabled:
            return
        self._enabled = False
        await self._call("unloadScript", "s", [PLUGIN_NAME], quiet=True)

    async def _call(
        self, member: str, signature: str, body: list, *, quiet: bool = False
    ) -> object | None:
        """One method call to KWin's scripting interface.

        Returns the first value of the reply, or ``None`` if the call failed in
        any way at all.  *quiet* suppresses the warning for calls whose failure
        is ordinary — unloading a script that was never loaded.
        """
        try:
            reply = await asyncio.wait_for(
                self._bus.call(
                    Message(
                        destination=KWIN_BUS,
                        path=KWIN_SCRIPTING_PATH,
                        interface=KWIN_SCRIPTING_INTERFACE,
                        member=member,
                        signature=signature,
                        body=body,
                    )
                ),
                timeout=_CALL_TIMEOUT_S,
            )
        except Exception as exc:  # noqa: BLE001
            if not quiet:
                logger.warning(
                    "KWin did not answer %s: %s", member, exception_text(exc)
                )
            return None

        if reply.message_type is MessageType.ERROR:
            if not quiet:
                logger.warning("KWin refused %s: %s", member, reply.error_name)
            return None
        return reply.body[0] if reply.body else True


__all__ = ["KWIN_BUS", "SCRIPT_PATH", "FocusGuard"]
