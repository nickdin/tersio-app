"""The instruction field and the keys around it (the findings on GitHub #629 and #632).

The daemon, the box presenter and the field are the real ones, as in
``tests/test_revision_typed_instruction.py``, whose parts these tests use.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from test_cap_ends_dictation import _settle, _until
from test_graphite_plate import drawing  # noqa: F401 — the fixture
from test_revision_key import CLEANED, PICKED_UP, REVISE, SPOKEN, FakeEngine
from test_revision_typed_instruction import TYPED, FakeEntry, Typing
from tersio import box
from tersio.desktop import copykeys
from tersio.desktop.hyprland.hotkeys import HyprlandHotkeys
from tersio.desktop.instruction_field_gtk import build_instruction_field
from tersio.desktop.portal_hotkeys import HotkeyListener
from tersio.shortcuts import Shortcut

CTRL_ALT = copykeys.CONTROL_MASK | copykeys.ALT_MASK


# --- #645: a tap whose release the desktop loses ----------------------------


def _press_and_keep(typing: Typing, losing: frozenset) -> None:
    """The revision key goes down and no release is ever delivered.

    *losing* is what the desktop says can lose this key's release.
    """
    typing.parts.listener.losing = losing


async def _down(typing: Typing) -> None:
    gesture = typing.parts.listener.gestures[REVISE]
    await typing.parts.deliver(REVISE, gesture.pressed(1.0))
    typing.field.set_text(box.INSTRUCTION_FIELD)


def test_a_plain_character_is_taken_after_a_lost_release() -> None:
    """Breaks if a key whose release was lost is still read as held for a
    character typed with none of its modifiers down, which wipes the line."""
    typing = Typing()
    parts = typing.parts
    _press_and_keep(typing, frozenset({"CTRL", "ALT"}))

    async def go() -> None:
        await _down(typing)
        typing.field.key_pressed(0)
        typing.entry.type(TYPED)
        await _until(lambda: parts.recorder.stops == 1)
        typing.entry.enter()
        await typing.sent()

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, TYPED)]


def test_a_character_with_a_shortcut_modifier_down_waits_for_the_release() -> None:
    """Breaks if any character is taken while the key may really be held: here
    one of the shortcut's modifiers is down."""
    typing = Typing()
    parts = typing.parts
    _press_and_keep(typing, frozenset({"CTRL", "ALT"}))

    async def go() -> None:
        await _down(typing)
        # One of the two is enough: the key may still be held.
        typing.field.key_pressed(copykeys.CONTROL_MASK)
        typing.entry.type("x")
        await _settle()

    asyncio.run(go())

    assert (typing.entry.text, parts.recorder.stops) == ("", 0)


def test_a_held_key_with_no_modifier_takes_nothing() -> None:
    """Breaks if a lone key (F9), whose release is not lost this way, lets a
    plain character through while it is held."""
    typing = Typing()
    parts = typing.parts
    _press_and_keep(typing, frozenset())

    async def go() -> None:
        await _down(typing)
        typing.field.key_pressed(0)
        typing.entry.type("x")
        await _settle()

    asyncio.run(go())

    assert (typing.entry.text, parts.recorder.stops) == ("", 0)


def _listener(trigger: str) -> HotkeyListener:
    return HotkeyListener(
        None, None, None, (Shortcut(REVISE, trigger, "revise"),)  # type: ignore[arg-type]
    )


def test_only_hyprland_says_a_release_can_be_lost() -> None:
    """Breaks if a desktop that delivers every release names modifiers, or if
    Hyprland names none for a modified key or any for a lone one."""
    assert _listener("CTRL+ALT+R").release_loss_modifiers(REVISE) == frozenset()
    for trigger, expected in (("CTRL+ALT+R", {"CTRL", "ALT"}), ("F9", set())):
        listener = _listener(trigger)
        hyprland = HyprlandHotkeys(listener, listener.shortcuts)
        assert hyprland.release_loss_modifiers(REVISE) == frozenset(expected)


