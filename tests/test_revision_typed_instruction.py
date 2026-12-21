"""Typing the instruction instead of speaking it (GitHub issue #632, spec #624).

The daemon receives the revision key as in ``tests/test_revision_key.py``, and
the characters go into the **real** :class:`InstructionField` over a fake entry,
hooked to the presses the real box presenter handed the fake drawing.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest

from test_abandoned_draw_restores import _real_drawing
from test_cap_ends_dictation import _settle, _until
from test_revision_key import (
    PICKED_UP,
    REVISE,
    REVISED_TEXT,
    SPOKEN,
    Listener,
    Parts,
    _kept,
    _lines,
    _messages,
)
from tersio import box, revision
from tersio.desktop.hyprland.hotkeys import HyprlandHotkeys
from tersio.desktop.instruction_field_gtk import InstructionField
from tersio.desktop.portal_hotkeys import HotkeyListener

TYPED = "make it more formal"


class FakeEntry:
    def __init__(self) -> None:
        self.text = ""
        self.placeholder = ""
        self.handlers: dict[str, Callable] = {}

    def connect(self, signal: str, handler: Callable) -> None:
        self.handlers[signal] = handler

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text
        self.handlers["changed"](self)

    def set_placeholder_text(self, words: str) -> None:
        self.placeholder = words

    def type(self, characters: str) -> None:
        for character in characters:
            self.set_text(self.text + character)

    def enter(self) -> None:
        self.handlers["activate"](self)


class FakeWidget:
    def __init__(self) -> None:
        self.visible = True

    def set_visible(self, visible: bool) -> None:
        self.visible = visible


class HeldListener(Listener):
    #: The modifiers whose release first loses a key's release here.
    losing: frozenset = frozenset()

    def held(self, shortcut_id: str) -> bool:
        return self.gestures[shortcut_id].held

    def release_loss_modifiers(self, shortcut_id: str) -> frozenset:
        return self.losing


class Typing:
    """The parts of ``test_revision_key``, with a field on the box."""

    def __init__(self, **kwargs: object) -> None:
        self.parts = Parts(**kwargs)  # type: ignore[arg-type]
        self.parts.listener = HeldListener()
        self.parts.dictation.attach(self.parts.listener)
        self.entry = FakeEntry()
        self.hint = FakeWidget()
        self.field = InstructionField(FakeWidget(), self.entry, self.hint)
        self.field.report_to(self.buttons)

    def buttons(self):  # noqa: ANN201
        shown = self.parts.drawing.shown
        return shown[-1][2] if shown else None

    async def tap(self) -> None:
        await self.parts.tap(REVISE, 1.0)
        self.field.set_text(box.INSTRUCTION_FIELD)

    async def sent(self) -> None:
        await _until(lambda: len(self.parts.drawing.shown) == 2)
        await _settle()


def test_a_typed_instruction_reaches_the_engine_and_the_result_is_shown(
    tmp_path: Path,
) -> None:
    """Breaks if the typed line never reaches the engine, if the recording the
    press started is kept, transcribed or left running, or if the line in the
    record says it was spoken."""
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        assert (parts.recorder.starts, parts.recorder.stops) == (1, 0)
        typing.entry.type(TYPED[0])
        await _until(lambda: parts.recorder.stops == 1)
        assert typing.hint.visible is True
        typing.entry.type(TYPED[1:])
        await _settle()
        assert parts.engine.sent == [], "nothing is sent before Enter"
        typing.entry.enter()
        await typing.sent()

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, TYPED)]
    assert parts.drawing.shown[-1][0] == REVISED_TEXT
    assert parts.transcriber.heard == 0
    assert _kept(tmp_path) == []
    assert parts.sign.states == []
    [line] = _lines(tmp_path)
    assert line["instruction_by"] == "typed"
    assert line["instruction_sent"] == TYPED
    assert line.get("instruction_heard") is None
    assert line.get("whisper_model") is None
    assert line.get("audio_duration_s") is None


def test_typing_during_a_hold_does_nothing(tmp_path: Path) -> None:
    """Breaks if a character typed while the key is held stops the recording,
    stays in the field, or takes the spoken instruction's place."""
    typing = Typing()
    parts = typing.parts
    gesture = parts.listener.gestures[REVISE]

    async def go() -> None:
        await parts.deliver(REVISE, gesture.pressed(1.0))
        typing.field.set_text(box.INSTRUCTION_FIELD)
        typing.entry.type("x")
        typing.entry.enter()
        await _settle()
        assert typing.entry.text == ""
        assert typing.hint.visible is False
        assert parts.recorder.stops == 0
        assert parts.engine.sent == []
        await parts.deliver(REVISE, gesture.released(3.0))

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, SPOKEN)]
    [line] = _lines(tmp_path)
    assert line["instruction_by"] == "spoken"


def test_the_field_takes_nothing_once_a_hold_has_ended_the_recording() -> None:
    """Breaks if letting go of a held key leaves the field open to typing while
    the spoken instruction is still being heard."""
    typing = Typing()
    parts = typing.parts
    gesture = parts.listener.gestures[REVISE]
    taken: list[bool] = []

    async def go() -> None:
        await parts.deliver(REVISE, gesture.pressed(1.0))
        buttons = typing.buttons()
        real_stop = parts.recorder.stop

        def stop():  # noqa: ANN202
            taken.append(buttons.may_type())
            return real_stop()

        parts.recorder.stop = stop
        await parts.deliver(REVISE, gesture.released(3.0))

    asyncio.run(go())

    assert taken == [False]


