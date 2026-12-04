"""The microphone-fallback listeners stop at shutdown (GitHub issue #261).

The tray stops listening when it closes, and the fallback card's pending steps
are cancelled by the shutdown instead of being left for asyncio to complain
about ("Task was destroyed but it is pending").
"""

from __future__ import annotations

import asyncio
import threading

from tersio import daemon
from tersio.microphone_fallback import MicrophoneFallback
from tersio.tray import Pause, Tray

ABSENT = "Desk microphone"


def _report_from_a_thread(shared: MicrophoneFallback) -> None:
    worker = threading.Thread(target=shared.report, args=(ABSENT, "is not there"))
    worker.start()
    worker.join()


def test_an_unlistened_listener_is_told_nothing() -> None:
    shared = MicrophoneFallback()
    told: list[bool] = []
    shared.listen(told.append)
    shared.unlisten(told.append)
    shared.report(ABSENT, "is not there")
    assert told == []


def test_unlistening_a_listener_never_added_is_harmless() -> None:
    MicrophoneFallback().unlisten(lambda _is_new: None)


def test_a_closed_tray_schedules_nothing_for_a_report_or_a_clear() -> None:
    async def scenario() -> list[object]:
        loop = asyncio.get_running_loop()
        scheduled: list[object] = []
        real = loop.call_soon_threadsafe
        shared = MicrophoneFallback()
        tray = Tray(pause=Pause(), stop=lambda: None, microphone=shared)
        await tray.close()
        loop.call_soon_threadsafe = (  # type: ignore[method-assign]
            lambda callback, *a, **k: scheduled.append(callback) or real(callback, *a, **k)
        )
        try:
            _report_from_a_thread(shared)
            shared.clear()
        finally:
            loop.call_soon_threadsafe = real  # type: ignore[method-assign]
        await asyncio.sleep(0.01)
        return scheduled

    assert asyncio.run(scenario()) == []


class _SlowNotifier:
    async def stay(self, message: str) -> int:
        await asyncio.sleep(60)
        return 1


def test_shutdown_with_a_card_step_pending_leaves_no_pending_task() -> None:
    async def scenario() -> list[asyncio.Task]:
        shared = MicrophoneFallback()
        stop = daemon.announce_microphone_fallback(
            shared, _SlowNotifier(), asyncio.get_running_loop(), None
        )
        _report_from_a_thread(shared)
        await asyncio.sleep(0.05)  # the step is now waiting on the slow stay
        await asyncio.wait_for(stop(), timeout=2)  # a step left running is a hang
        here = asyncio.current_task()
        return [t for t in asyncio.all_tasks() if t is not here and not t.done()]

    assert asyncio.run(scenario()) == []


def test_after_the_shutdown_step_a_report_queues_no_new_card_step() -> None:
    async def scenario() -> list[str]:
        shared = MicrophoneFallback()
        shown: list[str] = []

        class Notifier:
            async def stay(self, message: str) -> int:
                shown.append(message)
                return 1

        stop = daemon.announce_microphone_fallback(
            shared, Notifier(), asyncio.get_running_loop(), None
        )
        await stop()
        _report_from_a_thread(shared)
        await asyncio.sleep(0.05)
        return shown

    assert asyncio.run(scenario()) == []


def test_a_hop_already_scheduled_when_the_shutdown_step_runs_queues_nothing() -> None:
    async def scenario() -> list[str]:
        shared = MicrophoneFallback()
        shown: list[str] = []

        class Notifier:
            async def stay(self, message: str) -> int:
                shown.append(message)
                return 1

        stop = daemon.announce_microphone_fallback(
            shared, Notifier(), asyncio.get_running_loop(), None
        )
        shared.report(ABSENT, "is not there")  # schedules its hop; the loop has not run it
        await stop()
        await asyncio.sleep(0.05)
        return shown

    assert asyncio.run(scenario()) == []
