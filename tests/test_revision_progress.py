"""The instruction field shows Listening, Transcribing and Revising (GitHub #633).

The daemon, the revision and the box presenter are the real ones, as in
``tests/test_revision_key.py``, whose parts these tests use.  Expected values
are written out from the ticket and its approved mock-up, never read back from
the code under test.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_key import CLEANED, PICKED_UP, REVISE, SPOKEN, Parts
from test_revision_messages_in_the_box import (
    ScriptedEngine,
    _buttons,
    _parts,
    _real_box,
    _speak,
)
from test_revision_typed_instruction import TYPED, Typing
from tersio import box, daemon
from tersio.cleanup_reply import CleanerError
from tersio.desktop import signgeometry
from tersio.microphone_level import MicrophoneLevel
from tersio.revision_reply import Revised

NONE = (None, "")
LISTENING = ("listening", "Listening. Or type the instruction")
TRANSCRIBING = ("transcribing", "Transcribing")
REVISING = ("revising", "Revising")


def _stages(parts: Parts) -> list:
    """What the drawing was told, a repeat of the same stage counted once."""
    seen: list = []
    for stage in parts.drawing.progress:
        if not seen or seen[-1] != stage:
            seen.append(stage)
    return seen


# --- the presenter passes each stage to the drawing --------------------------


def test_a_spoken_instruction_shows_listening_transcribing_revising() -> None:
    """Breaks if a stage is missing, out of order or worded otherwise, or the
    result is left with a graphic."""
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _settle()

    asyncio.run(go())

    assert _stages(parts) == [NONE, LISTENING, TRANSCRIBING, REVISING, NONE]


def test_a_typed_instruction_goes_straight_to_revising() -> None:
    """Breaks if *Transcribing* shows for a typed line, or the bars go on
    moving while the user types."""
    typing = Typing()

    async def go() -> None:
        await typing.tap()
        typing.entry.type(TYPED)
        await _until(lambda: typing.parts.recorder.stops == 1)
        await _settle()
        assert typing.parts.drawing.progress[-1] == NONE
        typing.entry.enter()
        await typing.sent()

    asyncio.run(go())

    assert _stages(typing.parts) == [NONE, LISTENING, NONE, REVISING, NONE]


def test_a_second_send_shows_revising_and_a_message_shows_none(tmp_path: Path) -> None:
    """Breaks if the field stays on *Revising* under a message, or the redrawn
    box of a second send shows nothing."""
    parts = _parts(
        tmp_path,
        engine=ScriptedEngine(CleanerError("down"), CleanerError("down")),
    )

    async def go() -> None:
        await _speak(parts)
        assert _stages(parts) == [NONE, LISTENING, TRANSCRIBING, REVISING, NONE]
        _buttons(parts).entered(SPOKEN)
        await _until(lambda: len(parts.engine.sent) == 2)
        await _settle()

    asyncio.run(go())

    assert _stages(parts)[5:] == [REVISING, NONE]


def test_the_key_after_a_message_shows_listening_again(tmp_path: Path) -> None:
    """Breaks if the second listening has no graphic."""
    parts = _parts(
        tmp_path, engine=ScriptedEngine(CleanerError("down"), Revised("new text"))
    )

    async def go() -> None:
        await _speak(parts)
        await parts.tap(REVISE, 5.0)
        await _settle()
        assert parts.drawing.progress[-1] == LISTENING
        await parts.tap(REVISE, 7.0)
        await _settle()

    asyncio.run(go())

    assert _stages(parts)[4:] == [
        NONE, LISTENING, TRANSCRIBING, REVISING, NONE,
    ]


# --- the real box is wired to the graphic ------------------------------------


class Picture:
    """The ``DrawingArea``: counts the frame callbacks that are installed."""

    def __init__(self) -> None:
        self.ticks: dict = {}
        self.visible = True
        self._next = 0

    def set_visible(self, visible: bool) -> None:
        self.visible = visible

    def add_tick_callback(self, callback):  # noqa: ANN001, ANN201
        self._next += 1
        self.ticks[self._next] = callback
        return self._next

    def remove_tick_callback(self, tick: int) -> None:
        del self.ticks[tick]

    def set_draw_func(self, draw) -> None:  # noqa: ANN001
        self.draw = draw

    def queue_draw(self) -> None:
        pass

    def set_content_width(self, _width: int) -> None:
        pass

    def set_content_height(self, _height: int) -> None:
        pass


def _wired(monkeypatch, *, animations: bool = True, level=None):  # noqa: ANN001, ANN202
    """The real ``GtkBox`` with a picture that can be asked, and its field."""
    the_box = _real_box(monkeypatch)
    field = the_box._field
    picture = Picture()
    field.progress.graphic = picture
    field.progress.level = level
    module = type(the_box).__init__.__globals__
    monkeypatch.setitem(module, "_animations_on", lambda: animations)
    return the_box, field, picture


def _opening(the_box, layout=box.REVISION_OPENING) -> None:  # noqa: ANN001
    buttons = box.Buttons(
        copy=lambda text: None,
        take_part=lambda text: None,
        wrong=lambda: None,
        dismiss=lambda: None,
    )
    the_box._show_now(PICKED_UP, "note", None, buttons, box.ShowTicket(), layout)


def test_the_real_box_runs_the_clock_only_for_a_stage_on_a_shown_field(
    monkeypatch,
) -> None:
    """Breaks if ``GtkBox`` never hands the stage to its field, runs no frame
    clock, or leaves one running under a message, a dictation's box or a closed
    box."""
    the_box, field, picture = _wired(monkeypatch)
    _opening(the_box)
    assert len(picture.ticks) == 0

    the_box._show_progress_now(*LISTENING)
    assert (len(picture.ticks), picture.visible) == (1, True)
    the_box._show_progress_now(*REVISING)
    assert len(picture.ticks) == 1
    the_box._show_progress_now(*NONE)
    assert (len(picture.ticks), picture.visible) == (0, False)

    the_box._show_progress_now(*REVISING)
    _opening(the_box, None)  # a dictation's box
    assert len(picture.ticks) == 0

    _opening(the_box)
    the_box._show_progress_now(*REVISING)
    # The box is only fading out: the clock stops now, not when it is gone.
    the_box._motion.leave = lambda animate, finish: None
    the_box._hide_now()
    assert (len(picture.ticks), field.progress.stage) == (0, None)


def test_a_stage_told_before_the_box_is_drawn_again_still_shows(monkeypatch) -> None:
    """Breaks if drawing the box clears the stage it was told first."""
    the_box, field, picture = _wired(monkeypatch)
    the_box._show_progress_now(*REVISING)

    _opening(the_box)

    assert (field.progress.stage, len(picture.ticks)) == ("revising", 1)


def test_the_entry_gives_way_to_the_word_after_listening(monkeypatch) -> None:
    """Breaks if *Revising* is hidden behind a typed line, the entry cannot be
    typed in while listening, or the line is lost over the wait."""
    the_box, field, _picture = _wired(monkeypatch)
    visible: list = []
    field.entry.set_visible = visible.append
    word = SimpleNamespace(text="", visible=False)
    word.set_text = lambda text: setattr(word, "text", text)
    word.set_visible = lambda shown: setattr(word, "visible", shown)
    field.progress.word = word
    _opening(the_box)
    field.set_typed_text(TYPED)

    the_box._show_progress_now(*LISTENING)
    assert (visible, word.visible) == ([], False)
    the_box._show_progress_now(*REVISING)
    assert (visible, word.text, word.visible) == ([False], "Revising", True)
    the_box._show_progress_now(*NONE)

    assert (visible, word.visible, field.text()) == ([False, True], False, TYPED)


def test_with_animations_off_the_field_holds_the_still_frame(monkeypatch) -> None:
    """Breaks if a frame clock runs, or the picture is not time zero: the two
    pieces that stay and the old piece in its place."""
    the_box, field, picture = _wired(monkeypatch, animations=False)
    _opening(the_box)

    the_box._show_progress_now(*REVISING)

    assert picture.ticks == {}
    assert _ends(field.progress.strokes()) == [
        (4, 10, 11, 10, 1.0), (34, 10, 40, 10, 1.0), (18, 10, 24, 10, 1.0),
    ]


def test_listening_follows_the_one_microphone_level(monkeypatch) -> None:
    """Breaks if the field's bars loop on their own instead of following the
    level it was handed, or read a copy of it."""
    level = MicrophoneLevel()
    the_box, field, picture = _wired(monkeypatch, level=level)
    clock = [100.0]
    module = type(field.progress).__init__.__globals__
    monkeypatch.setitem(
        module, "time", SimpleNamespace(monotonic=lambda: clock[0])
    )
    _opening(the_box)
    the_box._show_progress_now(*LISTENING)
    [tick] = picture.ticks.values()

    def middle_half_after(value: float) -> float:
        level._value = value
        clock[0] += 1.0
        tick(None, None)
        middle = field.progress.strokes()[2]
        return (middle.y2 - middle.y1) / 2

    assert middle_half_after(0.0) == pytest.approx(1.0)
    assert middle_half_after(1.0) == pytest.approx(7.0)


def test_the_daemon_hands_the_box_the_recorders_level(monkeypatch) -> None:
    """Breaks if the box is built with no level, or with a second one."""
    from tests.test_tray_in_the_daemon import (  # noqa: PLC0415
        FakeRecorder,
        NoProfileWindow,
        _fake_the_whole_desktop,
        _NoBox,
        _wait_until,
        always,
    )

    started = _fake_the_whole_desktop(monkeypatch)
    recorder_given: list = []
    box_given: list = []

    def recording_recorder(**kwargs):  # noqa: ANN003, ANN202
        recorder_given.append(kwargs.get("level"))
        made = FakeRecorder(started.order)
        started.recorders.append(made)
        return made

    class WatchingBox(_NoBox):
        def build(self, **kwargs):  # noqa: ANN003, ANN202
            box_given.append(kwargs.get("level"))
            return super().build(**kwargs)

    monkeypatch.setattr(daemon, "Recorder", recording_recorder)
    monkeypatch.setattr(daemon.overlay, "wrap", lambda presenter, **_: presenter)
    monkeypatch.setattr(daemon, "box", WatchingBox())
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon.profile_window, "build", lambda **_: NoProfileWindow())

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        try:
            await _wait_until(lambda: bool(started.dictations), "the daemon was built")
        finally:
            run.cancel()
            try:
                await run
            except asyncio.CancelledError:
                pass

    asyncio.run(drive())

    assert isinstance(recorder_given[0], MicrophoneLevel)
    assert box_given == recorder_given


def test_a_dictation_key_with_pasting_on_leaves_no_graphic(
    tmp_path: Path, monkeypatch
) -> None:
    """Breaks if a dictation key pressed over *Listening*, with pasting on,
    finishes the instruction and leaves the field's clock running."""
    parts = _parts(tmp_path)
    parts.cfg.paste_into_focused_window = True
    the_box, field, picture = _wired(monkeypatch)
    # The real box queues for the drawing's thread; the stand-in never runs it.
    the_box.show_progress = the_box._show_progress_now
    parts.box._box = the_box
    told: list = []
    field_show = field.show_progress
    field.show_progress = lambda stage, words: (
        told.append(stage), field_show(stage, words)
    )

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(CLEANED, 5.0)
        await _settle()

    asyncio.run(go())

    assert "revising" in told
    assert (field.progress.stage, picture.ticks) == (None, {})