@pytest.mark.parametrize("line", ["", "   "], ids=["emptied", "spaces"])
def test_an_empty_typed_line_is_no_instruction(tmp_path: Path, line: str) -> None:
    """Breaks if Enter on an empty line sends it to the engine, or sends the
    discarded recording instead."""
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.type("a")
        await _until(lambda: parts.recorder.stops == 1)
        typing.entry.set_text(line)
        typing.entry.enter()
        await _until(lambda: _messages(parts))
        await _settle()

    asyncio.run(go())

    assert _messages(parts) == [
        "No instruction heard. Press the key and speak, or type."
    ]
    assert parts.notifier.said == []
    assert parts.engine.sent == []
    assert _lines(tmp_path) == []
    assert _kept(tmp_path) == []


def test_enter_before_any_typing_leaves_the_microphone_listening() -> None:
    """Breaks if Enter alone ends the listening or sends an empty line."""
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.enter()
        await _settle()

    asyncio.run(go())

    assert (parts.recorder.stops, parts.engine.sent, parts.notifier.said) == (0, [], [])


def test_a_second_enter_sends_nothing_more() -> None:
    """Breaks if two presses of Enter send the instruction twice."""
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.type(TYPED)
        typing.entry.enter()
        typing.entry.enter()
        await typing.sent()

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, TYPED)]


def test_a_typed_instruction_over_the_limit_is_refused_before_sending(
    tmp_path: Path,
) -> None:
    """Breaks if a typed line skips the 1,000-character limit."""
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.set_text("a" * 1001)
        typing.entry.enter()
        await _until(lambda: _messages(parts))
        await _settle()

    asyncio.run(go())

    assert _messages(parts) == [
        "The instruction is too long: 1,001 characters, and the limit is 1,000. "
        "Shorten it and send again."
    ]
    assert parts.notifier.said == []
    assert parts.engine.sent == []
    assert _lines(tmp_path) == []


@pytest.mark.parametrize("press", ["press_escape", "press_dismiss"])
def test_leaving_the_box_while_typing_sends_nothing(
    tmp_path: Path, press: str
) -> None:
    """Breaks if Escape or Dismiss before Enter still lets the line be sent."""
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.type(TYPED)
        await _until(lambda: parts.recorder.stops == 1)
        buttons = typing.buttons()
        getattr(parts.drawing, press)()
        buttons.entered(TYPED)
        await _settle()

    asyncio.run(go())

    assert parts.engine.sent == []
    assert _lines(tmp_path) == []
    assert parts.revisions.report_lost() is None


def test_a_shutdown_while_typing_names_the_revision() -> None:
    """Breaks if throwing the recording away also forgets that a revision is
    under way, so a shutdown loses the typed line without a word."""
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.type(TYPED)
        await _until(lambda: parts.recorder.stops == 1)
        await _settle()
        assert parts.revisions.report_lost() == revision.LOST_AT_SHUTDOWN

    asyncio.run(go())


def test_the_line_is_empty_on_the_next_box() -> None:
    """Breaks if what was typed in one revision's box is still in the next one's."""
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.type(TYPED)
        typing.entry.enter()
        await typing.sent()
        await parts.tap(REVISE, 10.0)
        typing.field.set_text(box.INSTRUCTION_FIELD)

    asyncio.run(go())

    assert typing.field.text() == ""
    assert typing.hint.visible is False


def test_the_hotkey_listener_says_whether_a_key_is_down() -> None:
    """Breaks if the listener answers a key's state from the dictation running
    rather than from the key: a tap would then read as held."""
    listener = HotkeyListener(None, None, None)  # type: ignore[arg-type]
    gesture = listener._gestures[REVISE]

    hyprland = HyprlandHotkeys(listener, ())

    gesture.pressed(1.0)
    down = listener.held(REVISE)
    assert hyprland.held(REVISE) is True
    gesture.released(1.05)

    assert (down, listener.held(REVISE), gesture.active) == (True, False, True)


def test_the_boxs_keys_go_to_the_field_at_the_press_and_to_the_text_after() -> None:
    """Breaks if the box keeps the keys on its read-only text at the press, so
    that a typed character reaches no field, or leaves them on the field."""
    drawing, window = _real_drawing()
    entry = FakeEntry()
    drawing._field = InstructionField(FakeWidget(), entry, FakeWidget())
    drawing._lay_out = lambda layout: setattr(drawing, "_laid_out", layout)
    nothing = box.Buttons(
        copy=lambda text: None,
        take_part=lambda text: None,
        wrong=lambda: None,
        dismiss=lambda: None,
    )

    drawing._show_now("t", "n", None, nothing, box.ShowTicket(), box.REVISION_OPENING)
    at_the_press = window.focus
    drawing._show_now("t", "n", None, nothing, box.ShowTicket(), None)

    assert at_the_press is entry
    assert window.focus is drawing._text
