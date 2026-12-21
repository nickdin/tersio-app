"""Reading the text most recently marked anywhere: the primary selection.

Selecting text in almost any program publishes it as the *primary selection*,
the second clipboard a middle click pastes.  ``wl-paste --primary`` reads it
through the data-control protocol, which needs no keyboard focus, no window of
Tersio's own and no consent, and leaves the user's clipboard untouched.  KWin
(Plasma 6) and Hyprland both offer it to an unsandboxed program, so the read is
shared by every desktop, as :mod:`tersio.desktop.clipboard` is; only the
setting that switches it off differs, and each desktop hands its own in
(``docs/research/reading-marked-text.md``, GitHub issues #612 and #626).

**The read answers one of four ways** (:data:`tersio.desktop.MarkedText`) and
never raises.  Nothing here logs the text — only how many characters it was.

Two traps shape it:

* **An empty read does not say why.**  "Nothing is marked" and "the desktop's
  middle-click paste is switched off" come back from ``wl-paste`` identically,
  so on an empty read, and only then, the desktop's setting is asked.  A
  setting that could not be read is *unknown*, and unknown is not off: the
  answer is then nothing marked, and the failed reading is logged.  The setting
  is never asked when text came back, because a program running under
  XWayland still publishes with the setting off.
* **The read can hang.**  From Plasma 6.4 KWin offers only
  ``ext-data-control-v1``, which ``wl-clipboard`` learned in 2.3.0; an older
  ``wl-paste`` falls back to a popup surface that may never get focus and then
  waits forever.  So the read has a short time limit of its own,
  :data:`READ_TIMEOUT_S`, and a read that outlasts it is killed and answers
  *unreadable* — never *nothing marked*, which it has not seen.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from tersio.desktop import Marked, MarkedText, MiddleClickOff, NothingMarked, Unreadable
from tersio.desktop.clipboard import Spawner
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: How long one read of the marked text gets before ``wl-paste`` is killed.
#: A healthy read is one round trip to the compositor plus the owning program
#: writing the text into a pipe, which is milliseconds; the user is waiting at
#: a key press, so this is short, and shorter than the clipboard's five seconds.
READ_TIMEOUT_S = 2.0

#: The read.  ``--type text`` makes a marked picture fail as *not text* rather
#: than arrive as bytes; ``--no-newline`` keeps the text as it was marked.
READ_COMMAND = ("wl-paste", "--primary", "--no-newline", "--type", "text")

#: What ``wl-paste`` says on standard error, with exit 1, when the primary
#: selection is empty: nothing marked, the owner deselected or exited, or the
#: desktop's switch is off (wl-clipboard v2.3.0, ``src/wl-paste.c`` line 267).
_NOTHING_IS_COPIED = "Nothing is copied"

#: What ``wl-paste --type text`` says when what is marked has no text type, a
#: picture selected in a browser (wl-clipboard v2.3.0, ``src/wl-paste.c``
#: lines 222-244).  Something *is* marked, so the switch is not asked.
_NOT_AVAILABLE_AS_TYPE = "is not available as requested type"

#: Asks the desktop whether its middle-click paste is on: ``True``, ``False``,
#: or ``None`` when the setting could not be read.  Never raises.
SettingIsOn = Callable[[], Awaitable["bool | None"]]


@dataclass(frozen=True)
class MiddleClickSetting:
    """One desktop's switch for the primary selection, as a reader needs it."""

    #: The desktop's own name for the switch, shown to the user as it is.
    name: str
    #: Reads the switch now.
    is_on: SettingIsOn


async def communicate_bounded(
    proc: "asyncio.subprocess.Process", timeout: float
) -> tuple[bytes, bytes] | None:
    """A helper's standard output and error, or ``None`` if it outlasted *timeout*.

    A helper that outlasts it is killed and reaped, so it neither keeps running
    nor lingers as a zombie.  :class:`tersio.desktop.clipboard.Clipboard` keeps
    its own copy, which feeds standard input and raises a delivery error
    instead of answering ``None``.
    """
    try:
        return await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return None


class PrimaryReader:
    """Reads the primary selection, and says which of four answers it got."""

    def __init__(self, setting: MiddleClickSetting, spawn: Spawner) -> None:
        self._setting = setting
        self._spawn = spawn

    async def __call__(self) -> MarkedText:
        try:
            proc = await self._spawn(
                list(READ_COMMAND),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError:
            return self._unreadable(
                "wl-paste is not installed — Tersio needs the wl-clipboard package"
            )
        except OSError as exc:
            return self._unreadable(f"wl-paste could not be started: {exception_text(exc)}")
        answered = await communicate_bounded(proc, READ_TIMEOUT_S)
        if answered is None:
            return self._unreadable(
                f"wl-paste did not answer within {READ_TIMEOUT_S:.0f} s and was killed "
                "— the program the text was marked in may be frozen, or this "
                "wl-clipboard may be older than 2.3.0, which newer desktops need"
            )
        out, err = answered
        text = out.decode("utf-8", "replace")
        said = err.decode("utf-8", "replace").strip()
        if proc.returncode == 0:
            if text:
                logger.info("read %d marked characters", len(text))
                return Marked(text)
            return await self._empty()
        if _NOTHING_IS_COPIED in said:
            return await self._empty()
        if _NOT_AVAILABLE_AS_TYPE in said:
            return self._unreadable("what is marked is not text")
        return self._unreadable(
            f"wl-paste failed (exit {proc.returncode}): {said or 'it said nothing'}"
        )

    @staticmethod
    def _unreadable(reason: str) -> Unreadable:
        logger.warning("could not read the marked text: %s", reason)
        return Unreadable(reason)

    async def _empty(self) -> MarkedText:
        """The read came back empty: nothing is marked, unless the switch is off."""
        if await self._setting.is_on() is False:
            return MiddleClickOff(self._setting.name)
        return NothingMarked()


__all__ = [
    "READ_COMMAND",
    "communicate_bounded",
    "READ_TIMEOUT_S",
    "MiddleClickSetting",
    "PrimaryReader",
    "SettingIsOn",
]
