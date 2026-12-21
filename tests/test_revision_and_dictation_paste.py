"""With pasting on, a revision's paste and a dictation's never meet.

A dictation is never pasted while a box of the revision's holds the keyboard,
and the revised text is never pasted behind a Tersio key (spec #624, GitHub
issues #660 to #673).  The parts are those of the revision's own tests, with a
dictation that pastes through the real presenter and a desk that answers the
box until its fade has ended.
"""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_key import (
    CLEANED,
    PICKED_UP,
    REVISE,
    REVISED_TEXT,
    SPOKEN,
    FakeTranscriber,
    Parts,
    _messages,
)
from test_revision_messages_in_the_box import ScriptedEngine
from test_revision_pasted import (
    BOX_FADE_S,
    KATE,
    MAIL,
    Pasting,
    _revision_lines_now,
    _verdicts_now,
)
from tersio import revision
from tersio.audio import RecorderError
from tersio.present import PastingPresenter
from tersio.revision_reply import Refusal, Revised
from tersio.shortcuts import SHORTCUT_ID_RAW, Gesture

RAW = SHORTCUT_ID_RAW


class Gated(FakeTranscriber):
    """Holds the first recording it hears, the instruction, until released."""

    def __init__(self) -> None:
        super().__init__()
        self.release = threading.Event()

    def transcribe(self, audio):  # noqa: ANN001, ANN201
        first = self.heard == 0
        heard = super().transcribe(audio)
        if first:
            assert self.release.wait(5), "the instruction was never released"
        return heard


class Desktop(Pasting):
    """Pasting on for the revision and the dictation alike."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, *, pasting: bool = True, **kwargs: object
    ) -> None:
        super().__init__(monkeypatch, **kwargs)
        parts = self.parts
        drawing = parts.drawing
        self.seen = 0
        hide = drawing.hide

        def noting_hide() -> None:
            self.seen = len(drawing.shown)
            hide()

        drawing.hide = noting_hide  # type: ignore[method-assign]

        def box_up() -> bool:
            fading = (
                self.desk.hidden_at is not None
                and time.monotonic() - self.desk.hidden_at < BOX_FADE_S
            )
            return len(drawing.shown) > self.seen or fading

        self.desk.box_up = box_up  # type: ignore[method-assign]
        parts.listener.gestures[RAW] = Gesture()
        if pasting:
            parts.cfg.paste_into_focused_window = True
            parts.dictation._presenter = PastingPresenter(
                delivery=self.keyboard, focus=self.desk, marker=parts.marker
            )
            parts.dictation._focus = self.desk
            parts.dictation._delivery = self.keyboard

    def in_the_box(self) -> str:
        return self.parts.drawing.shown[-1][0]


async def _refused(desktop: Desktop) -> None:
    parts = desktop.parts
    await parts.tap(REVISE, 1.0)
    await parts.tap(REVISE, 3.0)
    await _until(lambda: bool(_messages(parts)))
    await _settle()


def _refusing(monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> Desktop:
    return Desktop(
        monkeypatch,
        engine=ScriptedEngine(Refusal("question", None), Revised(REVISED_TEXT)),
        **kwargs,
    )


def _when_the_box_goes(desktop: Desktop, do) -> None:  # noqa: ANN001
    """Run *do* once, as the box is told to go: the paste's wait begins there."""
    drawing = desktop.parts.drawing
    hide = drawing.hide
    done: list[bool] = []

    def hide_then_do() -> None:
        hide()
        if not done:
            done.append(True)
            do()

    drawing.hide = hide_then_do  # type: ignore[method-assign]


async def _revise(desktop: Desktop) -> None:
    parts = desktop.parts
    await parts.tap(REVISE, 1.0)
    await parts.tap(REVISE, 3.0)
    await _settle()


# --- #663: the wait before the paste is part of the revision -----------------