def test_hyprland_answers_from_the_bind_the_user_has() -> None:
    """Breaks if the modifiers come from config.json when the user's Hyprland
    line binds the key otherwise: a lone F9 there must name none."""
    listener = _listener("CTRL+ALT+R")
    binds = [{"modmask": 0, "description": "Tersio [io.github.nickdin.Tersio:tersio-revise]"}]

    async def hyprctl(args):  # noqa: ANN001, ANN202
        return json.dumps(binds if args[1] == "binds" else [])

    hyprland = HyprlandHotkeys(listener, listener.shortcuts, hyprctl=hyprctl)

    asyncio.run(hyprland.recheck())
    lone = hyprland.release_loss_modifiers(REVISE)
    binds[0]["modmask"] = 64 | 1
    asyncio.run(hyprland.recheck())

    assert (lone, hyprland.release_loss_modifiers(REVISE)) == (
        frozenset(),
        frozenset({"LOGO", "SHIFT"}),
    )


def test_the_real_field_hears_which_modifiers_a_character_arrived_with() -> None:
    """Breaks if the built entry has no key controller, or its modifier state
    never reaches the question the field asks."""
    Gtk = MagicMock()
    field = build_instruction_field(Gtk, MagicMock(), MagicMock())
    asked: list = []
    buttons = MagicMock()
    buttons.may_type = lambda modifiers=None: asked.append(modifiers) or False
    field.report_to(lambda: buttons)
    controller = Gtk.EventControllerKey.return_value
    field.entry.add_controller.assert_called_once_with(controller)
    signal, handler = controller.connect.call_args.args
    assert signal == "key-pressed"

    assert handler(controller, 0x61, 38, CTRL_ALT) is False
    field.entry.get_text.return_value = "a"
    field._changed(field.entry)

    assert asked == [frozenset({"CTRL", "ALT"})]


# --- #646: a dictation key while an instruction is typed --------------------


def test_a_dictation_key_begins_nothing_while_a_line_is_typed(caplog) -> None:
    """Breaks if a dictation starts behind the revision's box, if its key's
    gesture still believes in it afterwards, if anything new is said, or if the
    refusal takes the typed line or the box with it."""
    typing = Typing()
    parts = typing.parts
    gesture = parts.listener.gestures[CLEANED]

    async def go() -> None:
        await typing.tap()
        typing.entry.type(TYPED)
        await _until(lambda: parts.recorder.stops == 1)
        await _settle()
        caplog.clear()
        with caplog.at_level(logging.INFO):
            await parts.tap(CLEANED, 5.0)
        assert gesture.active is False
        assert len([r for r in caplog.records if "begins nothing" in r.message]) == 1
        # Held, and let go: nothing either.
        await parts.deliver(CLEANED, gesture.pressed(8.0))
        await parts.deliver(CLEANED, gesture.released(11.0))
        assert parts.recorder.starts == 1
        assert parts.notifier.said == []
        assert (len(parts.drawing.shown), typing.entry.text) == (1, TYPED)
        typing.entry.enter()
        await typing.sent()

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, TYPED)]


def test_a_dictation_key_works_again_once_the_typed_box_is_dismissed() -> None:
    """Breaks if the refusal outlives the revision it protects."""
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.type(TYPED)
        await _until(lambda: parts.recorder.stops == 1)
        await _settle()
        parts.drawing.press_dismiss()
        await parts.tap(CLEANED, 5.0)

    asyncio.run(go())

    assert parts.recorder.starts == 2


# --- the real box over a stand-in toolkit (#648, #658) ----------------------


class ToolkitEntry(FakeEntry):
    """The entry ``build_instruction_field`` makes, in the stand-in toolkit."""

    def __init__(self) -> None:
        super().__init__()
        self.selected: tuple = ()

    def set_hexpand(self, _on: bool) -> None:
        pass

    def add_controller(self, _controller: object) -> None:
        pass

    def get_selection_bounds(self) -> tuple:
        return self.selected


