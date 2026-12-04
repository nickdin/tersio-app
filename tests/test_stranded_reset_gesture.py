"""A stranded ending never wipes the gesture state of a dictation that began after it.

GitHub issues #206, #207, #209 and #210, all against #105.

``tests/test_stranded_reset_race.py`` drives the daemon with a listener whose
``reset`` only writes a line into a log, so "keeps its gesture state" there
means "no reset was logged" and a gesture state that is really lost cannot be
seen.  Here the listener is the real ``HotkeyListener`` with a real ``Gesture``
per key, fed the portal's own ``Activated`` / ``Deactivated`` messages — the
road ``tersio/desktop/portal_hotkeys.py`` takes in production.

The road matters because ``Gesture`` changes its ``_active`` *synchronously*
when the key event arrives, while the daemon hears about it only when the task
that carries the action gets the state lock.  A stop and a fresh start for one
key can therefore both be waiting behind a stranded ending, with the gesture
machine already past both.
"""

from __future__ import annotations

import asyncio

import pytest

from test_daemon import _DeafBus, _portal_signal, _SettledPortal
from test_lost_release import (
    CLEANED_KEY,
    _dictation,
    _never_the_real_log,  # noqa: F401  (autouse fixture, reused by import)
)
from tersio import pipeline
from tersio.desktop import portal_hotkeys


async def _listener_for(obj) -> portal_hotkeys.HotkeyListener:  # noqa: ANN001
    listener = portal_hotkeys.HotkeyListener(_DeafBus(), _SettledPortal(), obj.on_gesture)
    await listener.start()
    obj.attach(listener)
    return listener


def _press(listener, member: str) -> None:  # noqa: ANN001
    listener._on_signal(_portal_signal(CLEANED_KEY, member))  # noqa: SLF001


async def _settled(listener) -> None:  # noqa: ANN001
    while listener._tasks:  # noqa: SLF001
        await asyncio.gather(*listener._tasks, return_exceptions=True)  # noqa: SLF001
        await asyncio.sleep(0)


def _gesture_active(listener) -> bool:  # noqa: ANN001
    return listener._gestures[CLEANED_KEY].active  # noqa: SLF001


async def _start_a_tap_dictation(listener) -> None:  # noqa: ANN001
    """A tap: press and release inside the hold threshold, so it stays open."""
    _press(listener, "Activated")
    _press(listener, "Deactivated")
    await _settled(listener)


async def _tap_to_stop_then_tap_to_start(listener) -> None:  # noqa: ANN001
    """The user ends the dictation and begins another, faster than the lock frees."""
    _press(listener, "Activated")   # the second tap: STOP_TOGGLE
    _press(listener, "Deactivated")
    _press(listener, "Activated")   # a fresh START
    _press(listener, "Deactivated")


async def _let_queued_tasks_reach_the_lock() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


def test_a_start_queued_behind_a_stranded_ending_keeps_its_gesture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#209, driven: the lock is busy as the ending fires, then stop and start queue."""
    obj, parts, _, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> tuple[str | None, bool, bool]:
        listener = await _listener_for(obj)
        await _start_a_tap_dictation(listener)
        async with obj._state_lock:  # noqa: SLF001
            ending = asyncio.create_task(obj.end_stranded("the screen locked"))
            await _let_queued_tasks_reach_the_lock()
            await _tap_to_stop_then_tap_to_start(listener)
            await _let_queued_tasks_reach_the_lock()
        await ending
        await _settled(listener)
        # A tap left the second dictation open; the machine must still believe in it.
        return obj._recording_for, _gesture_active(listener), True  # noqa: SLF001

    recording_for, gesture_active, _ = asyncio.run(drive())
    assert recording_for == CLEANED_KEY, "the second dictation never began"
    assert gesture_active, (
        "the daemon is recording and the gesture machine has been told it is not: "
        "the next tap reads as a fresh start and the user is told Tersio lost track"
    )
    assert parts["recorder"].starts == 2


def test_the_next_press_after_a_queued_start_ends_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#207's other half: what the user sees next is a stop, never a second start."""
    obj, parts, _, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        listener = await _listener_for(obj)
        await _start_a_tap_dictation(listener)
        async with obj._state_lock:  # noqa: SLF001
            ending = asyncio.create_task(obj.end_stranded("the screen locked"))
            await _let_queued_tasks_reach_the_lock()
            await _tap_to_stop_then_tap_to_start(listener)
            await _let_queued_tasks_reach_the_lock()
        await ending
        await _settled(listener)
        _press(listener, "Activated")   # must end dictation 2
        _press(listener, "Deactivated")
        await _settled(listener)

    asyncio.run(drive())
    assert parts["recorder"].stops == 2
    assert obj._recording_for is None  # noqa: SLF001
    assert not [m for m in parts["notifier"].said if "lost track" in m], (
        parts["notifier"].said
    )


def test_the_stranded_dictations_own_gesture_is_still_cleared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reset #105 exists for must survive: an unrelated ending clears it."""
    obj, _, _, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> tuple[bool, str | None]:
        listener = await _listener_for(obj)
        await _start_a_tap_dictation(listener)
        assert _gesture_active(listener)
        await obj.end_stranded("the screen locked")
        after_ending = _gesture_active(listener)
        _press(listener, "Activated")
        await _settled(listener)
        return after_ending, obj._recording_for  # noqa: SLF001

    active_after_ending, recording_for = asyncio.run(drive())
    assert not active_after_ending, "the ended dictation's gesture still believes in it"
    assert recording_for == CLEANED_KEY, "the next press should begin a dictation"


def test_the_timer_for_an_earlier_dictation_leaves_a_healthy_second_one_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#210: the timer's check is made against the recording it was armed for."""
    obj, parts, _, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> tuple[str | None, bool]:
        listener = await _listener_for(obj)
        await _start_a_tap_dictation(listener)
        first_started_at = obj._recording_since  # noqa: SLF001
        async with obj._state_lock:  # noqa: SLF001
            # The stop and the start are on their way before the timer's task runs.
            await _tap_to_stop_then_tap_to_start(listener)
            timer = asyncio.create_task(
                obj.end_stranded("the timer", CLEANED_KEY, first_started_at)
            )
            await _let_queued_tasks_reach_the_lock()
        await timer
        await _settled(listener)
        return obj._recording_for, _gesture_active(listener)  # noqa: SLF001

    recording_for, gesture_active = asyncio.run(drive())
    assert parts["recorder"].stops == 1, "the healthy second dictation was ended"
    assert recording_for == CLEANED_KEY
    assert gesture_active
