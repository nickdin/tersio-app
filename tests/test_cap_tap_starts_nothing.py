"""The press after a cap ending starts nothing (GitHub issues #243 and #258).

``Dictation.end_at_cap`` (#241) ends a dictation whose recording reached the
ten-minute cap.  A user who *tapped* to start is still talking and unaware, and
taps the key to stop.  That tap must not start a second dictation: Nicklas
decided on 2026-10-02 that it starts nothing and is swallowed once, the rule
#56 chose for a press that finds a screen-lock-stranded dictation.  The press
after it is an ordinary first press.

Driven with the real :class:`~tersio.shortcuts.Gesture`, the way
``tests/test_cap_ends_dictation.py`` drives a held key's release: a fake
gesture machine could not show what the user's late press *does*, and the
gesture machine is what decides that.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from test_cap_ends_dictation import (
    GestureListener,
    _capped_dictation,
    _fire_from_the_audio_thread,
    _settle,
    _until,
)
from test_lost_release import (
    CLEANED_KEY,
    _never_the_real_log,  # noqa: F401  (autouse fixture, reused by import)
)
from tersio.shortcuts import START_GENERATION, Gesture


def _driven(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN202
    """A capped dictation with a real gesture machine, and the way to feed it."""
    obj, parts, cap, calls = _capped_dictation(monkeypatch)
    listener = GestureListener()
    obj.attach(listener)
    gesture = listener.gestures[CLEANED_KEY]

    async def deliver(action: "str | None") -> None:
        if action is None:
            return
        token = START_GENERATION.set(gesture.generation)
        try:
            await obj.on_gesture(CLEANED_KEY, action)
        finally:
            START_GENERATION.reset(token)

    return obj, parts, cap, calls, gesture, deliver


async def _tap_then_cap(gesture, deliver, cap, calls) -> None:  # noqa: ANN001
    """Tap to start at 0.0, then let the recording reach the cap."""
    await deliver(gesture.pressed(0.0))
    await deliver(gesture.released(0.1))
    _fire_from_the_audio_thread(cap)
    await _until(lambda: calls)
    await _settle()


# ---------------------------------------------------------------------------
# A tap after the cap ended a tapped dictation
# ---------------------------------------------------------------------------

def test_the_tap_after_a_cap_ending_starts_no_second_recording(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    obj, parts, cap, calls, gesture, deliver = _driven(monkeypatch)

    async def drive() -> list["str | None"]:
        await _tap_then_cap(gesture, deliver, cap, calls)
        seen = [gesture.pressed(605.0)]
        await deliver(seen[0])
        seen.append(gesture.released(605.1))
        await deliver(seen[1])
        await _settle()
        return seen

    with caplog.at_level(logging.WARNING, logger="tersio"):
        seen = asyncio.run(drive())
    assert seen[0] != Gesture.START, "the tap meant as stop began a dictation"
    assert seen[1] is None
    recorder = parts["recorder"]
    assert (recorder.starts, recorder.stops) == (1, 1)
    # One pipeline run: the swallowed tap produced no dictation, no empty
    # recording and no card.
    assert len(calls) == 1
    presenter = parts["presenter"]
    assert presenter.states == ["listening", "transcribing"]
    assert presenter.presented == ["everything said in the first ten minutes"]
    # Only the cap's own card: the swallowed tap said nothing.
    assert len(parts["notifier"].said) == 1
    # The cap's own line is the only thing worth a warning; the swallowed tap
    # adds none.
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warned) == 1 and "limit" in warned[0].getMessage()


def test_the_press_after_the_swallowed_tap_starts_a_new_dictation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, cap, calls, gesture, deliver = _driven(monkeypatch)

    async def drive() -> list["str | None"]:
        await _tap_then_cap(gesture, deliver, cap, calls)
        await deliver(gesture.pressed(605.0))
        await deliver(gesture.released(605.1))
        await _settle()
        seen = [gesture.pressed(606.0)]
        await deliver(seen[0])
        seen.append(gesture.released(606.1))
        await deliver(seen[1])
        await _settle()
        return seen

    seen = asyncio.run(drive())
    assert seen == [Gesture.START, None]
    recorder = parts["recorder"]
    assert (recorder.starts, recorder.stops) == (2, 1), (
        "the press after the swallowed one did not start a dictation"
    )
    assert parts["presenter"].states[-1] == "listening"


# ---------------------------------------------------------------------------
# A held key, and the endings the cap rule must leave alone
# ---------------------------------------------------------------------------

def test_a_hold_started_dictation_ended_by_the_cap_ignores_the_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Holds for the old code too: the criterion is that this still holds."""
    obj, parts, cap, calls, gesture, deliver = _driven(monkeypatch)

    async def drive() -> list["str | None"]:
        await deliver(gesture.pressed(0.0))
        _fire_from_the_audio_thread(cap)
        await _until(lambda: calls)
        await _settle()
        late = gesture.released(605.0)
        await deliver(late)
        await _settle()
        # The key is clean afterwards: the next press is an ordinary first one.
        again = gesture.pressed(610.0)
        await deliver(again)
        await _settle()
        return [late, again]

    late, again = asyncio.run(drive())
    assert late in (None, Gesture.STOP_HOLD)
    assert again == Gesture.START
    recorder = parts["recorder"]
    assert (recorder.starts, recorder.stops) == (2, 1)
    assert len(calls) == 1


def test_a_lost_release_stranded_ending_still_lets_the_next_press_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#56's rule is unchanged: only the cap's ending swallows a press.

    A lost-release ending (the screen lock, the timer) clears the machine, so
    the press after it is an ordinary first press.  Holds for the old code too.
    """
    obj, parts, cap, calls, gesture, deliver = _driven(monkeypatch)

    async def drive() -> "str | None":
        await deliver(gesture.pressed(0.0))
        await deliver(gesture.released(0.1))
        await obj.end_stranded("the screen locked")
        await _settle()
        again = gesture.pressed(700.0)
        await deliver(again)
        await _settle()
        return again

    again = asyncio.run(drive())
    assert again == Gesture.START
    assert parts["recorder"].starts == 2
