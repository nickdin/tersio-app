"""Three races around a short hold's silence check (GitHub issues #732, #733, #735).

#694 made a hold of a dictating key under ``SILENT_HOLD_LIMIT_S`` wait for a
silence check before it is ended or taken back.  Each test below puts a press
into a moment that wait opened (or, for the revision key, into the moment before
the recording exists), with the real daemon and the real gesture machines of
``tests/hold_scenarios.py``; only the silence check, the daemon's one seam
``tersio.daemon.audio_has_speech``, is stubbed.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from hold_scenarios import RAW, REVISE, build, press, release, stub_the_check
from test_cap_ends_dictation import _settle, _until
from tersio import daemon, pipeline
from tersio.shortcuts import HOLD_SECONDS, START_GENERATION, Gesture, HoldWasATap

LOST_TRACK = "Tersio has lost track of that hotkey — restart Tersio"


def _count_pipeline(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    handed: list[str] = []

    async def process(heard, mode, **kwargs):  # noqa: ANN001, ANN202
        handed.append(mode)
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", process)
    return handed


def test_a_late_stop_after_a_check_with_speech_leaves_a_newer_recording_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#732.  Red if the stop that follows a check answering *speech* ends
    whatever recording the key owns by then: while the check ran the key was
    pressed twice (the tap's stop, then a new start), and the late stop ended
    the new dictation a moment after it began."""
    parts = build()
    entered, let_go = threading.Event(), threading.Event()

    def check(audio):  # noqa: ANN001, ANN202
        entered.set()
        assert let_go.wait(5), "the test never let the check answer"
        return True

    monkeypatch.setattr(daemon, "audio_has_speech", check, raising=False)
    handed = _count_pipeline(monkeypatch)
    gesture = parts.listener.gestures[RAW]

    async def go() -> None:
        await press(parts, RAW, 1.0)
        releasing = asyncio.create_task(release(parts, RAW, 1.5))
        await _until(entered.is_set)
        await parts.deliver(RAW, gesture.pressed(1.6))   # the tap's stop
        gesture.released(1.65)
        await _until(lambda: handed)
        await parts.deliver(RAW, gesture.pressed(1.7))   # a new dictation
        assert parts.dictation._recording_for == RAW  # noqa: SLF001
        let_go.set()
        await releasing
        await _settle()

    asyncio.run(go())

    assert (parts.recorder.starts, parts.recorder.stops) == (2, 1)
    assert handed == [pipeline.MODE_RAW], "only the first recording was ended"
    assert parts.dictation._recording_for == RAW  # noqa: SLF001


def test_a_press_reported_before_the_holds_handler_runs_ends_the_hold_as_it_did(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#733.  Red if a hold whose undo was refused (a later start had been
    reported) is still read as a tap: the new start then reaches a key that
    still owns the old recording, and the user is told Tersio has lost track of
    the hotkey."""
    parts = build()
    stub_the_check(monkeypatch, speech=False)
    handed = _count_pipeline(monkeypatch)
    gesture = parts.listener.gestures[RAW]

    async def go() -> None:
        await press(parts, RAW, 1.0)
        action = gesture.released(1.5)
        assert action == Gesture.STOP_HOLD
        token = HOLD_SECONDS.set(0.5)
        try:
            hold_task = asyncio.create_task(parts.dictation.on_gesture(RAW, action))
        finally:
            HOLD_SECONDS.reset(token)
        start = gesture.pressed(1.52)
        assert start == Gesture.START
        start_token = START_GENERATION.set(gesture.generation)
        try:
            start_task = asyncio.create_task(parts.dictation.on_gesture(RAW, start))
        finally:
            START_GENERATION.reset(start_token)
        await hold_task
        await start_task
        await _settle()

    asyncio.run(go())

    assert LOST_TRACK not in parts.notifier.said
    assert (parts.recorder.starts, parts.recorder.stops) == (2, 1)
    assert handed == [pipeline.MODE_RAW]
    assert parts.dictation._recording_for == RAW  # noqa: SLF001


def _slow_read(parts) -> asyncio.Event:  # noqa: ANN001
    """Make the revision's marked-text read wait until the returned event is set."""
    answer = asyncio.Event()
    read = parts.revisions._read  # noqa: SLF001

    async def waiting():  # noqa: ANN202
        await answer.wait()
        return await read()

    parts.revisions._read = waiting  # noqa: SLF001
    return answer


