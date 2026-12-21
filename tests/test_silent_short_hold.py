"""A short, silent hold of a dictating key is a tap (GitHub issue #694).

Nicklas decided on 2026-12-14, Option A: a press of the revision key or of a
dictation key that counts as a hold (``HOLD_THRESHOLD_S``, 0.3 s) and is let go
under ``SILENT_HOLD_LIMIT_S`` (1.0 s) is checked for speech in the audio so far,
**before anything on screen or in sound changes**.  With none in it, the press is
read as a tap: the recording runs on, the box keeps listening, and the next press
or release ends it.

The daemon, the box presenter and the field are the real ones
(``tests/hold_scenarios.py`` builds them, as ``tests/test_revision_key.py`` does);
only the silence check, the daemon's one seam ``tersio.daemon.audio_has_speech``,
is stubbed, so no test reaches a real Whisper model.  Every expected value below
is written from the ticket, never computed by the code under test.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from hold_scenarios import (
    CLEANED,
    DICTATING_KEYS,
    GOLDEN_ROWS,
    RAW,
    REVISE,
    TOGGLE_ROW,
    TRANSLATE,
    build,
    finish,
    hold,
    press,
    release,
    run_golden_row,
    stub_the_check,
    what_the_user_saw,
)
from test_cap_ends_dictation import _settle, _until
from test_daemon import FakeRecorder
from test_hotkey_shortcuts import FakeBus, FakePortal, FakeSignal
from test_revision_key import PICKED_UP, SPOKEN, FakeTranscriber, _lines
from test_revision_typed_instruction import TYPED, FakeEntry, FakeWidget
from tersio import box, daemon, pipeline, shortcuts
from tersio.desktop import portal_hotkeys
from tersio.desktop.instruction_field_gtk import InstructionField
from tersio.desktop.portal_hotkeys import HotkeyListener
from tersio.shortcuts import (
    HOLD_SECONDS,
    HOLD_THRESHOLD_S,
    SHORTCUT_ID_MARK,
    SILENT_HOLD_LIMIT_S,
    START_GENERATION,
    Gesture,
    HoldWasATap,
)

GOLDEN = Path(__file__).parent / "goldens" / "694-hold-as-today.json"
NO_INSTRUCTION = "No instruction heard. Press the key and speak, or type."
EMPTY = "Nothing was heard — check the microphone level"


class Typing:
    """The revision's box with its real field, over :func:`hold_scenarios.build`."""

    def __init__(self, **kwargs: object) -> None:
        self.parts = build(**kwargs)
        self.entry = FakeEntry()
        self.hint = FakeWidget()
        self.field = InstructionField(FakeWidget(), self.entry, self.hint)
        self.field.report_to(self.buttons)

    def buttons(self):  # noqa: ANN201
        shown = self.parts.drawing.shown
        return shown[-1][2] if shown else None


def _after_hold(typing: Typing) -> None:
    """The field is built the moment the box is up, as the drawing does."""
    typing.field.set_text(box.INSTRUCTION_FIELD)


# --- the limit and its home ---------------------------------------------------


def test_the_limit_is_one_second_and_the_tap_window_is_untouched() -> None:
    """Red if the limit is anything but Nicklas's 1.0 s, or if the 0.3 s tap
    window moved (the ticket changes neither of its edges)."""
    assert SILENT_HOLD_LIMIT_S == 1.0
    assert HOLD_THRESHOLD_S == 0.3


# --- the revision key ---------------------------------------------------------


