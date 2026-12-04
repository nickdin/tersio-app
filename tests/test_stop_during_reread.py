"""A stop that arrives while the profile re-read is still running (#439).

``test_a_stop_arriving_while_the_microphone_is_opening_is_not_lost`` sends its
stop once the microphone open has begun, which is after the re-read's hop to a
worker thread (``await asyncio.to_thread(self._cfg.reread_profiles)`` in
``Dictation._begin_locked``) has returned.  Taking the hop out would leave it
green.  This test holds the re-read open on a ``threading.Event`` it controls
and sends the stop while the re-read is blocked, so the race with the hop is
really run.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import pytest

from test_daemon import CLEANED_KEY, FakeRecorder, _dictation
from tersio import pipeline
from tersio.config import Config
from tersio.shortcuts import Gesture

# A hang must fail rather than stall the suite.
WAIT_SECONDS = 10


def test_a_stop_arriving_during_the_profile_reread_is_not_lost(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A double-tap whose second press lands inside the re-read still works.

    The re-read runs on a worker thread, so the event loop serves the second
    press while the first is parked on it.  That press must wait for the
    start, then end the recording it opened: one dictation, no notice.
    """
    cfg = Config.load(tmp_path / "config.json")
    assert cfg.source is not None
    reread_entered = threading.Event()
    reread_may_return = threading.Event()
    real_reread = cfg.reread_profiles

    def blocked_reread() -> None:
        reread_entered.set()
        assert reread_may_return.wait(WAIT_SECONDS), "the test never released the re-read"
        real_reread()

    monkeypatch.setattr(cfg, "reread_profiles", blocked_reread)
    recorder = FakeRecorder()
    obj, parts, _listener, calls, fake_process = _dictation(
        recorder=recorder, cfg=cfg
    )
    monkeypatch.setattr(pipeline, "process", fake_process)
    observed: dict[str, bool] = {}

    async def drive() -> None:
        loop = asyncio.get_running_loop()
        press = asyncio.create_task(obj.on_gesture(CLEANED_KEY, Gesture.START))
        # Wait, without blocking the loop, until the worker thread is inside
        # the re-read.
        await asyncio.wait_for(
            loop.run_in_executor(None, reread_entered.wait, WAIT_SECONDS),
            WAIT_SECONDS,
        )
        observed["reread_blocked"] = reread_entered.is_set() and not press.done()
        stop = asyncio.create_task(obj.on_gesture(CLEANED_KEY, Gesture.STOP_TOGGLE))
        await asyncio.sleep(0)                 # let the stop get as far as it can
        reread_may_return.set()
        await asyncio.wait_for(asyncio.gather(press, stop), WAIT_SECONDS)

    asyncio.run(drive())
    assert observed == {"reread_blocked": True}, (
        "the stop was not sent while the re-read was running"
    )
    assert len(calls) == 1, "the double-tap produced no dictation"
    assert parts["notifier"].said == []
