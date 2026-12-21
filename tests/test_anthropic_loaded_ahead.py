"""The Anthropic library is loaded in the background once Tersio is ready.

GitHub issue #599.  Importing ``anthropic`` takes a second or more on a busy
machine, and until this ticket the first cleaned or translated dictation after
every start waited for it.  The running program now imports it on a thread of
its own, when the configured cleanup provider is Anthropic.

Every test here takes :func:`tersio.daemon.run` to ready with the whole desktop
faked and :func:`tersio.cleanup._import_anthropic` replaced, so nothing imports
the SDK, reads a key or reaches a network.
"""

from __future__ import annotations

import asyncio
import logging
import threading

import numpy as np
import pytest

from cleanupsources import always
from desktops import NoProfileWindow, PARTS, fake_detect
from lostrelease import FakeLostReleaseWatch
from tersio import audiostore, cleanup, daemon, emplog
from tersio.config import Config
from tersio.present import Delivered, FinishedDictation
from tersio.shortcuts import Gesture, default_shortcuts
from tersio.transcribe import Transcription

#: A bound on every wait, never a measurement: spending it means a failure.
STEP_TIMEOUT_S = 5.0

RAW_KEY = default_shortcuts()[1].id


@pytest.fixture(autouse=True)
def _never_the_real_log(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    """Keep the start-up prune and the dictation off ``~/.local/state/tersio/``."""
    monkeypatch.setattr(emplog, "log_path", lambda: tmp_path / "empirics.jsonl")
    assert audiostore.audio_dir() == tmp_path / "audio"


class _Bus:
    def disconnect(self) -> None:
        return None

    async def request_name(self, name, flags=0):  # noqa: ANN001, ANN201
        from dbus_fast import RequestNameReply

        return RequestNameReply.PRIMARY_OWNER


class _Transcriber:
    first_pass_model = "fake/detecting"
    allowed_languages: list[str] = []

    def transcribe(self, audio):  # noqa: ANN001, ANN201
        return Transcription(
            text="what was said", model="fake/detecting", language="en"
        )


class _Presenter:
    def __init__(self) -> None:
        self.presented: list[FinishedDictation] = []

    def standing_box_to_put_away(self):  # noqa: ANN201
        """The box surface a dictation press asks with pasting off: none stands
        here (GitHub issues #723, #725)."""
        return None

    async def listening(self) -> None:
        return None

    async def transcribing(self) -> None:
        return None

    async def cleaning(self) -> None:
        return None

    async def translating(self) -> None:
        return None

    async def present(self, dictation: FinishedDictation) -> Delivered:
        self.presented.append(dictation)
        return Delivered(pasted=True)

    async def ended(self) -> None:
        return None

    async def recorded(self, stamp: str | None) -> None:
        return None


class _Recorder:
    microphone_lost_after_s = None

    def start(self) -> None:
        return None

    def stop(self):  # noqa: ANN201
        return np.zeros(16000, dtype=np.float32)

    def close(self) -> None:
        return None


class _Focus:
    async def start(self) -> bool:
        return False

    async def close(self) -> None:
        return None

    async def current(self):  # noqa: ANN202
        return None

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


class _Notifier:
    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        return None

    async def stay(self, message: str) -> None:
        return None


class _Delivery:
    async def start(self) -> None:
        return None


class _Listener:
    def __init__(self, *_args: object, **_kwargs: object) -> None:
        return None

    async def start(self) -> None:
        return None

    def reset(self, shortcut_id: str) -> None:
        return None


class _NoOverlay:
    @staticmethod
    def wrap(presenter, **_):  # noqa: ANN001, ANN205
        return presenter


class _NoBox:
    def __init__(self, presenter: _Presenter) -> None:
        self._presenter = presenter

    def build(self, **_):  # noqa: ANN003, ANN202
        return self._presenter


class _Started:
    def __init__(self) -> None:
        self.presenter = _Presenter()
        self.dictations: list[daemon.Dictation] = []


def _fake_the_whole_desktop(
    monkeypatch: pytest.MonkeyPatch, *, provider: str = "anthropic"
) -> _Started:
    started = _Started()
    real_dictation = daemon.Dictation

    def noted_dictation(**kwargs):  # noqa: ANN003, ANN202
        made = real_dictation(**kwargs)
        started.dictations.append(made)
        return made

    async def fake_session_bus():  # noqa: ANN202
        return _Bus()

    def load(cls, *_a):  # noqa: ANN001, ANN202
        cfg = Config._defaults()
        cfg.cleanup_provider = provider
        return cfg

    monkeypatch.setattr(daemon.Config, "load", classmethod(load))
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", lambda **_: _Transcriber())
    monkeypatch.setattr(daemon, "Recorder", lambda **_: _Recorder())
    monkeypatch.setattr(daemon, "Dictation", noted_dictation)
    monkeypatch.setattr(daemon, "session_bus", fake_session_bus)
    monkeypatch.setattr(daemon, "detect", fake_detect)
    monkeypatch.setattr(daemon, "LostReleaseWatch", FakeLostReleaseWatch)
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: _Notifier())
    monkeypatch.setattr(daemon, "PastingPresenter", lambda **_: started.presenter)
    monkeypatch.setattr(daemon, "overlay", _NoOverlay())
    monkeypatch.setattr(daemon, "box", _NoBox(started.presenter))
    monkeypatch.setattr(daemon.profile_window, "build", lambda **_: NoProfileWindow())
    monkeypatch.setattr(PARTS, "portal", lambda _bus: object())
    monkeypatch.setattr(PARTS, "delivery", lambda _bus, _portal: _Delivery())
    monkeypatch.setattr(PARTS, "focus", lambda _bus: _Focus())
    monkeypatch.setattr(PARTS, "listener", _Listener)
    return started


