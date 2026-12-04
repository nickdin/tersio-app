"""An unplugged microphone reached through PipeWire is noticed (GitHub issue #277).

Measured on the laptop on 2026-10-30: pulling a USB headset's cable mid-dictation
leaves the PortAudio stream reporting itself active and delivering blocks, every
one of them exact zeros, until the recording ends.  #245's check asks only
whether the stream is alive, so its note never appeared.  These drive the real
recorder through the suite's fake sound card with the stream left active.
"""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from tersio import audio
from tersio.audio import Recorder
from tests.test_audio import (
    PRIMING_BLOCK,
    FakeSoundDevice,
    _installed,
    fake_sd,  # noqa: F401
)
from tests.test_lost_release import _never_the_real_log  # noqa: F401
from tests.test_mic_dropout_fixes import (
    CLEANED_KEY,
    _CapturingPresenter,
    _dictation_with,
)

#: Speech at the fake card's 16 kHz: half a second of a level a voice reaches.
SPEECH = [0.1, -0.2, 0.15, -0.05] * 4_000


def test_speech_then_a_second_of_exact_zeros_is_a_lost_microphone(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    stream.deliver(SPEECH)
    stream.deliver([0.0] * 16_000)  # unplugged: the stream stays active

    kept = rec.stop()

    # The priming sample and the speech: 16 001 samples, at 16 kHz.
    assert rec.microphone_lost_after_s == pytest.approx(16_001 / 16_000)
    assert kept is not None
    np.testing.assert_array_equal(
        kept, np.array(PRIMING_BLOCK + SPEECH, dtype=np.float32)
    )


def test_a_quiet_room_through_a_live_microphone_is_not_a_lost_one(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    """Two seconds of the measured noise floor: low, but never exactly zero."""
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    stream.deliver(SPEECH)
    floor = [0.002, -0.001, 0.0015, -0.002] * 8_000
    stream.deliver(floor)

    kept = rec.stop()

    assert rec.microphone_lost_after_s is None
    assert kept is not None
    assert len(kept) == len(PRIMING_BLOCK) + len(SPEECH) + len(floor)


def test_exact_zeros_shorter_than_the_threshold_at_the_end_are_kept(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    stream.deliver(SPEECH)
    stream.deliver([0.0] * 15_999)  # one sample short of a second

    kept = rec.stop()

    assert rec.microphone_lost_after_s is None
    assert kept is not None
    assert len(kept) == len(PRIMING_BLOCK) + len(SPEECH) + 15_999


def test_a_run_of_zeros_with_audio_after_it_is_left_whole(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    """Not measured, so never cut: cutting there could throw speech away."""
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    stream.deliver(SPEECH)
    stream.deliver([0.0] * 32_000)
    stream.deliver(SPEECH)

    kept = rec.stop()

    assert rec.microphone_lost_after_s is None
    assert kept is not None
    assert len(kept) == len(PRIMING_BLOCK) + 2 * len(SPEECH) + 32_000


def test_on_a_48_khz_card_the_run_is_counted_in_the_cards_own_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """16 000 zeros are a third of a second at 48 kHz, not a lost microphone;
    48 000 are one, and the seconds kept are still the handed-over seconds."""
    module = FakeSoundDevice(refuse_rates=(audio.SAMPLE_RATE,))
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)
    rec = Recorder()

    rec.start()
    stream = _installed(module)
    assert stream.samplerate == 48_000
    stream.deliver([0.1] * (48_000 - len(PRIMING_BLOCK)))
    stream.deliver([0.0] * 16_000)
    rec.stop()
    assert rec.microphone_lost_after_s is None

    rec.start()
    stream = _installed(module)
    stream.deliver([0.1] * (48_000 - len(PRIMING_BLOCK)))
    stream.deliver([0.0] * 48_000)
    kept = rec.stop()
    assert rec.microphone_lost_after_s == pytest.approx(1.0)
    assert kept is not None
    assert len(kept) == pytest.approx(16_000, abs=2)


def test_a_recording_of_nothing_but_exact_zeros_hands_back_nothing(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    """Silence from the first sample: there is nothing to keep, and Whisper is
    not handed seconds of it to invent words into."""
    rec = Recorder()
    rec.start()
    _installed(fake_sd).deliver([0.0] * 20_000)

    assert rec.stop() is None
    # Ticket #398 (Nicklas's yes, 2026-12-01): this used to be ``None``, which
    # let the fact that the microphone sent no sound at all vanish.  It is now
    # 0.0 seconds kept, which only this case produces, so the daemon and the
    # pipeline can tell it from a recording that was merely quiet.  The
    # returned audio is still ``None``, as above.
    assert rec.microphone_lost_after_s == 0.0


def test_an_unplug_through_pipewire_reaches_what_the_presenter_is_shown(
    fake_sd: FakeSoundDevice,  # noqa: F811
    _never_the_real_log: None,  # noqa: F811
) -> None:
    """Speech, then exact zeros with the stream still active, reaches the box
    as the seconds kept before the zeros — the note #245 puts there."""
    presenter = _CapturingPresenter()
    obj = _dictation_with(Recorder(), presenter)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        stream = _installed(fake_sd)
        stream.deliver([0.3] * 16_000)
        stream.deliver([0.0] * 24_000)  # the stream stays active throughout
        await obj.on_gesture(CLEANED_KEY, "stop")

    asyncio.run(drive())

    shown = presenter.dictations[0]
    assert shown.text
    assert shown.microphone_lost_after_s == pytest.approx(1.0, abs=0.01)