class FocusedChild:
    """The text widget inside the entry, which is what really holds the focus."""

    def __init__(self, parent: object) -> None:
        self.parent = parent

    def is_ancestor(self, widget: object) -> bool:
        return widget is self.parent


def _real_box(drawing, monkeypatch):  # noqa: ANN001, ANN202
    """A ``GtkBox`` through its own constructor, over the stand-in toolkit."""
    monkeypatch.setattr(drawing, "gtk_thread", lambda: SimpleNamespace(build=lambda f: f()))
    monkeypatch.setattr(drawing.Gtk, "Entry", ToolkitEntry, raising=False)
    monkeypatch.setattr(drawing, "_animations_on", lambda: False)
    the_box = drawing.GtkBox()
    the_box._motion = SimpleNamespace(
        arriving=lambda animate: None,
        leave=lambda animate, finish: finish(),
        end_the_other_leaves=lambda: None,
    )
    return the_box


def _show_opening(the_box, buttons) -> None:  # noqa: ANN001
    the_box._show_now(
        PICKED_UP, "note", None, buttons, box.ShowTicket(), box.REVISION_OPENING
    )


@pytest.mark.parametrize("selected", [(0, 4), ()], ids=["a selection", "nothing"])
def test_ctrl_c_in_the_field_copies_the_entrys_own_selection(
    drawing, monkeypatch, selected: tuple
) -> None:
    """Breaks if Ctrl+C in the field reads the picked-up text's selection
    instead of the entry's, copies nothing, or closes the box."""
    the_box = _real_box(drawing, monkeypatch)
    typing = Typing()
    parts = typing.parts
    entry = the_box._field.entry
    the_box._window.get_focus = lambda: FocusedChild(entry)

    async def go() -> None:
        await typing.tap()
        _show_opening(the_box, typing.buttons())
        entry.type(TYPED)
        entry.selected = selected
        answered = the_box._key_pressed(
            None, copykeys.KEY_C_LOWER, 0, copykeys.CONTROL_MASK
        )
        assert answered is True
        await _settle()

    asyncio.run(go())

    assert parts.delivery.copied == ([TYPED[:4]] if selected else [])
    assert parts.drawing.hides == 0


def test_the_real_boxs_field_is_heard_and_emptied(drawing, monkeypatch) -> None:
    """Breaks if ``GtkBox`` never joins its field to the box's presses (the
    field then wipes every character), or leaves the typed line in the hidden
    window when the box goes down."""
    the_box = _real_box(drawing, monkeypatch)
    heard: list[str] = []
    buttons = box.Buttons(
        copy=lambda text: None,
        take_part=lambda text: None,
        wrong=lambda: None,
        dismiss=lambda: None,
        typed=lambda *_: heard.append("typed"),
        entered=heard.append,
    )
    entry = the_box._field.entry

    _show_opening(the_box, buttons)
    entry.type("hi")
    entry.enter()
    assert (heard, entry.text) == (["typed", "hi"], "hi")
    the_box._hide_now()

    assert entry.text == ""


# --- #647: a keystroke after Enter ------------------------------------------


def test_a_keystroke_after_enter_leaves_the_sent_line_in_the_field() -> None:
    """Breaks if a refused change after Enter empties the field instead of
    putting the sent line back."""
    release = threading.Event()

    class Waits(FakeEngine):
        def revise(self, text: str, instruction: str):  # noqa: ANN201
            release.wait(5)
            return super().revise(text, instruction)

    typing = Typing(engine=Waits())
    parts = typing.parts

    async def go() -> None:
        try:
            await typing.tap()
            typing.entry.type(TYPED)
            await _until(lambda: parts.recorder.stops == 1)
            typing.entry.enter()
            await _settle()
            typing.entry.type(".")
            assert (typing.entry.text, typing.hint.visible) == (TYPED, True)
            typing.entry.set_text("")
            assert typing.entry.text == TYPED
        finally:
            release.set()
        await typing.sent()

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, TYPED)]


# --- #651: a key let go while the checks at the press still run -------------


