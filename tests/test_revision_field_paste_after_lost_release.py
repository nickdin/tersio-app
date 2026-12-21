"""Ctrl+V into the empty instruction field after a lost release (GitHub #688).

The daemon, the box presenter and the field are the real ones, with the fakes
of ``tests/test_revision_field_in_the_box.py``.
"""

from __future__ import annotations

import asyncio

from test_cap_ends_dictation import _settle, _until
from test_revision_field_in_the_box import _down, _press_and_keep
from test_revision_key import PICKED_UP, REVISE
from test_revision_typed_instruction import TYPED, Typing
from tersio.desktop import copykeys
from tersio.desktop.hyprland.hotkeys import HyprlandHotkeys
from tersio.desktop.portal_hotkeys import HotkeyListener
from tersio.shortcuts import Shortcut

# GDK's own values for the letters v and x (gdk/gdkkeysyms.h), written out so
# the test does not depend on a name the fix may choose.
KEY_V = 0x76
KEY_X = 0x78


def test_a_paste_is_taken_after_a_lost_release() -> None:
    """Breaks if a Ctrl+V paste is refused while the key reads as held, because
    Ctrl is one of the shortcut's modifiers: the pasted line is taken straight
    out again, the listening recording is not stopped, and Enter sends nothing."""
    typing = Typing()
    parts = typing.parts
    _press_and_keep(typing, frozenset({"CTRL", "ALT"}))

    async def go() -> None:
        await _down(typing)
        typing.field.key_pressed(copykeys.CONTROL_MASK, KEY_V)
        typing.entry.set_text(TYPED)
        await _until(lambda: parts.recorder.stops == 1)
        typing.entry.enter()
        await typing.sent()

    asyncio.run(go())

    assert (typing.entry.text, parts.engine.sent) == (TYPED, [(PICKED_UP, TYPED)])


def test_ctrl_alt_v_is_not_a_paste_while_the_key_may_be_held() -> None:
    """Breaks if every Ctrl character is taken during a lost release, not only
    a paste: while Ctrl+Alt+R may really be held, V arrives as Ctrl+Alt+V,
    which pastes nothing, and a character with it must still be refused."""
    typing = Typing()
    parts = typing.parts
    _press_and_keep(typing, frozenset({"CTRL", "ALT"}))

    async def go() -> None:
        await _down(typing)
        typing.field.key_pressed(copykeys.CONTROL_MASK | copykeys.ALT_MASK, KEY_V)
        typing.entry.type("v")
        await _settle()

    asyncio.run(go())

    assert (typing.entry.text, parts.recorder.stops) == ("", 0)


def test_a_ctrl_letter_other_than_v_is_refused_during_a_lost_release() -> None:
    """Breaks if the field takes any Ctrl character, not only a paste, while
    the key reads as held."""
    typing = Typing()
    parts = typing.parts
    _press_and_keep(typing, frozenset({"CTRL", "ALT"}))

    async def go() -> None:
        await _down(typing)
        typing.field.key_pressed(copykeys.CONTROL_MASK, KEY_X)
        typing.entry.type("x")
        await _settle()

    asyncio.run(go())

    assert (typing.entry.text, parts.recorder.stops) == ("", 0)


# --- the roads #688's tests did not drive (GitHub #742) ---------------------

KEY_V_UPPER = 0x56


def _losing_of(trigger: str, *, hyprland: bool) -> frozenset:
    """What the real desktop code says can lose the revision key's release."""
    listener = HotkeyListener(
        None, None, None, (Shortcut(REVISE, trigger, "revise"),)  # type: ignore[arg-type]
    )
    if hyprland:
        return HyprlandHotkeys(listener, listener.shortcuts).release_loss_modifiers(REVISE)
    return listener.release_loss_modifiers(REVISE)


def _paste(typing: Typing, keyval: int = KEY_V, state: int = copykeys.CONTROL_MASK) -> None:
    """The user pastes TYPED: the key press, then the entry's change."""
    typing.field.key_pressed(state, keyval)
    typing.entry.set_text(TYPED)