# --- the graphics --------------------------------------------------------------


def _ends(strokes) -> list:  # noqa: ANN001
    return [(s.x1, s.y1, s.x2, s.y2, s.opacity) for s in strokes]


def _flat(strokes) -> list:  # noqa: ANN001
    return [value for stroke in _ends(strokes) for value in stroke]


@pytest.mark.parametrize(
    "seconds, expected",
    [
        # 0.38 of the loop: the old piece is gone, the new one not yet begun.
        (0.836, [(4, 10, 11, 10, 1), (34, 10, 40, 10, 1)]),
        # 0.75: the new piece stands, written from x = 17 to length 10.
        (1.65, [(4, 10, 11, 10, 1), (34, 10, 40, 10, 1), (17, 10, 27, 10, 1)]),
    ],
)
def test_revising_replaces_a_piece_of_the_line(seconds: float, expected: list) -> None:
    """Breaks if the graphic is not the approved mock-up's: another loop, place
    or length."""
    flat = [value for stroke in expected for value in stroke]
    assert _flat(signgeometry.shapes("revising", seconds)) == pytest.approx(flat)


def test_the_old_piece_lifts_five_units_as_it_fades() -> None:
    """Breaks if the old piece fades where it is, or does not lift five."""
    # 0.27 of the loop, half-way through 0.18 to 0.36.
    old = signgeometry.shapes("revising", 0.594)[2]

    assert (old.y1, old.opacity) == pytest.approx((7.5, 0.5), abs=1e-3)
    assert signgeometry.shapes("revising", 2.2) == signgeometry.still("revising")


def test_no_sign_word_names_revising() -> None:
    """Breaks if the sign could be told to show the revision's graphic."""
    assert signgeometry.state_for_words("Revising") is None