def _slow_read(typing: Typing) -> asyncio.Event:
    """Make the marked-text read wait until the returned event is set."""
    answer = asyncio.Event()
    read = typing.parts.revisions._read

    async def waiting():  # noqa: ANN202
        await answer.wait()
        return await read()

    typing.parts.revisions._read = waiting
    return answer


@pytest.mark.parametrize("how", ["hold", "second tap"])
def test_a_stop_during_the_checks_begins_nothing(how: str) -> None:
    """Breaks if a release or a second tap that arrives during the checks is
    dropped, so the microphone starts with nobody holding the key, or if the
    key's next press is not a fresh one."""
    typing = Typing()
    parts = typing.parts
    gesture = parts.listener.gestures[REVISE]

    async def go() -> None:
        answer = _slow_read(typing)
        pressing = asyncio.ensure_future(
            parts.deliver(REVISE, gesture.pressed(1.0))
        )
        await _settle()
        if how == "hold":
            await parts.deliver(REVISE, gesture.released(3.0))
        else:
            await parts.deliver(REVISE, gesture.released(1.05))
            await parts.tap(REVISE, 2.0)
        answer.set()
        await pressing
        await _settle()
        assert (parts.recorder.starts, len(parts.drawing.shown)) == (0, 0)
        assert parts.notifier.said == []
        await parts.tap(REVISE, 10.0)
        assert (parts.recorder.starts, len(parts.drawing.shown)) == (1, 1)
        await parts.tap(REVISE, 20.0)

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, SPOKEN)]


def test_a_tap_during_slow_checks_still_opens_and_listens() -> None:
    """Breaks if a press-and-release the gesture machine calls a tap is taken
    for a stop."""
    typing = Typing()
    parts = typing.parts
    gesture = parts.listener.gestures[REVISE]

    async def go() -> None:
        answer = _slow_read(typing)
        pressing = asyncio.ensure_future(
            parts.deliver(REVISE, gesture.pressed(1.0))
        )
        await _settle()
        await parts.deliver(REVISE, gesture.released(1.05))
        answer.set()
        await pressing

    asyncio.run(go())

    assert (parts.recorder.starts, parts.recorder.stops) == (1, 0)
    assert len(parts.drawing.shown) == 1


# --- #654: a letter typed just as the recording ends some other way ---------


def test_a_letter_the_flow_refuses_leaves_the_field_empty() -> None:
    """Breaks if a letter that lost the race to the tray's Finish stays in the
    field with *Enter sends*, or if the field is emptied from the event loop
    rather than the drawing's thread."""
    typing = Typing()
    parts = typing.parts
    drawing_thread: list = []
    typing.field.to_drawing_thread = drawing_thread.append

    async def go() -> None:
        await typing.tap()
        finishing = asyncio.ensure_future(parts.dictation.finish_from_tray())
        # Typed before the loop has run the Finish: the field takes it.
        typing.entry.type("m")
        await finishing
        await _until(lambda: len(parts.drawing.shown) == 2 and drawing_thread)
        assert typing.entry.text == "m", "emptied off the drawing's thread"
        for run in drawing_thread:
            run()
        assert (typing.entry.text, typing.hint.visible) == ("", False)

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, SPOKEN)]


def test_a_refusal_that_arrives_late_leaves_the_next_box_alone() -> None:
    """Breaks if a refusal meant for one box empties the line of the next."""
    typing = Typing()
    parts = typing.parts
    drawing_thread: list = []
    typing.field.to_drawing_thread = drawing_thread.append

    async def go() -> None:
        await typing.tap()
        finishing = asyncio.ensure_future(parts.dictation.finish_from_tray())
        typing.entry.type("m")
        await finishing
        await _until(lambda: len(parts.drawing.shown) == 2 and drawing_thread)
        await parts.tap(REVISE, 10.0)
        typing.field.set_text(box.INSTRUCTION_FIELD)
        typing.entry.type("new")
        for run in drawing_thread:
            run()

    asyncio.run(go())

    assert typing.entry.text == "new"
