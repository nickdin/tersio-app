"""Reading the marked text on Hyprland: the shared read, and Hyprland's switch.

The read itself is :mod:`tersio.desktop.primary`.  What is Hyprland's own is
the option that empties it, ``misc:middle_click_paste`` (default on).  Switched
off, Hyprland ignores every primary selection a native Wayland program sets,
so a read comes back empty whatever is marked; Hyprland reads it on each
request, so a change applies at once (``docs/research/reading-marked-text.md``
§ The settings that switch it off, read from Hyprland v0.56.2 source).

The option is asked with ``j/getoption`` over Hyprland's socket, through
:mod:`tersio.desktop.hyprland.ipc` like every other Hyprland request, so the
connection is bounded and always closed.  Hyprland v0.56.2 declares the option
a boolean and answers ``{"option": …, "bool": true, "set": …}``; an earlier
build that held it as an integer answers ``"int": 1`` instead, and both are
read.  An unknown option is the plain text ``no such option``
(``src/debug/HyprCtl.cpp``, ``dispatchGetOption``, read 2026-12-10).
**Inferred, not driven**: read from source, not seen on the laptop (``docs/acceptance-queue.md``, #626).
"""
from __future__ import annotations

import functools
import json
import logging

from tersio.desktop import clipboard
from tersio.desktop.clipboard import Spawner
from tersio.desktop.hyprland import ipc
from tersio.desktop.primary import MiddleClickSetting, PrimaryReader
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: The option's name, which is also what the user writes in their config.
SETTING_NAME = "misc:middle_click_paste"

#: The request: the option's value, as JSON.
GET_OPTION = f"j/getoption {SETTING_NAME}"


def parse_option(answer: str) -> bool | None:
    """The option's value from Hyprland's answer, or ``None`` for any other shape."""
    try:
        parsed = json.loads(answer)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    value = parsed.get("bool")
    if isinstance(value, bool):
        return value
    value = parsed.get("int")
    if isinstance(value, int) and not isinstance(value, bool):
        return value != 0
    return None


async def middle_click_paste_on(request: ipc.Request) -> bool | None:
    """Whether Hyprland's middle-click paste is on, or ``None`` if it could not be read.

    Never raises: every way the reading fails is logged and answers ``None``,
    because the caller treats unknown as on.
    """
    try:
        answer = await request(GET_OPTION)
    except ipc.HyprlandUnanswered as exc:
        logger.warning(
            "could not read Hyprland's %s: %s", SETTING_NAME, exception_text(exc)
        )
        return None
    value = parse_option(answer)
    if value is None:
        logger.warning(
            "could not read Hyprland's %s: it answered %r, which is not a value",
            SETTING_NAME,
            answer[:200],
        )
    return value


def reader(spawn: Spawner | None = None, request: ipc.Request | None = None) -> PrimaryReader:
    """The marked-text reader for Hyprland: *spawn* for the read, *request* for the option.

    Either left out is :func:`tersio.desktop.clipboard.spawn` or
    :func:`tersio.desktop.hyprland.ipc.request` as it stands when the reader is
    built, so a test that replaces those seams reaches no real helper and no
    compositor through :func:`tersio.desktop.hyprland.build` either.
    """
    helper = spawn if spawn is not None else clipboard.spawn
    ask = request if request is not None else ipc.request
    is_on = functools.partial(middle_click_paste_on, ask)
    return PrimaryReader(MiddleClickSetting(SETTING_NAME, is_on), spawn=helper)


__all__ = ["GET_OPTION", "SETTING_NAME", "middle_click_paste_on", "parse_option", "reader"]
