"""Two findings against the card-not-shown tray line (GitHub issue #246).

#272: the tray stops listening to the card-failure state when it closes, the
rule #261 wrote for the microphone state.
#274: the daemon hands the notifier and the tray the very same state object,
proven on objects, and a refused start-up card (#247's unguarded-paste card)
reaches the tray's tooltip.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from cleanupsources import always
from desktops import PARTS
from test_no_cleanup_key import FakeNotifier, FakeRecorder, _start_up_with_no_key
from tersio import daemon
from tersio.card_failure import LINE_PREFIX, CardFailure
from tersio.config import Config
from tersio.present import UNGUARDED_PASTE_WORDS
from tersio.tray import Pause, Tray


def _report_from_a_thread(shared: CardFailure) -> None:
    worker = threading.Thread(target=shared.report, args=("a lost card",))
    worker.start()
    worker.join()


# ---------------------------------------------------------------------------
# #272
# ---------------------------------------------------------------------------

def test_an_unlistened_card_failure_listener_is_told_nothing() -> None:
    shared = CardFailure()
    told: list[bool] = []
    shared.listen(told.append)
    shared.unlisten(told.append)
    shared.report("a lost card")
    assert told == []


def test_unlistening_a_card_failure_listener_never_added_is_harmless() -> None:
    CardFailure().unlisten(lambda _is_new: None)


def test_a_closed_tray_schedules_nothing_for_a_card_failure_report_or_clear() -> None:
    async def scenario() -> list[object]:
        loop = asyncio.get_running_loop()
        scheduled: list[object] = []
        real = loop.call_soon_threadsafe
        shared = CardFailure()
        tray = Tray(pause=Pause(), stop=lambda: None, card_failure=shared)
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


# ---------------------------------------------------------------------------
# #274
# ---------------------------------------------------------------------------

class _RefusingNotifier(FakeNotifier):
    """Records the refusal the way the real ``Notifier`` does for a lost card.

    ``card_failure`` is assigned by the daemon after construction; every
    ``stay`` comes back with no id, so the state is told.
    """

    card_failure: CardFailure | None = None

    async def stay(self, message: str) -> None:
        await super().stay(message)
        if self.card_failure is not None:
            self.card_failure.report(message)


class _StartingListener:
    def __init__(self, *_a: object, **_k: object) -> None:
        pass

    async def start(self) -> None:
        return None

    def __getattr__(self, name: str):  # noqa: ANN204
        return lambda *a, **k: None


def test_the_daemon_hands_the_notifier_and_the_tray_one_state_and_the_line_shows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _start_up_with_no_key(monkeypatch)
    notifier = _RefusingNotifier()
    built: list[Tray] = []
    tooltips: list[str] = []

    async def build(_bus: object, **kwargs: object) -> Tray:
        tray = Tray(
            pause=kwargs["pause"],  # type: ignore[arg-type]
            stop=kwargs["stop"],  # type: ignore[arg-type]
            card_failure=kwargs["card_failure"],  # type: ignore[arg-type]
            paste_guard=kwargs["paste_guard"],  # type: ignore[arg-type]
        )
        built.append(tray)
        tooltips.append(tray.tooltip)
        kwargs["stop"]()  # type: ignore[operator]
        return tray

    def pasting_config(cls: type, *_args: object) -> Config:  # noqa: ARG001
        cfg = Config._defaults()
        cfg.paste_into_focused_window = True
        return cfg

    monkeypatch.setattr(daemon, "Notifier", lambda _bus: notifier)
    monkeypatch.setattr(daemon.Config, "load", classmethod(pasting_config))
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(PARTS, "listener", _StartingListener)
    monkeypatch.setattr(daemon.tray, "build", build)

    asyncio.run(daemon.run())

    assert notifier.stayed == [UNGUARDED_PASTE_WORDS], "the start-up card was raised"
    assert len(built) == 1
    assert notifier.card_failure is not None
    assert built[0]._card_failure is notifier.card_failure
    assert f"{LINE_PREFIX} " in tooltips[0]


def test_the_recorder_and_the_tray_are_handed_one_microphone_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``run()`` gives ``Recorder(fallback=...)`` and ``tray.build(microphone=...)``
    the same :class:`MicrophoneFallback` object, and builds the tray once.

    Turns red when ``microphone`` is rebound to a new object between the two
    calls (``microphone = type(microphone)()`` just before ``tray.build(``):
    the recorder then reports a fallback to a state the tray never reads, so
    the tray never shows that Tersio fell back to another microphone (#518).
    """
    _start_up_with_no_key(monkeypatch)
    recorder_kwargs: dict[str, object] = {}
    tray_kwargs: list[dict[str, object]] = []

    def recorder(**kwargs: object) -> FakeRecorder:
        recorder_kwargs.update(kwargs)
        return FakeRecorder()

    async def build(_bus: object, **kwargs: object) -> Tray:
        tray_kwargs.append(kwargs)
        kwargs["stop"]()  # type: ignore[operator]
        return Tray(
            pause=kwargs["pause"],  # type: ignore[arg-type]
            stop=kwargs["stop"],  # type: ignore[arg-type]
        )

    # The helper above replaces ``daemon.Recorder`` with a lambda that throws
    # ``fallback=`` away, so it is replaced again, after it.
    monkeypatch.setattr(daemon, "Recorder", recorder)
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(PARTS, "listener", _StartingListener)
    monkeypatch.setattr(daemon.tray, "build", build)

    asyncio.run(daemon.run())

    assert len(tray_kwargs) == 1
    assert recorder_kwargs["fallback"] is tray_kwargs[0]["microphone"]
