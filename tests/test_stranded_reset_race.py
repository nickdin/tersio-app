"""A stranded ending's gesture reset never lands on a dictation started since.

GitHub issue #105.  ``Dictation.end_stranded`` used to reset the key's gesture
machine *after* ``_stop`` returned, and ``_stop`` awaits the whole pipeline —
minutes of transcription.  It decided whether to reset from
``_recording_for``, which ``_begin_locked`` sets only once the microphone is
open, so a dictation caught mid-open read as "not recording" and had its
gesture state cleared under it.  Its stop press then read as a fresh start.

Driven at the same seam as ``tests/test_lost_release.py``: a real
``Dictation`` with fake collaborators, and a listener whose ``reset`` writes
into the same ordered log the recorder and the pipeline write into.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from test_lost_release import (
    CLEANED_KEY,
    FakeRecorder,
    _dictation,
    _never_the_real_log,  # noqa: F401  (autouse fixture, reused by import)
)
from tersio import pipeline
from tersio.shortcuts import Gesture

RESET = f"reset {CLEANED_KEY}"


class _LoggingListener:
    def __init__(self, log: list[str]) -> None:
        self._log = log

    def reset(self, shortcut_id: str) -> None:
        self._log.append(f"reset {shortcut_id}")


class _GatedRecorder(FakeRecorder):
    """A recorder whose second ``start`` can be held open by the test."""

    def __init__(self, log: list[str]) -> None:
        super().__init__()
        self._log = log
        self.let_start_finish = threading.Event()
        self.let_start_finish.set()
        self.opening = threading.Event()

    def start(self) -> None:
        super().start()
        self._log.append(f"start {self.starts}")
        if self.starts == 2:
            self.opening.set()
            self.let_start_finish.wait(timeout=5)


def _stranded_with_a_slow_pipeline(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN202
    log: list[str] = []
    recorder = _GatedRecorder(log)
    obj, _, _, _, _ = _dictation(recorder=recorder)
    obj.attach(_LoggingListener(log))
    in_pipeline = asyncio.Event()
    release_pipeline = asyncio.Event()

    async def slow_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        in_pipeline.set()
        await release_pipeline.wait()
        log.append("pipeline done")
        return "delivered"

    monkeypatch.setattr(pipeline, "process", slow_process)
    return obj, recorder, log, in_pipeline, release_pipeline


def test_a_dictation_started_during_the_transcription_keeps_its_gesture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, _, log, in_pipeline, release_pipeline = _stranded_with_a_slow_pipeline(
        monkeypatch
    )

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        ending = asyncio.create_task(obj.end_stranded("the screen locked"))
        await asyncio.wait_for(in_pipeline.wait(), timeout=5)
        await obj.on_gesture(CLEANED_KEY, "start")  # the user's next dictation
        release_pipeline.set()
        await asyncio.wait_for(ending, timeout=5)

    asyncio.run(drive())
    assert RESET not in log[log.index("start 2"):]


def test_a_dictation_caught_mid_open_keeps_its_gesture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, recorder, log, in_pipeline, release_pipeline = (
        _stranded_with_a_slow_pipeline(monkeypatch)
    )
    recorder.let_start_finish.clear()

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        ending = asyncio.create_task(obj.end_stranded("the screen locked"))
        await asyncio.wait_for(in_pipeline.wait(), timeout=5)
        opening = asyncio.create_task(obj.on_gesture(CLEANED_KEY, "start"))
        await asyncio.wait_for(asyncio.to_thread(recorder.opening.wait, 5), 6)
        # The pipeline ends while the microphone is still opening.
        release_pipeline.set()
        await asyncio.wait_for(ending, timeout=5)
        recorder.let_start_finish.set()
        await asyncio.wait_for(opening, timeout=5)

    asyncio.run(drive())
    assert RESET not in log[log.index("start 2"):]


def test_the_stranded_dictations_own_gesture_is_still_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, _, log, in_pipeline, release_pipeline = _stranded_with_a_slow_pipeline(
        monkeypatch
    )

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        ending = asyncio.create_task(obj.end_stranded("the screen locked"))
        await asyncio.wait_for(in_pipeline.wait(), timeout=5)
        release_pipeline.set()
        await asyncio.wait_for(ending, timeout=5)

    asyncio.run(drive())
    assert log.count(RESET) == 1


def test_an_ordinary_stop_resets_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    obj, _, log, in_pipeline, release_pipeline = _stranded_with_a_slow_pipeline(
        monkeypatch
    )

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        stopping = asyncio.create_task(
            obj.on_gesture(CLEANED_KEY, Gesture.STOP_TOGGLE)
        )
        await asyncio.wait_for(in_pipeline.wait(), timeout=5)
        release_pipeline.set()
        await asyncio.wait_for(stopping, timeout=5)

    asyncio.run(drive())
    assert RESET not in log
