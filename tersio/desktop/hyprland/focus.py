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
from tersio.desktop.hyprland import ipc
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: The request: the focused window, as JSON.
ACTIVE_WINDOW = "j/activewindow"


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
                "focus (%s). Dictations will paste into whatever window has focus "
                "when the text is ready.",
                exception_text(exc),
            )
            return False
        # Nothing focused is an answer, not a failure: a start that lands
        # mid-switch must not leave the guard off for the whole day.
        logger.info(
            "focus guard on — a dictation delivers only into the window it was "
            "spoken into (now: %s)",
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

    async def close(self) -> None:
        """Nothing to leave behind: every reading closed its own connection."""
        return None


__all__ = ["ACTIVE_WINDOW", "FocusGuard", "UnreadableWindow", "parse_active_window"]
