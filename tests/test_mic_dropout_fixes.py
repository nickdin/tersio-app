"""Fixes to the dropout note's evidence and its road (GitHub issues #268, #271).

#245 put a note in the box when the microphone disappeared mid-dictation.  Its
tests could not fail: the seconds were checked with the implementation's own
formula on a card running at the output rate, "nothing dropped" was a truthy
text, and the daemon's test used a fake with a constant.  These drive the real
recorder through a fake card.
"""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from cleanupsources import FakeCleanupSource
from tersio import audio, daemon
from tersio.audio import Recorder
from tersio.config import Config
from tersio.present import Delivered, FinishedDictation
from tersio.shortcuts import default_shortcuts
from tests.test_audio import (
    DEVICES,
    PRIMING_BLOCK,
    FakeSoundDevice,
    _installed,
    fake_sd,  # noqa: F401
)
from tests.test_lost_release import (
    FakeNotifier,
    _never_the_real_log,  # noqa: F401
)
from tests.test_pipeline import FakeCleaner, FakeDelivery, FakeTranscriber

CLEANED_KEY = default_shortcuts()[0].id


def test_the_seconds_kept_are_counted_at_the_cards_own_rate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A card refusing 16 kHz and running at 48 kHz: 48 000 samples are one second."""
    module = FakeSoundDevice(devices=DEVICES, refuse_rates=(audio.SAMPLE_RATE,))
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)
    rec = Recorder()
    rec.start()
    stream = _installed(module)
    assert stream.samplerate == 48_000  # the fixture really is the 48 kHz card
    stream.deliver([0.1] * (48_000 - len(PRIMING_BLOCK)))  # priming block makes up the rest
    stream.active = False  # unplugged

    rec.stop()

    assert rec.microphone_lost_after_s == pytest.approx(1.0)


def test_a_dropout_keeps_every_block_delivered_before_it(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    blocks = [[0.1, 0.2], [0.3], [0.4, 0.5, 0.6]]
    for block in blocks:
        stream.deliver(block)
    stream.active = False

    kept = rec.stop()

    expected = np.array(PRIMING_BLOCK + [s for b in blocks for s in b], dtype=np.float32)
    assert kept is not None
    np.testing.assert_array_equal(kept, expected)


def test_a_second_stop_does_not_wipe_the_first_dictations_dropout(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    stream.deliver([0.1])
    stream.active = False
    rec.stop()
    first = rec.microphone_lost_after_s

    assert rec.stop() is None  # a stray second stop: nothing is recording

    assert first is not None
    assert rec.microphone_lost_after_s == first


class _CapturingPresenter:
    """Answers the whole of :class:`~tersio.present.Presenter` and keeps what it was shown."""

    def __init__(self) -> None:
        self.dictations: list[FinishedDictation] = []

    async def listening(self) -> None:
        return None

    async def transcribing(self) -> None:
        return None

    async def cleaning(self) -> None:
        return None

    async def translating(self) -> None:
        return None

    async def present(self, dictation: FinishedDictation) -> Delivered:
        self.dictations.append(dictation)
        return Delivered(pasted=True)

    async def ended(self) -> None:
        return None

    async def recorded(self, stamp: str | None) -> None:
        return None


def _dictation_with(recorder, presenter) -> daemon.Dictation:  # noqa: ANN001
    return daemon.Dictation(
        cfg=Config._defaults(),
        recorder=recorder,
        transcriber=FakeTranscriber(),
        cleanup=FakeCleanupSource(lambda _cfg: FakeCleaner()),
        presenter=presenter,
        delivery=FakeDelivery(),
        notifier=FakeNotifier(),
        focus=None,
    )


def test_a_dropout_goes_from_the_fake_card_to_what_the_presenter_is_shown(
    fake_sd: FakeSoundDevice,  # noqa: F811
    _never_the_real_log: None,  # noqa: F811
) -> None:
    presenter = _CapturingPresenter()
    obj = _dictation_with(Recorder(), presenter)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        stream = _installed(fake_sd)
        stream.deliver([0.3] * 16_000)
        stream.active = False
        await obj.on_gesture(CLEANED_KEY, "stop")

    asyncio.run(drive())

    shown = presenter.dictations[0]
    assert shown.text
    assert shown.microphone_lost_after_s == pytest.approx(1.0, abs=0.01)


class _RecorderWithoutTheMember:
    """A recorder that predates (or lost) ``microphone_lost_after_s``."""

    def start(self) -> None:
        return None

    def stop(self) -> np.ndarray:
        return np.full(16_000, 0.3, dtype=np.float32)

    def close(self) -> None:
        return None


def test_a_recorder_that_cannot_report_a_dropout_fails_loudly(
    _never_the_real_log: None,  # noqa: F811
) -> None:
    """Silence here would mean every dropout reads as "no dropout" (#271)."""
    presenter = _CapturingPresenter()
    obj = _dictation_with(_RecorderWithoutTheMember(), presenter)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        await obj.on_gesture(CLEANED_KEY, "stop")

    with pytest.raises(AttributeError):
        asyncio.run(drive())
    assert presenter.dictations == []
