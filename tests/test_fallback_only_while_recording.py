"""The microphone-fallback lines are up only while the default really records.

GitHub issues #256 and #260, both against #57's display and #251's fix.

#256: the system default can open and then never deliver a block.  The
dictation ends in ``MicrophoneNotReady``; nothing was recorded, so nothing may
say "recording from the system default".  The shared state stays as it was.

#260: the system default can refuse to open outright after an earlier dictation
reported a fallback.  The dictation fails with its own error, and the state is
cleared (Nicklas, 2026-10-03: no third state), so the tray drops its line and
the card comes down.

**Why the two differ.**  A default that *opened* and stalled says nothing new
about the chosen microphone: whatever the state held before is still the
last thing known, so it is kept (#256: "leaves ``MicrophoneFallback.missing``
as it was").  A default that *refused* means no microphone opened at all, so
the earlier "recording from the default" is now false (#260: "the failed
dictation's own error already says no microphone opened").
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from test_audio import (
    FakeSoundDevice,
    _delivers_nothing,
)
from tersio import audio, daemon
from tersio.audio import MicrophoneNotReady, Recorder, RecorderError
from tersio.microphone_fallback import MicrophoneFallback, fallback_words

ABSENT = "Desk microphone"


class _Card:
    """A notifier that remembers its cards and a closer that remembers ids."""

    def __init__(self) -> None:
        self.stayed: list[str] = []
        self.closed: list[int] = []

    async def stay(self, message: str) -> int:
        self.stayed.append(message)
        return 100 + len(self.stayed)

    async def close(self, card_id: int) -> None:
        self.closed.append(card_id)


class _SwitchableSoundDevice(FakeSoundDevice):
    """A sound card whose system default can be made to refuse between dictations."""

    refuse_default = False

    def InputStream(self, samplerate, channels, dtype, device, callback):  # noqa: N802, ANN001, ANN201
        if device is None and self.refuse_default:
            raise ValueError("no default input [PaErrorCode -9996]")
        return super().InputStream(samplerate, channels, dtype, device, callback)


@pytest.fixture
def card_sd(monkeypatch: pytest.MonkeyPatch) -> _SwitchableSoundDevice:
    module = _SwitchableSoundDevice()
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)
    return module


def _recorder(shared: MicrophoneFallback) -> Recorder:
    return Recorder(device_name=ABSENT, fallback=shared, ready_timeout=0.05)


# ---------------------------------------------------------------------------
# #256 — opened, never ready
# ---------------------------------------------------------------------------

def test_a_default_that_opens_but_never_delivers_reports_no_fallback(
    card_sd: _SwitchableSoundDevice,
) -> None:
    card_sd.on_start = _delivers_nothing
    told: list[bool] = []
    shared = MicrophoneFallback()
    shared.listen(told.append)

    with pytest.raises(MicrophoneNotReady):
        _recorder(shared).start()

    assert shared.missing is None
    assert told == [], "nothing was recorded, so no card and no tray line"


def test_no_card_is_raised_for_a_default_that_never_delivers(
    card_sd: _SwitchableSoundDevice,
) -> None:
    card_sd.on_start = _delivers_nothing
    notifier = _Card()

    async def scenario() -> None:
        shared = MicrophoneFallback()
        daemon.announce_microphone_fallback(
            shared, notifier, asyncio.get_running_loop(), notifier.close
        )
        rec = _recorder(shared)
        await asyncio.to_thread(_expect_not_ready, rec)
        await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert notifier.stayed == []


def _expect_not_ready(rec: Recorder) -> None:
    with pytest.raises(MicrophoneNotReady):
        rec.start()


def test_a_fallback_already_showing_survives_a_default_that_never_delivers(
    card_sd: _SwitchableSoundDevice,
) -> None:
    told: list[bool] = []
    shared = MicrophoneFallback()
    shared.listen(told.append)
    rec = _recorder(shared)

    rec.start()
    rec.stop()
    assert shared.missing == ABSENT
    assert told == [True]

    card_sd.on_start = _delivers_nothing
    with pytest.raises(MicrophoneNotReady):
        rec.start()

    assert shared.missing == ABSENT, "not cleared"
    assert told == [True], "and not announced a second time"


# ---------------------------------------------------------------------------
# #260 — the default refuses after a fallback was reported
# ---------------------------------------------------------------------------

def test_a_default_that_refuses_after_a_fallback_clears_the_state(
    card_sd: _SwitchableSoundDevice,
) -> None:
    told: list[bool] = []
    shared = MicrophoneFallback()
    shared.listen(told.append)
    rec = _recorder(shared)

    rec.start()
    rec.stop()
    assert shared.missing == ABSENT

    card_sd.refuse_default = True
    with pytest.raises(RecorderError) as caught:
        rec.start()

    assert "could not open a microphone" in str(caught.value)
    assert not isinstance(caught.value, MicrophoneNotReady)
    assert shared.missing is None
    assert told == [True, False]


def test_the_card_comes_down_when_the_default_refuses_after_a_fallback(
    card_sd: _SwitchableSoundDevice,
) -> None:
    notifier = _Card()

    async def scenario() -> None:
        shared = MicrophoneFallback()
        daemon.announce_microphone_fallback(
            shared, notifier, asyncio.get_running_loop(), notifier.close
        )
        rec = _recorder(shared)

        def first() -> None:
            rec.start()
            rec.stop()

        await asyncio.to_thread(first)
        await asyncio.sleep(0.05)
        card_sd.refuse_default = True
        with pytest.raises(RecorderError):
            await asyncio.to_thread(rec.start)
        await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert notifier.stayed == [fallback_words(ABSENT)]
    assert notifier.closed == [101]


def test_a_refused_default_with_nothing_showing_tells_nobody(
    card_sd: _SwitchableSoundDevice,
) -> None:
    card_sd.refuse_default = True
    told: list[bool] = []
    shared = MicrophoneFallback()
    shared.listen(told.append)

    with pytest.raises(RecorderError):
        _recorder(shared).start()

    assert told == []
    assert shared.missing is None


# ---------------------------------------------------------------------------
# The ordering of reports across threads: unchanged contract
# ---------------------------------------------------------------------------

def test_the_report_after_readiness_is_still_made_from_the_starting_thread(
    card_sd: _SwitchableSoundDevice,
) -> None:
    """The listeners are told on the thread that called ``start``."""
    threads: list[int] = []
    shared = MicrophoneFallback()
    shared.listen(lambda _new: threads.append(threading.get_ident()))
    worker = threading.Thread(target=lambda: (_recorder(shared).start()))
    worker.start()
    worker.join()
    assert threads == [worker.ident]