async def _wait_until(predicate, what: str) -> None:  # noqa: ANN001
    deadline = asyncio.get_running_loop().time() + STEP_TIMEOUT_S
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"{what} never happened")
        await asyncio.sleep(0.001)


def _ready(caplog: pytest.LogCaptureFixture) -> bool:
    return any(r.getMessage().startswith("ready.") for r in caplog.records)


async def _stop(run: "asyncio.Task[int]") -> None:
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run


def test_the_library_is_imported_off_the_loop_with_no_dictation(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Breaks this forbids: no background step at all, or one run on the loop."""
    started = _fake_the_whole_desktop(monkeypatch)
    imports: list[threading.Thread] = []
    monkeypatch.setattr(
        cleanup,
        "_import_anthropic",
        lambda: imports.append(threading.current_thread()),
    )

    async def drive() -> None:
        loop_thread = threading.current_thread()
        run = asyncio.create_task(daemon.run())
        await _wait_until(lambda: imports, "the import of the anthropic library")
        assert imports[0] is not loop_thread
        await _stop(run)

    with caplog.at_level(logging.INFO):
        asyncio.run(drive())

    assert len(imports) == 1
    assert started.presenter.presented == []


def test_a_missing_library_is_logged_and_raw_dictation_still_delivers(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Break this forbids: the ``ImportError`` let out of the step.

    An exception escaping a thread does not stop the run, so it is the thread's
    exception hook that sees it.
    """
    started = _fake_the_whole_desktop(monkeypatch)
    escaped: list[object] = []
    monkeypatch.setattr(threading, "excepthook", escaped.append)
    tried = threading.Event()

    def missing() -> None:
        tried.set()
        raise ImportError("No module named 'anthropic'")

    monkeypatch.setattr(cleanup, "_import_anthropic", missing)

    def said() -> list[str]:
        return [
            r.getMessage()
            for r in caplog.records
            if "No module named 'anthropic'" in r.getMessage()
        ]

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: _ready(caplog) and tried.is_set() and (said() or escaped),
            "ready and the failed import",
        )
        dictation = started.dictations[0]
        await dictation.on_gesture(RAW_KEY, Gesture.START)
        await dictation.on_gesture(RAW_KEY, Gesture.STOP_HOLD)
        await _wait_until(lambda: started.presenter.presented, "the delivery")
        await _stop(run)

    with caplog.at_level(logging.INFO):
        asyncio.run(drive())

    assert escaped == []
    assert len(said()) == 1, said()
    assert [d.text for d in started.presenter.presented] == ["what was said"]


def test_a_slow_import_holds_up_neither_ready_nor_quit(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Breaks this forbids: the import awaited before ready, or handed to the
    loop's default executor, which ``asyncio.run`` waits for at shutdown."""
    _fake_the_whole_desktop(monkeypatch)
    entered = threading.Event()
    let_go = threading.Event()
    gave_up: list[bool] = []
    importing: list[threading.Thread] = []

    def slow() -> None:
        importing.append(threading.current_thread())
        entered.set()
        if not let_go.wait(STEP_TIMEOUT_S):
            gave_up.append(True)

    monkeypatch.setattr(cleanup, "_import_anthropic", slow)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: _ready(caplog) and entered.is_set(), "ready during the import"
        )
        assert gave_up == [], "ready was only reached once the import ended"
        await _stop(run)

    try:
        with caplog.at_level(logging.INFO):
            asyncio.run(drive())
        assert gave_up == [], "the shutdown waited for the import"
        assert importing[0].is_alive()
    finally:
        let_go.set()
        for thread in importing:
            if thread is not threading.current_thread():
                thread.join(STEP_TIMEOUT_S)


@pytest.mark.parametrize("provider", ["openrouter", "own-server"])
def test_the_other_providers_never_load_it_at_start_up(
    provider: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Guard.  Break this forbids: importing whatever the provider is."""
    _fake_the_whole_desktop(monkeypatch, provider=provider)
    imports: list[str] = []
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: imports.append("x"))
    before = set(threading.enumerate())

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(lambda: _ready(caplog), "ready")
        # Anything start-up set going gets to finish before the count is read.
        for thread in set(threading.enumerate()) - before:
            if thread.daemon:
                thread.join(STEP_TIMEOUT_S)
        await _stop(run)

    with caplog.at_level(logging.INFO):
        asyncio.run(drive())

    assert imports == []