async def _paste_is_taken(typing: Typing, **how: int) -> None:
    parts = typing.parts
    _paste(typing, **how)
    await _until(lambda: parts.recorder.stops == 1)
    typing.entry.enter()
    await typing.sent()


def test_under_the_portal_no_release_is_lost_so_a_held_key_still_refuses_a_paste() -> None:
    """Breaks if the paste rule reaches a desktop that loses no release: there the
    key's state is believed, so a Ctrl+V while the key really is down is refused
    (the pasted line is taken straight out again, the recording keeps running) and
    taken once the key has been let go, with the hint then showing."""
    typing = Typing()
    parts = typing.parts
    losing = _losing_of("CTRL+ALT+R", hyprland=False)
    assert losing == frozenset()
    _press_and_keep(typing, losing)

    async def go() -> None:
        await _down(typing)
        _paste(typing)
        await _settle()
        assert (typing.entry.text, parts.recorder.stops, typing.hint.visible) == ("", 0, False)
        typing.parts.listener.gestures[REVISE].released(1.1)
        await _paste_is_taken(typing)

    asyncio.run(go())

    assert (typing.entry.text, parts.engine.sent) == (TYPED, [(PICKED_UP, TYPED)])
    assert typing.hint.visible is True


def test_a_paste_is_taken_after_a_lost_release_under_a_super_bind() -> None:
    """Breaks if a Super-based bind is read like Ctrl+Alt: the key's modifier is
    ``{LOGO}``, Ctrl+V has Super up, so the paste shows the key released and is
    taken; refused, the line is wiped, Enter sends nothing, and no hint shows."""
    typing = Typing()
    parts = typing.parts
    losing = _losing_of("LOGO+R", hyprland=True)
    assert losing == frozenset({"LOGO"})
    _press_and_keep(typing, losing)

    async def go() -> None:
        await _down(typing)
        await _paste_is_taken(typing)

    asyncio.run(go())

    assert (typing.entry.text, parts.engine.sent) == (TYPED, [(PICKED_UP, TYPED)])
    assert typing.hint.visible is True


def test_ctrl_shift_v_is_refused_when_shift_is_one_of_the_shortcuts_modifiers() -> None:
    """Breaks if Ctrl+Shift+V (which ``is_paste_key`` accepts) is taken while
    Ctrl+Shift+R may really be held: Shift is down with it, so nothing shows the
    key let go, and the line must be wiped, the recording must keep running and no
    hint show."""
    typing = Typing()
    parts = typing.parts
    losing = _losing_of("CTRL+SHIFT+R", hyprland=True)
    assert losing == frozenset({"CTRL", "SHIFT"})
    _press_and_keep(typing, losing)

    async def go() -> None:
        await _down(typing)
        _paste(typing, KEY_V_UPPER, copykeys.CONTROL_MASK | copykeys.SHIFT_MASK)
        await _settle()

    asyncio.run(go())

    assert (typing.entry.text, parts.recorder.stops, typing.hint.visible) == ("", 0, False)


def test_ctrl_shift_v_is_taken_when_shift_is_not_one_of_the_shortcuts_modifiers() -> None:
    """Breaks if Ctrl+Shift+V is refused as a paste whenever Shift is down: with
    Ctrl+Alt+R as the shortcut, Alt is up, so the key shows let go and the paste is
    taken."""
    typing = Typing()
    parts = typing.parts
    _press_and_keep(typing, _losing_of("CTRL+ALT+R", hyprland=True))

    async def go() -> None:
        await _down(typing)
        await _paste_is_taken(
            typing, keyval=KEY_V_UPPER, state=copykeys.CONTROL_MASK | copykeys.SHIFT_MASK
        )

    asyncio.run(go())

    assert (typing.entry.text, parts.engine.sent) == (TYPED, [(PICKED_UP, TYPED)])
    assert typing.hint.visible is True
