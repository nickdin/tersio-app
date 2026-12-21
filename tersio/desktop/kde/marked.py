"""Reading the marked text on KDE Plasma: the shared read, and Plasma's switch.

The read itself is :mod:`tersio.desktop.primary`.  What is KDE's own is the
setting that empties it: System Settings → General Behavior → *Middle-click:
Pastes selected text*.  It is stored as ``EnablePrimarySelection`` in the
``[Wayland]`` group of ``kwinrc``, default on; switched off, KWin does not offer
native Wayland programs the primary selection at all, so a read comes back
empty whatever is marked (``docs/research/reading-marked-text.md`` § The
settings that switch it off, read from plasma-desktop and KWin source).

**KWin reads the setting once, at its own start**, so a box ticked or unticked
since the last restart is not yet what the desktop does.  Tersio reads the
file, not KWin, and asks only when the primary came back empty, so two cases
are misnamed until the restart.  Switched off and not yet restarted, with
nothing marked: the answer is *middle-click off*, though the desktop still
publishes; the user who restarts as the settings page asks sees it come true.
Switched back on and not yet restarted: the answer is *nothing marked*, though
the desktop still publishes nothing; the settings page has already told the
user a restart is needed.

``kreadconfig6`` rather than the file itself, because KDE's configuration
cascades (``/etc/xdg/kwinrc`` under the user's own) and ``kreadconfig6`` is
KDE's own reader of that cascade.  **Inferred, not driven**: the key and its
default are read from source; the command line was not run on a Plasma
desktop (``docs/acceptance-queue.md``, #626).
"""
from __future__ import annotations

import asyncio
import functools
import logging

from tersio.desktop import clipboard
from tersio.desktop.clipboard import Spawner
from tersio.desktop.primary import MiddleClickSetting, PrimaryReader, communicate_bounded
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: Plasma's own words for the switch, as its settings page shows them.
SETTING_NAME = "Middle-click: Pastes selected text (System Settings → General Behavior)"

#: The question, answered ``true`` or ``false``; an absent key is the default,
#: on, which KWin's own ``kwin.kcfg`` gives it.
SETTING_COMMAND = (
    "kreadconfig6",
    "--file", "kwinrc",
    "--group", "Wayland",
    "--key", "EnablePrimarySelection",
    "--type", "bool",
    "--default", "true",
)

#: How long ``kreadconfig6`` gets.  It reads a few small files and exits.
SETTING_TIMEOUT_S = 1.0


async def middle_click_paste_on(spawn: Spawner) -> bool | None:
    """Whether Plasma's middle-click paste is on, or ``None`` if it could not be read.

    Never raises: every way the reading fails is logged and answers ``None``,
    because the caller treats unknown as on.
    """
    try:
        proc = await spawn(
            list(SETTING_COMMAND),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        logger.warning(
            "could not read Plasma's middle-click setting: kreadconfig6 did not start: %s",
            exception_text(exc),
        )
        return None
    answered = await communicate_bounded(proc, SETTING_TIMEOUT_S)
    if answered is None:
        logger.warning(
            "could not read Plasma's middle-click setting: kreadconfig6 did not "
            "answer within %.0f s and was killed",
            SETTING_TIMEOUT_S,
        )
        return None
    out, err = answered
    answer = out.decode("utf-8", "replace").strip().lower()
    if proc.returncode == 0 and answer in ("true", "false"):
        return answer == "true"
    logger.warning(
        "could not read Plasma's middle-click setting: kreadconfig6 exited %s "
        "with %r on standard output and %r on standard error",
        proc.returncode,
        answer[:80],
        err.decode("utf-8", "replace").strip()[:200],
    )
    return None


def reader(spawn: Spawner | None = None) -> PrimaryReader:
    """The marked-text reader for KDE Plasma, with *spawn* for both helpers.

    Without *spawn*, :func:`tersio.desktop.clipboard.spawn` as it stands when
    the reader is built, so a test that replaces that seam reaches no real
    helper through :func:`tersio.desktop.kde.build` either.
    """
    helper = spawn if spawn is not None else clipboard.spawn
    is_on = functools.partial(middle_click_paste_on, helper)
    return PrimaryReader(MiddleClickSetting(SETTING_NAME, is_on), spawn=helper)


__all__ = ["SETTING_COMMAND", "SETTING_NAME", "middle_click_paste_on", "reader"]
