"""The daemon's own shutdown stops the microphone-fallback card's steps.

GitHub issue #273, a finding against #261: the criterion "shutdown with a card
step pending leaves no *Task was destroyed but it is pending*" was proven by
calling the returned ``stop()`` by hand, so dropping its wiring from ``_serve``
kept every test green.  This drives ``daemon.run()`` itself.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from cleanupsources import always
from desktops import PARTS
from test_no_cleanup_key import FakeNotifier, _start_up_with_no_key
from tersio import daemon
from tersio.desktop.portal import PortalError

ABSENT = "Desk microphone"


def test_the_daemons_shutdown_cancels_a_card_step_waiting_on_a_slow_stay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notifier: FakeNotifier = _start_up_with_no_key(monkeypatch)
    # ``asyncio.run`` cancels whatever is left when it ends, which would hide a
    # missing stop; so what is read is the state at the moment the bus is let
    # go, which is after every shutdown step and before that clean-up.
    seen: dict[str, object] = {"stay_cancelled": False, "stay_started": False}
    never = asyncio.Event()

    async def slow_stay(_message: str) -> None:
        seen["stay_started"] = True
        try:
            await never.wait()
        except asyncio.CancelledError:
            seen["stay_cancelled"] = True
            raise

    notifier.stay = slow_stay  # type: ignore[method-assign]

    class Bus:
        def disconnect(self) -> None:
            seen["cancelled_at_release"] = seen["stay_cancelled"]

    async def fake_session_bus() -> Bus:
        return Bus()

    class ReportingRecorder:
        def __init__(self, **kwargs: object) -> None:
            worker = threading.Thread(
                target=kwargs["fallback"].report, args=(ABSENT, "is not there")  # type: ignore[attr-defined]
            )
            worker.start()
            worker.join()

        def __getattr__(self, name: str):  # noqa: ANN204
            return lambda *a, **k: None

    class WaitingListener:
        def __init__(self, *_a: object, **_k: object) -> None:
            pass

        async def start(self) -> None:
            await asyncio.sleep(0.1)  # let the card step reach the slow stay
            raise PortalError("no shortcuts here")

    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "Recorder", ReportingRecorder)
    monkeypatch.setattr(daemon, "session_bus", fake_session_bus)
    monkeypatch.setattr(PARTS, "listener", WaitingListener)

    asyncio.run(daemon.run())

    assert seen["stay_started"], "the fixture never got a card step waiting"
    assert seen["cancelled_at_release"] is True
