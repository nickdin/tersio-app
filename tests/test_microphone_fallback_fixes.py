"""Three findings against the microphone-fallback display (GitHub issue #57).

#251: the fallback is reported only once the system default has opened.
#253: the card is taken down, by its id, when the chosen microphone returns.
#255: the daemon's own start-up hands the announcer the recorder's state.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from cleanupsources import always
from desktops import PARTS
from test_audio import FakeSoundDevice, fake_sd  # noqa: F401
from test_no_cleanup_key import FakeNotifier, _start_up_with_no_key
from tersio import audio, daemon
from tersio.audio import Recorder, RecorderError
from tersio.desktop.portal import PortalError
from tersio.microphone_fallback import MicrophoneFallback, fallback_words

ABSENT = "Desk microphone"


# ---------------------------------------------------------------------------
# #251
# ---------------------------------------------------------------------------

class _NoDefaultSoundDevice(FakeSoundDevice):
    """A sound card whose system default will not open, whatever the name."""

    def InputStream(self, samplerate, channels, dtype, device, callback):  # noqa: N802, ANN001, ANN201
        if device is None:
            raise ValueError("no default input [PaErrorCode -9996]")
        return super().InputStream(samplerate, channels, dtype, device, callback)


def test_a_default_that_refuses_too_reports_no_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: _NoDefaultSoundDevice())
    told: list[bool] = []
    shared = MicrophoneFallback()
    shared.listen(told.append)
    rec = Recorder(device_name=ABSENT, fallback=shared)

    with pytest.raises(RecorderError):
        rec.start()

    assert shared.missing is None
    assert told == [], "nothing is recording, so nothing may say it is recording"


def test_a_default_that_opens_is_still_reported(fake_sd: FakeSoundDevice) -> None:
    shared = MicrophoneFallback()
    rec = Recorder(device_name=ABSENT, fallback=shared)
    rec.start()
    rec.stop()
    assert shared.missing == ABSENT


# ---------------------------------------------------------------------------
# #253
# ---------------------------------------------------------------------------

class _CardNotifier:
    def __init__(self) -> None:
        self.stayed: list[str] = []

    async def stay(self, message: str) -> int:
        self.stayed.append(message)
        return 100 + len(self.stayed)


def _report_from_a_thread(shared: MicrophoneFallback) -> None:
    worker = threading.Thread(target=shared.report, args=(ABSENT, "is not there"))
    worker.start()
    worker.join()


def test_the_card_is_taken_down_by_its_id_when_the_microphone_returns() -> None:
    async def scenario() -> tuple[list[int], list[str]]:
        shared = MicrophoneFallback()
        notifier = _CardNotifier()
        closed: list[int] = []

        async def close(card_id: int) -> None:
            closed.append(card_id)

        daemon.announce_microphone_fallback(
            shared, notifier, asyncio.get_running_loop(), close
        )
        _report_from_a_thread(shared)
        await asyncio.sleep(0.05)
        assert closed == [], "a card that still holds stays up"
        shared.clear()
        await asyncio.sleep(0.05)
        _report_from_a_thread(shared)
        await asyncio.sleep(0.05)
        shared.clear()
        await asyncio.sleep(0.05)
        return closed, notifier.stayed

    closed, cards = asyncio.run(scenario())
    assert closed == [101, 102], "each card is taken down by the id it was given"
    assert cards == [fallback_words(ABSENT)] * 2


def test_a_clear_straight_after_a_report_still_takes_the_card_down() -> None:
    async def scenario() -> list[int]:
        shared = MicrophoneFallback()
        closed: list[int] = []

        class Slow(_CardNotifier):
            async def stay(self, message: str) -> int:
                await asyncio.sleep(0.05)
                return await super().stay(message)

        async def close(card_id: int) -> None:
            closed.append(card_id)

        daemon.announce_microphone_fallback(
            shared, Slow(), asyncio.get_running_loop(), close
        )
        shared.report(ABSENT, "is not there")
        shared.clear()
        await asyncio.sleep(0.3)
        return closed

    assert asyncio.run(scenario()) == [101]


# ---------------------------------------------------------------------------
# #255
# ---------------------------------------------------------------------------

def test_the_daemon_raises_a_card_for_a_fallback_the_recorder_reports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notifier: FakeNotifier = _start_up_with_no_key(monkeypatch)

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
            await asyncio.sleep(0.1)  # let the card reach the notifier
            raise PortalError("no shortcuts here")

    # Already replaced by the helper; named here too because a guard reads each
    # file that starts the daemon as text and wants to see it.
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "Recorder", ReportingRecorder)
    monkeypatch.setattr(PARTS, "listener", WaitingListener)

    asyncio.run(daemon.run())

    assert fallback_words(ABSENT) in notifier.stayed
