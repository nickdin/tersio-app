"""Text into the focused window on Hyprland: the clipboard, then Ctrl+V from the compositor.

Ctrl+V rather than typed characters, for KDE's reason
(:mod:`tersio.desktop.kde.deliver`): the clipboard is layout-blind, å, ä and ö
as keys are not.

**Which road, and why** (GitHub issue #99 left three open).  Hyprland's portal
has no RemoteDesktop, so KDE's road does not exist here (ADR-0003).  The three
unprivileged replacements were ``send_shortcut`` over Hyprland's own socket, a
``virtual-keyboard-unstable-v1`` client written for Tersio, and ``wtype``, a
ready-made client of that same protocol.  **``send_shortcut`` won**:

* **It answers.**  Hyprland replies ``ok`` only when the dispatcher ran, and
  names the failure otherwise — no keyboard, a key it cannot find.  The
  virtual-keyboard protocol has no reply to a key at all, so the other two
  roads could only report that they had sent one.
* **It uses the user's own keyboard and keymap.**  Hyprland finds V's keycode in
  the keymap of the keyboard already in use and sends Ctrl+V straight to the
  focused surface (v0.56.2, ``src/config/shared/actions/ConfigActions.cpp``
  ``Actions::pass``, verified in source).  A virtual keyboard is a second
  keyboard with a keymap of its own — one more thing to be wrong about.
* **It sets the modifiers itself.**  ``Actions::pass`` sends exactly the
  modifiers asked for, then clears them, so a SUPER still held from the hotkey
  does not turn Ctrl+V into SUPER+Ctrl+V for the window.  The cost: the window
  is then told no modifier is down while SUPER may still physically be, until
  the next real key event corrects it.
* **It is the socket the focus reading already uses**, bounded and closed the
  same way (:mod:`tersio.desktop.hyprland.ipc`), and it needs no extra program.

Asked with no window, it goes to whatever has keyboard focus — which is the
point: the focus guard has already decided that window is the right one.

**Two spellings, because Hyprland has two configs.**  With a Lua config,
``dispatch`` evaluates its argument as ``hl.dispatch(...)``; with the legacy
config it names a dispatcher and arguments (v0.56.2, ``src/debug/HyprCtl.cpp``
``dispatchRequest``).  Omarchy writes Lua, so :data:`LUA_PASTE` goes first.
**Only ``Invalid dispatcher`` sends the legacy spelling**: that is the legacy
config saying it ran nothing.  Any other answer is a real refusal, and asking
again in the other spelling could paste twice.  The key is spelled ``v``,
lower case: both roads look the name up case-insensitively, and xkb then
prefers the lower-case keysym, which is what the unshifted key produces.

**No consent step, and none is pretended.**  The socket is open to any program
running as the user, so nothing asks the user before keys are sent
(ADR-0003, Consequences).  :meth:`Delivery.start` says exactly that.
"""
from __future__ import annotations

import asyncio
import logging

from tersio.desktop import DeliveryError
from tersio.desktop.clipboard import Clipboard, Spawner, spawn
from tersio.desktop.hyprland import ipc

logger = logging.getLogger(__name__)

#: Ctrl+V to the focused window, as a Lua config's ``dispatch`` takes it.
LUA_PASTE = '/dispatch hl.dsp.send_shortcut({ mods = "CTRL", key = "v" })'

#: The same, as a legacy config's ``dispatch`` takes it: mods, key, no window.
#: Inferred, not verified: that the trailing comma reads as an empty third
#: argument.  Omarchy writes Lua, so the drive there never reaches this.
LEGACY_PASTE = "/dispatch sendshortcut CTRL, v,"

#: What a legacy config answers for a dispatcher it does not have — and so for
#: the Lua spelling.  The one answer that proves nothing was sent.
_NOT_THIS_SPELLING = "Invalid dispatcher"

#: What Hyprland answers when the dispatcher ran.
_RAN = "ok"


class Delivery:
    """The clipboard, then Ctrl+V through Hyprland's socket."""

    def __init__(self, spawn: Spawner = spawn, request: ipc.Request = ipc.request) -> None:
        self._clipboard = Clipboard(spawn)
        self._request = request
        # One delivery at a time, so two pastes can never deliver each other's text.
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        logger.info(
            "Hyprland asks no permission before a program sends keys, so there is "
            "no dialog to answer: a paste is Ctrl+V sent through Hyprland's own socket."
        )

    async def copy(self, text: str) -> None:
        if not text:
            logger.warning("nothing to copy — empty text, clipboard left alone")
            return
        async with self._lock:
            await self._clipboard.set(text)
        logger.info("copied %d characters to the clipboard, no keystroke sent", len(text))

    async def deliver(self, text: str) -> None:
        """Put *text* on the clipboard, then paste it into the focused window.

        Raises :class:`DeliveryError`; once the clipboard step has succeeded it
        carries ``text_saved``, so a failed paste never loses the text.
        """
        if not text:
            logger.warning("nothing to deliver — empty text, clipboard left alone")
            return
        async with self._lock:
            await self._clipboard.set(text)
            try:
                await self._paste()
            except DeliveryError as exc:
                exc.text_saved = True
                raise
        logger.info("delivered %d characters", len(text))

    async def _paste(self) -> None:
        answer = await self._ask(LUA_PASTE)
        if answer == _NOT_THIS_SPELLING:
            answer = await self._ask(LEGACY_PASTE)
        if answer != _RAN:
            raise DeliveryError(f"Hyprland refused Ctrl+V: {answer}")

    async def _ask(self, command: str) -> str:
        try:
            return (await self._request(command)).strip()
        except ipc.HyprlandUnanswered as exc:
            raise DeliveryError(f"Ctrl+V was not sent: {exc}") from exc


__all__ = ["LEGACY_PASTE", "LUA_PASTE", "Delivery"]