def test_a_revision_key_in_the_wait_before_the_paste_does_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the wait before the paste leaves the keys alive: the new
    revision reads the desktop and the finished text is thrown away (#663)."""
    desktop = Desktop(monkeypatch)
    parts = desktop.parts
    presses: list[asyncio.Task] = []
    _when_the_box_goes(
        desktop,
        lambda: presses.append(asyncio.ensure_future(parts.tap(REVISE, 5.0))),
    )

    async def go() -> None:
        await _revise(desktop)
        await presses[0]

    asyncio.run(go())

    assert parts.reads == 1
    assert desktop.keyboard.pasted == [REVISED_TEXT]
    assert [shown[0] for shown in parts.drawing.shown] == [PICKED_UP]


def test_a_quit_in_the_wait_before_the_paste_names_the_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the shutdown's report takes the revision for finished while its
    text is still on the way (#663)."""
    desktop = Desktop(monkeypatch)
    said: "list[str | None]" = []
    _when_the_box_goes(
        desktop,
        lambda: said.append(desktop.parts.dictation.report_lost_dictations()),
    )

    asyncio.run(_revise(desktop))

    assert said == [revision.LOST_AT_SHUTDOWN]


# --- #661: never pasted behind a Tersio key ----------------------------------


def test_a_dictation_recording_at_the_paste_keeps_the_text_in_the_box(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if a recording begun while the instruction was heard does not
    keep the revised text off the paste road: Ctrl+V behind a Tersio key lands
    nowhere (#661)."""
    heard = Gated()
    desktop = Desktop(monkeypatch, transcriber=heard)
    parts = desktop.parts

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: heard.heard == 1)
        await parts.tap(RAW, 4.0)
        heard.release.set()
        await ending
        await _settle()

    asyncio.run(go())

    assert parts.recorder.starts == 2
    assert desktop.keyboard.pasted == []
    assert desktop.in_the_box() == REVISED_TEXT


# --- #660: no dictation is pasted into the revision's box --------------------


@pytest.mark.parametrize("engine_busy", [False, True], ids=["message", "sending"])
def test_a_dictation_begun_while_the_instruction_is_heard_never_enters_the_box(
    monkeypatch: pytest.MonkeyPatch, engine_busy: bool
) -> None:
    """Breaks if a dictation ending over a message is pasted while its box holds
    the keyboard, or one ending while the instruction is still being sent is
    pasted at all (#660)."""
    heard = Gated()
    answer = threading.Event()

    class Engine(ScriptedEngine):
        def revise(self, text: str, instruction: str):  # noqa: ANN201
            if engine_busy:
                assert answer.wait(5), "the engine was never released"
            return super().revise(text, instruction)

    desktop = Desktop(
        monkeypatch,
        transcriber=heard,
        engine=Engine(Refusal("question", None), Revised(REVISED_TEXT)),
    )
    parts = desktop.parts
    # No focus guard, so nothing but the rule under test withholds a paste.
    parts.dictation._presenter = PastingPresenter(
        delivery=desktop.keyboard, focus=None, marker=parts.marker
    )

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: heard.heard == 1)
        await parts.tap(RAW, 4.0)
        heard.release.set()
        if engine_busy:
            await parts.tap(RAW, 6.0)
            answer.set()
            await ending
        else:
            await ending
            await _until(lambda: bool(_messages(parts)))
            await parts.tap(RAW, 6.0)
        await _settle()

    asyncio.run(go())

    if engine_busy:
        assert desktop.keyboard.pasted == []
        assert desktop.keyboard.copied == [SPOKEN]
    else:
        assert desktop.keyboard.pasted == [SPOKEN]
        assert desktop.keyboard.box_was_up == [False]


def test_a_dictation_ready_while_the_revised_text_is_on_its_way_waits_for_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if a dictation is let through, or sent to the clipboard, while
    the revised text is not yet in the window (#660)."""
    desktop = Desktop(monkeypatch)
    asked: "list[tuple[bool, int]]" = []
    tasks: "list[asyncio.Task]" = []

    async def ask() -> None:
        may = await desktop.parts.revisions.make_way_for_a_paste()
        asked.append((may, len(desktop.keyboard.pasted)))

    _when_the_box_goes(
        desktop, lambda: tasks.append(asyncio.ensure_future(ask()))
    )

    async def go() -> None:
        await _revise(desktop)
        await tasks[0]

    asyncio.run(go())

    assert asked == [(True, 1)]


# --- #667: a revised text standing in the box --------------------------------


def test_a_dictation_puts_a_standing_result_away_before_it_is_pasted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if a dictation is pasted into the revised text standing in the
    box, or the result put away is not judged unjudged, as one a dictation's
    box replaces is (#667)."""
    desktop = Desktop(monkeypatch)
    parts = desktop.parts
    # The window read as the dictation begins is another matter (#662).
    parts.dictation._focus = None

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        desktop.desk.window = MAIL
        await parts.tap(REVISE, 3.0)
        await _settle()
        assert desktop.in_the_box() == REVISED_TEXT
        await parts.tap(RAW, 4.0)
        await parts.tap(RAW, 6.0)
        await _settle()

    asyncio.run(go())

    [line] = _revision_lines_now()
    assert desktop.keyboard.pasted == [SPOKEN]
    assert desktop.keyboard.box_was_up == [False]
    assert (line["timestamp"], "unjudged") in _verdicts_now()


# --- #671: the box goes only once the recording runs -------------------------


def test_a_microphone_that_will_not_open_leaves_the_message_in_the_box(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the message's box is put away before the dictation exists, so
    a microphone that will not open throws the instruction away (#671)."""
    desktop = _refusing(monkeypatch)
    parts = desktop.parts

    async def go() -> None:
        await _refused(desktop)
        parts.recorder._start_error = RecorderError("no card")
        await parts.tap(RAW, 4.0)
        await _settle()

    asyncio.run(go())

    assert parts.drawing.hides == 0
    assert parts.notifier.said == ["The microphone would not open"]


# --- #662: the window is read once the box is gone ---------------------------


@pytest.mark.parametrize("standing", ["message", "result"])
def test_a_dictation_begun_over_a_box_takes_the_users_window_for_its_target(
    monkeypatch: pytest.MonkeyPatch, standing: str
) -> None:
    """Breaks if the window is read while the box is still fading, so the box is
    the target and the dictation is never pasted, if the box goes before the
    recording runs, or if it is not put away until the paste (#662, #667)."""
    desktop = (
        _refusing(monkeypatch) if standing == "message" else Desktop(monkeypatch)
    )
    parts = desktop.parts
    hidden_after_starts: "list[int]" = []

    async def go() -> None:
        if standing == "message":
            await _refused(desktop)
        else:
            await parts.tap(REVISE, 1.0)
            desktop.desk.window = MAIL
            await parts.tap(REVISE, 3.0)
            await _settle()
            desktop.desk.window = KATE
        _when_the_box_goes(
            desktop, lambda: hidden_after_starts.append(parts.recorder.starts)
        )
        await parts.tap(RAW, 14.0)
        await _until(lambda: bool(hidden_after_starts))
        await parts.tap(RAW, 16.0)
        await _settle()

    asyncio.run(go())

    assert hidden_after_starts == [2]
    assert desktop.keyboard.pasted == [SPOKEN]
    assert desktop.keyboard.box_was_up == [False]


# --- #672: a line being typed is not replaced --------------------------------


@pytest.mark.parametrize("typing", [True, False], ids=["typing", "untouched"])
def test_a_dictation_ending_over_a_message_leaves_a_typed_line_standing(
    monkeypatch: pytest.MonkeyPatch, typing: bool
) -> None:
    """Breaks if a dictation already recording replaces the box with the line
    being typed in it, or if an untouched message is no longer replaced by the
    dictation's box, pasting off (#672)."""
    desktop = _refusing(monkeypatch, pasting=False)
    parts = desktop.parts
    parts.dictation._presenter = parts.box

    async def go() -> None:
        await _refused(desktop)
        await parts.tap(RAW, 14.0)
        if typing:
            parts.drawing.shown[-1][2].typed(lambda: None)
            await _settle()
        await parts.tap(RAW, 16.0)
        await _settle()

    asyncio.run(go())

    if typing:
        assert desktop.in_the_box() == PICKED_UP
        assert parts.delivery.copied == [SPOKEN]
        assert parts.revisions.being_typed()
    else:
        assert desktop.in_the_box() == SPOKEN
        assert parts.delivery.copied == []


def test_a_key_held_at_the_first_instruction_does_not_withhold_a_second_try(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the revision remembers that a key may have been held at an
    earlier ending, and never pastes after a message (#661)."""
    desktop = _refusing(monkeypatch)
    parts = desktop.parts

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(CLEANED, 3.0)
        await _until(lambda: bool(_messages(parts)))
        await _settle()
        await parts.tap(REVISE, 14.0)
        await parts.tap(REVISE, 16.0)
        await _settle()

    asyncio.run(go())

    assert desktop.keyboard.pasted == [REVISED_TEXT]


# --- #673: nothing waits between the last look for a Dismiss and the box -----


@pytest.mark.parametrize("pasting", [False, True], ids=["off", "on"])
def test_a_dismiss_right_after_the_last_look_comes_after_the_box_has_moved(
    monkeypatch: pytest.MonkeyPatch, pasting: bool
) -> None:
    """Breaks if a wait stands between the last look for a Dismiss and the
    revised text being shown, or the box being told to go for the paste: the
    Dismiss would be ignored (#673)."""
    parts = Desktop(monkeypatch).parts if pasting else Parts()
    drawing = parts.drawing
    events: "list[str]" = []
    show, hide = drawing.show, drawing.hide

    def noting_show(text: str, *args: object, **kwargs: object):  # noqa: ANN202
        if text == REVISED_TEXT:
            events.append("shown")
        return show(text, *args, **kwargs)

    def noting_hide() -> None:
        events.append("hidden")
        hide()

    drawing.show, drawing.hide = noting_show, noting_hide  # type: ignore[method-assign]
    scheduled: "list[bool]" = []

    def dismiss() -> None:
        events.append("dismiss")
        drawing.press_dismiss()

    def stage(session: "revision.Session", value: str) -> None:
        session.__dict__["stage_now"] = value
        if value == revision.DONE and not scheduled:
            scheduled.append(True)
            asyncio.get_running_loop().call_soon(dismiss)

    monkeypatch.setattr(
        revision.Session,
        "stage",
        property(lambda session: session.__dict__["stage_now"], stage),
        raising=False,
    )

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _settle()

    asyncio.run(go())

    assert "dismiss" in events
    assert events[0] == ("hidden" if pasting else "shown")


@pytest.mark.parametrize("key", [RAW, REVISE], ids=["dictation", "revision"])
def test_a_key_held_in_the_wait_before_the_paste_keeps_the_text_in_the_box(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    """Breaks if only the keys at the instruction's ending are asked about, so
    one pressed in the wait has Ctrl+V sent behind it (#661)."""
    desktop = Desktop(monkeypatch)
    parts = desktop.parts
    _when_the_box_goes(
        desktop, lambda: parts.listener.gestures[key].pressed(20.0)
    )

    asyncio.run(_revise(desktop))

    assert desktop.keyboard.pasted == []
    assert desktop.in_the_box() == REVISED_TEXT
