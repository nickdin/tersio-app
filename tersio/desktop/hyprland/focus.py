"""Which window has focus on Hyprland: ``activewindow``, compared by ``stableId``.

**The hazard is KDE's** (:mod:`tersio.desktop.kde.focus`): Ctrl+V reaches
whatever has focus when the text is ready, seconds after the dictation began.

**How it is read.**  One ``j/activewindow`` request to Hyprland's socket
(:mod:`tersio.desktop.hyprland.ipc`), asked on demand — twice per pasted
dictation, never on a timer.  Hyprland answers with the focused window as JSON,
or ``{}`` when nothing has focus (v0.56.2, ``src/debug/HyprCtl.cpp``
``activeWindowRequest``, read 2026-09-17).  Watching the event socket's
``activewindowv2`` instead would keep a connection open for the whole run to
answer a question asked twice a dictation.

**Why ``stableId`` and not ``address``.**  The address is the window object's
pointer: unique among live windows, reusable the moment one closes — so a
window opened mid-dictation could inherit the address of the one it replaced
and the guard would paste into a stranger.  ``stableId`` is a counter Hyprland
increments for every window it creates and never reuses within a session
(v0.56.2, ``src/desktop/view/Window.cpp``, ``m_stableID(windowIDCounter++)``,
verified in source).  That is the identity; the class and the title are only
the readable name for the log.

**Never guard on a missing fact.**  No socket, no answer in time, an answer in
a shape this module does not know, nothing focused — each is ``None``, and
``None`` means *paste normally*.

**The bus name ``org.tersio.FocusGuard`` is not taken here.**  It is Tersio's
single-instance lock (:mod:`tersio.single_instance`); KDE's guard borrows it as
a call-back address, and this one needs no call-back at all.
"""
from __future__ import annotations

import json
import logging

from tersio.desktop import Window
from tersio.desktop import front
from tersio.desktop.front import FOCUS_WAIT_S, FrontResult
from tersio.desktop.hyprland import ipc
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: The request: the focused window, as JSON.
ACTIVE_WINDOW = "j/activewindow"

#: Every window, as JSON: where a ``stableId`` becomes the address a dispatch takes.
CLIENTS = "j/clients"

#: What Hyprland answers a dispatch that worked.  Anything else is its error text.
DISPATCH_OK = "ok"

#: What a legacy config answers for a dispatcher it does not have, and so for
#: the Lua spelling: the one answer that proves nothing was run.
NOT_THIS_SPELLING = "Invalid dispatcher"


def lua_focus(address: str) -> str:
    """The focus request as a Lua config's ``dispatch`` takes it (Omarchy's)."""
    return f'/dispatch hl.dsp.focus({{ window = "address:{address}" }})'


def legacy_focus(address: str) -> str:
    """The focus request as a legacy config's ``dispatch`` takes it."""
    return f"/dispatch focuswindow address:{address}"


class UnreadableWindow(ValueError):
    """Hyprland answered ``activewindow`` in a shape this module does not know."""