def test_a_short_silent_hold_let_go_before_the_recording_opens_is_a_tap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#735.  Red if a short, silent hold of the revision key let go while the
    checks still run marks the revision start stopped, so no box appears and no
    recording begins: the release is remembered and judged once the recording
    opens, and a silent one leaves the box listening."""
    parts = build()
    asked = stub_the_check(monkeypatch, speech=False)
    gesture = parts.listener.gestures[REVISE]

    async def go() -> None:
        answer = _slow_read(parts)
        pressing = asyncio.ensure_future(parts.deliver(REVISE, gesture.pressed(1.0)))
        await _settle()
        await release(parts, REVISE, 1.5)
        answer.set()
        await pressing
        await _settle()

    asyncio.run(go())

    assert (parts.recorder.starts, parts.recorder.stops) == (1, 0)
    assert len(parts.drawing.shown) == 1, "the box is up, listening"
    assert len(asked) == 1, "the silence check judged the remembered release"
    assert parts.notifier.said == []


def test_a_short_hold_with_speech_let_go_before_the_recording_opens_ends_as_a_hold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#735.  Red if the remembered release is dropped when the audio so far
    has speech: the recording must then end as an ordinary hold's does, not run
    on with nobody holding the key."""
    parts = build()
    stub_the_check(monkeypatch, speech=True)
    gesture = parts.listener.gestures[REVISE]

    async def go() -> None:
        answer = _slow_read(parts)
        pressing = asyncio.ensure_future(parts.deliver(REVISE, gesture.pressed(1.0)))
        await _settle()
        await release(parts, REVISE, 1.5)
        answer.set()
        await pressing
        await _settle()

    asyncio.run(go())

    assert (parts.recorder.starts, parts.recorder.stops) == (1, 1)


# --- #733 on Hyprland: the wrapper passes the undo's answer on -----------------


class _GestureListener:
    """The portal listener's half the Hyprland wrapper calls: a real gesture per key."""

    def __init__(self) -> None:
        self.gesture = Gesture(shortcut_id=RAW)

    def reset(self, shortcut_id: str, generation: "int | None" = None) -> bool:
        return self.gesture.reset(generation)


def _hyprland_over(listener: _GestureListener):  # noqa: ANN202
    from tersio.desktop.hyprland.hotkeys import HyprlandHotkeys

    return HyprlandHotkeys(listener, [])  # type: ignore[arg-type]


def _a_hold_ended(listener: _GestureListener) -> int:
    """Press and let go after a hold; returns the start's generation."""
    gesture = listener.gesture
    assert gesture.pressed(1.0) == Gesture.START
    generation = gesture.generation
    assert gesture.released(1.5) == Gesture.STOP_HOLD
    return generation


def test_hyprland_reset_reads_false_for_an_undo_the_gesture_refuses() -> None:
    """#733.  Red if ``HyprlandHotkeys.reset`` drops the listener's answer (reads
    ``None``): a hold whose undo was refused, because a later press had been
    reported, would then be read as a tap on Hyprland."""
    listener = _GestureListener()
    generation = _a_hold_ended(listener)
    assert listener.gesture.pressed(1.52) == Gesture.START   # a later start
    assert _hyprland_over(listener).reset(RAW, HoldWasATap(generation)) is False
    assert _hyprland_over(listener).reset(RAW) is True


def test_hyprland_reset_reads_true_for_an_undo_that_applies() -> None:
    """#733.  Red if the wrapper answers anything but ``True`` for an undo the
    gesture applied, or the undo is not applied through it."""
    listener = _GestureListener()
    generation = _a_hold_ended(listener)
    assert _hyprland_over(listener).reset(RAW, HoldWasATap(generation)) is True
    assert listener.gesture.active is True, "the key is back where a tap leaves it"