def test_a_short_silent_hold_of_the_revision_key_leaves_the_box_listening(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Red if a 0.5 s silent hold stops the recording, closes the field to
    typing, sends anything to the engine or the transcriber, or shows *No
    instruction heard*: the very press the ticket describes."""
    typing = Typing()
    parts = typing.parts
    asked = stub_the_check(monkeypatch, speech=False)

    async def go() -> None:
        await hold(parts, REVISE, 0.5)
        _after_hold(typing)
        await _settle()
        assert typing.buttons().may_type() is True, "the field takes characters"
        typing.entry.type(TYPED)
        await _until(lambda: parts.recorder.stops == 1)
        typing.entry.enter()
        await _until(lambda: len(parts.drawing.shown) == 2)

    asyncio.run(go())

    assert asked == [16000], "the audio recorded so far was checked, once"
    assert parts.transcriber.heard == 0
    assert parts.engine.sent == [(PICKED_UP, TYPED)], "only the typed line was sent"
    assert [ly.message for ly in parts.drawing.layouts if ly and ly.message] == []
    assert parts.sign.states == []


def test_a_short_silent_hold_leaves_the_recording_running_for_the_next_tap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Red if the release closes the microphone, or if the key's next press is
    not read as the tap that ends the recording and sends it, as after a tap."""
    typing = Typing()
    parts = typing.parts
    stub_the_check(monkeypatch, speech=False)

    async def go() -> None:
        await hold(parts, REVISE, 0.5)
        _after_hold(typing)
        await _settle()
        assert (parts.recorder.starts, parts.recorder.stops) == (1, 0)
        assert parts.listener.gestures[REVISE].active is True
        await press(parts, REVISE, 5.0)
        await release(parts, REVISE, 5.05)
        await _until(lambda: len(parts.drawing.shown) == 2)

    asyncio.run(go())

    assert (parts.recorder.starts, parts.recorder.stops) == (1, 1)
    assert parts.engine.sent == [(PICKED_UP, SPOKEN)]
    [line] = _lines(tmp_path)
    assert line["instruction_by"] == "spoken"


class _Tones:
    """Stands where :class:`tersio.sounds.Sounds` would be, and only counts."""

    def __init__(self) -> None:
        self.order: list[str] = []

    def wake(self) -> None:
        self.order.append("wake")

    def start(self) -> None:
        self.order.append("start")

    def stop(self) -> None:
        self.order.append("stop")

    def rest(self) -> None:
        self.order.append("rest")


def _hold_the_check_open(monkeypatch: pytest.MonkeyPatch) -> tuple[threading.Event, threading.Event]:
    """Put a silence check that answers *silent* only when the test lets it.

    Returns ``(entered, let_go)``: ``entered`` is set when the check has been
    asked, ``let_go`` is what the test sets to let it answer.  The check runs on
    a thread (``asyncio.to_thread``), so the event loop, and everything the
    daemon would show or play at once, is free to run while it waits.
    """
    entered, let_go = threading.Event(), threading.Event()

    def check(audio):  # noqa: ANN001, ANN202
        entered.set()
        assert let_go.wait(5), "the test never let the check answer"
        return False

    monkeypatch.setattr(daemon, "audio_has_speech", check, raising=False)
    return entered, let_go


def test_nothing_visible_happens_before_the_checks_answer_for_the_revision_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the check held open (a gate the test releases) and the key already
    let go, red if the box gets a new layout or is hidden, the field stops taking
    characters (read once the key is let go, which is when it takes them), a card is said, the stop sound plays, the sign is told anything,
    the recorder is stopped, or the revision's listening is marked over: each is
    read while the check is waiting, and again after it answered *silent*."""
    typing = Typing()
    parts = typing.parts
    tones = _Tones()
    parts.dictation._sounds = tones  # noqa: SLF001
    entered, let_go = _hold_the_check_open(monkeypatch)

    def what_is_visible() -> tuple:
        session = parts.revisions._session  # noqa: SLF001
        return (
            list(parts.drawing.layouts), list(parts.drawing.shown), parts.drawing.hides,
            list(parts.notifier.said), list(tones.order), list(parts.sign.states),
            list(parts.sign.presented), parts.recorder.stops,
            session.listening_over, session.stage,
        )

    async def go() -> None:
        await press(parts, REVISE, 1.0)
        _after_hold(typing)
        await _settle()
        before = what_is_visible()
        releasing = asyncio.create_task(release(parts, REVISE, 1.5))
        await _until(entered.is_set)
        await _settle()
        assert what_is_visible() == before, "something changed while the check ran"
        assert before[3] == [] and "stop" not in before[4] and before[7] == 0
        assert before[8] is False and before[9] == "listening"
        assert typing.buttons().may_type() is True, "the field takes characters"
        let_go.set()
        await releasing
        await _settle()
        assert what_is_visible() == before, "something changed once it answered silent"
        assert typing.buttons().may_type() is True, "the field takes characters"

    asyncio.run(go())


# --- the three dictation keys -------------------------------------------------


@pytest.mark.parametrize("key", DICTATING_KEYS, ids=["cleaned", "raw", "translate"])
def test_a_short_silent_hold_of_a_dictation_key_keeps_recording_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog, key: str  # noqa: ANN001
) -> None:
    """Red if the release stops the recorder, writes an ``empty`` line, plays
    the stop sound or moves the sign, for any of the three dictation keys; or if
    the next tap does not end the recording and hand it, all of it, on."""
    parts = build()
    asked = stub_the_check(monkeypatch, speech=False)
    audio = np.full(24000, 0.25, dtype=np.float32)
    parts.recorder.stop = lambda: (setattr(parts.recorder, "stops", parts.recorder.stops + 1), audio)[1]
    handed: list[object] = []

    async def process(heard, mode, **kwargs):  # noqa: ANN001, ANN202
        handed.append((heard, mode))
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", process)

    async def go() -> None:
        with caplog.at_level(logging.INFO):
            await hold(parts, key, 0.5)
            await _settle()
            assert (parts.recorder.starts, parts.recorder.stops) == (1, 0)
            assert parts.sign.states == ["listening"]
            assert parts.listener.gestures[key].active is True
            assert not [r for r in caplog.records if "dictation finished" in r.getMessage()]
            assert _lines(tmp_path) == []
            await press(parts, key, 5.0)
            await _until(lambda: len(handed) == 1)

    asyncio.run(go())

    assert asked == [16000]
    assert handed[0][0] is audio, "all of its audio"
    assert handed[0][1] == daemon.MODE_BY_SHORTCUT[key]
    assert (parts.recorder.starts, parts.recorder.stops) == (1, 1)


def test_nothing_visible_happens_before_the_checks_answer_for_a_dictation_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the check held open (a gate the test releases) and the key already
    let go, red if the sign is told anything beyond *listening*, a card is said,
    the stop sound plays, the box is shown, or the recorder is stopped: each is
    read while the check is waiting, and again after it answered *silent*."""
    parts = build()
    tones = _Tones()
    parts.dictation._sounds = tones  # noqa: SLF001
    entered, let_go = _hold_the_check_open(monkeypatch)

    def what_is_visible() -> tuple:
        return (
            list(parts.sign.states), list(parts.sign.presented), list(parts.notifier.said),
            list(tones.order), parts.recorder.stops, list(parts.drawing.shown), parts.drawing.hides,
        )

    async def go() -> None:
        await press(parts, RAW, 1.0)
        await _settle()
        before = what_is_visible()
        assert before[0] == ["listening"]
        releasing = asyncio.create_task(release(parts, RAW, 1.5))
        await _until(entered.is_set)
        await _settle()
        assert what_is_visible() == before, "something changed while the check ran"
        assert before[2] == [] and "stop" not in before[3] and before[4] == 0
        let_go.set()
        await releasing
        await _settle()
        assert what_is_visible() == before, "something changed once it answered silent"

    asyncio.run(go())


# --- what ends as today -------------------------------------------------------


def test_a_press_under_a_second_with_speech_in_it_is_sent_as_today(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Red if a hold with speech is read as a tap: the revision is then never
    sent, and the whole recording must go, the part recorded during the check
    included (the recorder is stopped once, after the check)."""
    typing = Typing()
    parts = typing.parts
    asked = stub_the_check(monkeypatch, speech=True)

    async def go() -> None:
        await hold(parts, REVISE, 0.5)
        await _until(lambda: len(parts.drawing.shown) == 2)

    asyncio.run(go())

    assert asked == [16000]
    assert parts.engine.sent == [(PICKED_UP, SPOKEN)]
    assert (parts.recorder.starts, parts.recorder.stops) == (1, 1)


@pytest.mark.parametrize("key", DICTATING_KEYS, ids=["cleaned", "raw", "translate"])
def test_a_dictation_under_a_second_with_speech_in_it_ends_as_today(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    """Red if a dictation hold with speech in it is read as a tap, for any key."""
    parts = build()
    stub_the_check(monkeypatch, speech=True)
    handed: list[str] = []

    async def process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        handed.append(mode)
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", process)

    async def go() -> None:
        await hold(parts, key, 0.5)
        await _until(lambda: handed)

    asyncio.run(go())

    assert handed == [daemon.MODE_BY_SHORTCUT[key]]
    assert parts.recorder.stops == 1


def test_a_silent_hold_of_a_second_or_longer_answers_no_instruction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red if 1.0 s counts as short (``<=`` for ``<``): the check would be asked
    and its silence would swallow the press, and no *No instruction heard* come."""
    typing = Typing(transcriber=FakeTranscriber(text=""))
    parts = typing.parts
    asked = stub_the_check(monkeypatch, speech=False)

    async def go() -> None:
        await hold(parts, REVISE, 1.0)
        await _until(lambda: [ly for ly in parts.drawing.layouts if ly and ly.message])

    asyncio.run(go())

    assert asked == [], "a hold of the limit's own length is not short"
    assert [ly.message for ly in parts.drawing.layouts if ly and ly.message] == [NO_INSTRUCTION]


def test_a_silent_dictation_hold_of_a_second_or_longer_ends_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Red if a silent hold of the limit's own length is kept recording (``<=`` for
    ``<``): it must end ``empty``."""
    parts = build(transcriber=FakeTranscriber(text=""))
    asked = stub_the_check(monkeypatch, speech=False)

    async def go() -> None:
        await hold(parts, RAW, 1.0)
        await _until(lambda: parts.notifier.said)

    asyncio.run(go())

    assert asked == []
    assert parts.notifier.said == [EMPTY]
    assert parts.recorder.stops == 1


# --- a check that cannot answer -----------------------------------------------


@pytest.mark.parametrize("key", [REVISE, RAW], ids=["revise", "raw"])
def test_a_check_that_raises_ends_the_press_as_a_hold_and_says_so(
    monkeypatch: pytest.MonkeyPatch, caplog, key: str  # noqa: ANN001
) -> None:
    """Red if the failure is swallowed (no log line), ends the press as a tap
    (the recording keeps running with a broken check), or loses the recording."""
    parts = build(transcriber=FakeTranscriber(text=""))
    stub_the_check(monkeypatch, speech=True, fail=RuntimeError("the vad model will not load"))

    async def go() -> None:
        with caplog.at_level(logging.INFO):
            await hold(parts, key, 0.5)
            await _until(lambda: parts.recorder.stops == 1)
            await _settle()

    asyncio.run(go())

    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert "silence check" in errors[0].getMessage()
    assert "the vad model will not load" in errors[0].getMessage()
    assert parts.recorder.stops == 1
    assert parts.listener.gestures[key].active is False


def test_a_recorder_that_cannot_hand_over_its_audio_ends_the_press_as_a_hold(
    monkeypatch: pytest.MonkeyPatch, caplog  # noqa: ANN001
) -> None:
    """Red if a recorder without the method (or one that raises) leaves the press
    as a tap, or the failure unlogged."""
    parts = build(transcriber=FakeTranscriber(text=""))
    stub_the_check(monkeypatch, speech=False)
    parts.recorder = SimpleNamespace(
        starts=0, stops=0, microphone_lost_after_s=None,
        start=lambda: None, stop=lambda: np.zeros(16000, dtype=np.float32),
        close=lambda: None,
    )
    parts.dictation._recorder = parts.recorder  # noqa: SLF001

    async def go() -> None:
        with caplog.at_level(logging.INFO):
            await hold(parts, RAW, 0.5)
            await _until(lambda: parts.notifier.said)

    asyncio.run(go())

    assert [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert parts.listener.gestures[RAW].active is False


def test_no_audio_yet_ends_the_press_as_today_without_asking_the_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red if a hold released before any audio exists is read as silent: the
    check is not asked about nothing, and the press ends as it does today."""
    parts = build(transcriber=FakeTranscriber(text=""))
    asked = stub_the_check(monkeypatch, speech=False)
    parts.recorder.audio_so_far = lambda: None

    async def go() -> None:
        await hold(parts, RAW, 0.5)
        await _until(lambda: parts.notifier.said)

    asyncio.run(go())

    assert asked == []
    assert parts.recorder.stops == 1


def test_a_press_while_the_check_runs_is_the_taps_second_press(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red if the gesture is put back only after the check has answered: the
    machine said ``STOP_HOLD`` and is idle for exactly that long, so a press that
    arrives meanwhile is read as a *new start* behind a recording that is still
    running, instead of the tap that ends it.  The check is held open on a
    thread while the key is pressed again."""
    parts = build()
    entered, let_go = threading.Event(), threading.Event()

    def check(audio):  # noqa: ANN001, ANN202
        entered.set()
        assert let_go.wait(5), "the test never let the check answer"
        return False

    monkeypatch.setattr(daemon, "audio_has_speech", check, raising=False)
    handed: list[str] = []

    async def process(heard, mode, **kwargs):  # noqa: ANN001, ANN202
        handed.append(mode)
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", process)
    seen: list["str | None"] = []

    async def go() -> None:
        await press(parts, RAW, 1.0)
        releasing = asyncio.create_task(release(parts, RAW, 1.5))
        await _until(entered.is_set)
        gesture = parts.listener.gestures[RAW]
        action = gesture.pressed(1.6)
        seen.append(action)
        await parts.deliver(RAW, action)
        let_go.set()
        await releasing
        await _until(lambda: handed)
        await _settle()

    asyncio.run(go())

    assert seen == [Gesture.STOP_TOGGLE]
    assert handed == [pipeline.MODE_RAW], "ended once, by the second press"
    assert (parts.recorder.starts, parts.recorder.stops) == (1, 1)
    assert parts.listener.gestures[RAW].active is False


# --- the restored state is the tap's state -------------------------------------


async def _a_tap_then(parts, key: str) -> dict:  # noqa: ANN001
    """The reference: the revision key tapped (started and let go at once), then *key*."""
    await hold(parts, REVISE, 0.05)
    await _then(parts, key)
    return {}


async def _then(parts, key: str) -> None:  # noqa: ANN001
    """Press *key* five seconds on, as the next thing the user does."""
    if key == SHORTCUT_ID_MARK:
        await parts.dictation.on_gesture(SHORTCUT_ID_MARK, shortcuts.PRESS)
    else:
        await press(parts, key, 6.0)
        await release(parts, key, 6.05)
    await _settle()
    await _settle()


@pytest.mark.parametrize("pasting", [False, True], ids=["pasting-off", "pasting-on"])
@pytest.mark.parametrize(
    "key", [CLEANED, RAW, TRANSLATE, REVISE, SHORTCUT_ID_MARK],
    ids=["cleaned", "raw", "translate", "revise", "mark"],
)
def test_each_key_pressed_in_the_restored_listening_state_acts_as_after_a_tap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog, key: str, pasting: bool  # noqa: ANN001
) -> None:
    """Red if a short silent hold leaves any state a real tap does not: each
    key pressed next (the three dictation keys, the revision key, the mark key),
    with ``paste_into_focused_window`` on and off, shows the user what it shows
    after a tap.  The expected observation is the tap's own, measured in the
    same run."""
    monkeypatch.setattr(
        pipeline, "process", _fake_process
    )
    seen = {}
    for how in ("tap", "short-silent-hold"):
        folder = tmp_path / how
        folder.mkdir()
        monkeypatch.setattr("tersio.emplog.log_path", lambda f=folder: f / "empirics.jsonl")
        stub_the_check(monkeypatch, speech=False)
        parts = build()
        parts.cfg.paste_into_focused_window = pasting
        caplog.clear()

        async def go() -> None:
            with caplog.at_level(logging.INFO):
                if how == "tap":
                    await hold(parts, REVISE, 0.05)
                else:
                    await hold(parts, REVISE, 0.5)
                await _settle()
                await _then(parts, key)

        asyncio.run(go())
        saw = what_the_user_saw(parts, folder, caplog)
        # The state folder's own name is the one thing that differs by design.
        saw["log"] = [line.replace(str(folder), "<state>") for line in saw["log"]]
        seen[how] = saw

    assert seen["short-silent-hold"] == seen["tap"]


async def _fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
    return "pasted_raw"


# --- the gesture, and the listener's half --------------------------------------


def test_undoing_a_hold_makes_the_next_press_the_tap_that_ends_it() -> None:
    """Red if :class:`HoldWasATap` leaves the machine idle (the next press would
    start a second dictation) or active but still owing a release."""
    gesture = Gesture()
    assert gesture.pressed(1.0) == Gesture.START
    generation = gesture.generation
    assert gesture.released(1.5) == Gesture.STOP_HOLD
    assert gesture.active is False

    gesture.reset(HoldWasATap(generation))

    assert gesture.active is True
    assert gesture.released(4.0) is None, (
        "the release was already spent: a second one is no hold and ends nothing"
    )
    assert gesture.pressed(5.0) == Gesture.STOP_TOGGLE
    assert gesture.released(5.05) is None


def test_the_undo_of_a_hold_does_nothing_once_a_later_start_has_been_reported() -> None:
    """The generation guard (#206, #209): red if the undo reaches past the start
    it is about.  The later start ran and ended as a hold of its own; a stale undo
    of the first hold must not bring it back, or the next press is read as the
    tap that ends a dictation nobody is running."""
    gesture = Gesture()
    gesture.pressed(1.0)
    stale = gesture.generation
    assert gesture.released(1.5) == Gesture.STOP_HOLD
    assert gesture.pressed(1.6) == Gesture.START
    assert gesture.generation == stale + 1
    assert gesture.released(2.5) == Gesture.STOP_HOLD
    assert gesture.active is False

    gesture.reset(HoldWasATap(stale))

    assert gesture.active is False
    assert gesture.pressed(5.0) == Gesture.START


def test_the_listener_hands_a_holds_length_to_the_daemons_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red if the listener does not say how long the key was held: the daemon
    could not tell a 0.5 s hold from a 5 s one.  Only a hold carries a length."""
    clock = [100.0]
    monkeypatch.setattr(portal_hotkeys, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    seen: list[tuple[str, "float | None", "int | None"]] = []

    async def record(shortcut_id: str, action: str) -> None:
        seen.append((action, HOLD_SECONDS.get(), START_GENERATION.get()))

    async def drive() -> None:
        listener = HotkeyListener(FakeBus(), FakePortal(), record)
        await listener.start()
        listener._on_signal(FakeSignal("tersio-dictate"))  # noqa: SLF001
        clock[0] += 0.5
        listener._on_signal(FakeSignal("tersio-dictate", "Deactivated"))  # noqa: SLF001
        clock[0] += 3.0
        listener._on_signal(FakeSignal("tersio-dictate"))  # noqa: SLF001
        clock[0] += 0.1
        listener._on_signal(FakeSignal("tersio-dictate", "Deactivated"))  # noqa: SLF001
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(drive())

    assert seen == [
        (Gesture.START, None, 1),
        (Gesture.STOP_HOLD, 0.5, None),
        (Gesture.START, None, 2),
    ]


# --- the golden ---------------------------------------------------------------


@pytest.mark.parametrize(
    "row", GOLDEN_ROWS + (TOGGLE_ROW,), ids=[r[0] for r in GOLDEN_ROWS + (TOGGLE_ROW,)]
)
def test_a_press_that_is_not_short_and_silent_ends_exactly_as_it_did_at_the_base(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog, row: tuple  # noqa: ANN001
) -> None:
    """Red if any stage the box or the sign shows, the outcome, the record's mode
    and outcome, or an INFO log line differs from what base ``91db160`` did for
    the same press (``tests/goldens/694-hold-as-today.json``): a press under 1.0 s
    whose audio has speech, one of 1.0 s or longer that is silent, a second tap
    whatever the audio, for the revision key and a dictation key."""
    name, key, seconds, speech, heard = row
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    stub_the_check(monkeypatch, speech=speech)
    parts = build(transcriber=FakeTranscriber(text=heard))

    async def go() -> None:
        with caplog.at_level(logging.INFO):
            await run_golden_row(parts, key, seconds)

    asyncio.run(go())

    assert what_the_user_saw(parts, tmp_path, caplog) == golden[name]