def parse_active_window(answer: str) -> Window | None:
    """The window in *answer*, or ``None`` when Hyprland says nothing has focus.

    Raises :class:`UnreadableWindow` for anything that is not an object carrying
    a non-empty string ``stableId``.
    """
    try:
        parsed = json.loads(answer)
    except json.JSONDecodeError as exc:
        raise UnreadableWindow(f"activewindow did not answer JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise UnreadableWindow("activewindow did not answer an object")
    if not parsed:
        return None
    stable_id = parsed.get("stableId")
    if not isinstance(stable_id, str) or not stable_id:
        raise UnreadableWindow(f"activewindow answered no usable stableId ({stable_id!r})")
    return Window(stable_id, str(parsed.get("class") or ""), str(parsed.get("title") or ""))


def find_address(answer: str, window: Window) -> str | None:
    """The address of the window whose ``stableId`` is *window*, or ``None`` if none.

    The window is found by ``stableId`` and never by address (see the module
    docstring): *window* is a reading from some seconds ago, and an address read
    then may belong to another window now.  Raises :class:`UnreadableWindow` when
    the answer is not a list of objects.
    """
    try:
        parsed = json.loads(answer)
    except json.JSONDecodeError as exc:
        raise UnreadableWindow(f"clients did not answer JSON: {exc}") from exc
    if not isinstance(parsed, list):
        raise UnreadableWindow("clients did not answer a list")
    for client in parsed:
        if not isinstance(client, dict) or client.get("stableId") != str(window):
            continue
        address = client.get("address")
        if not isinstance(address, str) or not address:
            raise UnreadableWindow(f"clients gave the window no usable address ({address!r})")
        return address
    return None


class FocusGuard:
    """Reads the focused window from Hyprland.  Holds nothing between readings."""

    def __init__(self, request: ipc.Request = ipc.request) -> None:
        self._request = request

    async def start(self) -> bool:
        """One trial reading.  ``False``, said, when Hyprland cannot be read."""
        try:
            window = parse_active_window(await self._request(ACTIVE_WINDOW))
        except (ipc.HyprlandUnanswered, UnreadableWindow) as exc:
            logger.warning(
                "the focus guard is OFF: Hyprland could not be asked which window has "
                "focus (%s). The window is not read at a dictation key, and with "
                "pasting on a dictation will paste into whatever window has focus "
                "when the text is ready.",
                exception_text(exc),
            )
            return False
        # Nothing focused is an answer, not a failure: a start that lands
        # mid-switch must not leave the guard off for the whole day.
        logger.info(
            "focus guard on — the focused window can be read (now: %s). With pasting on, a "
            "dictation is delivered only into the window it was spoken into; "
            "with pasting off nothing is pasted.",
            window.describe() if window else "nothing focused",
        )
        return True

    async def current(self) -> Window | None:
        """The window with focus now, or ``None`` if that is unknown."""
        try:
            return parse_active_window(await self._request(ACTIVE_WINDOW))
        except (ipc.HyprlandUnanswered, UnreadableWindow) as exc:
            # Only the ways Hyprland can fail to say; anything else is a bug
            # here and propagates rather than reading as an unknown window.
            logger.warning(
                "could not read the focused window from Hyprland (%s) — this "
                "delivery goes ahead without the focus guard",
                exception_text(exc),
            )
            return None

    async def bring_forward(self, window: Window | None) -> FrontResult:
        """Focus *window*, whichever workspace it is on.  Never hangs; Hyprland's failures are
        answers, never exceptions, while a bug in this code propagates.

        Two requests, both through :mod:`tersio.desktop.hyprland.ipc`, so each
        is bounded and closes its connection on every road out: ``j/clients`` to
        turn the window's ``stableId`` into the address ``focuswindow`` takes,
        then the focus dispatch.  **Two spellings, as in
        :mod:`tersio.desktop.hyprland.deliver`**: a Lua config evaluates
        ``dispatch``'s argument as ``hl.dispatch(...)`` and refuses the legacy
        spelling with a syntax error (#714), so the Lua one goes first.  **Only
        ``Invalid dispatcher`` sends the legacy one**: that is a legacy config
        saying it ran nothing; any other answer is a real refusal.  Either
        spelling switches to the window's workspace.  A window no longer in the
        list is gone: a failure that says so.
        """
        if not window:
            return front.nothing_to_do()
        try:
            address = find_address(await self._request(CLIENTS), window)
            if address is None:
                return front.failed(f"{window.describe()!r} is no longer open")
            answer = (await self._request(lua_focus(address))).strip()
            if answer == NOT_THIS_SPELLING:
                legacy_answer = (await self._request(legacy_focus(address))).strip()
                if legacy_answer != DISPATCH_OK:
                    return front.failed(
                        f"Hyprland refused to focus {window.describe()!r}: "
                        f"the Lua spelling answered {answer!r}, "
                        f"the legacy one {legacy_answer or 'no answer text'!r}"
                    )
                return front.done()
        except (ipc.HyprlandUnanswered, UnreadableWindow) as exc:
            return front.failed(f"Hyprland could not bring {window.describe()!r} forward: {exception_text(exc)}")
        if answer != DISPATCH_OK:
            return front.failed(
                f"Hyprland refused to focus {window.describe()!r}: {answer or 'no answer text'}"
            )
        return front.done()

    async def wait_for_focus(self, window: Window | None, timeout: float = FOCUS_WAIT_S) -> FrontResult:
        """Wait until Hyprland says focus is on *window*; bounded by *timeout*."""
        return await front.wait_until_focused(self._read_quietly, window, timeout=timeout)

    async def _read_quietly(self) -> Window | None:
        """One reading for the wait: a failed one is ``None`` and says nothing.

        :meth:`current` warns on every failure, and the wait reads every few
        milliseconds; the wait's own failure carries the one sentence.
        """
        try:
            return parse_active_window(await self._request(ACTIVE_WINDOW))
        except (ipc.HyprlandUnanswered, UnreadableWindow):
            return None

    async def close(self) -> None:
        """Nothing to leave behind: every reading closed its own connection."""
        return None


__all__ = [
    "ACTIVE_WINDOW",
    "CLIENTS",
    "DISPATCH_OK",
    "FocusGuard",
    "UnreadableWindow",
    "find_address",
    "parse_active_window",
]
