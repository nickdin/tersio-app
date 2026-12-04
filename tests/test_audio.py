"""The Recorder, exercised with a fake microphone.

No PortAudio and no hardware: :func:`tersio.audio._import_sounddevice` is
replaced with a stub module, which is the reason that function exists.  What is
tested here is the part that can be wrong silently — which blocks end up in
which dictation, and what happens when the chosen microphone is not there.

The wrong-microphone class is what Dikta's device layer was built against, and
it is the one failure that produces no error at all: a stale index points at
*another live device*, so the recording succeeds and captures the wrong room.

The fake microphone here **delivers audio the moment its stream starts**, the way
a working device does, because that is what the readiness gate waits for
(``tersio/audio.py``, "The readiness gate").  That one silent priming sample is in
every recording these tests make, so anything asserting on what was captured
reads it through :func:`_spoken`.  A fake that delivers nothing is a device that
never delivers, which is a test of its own rather than the default.
"""

from __future__ import annotations

import builtins
import logging
import sys
import threading
import time

import numpy as np
import pytest

from tersio import audio, resample
from tersio.audio import (
    MicrophoneNotReady,
    Readiness,
    Recorder,
    RecorderError,
    list_input_device_names,
)

# A device list shaped like this machine's own: one microphone enumerated twice,
# one output-only device, and the two pseudo-devices that mean "system default".
#
# ``default_samplerate`` is what PortAudio reports as the rate a device would
# rather run at, and it is the rate Tersio falls back to when the one Whisper
# wants is refused (GitHub issue #6).  48 kHz here, because that is what this
# laptop's own microphone reports.
DEVICES = [
    {"index": 0, "name": "Arctis Nova Pro Wireless", "max_input_channels": 1,
     "default_samplerate": 48_000.0},
    {"index": 1, "name": "Lenovo Performance Camera", "max_input_channels": 2,
     "default_samplerate": 48_000.0},
    {"index": 2, "name": "HDMI out", "max_input_channels": 0,
     "default_samplerate": 48_000.0},
    {"index": 3, "name": "Arctis Nova Pro Wireless", "max_input_channels": 1,
     "default_samplerate": 48_000.0},
    {"index": 4, "name": "default", "max_input_channels": 128,
     "default_samplerate": 48_000.0},
]


#: What a working fake microphone delivers the instant its stream starts: one
#: silent sample.  It is what satisfies the readiness gate, and it is in every
#: recording made here, so tests that assert on the audio use :func:`_spoken`.
PRIMING_BLOCK = [0.0]


class FakeStream:
    """A microphone that delivers exactly the blocks a test pushes into it."""

    def __init__(self, callback, device, module, fail_on_start=False, samplerate=None) -> None:  # noqa: ANN001
        self.callback = callback
        self.device = device
        #: The rate this stream was opened at — what the rate fallback is read by.
        self.samplerate = samplerate
        self.active = False
        self.closed = False
        self._module = module
        self._fail_on_start = fail_on_start

    def start(self) -> None:
        if self._fail_on_start:
            raise RuntimeError("device busy")
        self.active = True
        # Read off the module at call time rather than captured at construction,
        # so a test can change what the *next* stream does once an earlier one
        # already exists — which is how the superseded-start test is written.
        self._module.on_start(self)

    def stop(self) -> None:
        self.active = False

    def close(self) -> None:
        self.closed = True

    def deliver(self, samples: list[float]) -> None:
        """Hand one block to the recorder, the way PortAudio's thread would."""
        self.deliver_block(np.array(samples, dtype=np.float32).reshape(-1, 1))

    def deliver_block(self, block: np.ndarray) -> None:
        """Hand one block over exactly as given — its shape and dtype included.

        The way to deliver audio the recorder should refuse.
        """
        self.callback(block, block.shape[0], None, None)


def _delivers_at_once(stream: FakeStream) -> None:
    """A microphone that works: audio arrives as soon as the stream starts."""
    stream.deliver(PRIMING_BLOCK)


def _delivers_nothing(stream: FakeStream) -> None:  # noqa: ARG001
    """A microphone that opens and then stays silent for ever.

    The failure the readiness gate exists for: the stream is open, the user is
    speaking, and not one sample is arriving.
    """


class FakeSoundDevice:
    """Stands in for the ``sounddevice`` module.

    *refuse_rates* is the sound card that will not run at the rate it is asked
    for — the `Invalid sample rate` failure of GitHub issue #6.  A rate in that
    set is refused at the open, exactly where PortAudio refuses it.
    """

    def __init__(  # noqa: ANN001
        self,
        devices=DEVICES,
        fail_indices=(),
        on_start=_delivers_at_once,
        refuse_rates=(),
    ) -> None:
        self._devices = devices
        self._fail_indices = set(fail_indices)
        self._refuse_rates = set(refuse_rates)
        self.streams: list[FakeStream] = []
        #: What every stream this module hands out does when it is started.
        #: Reassignable between starts.
        self.on_start = on_start

    def query_devices(self, device=None, kind=None):  # noqa: ANN001, ANN201
        """The real signature: a list, or one device's own dictionary.

        ``sounddevice.query_devices()`` answers three different questions
        depending on its arguments, and Tersio asks two of them — the whole list
        (for name resolution) and one device's details (for its preferred rate).
        """
        if device is None and kind is None:
            return list(self._devices)
        if device is None:
            # "The default input device", which here is the first that records.
            for info in self._devices:
                if int(info.get("max_input_channels", 0)) > 0:
                    return dict(info)
            raise ValueError("no input device")
        for info in self._devices:
            if info.get("index") == device:
                return dict(info)
        raise ValueError(f"no device {device!r}")

    def InputStream(self, samplerate, channels, dtype, device, callback):  # noqa: N802, ANN001, ANN201, ARG002
        if samplerate in self._refuse_rates:
            raise ValueError(f"Invalid sample rate [PaErrorCode -9997] ({samplerate})")
        stream = FakeStream(
            callback,
            device,
            self,
            fail_on_start=device in self._fail_indices,
            samplerate=samplerate,
        )
        self.streams.append(stream)
        return stream


@pytest.fixture
def fake_sd(monkeypatch: pytest.MonkeyPatch) -> FakeSoundDevice:
    module = FakeSoundDevice()
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)
    return module


def _installed(module: FakeSoundDevice) -> FakeStream:
    """The stream the recorder most recently opened."""
    return module.streams[-1]


def _spoken(audio_captured: np.ndarray | None) -> np.ndarray:
    """What the test itself delivered: the recording minus the priming block."""
    assert audio_captured is not None, "the recording captured nothing at all"
    return audio_captured[len(PRIMING_BLOCK) :]


# ---------------------------------------------------------------------------
# What ends up in the recording
# ---------------------------------------------------------------------------


def test_captured_blocks_come_back_as_one_float32_array(fake_sd: FakeSoundDevice) -> None:
    rec = Recorder()
    rec.start()
    _installed(fake_sd).deliver([0.1, 0.2])
    _installed(fake_sd).deliver([0.3])
    result = rec.stop()
    assert result.dtype == np.float32
    assert _spoken(result).shape == (3,)
    np.testing.assert_allclose(_spoken(result), [0.1, 0.2, 0.3], rtol=1e-6)


def test_blocks_arriving_after_stop_are_discarded(fake_sd: FakeSoundDevice) -> None:
    """The buffer must not carry one dictation's tail into the next one."""
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    stream.deliver([0.1])
    first = rec.stop()

    # A block still in flight when stop() ran, delivered late.
    stream.deliver([0.9])

    rec.start()
    _installed(fake_sd).deliver([0.2])
    second = rec.stop()

    np.testing.assert_allclose(_spoken(first), [0.1], rtol=1e-6)
    np.testing.assert_allclose(_spoken(second), [0.2], rtol=1e-6)


def test_stop_without_start_returns_none_and_does_not_raise(
    fake_sd: FakeSoundDevice,
) -> None:
    assert Recorder().stop() is None


def test_start_while_already_recording_is_ignored(fake_sd: FakeSoundDevice) -> None:
    """A second start must not open a second stream and orphan the first."""
    rec = Recorder()
    rec.start()
    _installed(fake_sd).deliver([0.1])
    rec.start()
    assert len(fake_sd.streams) == 1
    np.testing.assert_allclose(_spoken(rec.stop()), [0.1], rtol=1e-6)


def test_the_microphone_is_released_when_the_recording_stops(
    fake_sd: FakeSoundDevice,
) -> None:
    """No afterglow in this plan: the mic light goes out when the user stops."""
    rec = Recorder()
    rec.start()
    rec.stop()
    assert _installed(fake_sd).closed is True


def test_a_microphone_that_dies_mid_recording_still_yields_its_audio(
    fake_sd: FakeSoundDevice, caplog: pytest.LogCaptureFixture
) -> None:
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    stream.deliver([0.1, 0.2])
    stream.active = False  # unplugged mid-sentence

    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        result = rec.stop()

    np.testing.assert_allclose(_spoken(result), [0.1, 0.2], rtol=1e-6)
    assert "disappeared while recording" in caplog.text


def test_a_recording_stops_growing_at_the_cap(
    fake_sd: FakeSoundDevice, caplog: pytest.LogCaptureFixture
) -> None:
    """Tap mode leaves the microphone running until the key is tapped again.

    A dictation started and then forgotten would otherwise buffer 64 kB a second
    for as long as the program lives.
    """
    rec = Recorder(max_seconds=6 / 16_000)  # six samples: the priming one, then five
    rec.start()
    stream = _installed(fake_sd)
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        stream.deliver([0.1, 0.2, 0.3])
        stream.deliver([0.4, 0.5, 0.6])  # crosses the cap, so it is the last one kept
        stream.deliver([0.7, 0.8, 0.9])  # dropped
        stream.deliver([1.0])            # dropped
        result = rec.stop()

    assert len(_spoken(result)) == 6
    assert "no longer capturing" in caplog.text
    assert "was cut off" in caplog.text


def test_the_cap_is_announced_once_not_once_per_block(
    fake_sd: FakeSoundDevice, caplog: pytest.LogCaptureFixture
) -> None:
    """At 16 kHz a per-block warning would be tens of lines a second."""
    rec = Recorder(max_seconds=2 / 16_000)  # the priming sample, then one more
    rec.start()
    stream = _installed(fake_sd)
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        for _ in range(10):
            stream.deliver([0.1])
        rec.stop()
    assert caplog.text.count("no longer capturing") == 1


def test_the_cap_resets_between_recordings(fake_sd: FakeSoundDevice) -> None:
    """A capped dictation must not leave the next one unable to record at all."""
    rec = Recorder(max_seconds=3 / 16_000)
    rec.start()
    _installed(fake_sd).deliver([0.1, 0.2, 0.3])
    rec.stop()

    rec.start()
    _installed(fake_sd).deliver([0.4, 0.5])
    np.testing.assert_allclose(_spoken(rec.stop()), [0.4, 0.5], rtol=1e-6)


def test_an_ordinary_dictation_is_nowhere_near_the_cap(
    fake_sd: FakeSoundDevice, caplog: pytest.LogCaptureFixture
) -> None:
    """The default is ten minutes: it must be invisible to real use."""
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        for _ in range(60):  # 60 blocks of a second each
            # A quiet room, not exact zeros: a second of those is an unplugged
            # microphone (GitHub issue #277), and this test is about the cap.
            stream.deliver([0.002] * 16_000)
        result = rec.stop()
    assert len(_spoken(result)) == 60 * 16_000
    assert caplog.text == ""


def test_close_is_idempotent_and_releases_the_stream(fake_sd: FakeSoundDevice) -> None:
    rec = Recorder()
    rec.start()
    rec.close()
    rec.close()
    assert _installed(fake_sd).closed is True


# ---------------------------------------------------------------------------
# The readiness gate: start() waits for audio, and every ending is named
# ---------------------------------------------------------------------------
#
# Four endings, one of which happens every time: ready, cancelled,
# format-invalidated, timed out.  All four are driven here.


def test_a_normal_start_passes_the_gate_at_once_and_reports_the_delay(
    fake_sd: FakeSoundDevice, caplog: pytest.LogCaptureFixture
) -> None:
    """The gate must be invisible on a working microphone.

    Run against the real :data:`tersio.audio.READY_TIMEOUT_S`, not a shortened
    one, so a gate that waited when it should not would show up here as a test
    that suddenly takes a second and a half.
    """
    rec = Recorder()
    with caplog.at_level(logging.INFO, logger="tersio.audio"):
        began = time.monotonic()
        rec.start()
        elapsed = time.monotonic() - began

    assert elapsed < 0.2
    # The number the delay is judged by, in the log where a hand-drive can read it.
    assert "the microphone was live" in caplog.text

    _installed(fake_sd).deliver([0.1])
    np.testing.assert_allclose(_spoken(rec.stop()), [0.1], rtol=1e-6)


def test_a_microphone_that_never_delivers_fails_within_the_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The failure this whole gate exists for.

    Before it, a stream that opened and stayed silent cost the user a whole
    spoken sentence and reported nothing until the transcription came back
    empty.  Now the wait is bounded, and it is the start that fails, by name.
    """
    module = FakeSoundDevice(on_start=_delivers_nothing)
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)

    rec = Recorder(ready_timeout=0.05)
    with pytest.raises(MicrophoneNotReady) as caught:
        rec.start()

    assert caught.value.outcome is Readiness.TIMED_OUT
    # Every caller already handles a microphone that would not open; this has to
    # reach the same place rather than sailing past as an unknown exception.
    assert isinstance(caught.value, RecorderError)
    # What the user is told, and what they can do about it.
    assert caught.value.headline
    assert "--list-devices" in str(caught.value)
    # And the microphone is not left held open by a recording that never began.
    assert _installed(module).closed is True


def test_a_failed_gate_leaves_the_microphone_free_for_the_next_dictation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refused start must not be the end of dictating.

    The claim is taken before the stream opens, so a start that fails at the
    gate has to put it back down — otherwise every later press answers "already
    recording" and the hotkey is dead for the rest of the run.
    """
    module = FakeSoundDevice(on_start=_delivers_nothing)
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)

    rec = Recorder(ready_timeout=0.05)
    with pytest.raises(MicrophoneNotReady):
        rec.start()

    module.on_start = _delivers_at_once
    rec.start()
    _installed(module).deliver([0.4])
    np.testing.assert_allclose(_spoken(rec.stop()), [0.4], rtol=1e-6)


def test_a_first_block_with_the_wrong_channel_count_is_refused_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unusable audio must fail loudly rather than be flattened into nonsense.

    Two channels buffered and then flattened come back as interleaved samples at
    twice the rate — Whisper hears a sentence nobody said, which is worse than
    hearing nothing.
    """
    module = FakeSoundDevice(
        on_start=lambda stream: stream.deliver_block(np.zeros((4, 2), dtype=np.float32))
    )
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)

    rec = Recorder(ready_timeout=0.05)
    with pytest.raises(MicrophoneNotReady) as caught:
        rec.start()

    assert caught.value.outcome is Readiness.FORMAT_INVALIDATED
    assert "(4, 2)" in str(caught.value)


def test_a_first_block_in_the_wrong_sample_format_is_refused_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = FakeSoundDevice(
        on_start=lambda stream: stream.deliver_block(np.zeros((4, 1), dtype=np.int16))
    )
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)

    rec = Recorder(ready_timeout=0.05)
    with pytest.raises(MicrophoneNotReady) as caught:
        rec.start()

    assert caught.value.outcome is Readiness.FORMAT_INVALIDATED
    assert "int16" in str(caught.value)


def test_mono_delivered_as_a_flat_block_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``(frames,)`` and ``(frames, 1)`` are the same audio.

    Refusing one of them would be inventing a failure rather than finding one.
    """
    module = FakeSoundDevice(
        on_start=lambda stream: stream.deliver_block(
            np.array([0.5, 0.5], dtype=np.float32)
        )
    )
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)

    rec = Recorder(ready_timeout=0.05)
    rec.start()
    np.testing.assert_allclose(rec.stop(), [0.5, 0.5], rtol=1e-6)


def test_a_recording_stopped_while_the_gate_waits_is_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Shutting down mid-start must not cost the timeout.

    ``close()`` takes the state lock, which ``start()`` has already released by
    the time it is waiting — so the close lands, settles the gate, and the start
    gives up at once instead of holding the microphone for the full wait.
    """
    opened = threading.Event()
    module = FakeSoundDevice(on_start=lambda _stream: opened.set())
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)

    # A long timeout on purpose: if the cancellation did not work, this test
    # would wait it out and the outcome would be TIMED_OUT rather than a hang.
    rec = Recorder(ready_timeout=5.0)
    raised: list[BaseException] = []

    def start_in_the_background() -> None:
        try:
            rec.start()
        except BaseException as exc:  # noqa: BLE001 — carried back to the assert
            raised.append(exc)

    worker = threading.Thread(target=start_in_the_background)
    worker.start()
    assert opened.wait(2.0), "the fake stream never started"
    rec.close()
    worker.join(5.0)

    assert not worker.is_alive()
    assert isinstance(raised[0], MicrophoneNotReady)
    assert raised[0].outcome is Readiness.CANCELLED


def test_an_earlier_attempts_audio_cannot_satisfy_a_later_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The keying, which is what makes the gate mean anything.

    A block from the stream of a dictation that is over says nothing about
    whether *this* microphone is delivering — and it must not land in this
    dictation's audio either.
    """
    module = FakeSoundDevice()
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)

    rec = Recorder(ready_timeout=0.05)
    rec.start()
    first_attempt = _installed(module)
    rec.stop()

    # The next start's own microphone stays silent; the finished attempt's
    # stream delivers a block while that start is waiting at the gate.
    module.on_start = lambda _stream: first_attempt.deliver([0.9])
    with pytest.raises(MicrophoneNotReady) as caught:
        rec.start()
    assert caught.value.outcome is Readiness.TIMED_OUT

    # And 0.9 is nowhere in what the next real dictation captures.
    module.on_start = _delivers_at_once
    rec.start()
    _installed(module).deliver([0.1])
    np.testing.assert_allclose(_spoken(rec.stop()), [0.1], rtol=1e-6)


# ---------------------------------------------------------------------------
# Which microphone gets opened
# ---------------------------------------------------------------------------


def test_no_name_asked_for_opens_the_system_default(fake_sd: FakeSoundDevice) -> None:
    rec = Recorder()
    rec.start()
    assert _installed(fake_sd).device is None
    assert rec.active_device is None


def test_a_named_microphone_is_resolved_to_its_index(fake_sd: FakeSoundDevice) -> None:
    rec = Recorder(device_name="Lenovo Performance Camera")
    rec.start()
    assert _installed(fake_sd).device == 1
    assert rec.active_device == "Lenovo Performance Camera"


def test_a_name_enumerated_twice_resolves_to_the_lowest_index(
    fake_sd: FakeSoundDevice,
) -> None:
    """Deterministic, and it lands on the same device the default resolves through."""
    rec = Recorder(device_name="Arctis Nova Pro Wireless")
    rec.start()
    assert _installed(fake_sd).device == 0


def test_a_missing_microphone_falls_back_to_the_default_and_says_so(
    fake_sd: FakeSoundDevice, caplog: pytest.LogCaptureFixture
) -> None:
    rec = Recorder(device_name="A microphone that is not plugged in")
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        rec.start()
    assert _installed(fake_sd).device is None
    assert "is not there" in caplog.text


def test_the_missing_warning_does_not_repeat_every_dictation(
    fake_sd: FakeSoundDevice, caplog: pytest.LogCaptureFixture
) -> None:
    """A warning on every sentence is a warning the user stops reading."""
    rec = Recorder(device_name="Not plugged in")
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        rec.start()
        rec.stop()
        rec.start()
        rec.stop()
    assert caplog.text.count("is not there") == 1


def test_a_microphone_that_refuses_to_open_falls_back_rather_than_failing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Listed and dead is a real state; it must not cost the user the dictation."""
    module = FakeSoundDevice(fail_indices=(1,))
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)

    rec = Recorder(device_name="Lenovo Performance Camera")
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        rec.start()
    assert _installed(module).device is None
    assert "would not open" in caplog.text
    assert rec.active_device is None


def test_no_microphone_at_all_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loud: a dictation with nothing recording it is not a degraded success."""
    module = FakeSoundDevice(fail_indices=(None,))
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)
    with pytest.raises(RecorderError, match="could not open a microphone"):
        Recorder().start()


# ---------------------------------------------------------------------------
# Enumeration
# ---------------------------------------------------------------------------


def test_device_names_skip_outputs_and_collapse_duplicates() -> None:
    module = FakeSoundDevice()
    assert list_input_device_names(module) == [
        "Arctis Nova Pro Wireless",
        "Lenovo Performance Camera",
        "default",
    ]


def test_a_missing_portaudio_is_a_recorder_error_not_a_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """sounddevice raises OSError, not ImportError, when PortAudio is absent.

    On Linux it opens the shared library at import time and re-raises rather
    than falling back to a bundled binary (``sounddevice.py`` lines 73 and 86).
    An unwrapped OSError would sail past every ``except RecorderError`` between
    here and the user.
    """

    real_import = builtins.__import__

    def fake_import(name: str, *args, **kwargs):  # noqa: ANN001, ANN202
        if name == "sounddevice":
            raise OSError("PortAudio library not found")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "sounddevice", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(RecorderError, match="libportaudio2"):
        audio._import_sounddevice()


def test_list_devices_survives_a_missing_portaudio(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Its docstring promises it never raises, and its caller is --list-devices.

    That flag exists to help someone whose microphone is not working, which is
    exactly when the sound stack is the likely culprit. A traceback there
    answers the question with a stack trace instead of an answer.
    """

    def explode() -> None:
        raise RecorderError("the microphone cannot be reached: … libportaudio2 …")

    monkeypatch.setattr(audio, "_import_sounddevice", explode)
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        assert list_input_device_names() == []
    assert "libportaudio2" in caplog.text


def test_an_unreadable_device_list_is_empty_rather_than_fatal(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _Broken:
        def query_devices(self, kind=None):  # noqa: ANN001, ANN201, ARG002
            raise OSError("PortAudio is not there")

    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        assert list_input_device_names(_Broken()) == []
    assert "could not list the audio devices" in caplog.text


def test_one_malformed_entry_does_not_lose_the_rest() -> None:
    module = FakeSoundDevice(
        devices=[
            {"index": 0, "name": "Good one", "max_input_channels": 1},
            {"index": 1, "name": None, "max_input_channels": 1},
            {"index": "not a number", "name": "Odd", "max_input_channels": "x"},
            {"index": 3, "name": "Another good one", "max_input_channels": 1},
        ]
    )
    assert list_input_device_names(module) == ["Good one", "Another good one"]


# ---------------------------------------------------------------------------
# The rate the microphone will actually run at (GitHub issue #6)
# ---------------------------------------------------------------------------
#
# Whisper is trained on 16 kHz and a great many microphones run only at 48.
# Until this issue the two were reconciled outside Tersio, by the Debian package
# `pipewire-alsa` putting a converting device in front of the sound card; with
# the package missing, every dictation died at the stream open with
# `Invalid sample rate`. Now the recorder asks for 16 kHz, accepts the device's
# own rate when that is refused, and converts on the way out.


def _refuses_16k(**kwargs) -> FakeSoundDevice:  # noqa: ANN003
    """A sound card like this laptop's: 48 kHz only."""
    return FakeSoundDevice(refuse_rates=(audio.SAMPLE_RATE,), **kwargs)


def _install(monkeypatch: pytest.MonkeyPatch, module: FakeSoundDevice) -> FakeSoundDevice:
    monkeypatch.setattr(audio, "_import_sounddevice", lambda: module)
    return module


def test_a_device_that_refuses_16k_is_opened_at_its_own_rate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _install(monkeypatch, _refuses_16k())
    rec = Recorder()
    rec.start()
    try:
        assert _installed(module).samplerate == 48_000
        assert rec.capture_rate == 48_000
    finally:
        rec.close()


def test_the_recording_still_comes_back_at_16k(monkeypatch: pytest.MonkeyPatch) -> None:
    """What the caller gets is the rate Whisper needs, whatever the card did.

    Half a second of 48 kHz audio in, a sixth of a second's worth of samples out
    — 8 000 becomes about 8 000/3. Getting this wrong is silent: Whisper would
    transcribe the same sentence at three times the speed and return words
    nobody said.
    """
    module = _install(monkeypatch, _refuses_16k())
    rec = Recorder()
    rec.start()
    # One second at the card's rate, of a quiet room rather than exact zeros: a
    # second of those is an unplugged microphone (GitHub issue #277).
    _installed(module).deliver([0.002] * 48_000)
    result = rec.stop()

    assert result.dtype == np.float32
    assert rec.sample_rate == 16_000
    assert abs(len(result) - 16_000) < 200


def test_a_device_that_accepts_16k_is_never_resampled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ordinary path must not gain a conversion it does not need."""
    module = _install(monkeypatch, FakeSoundDevice())

    def _must_not_convert(*_args, **_kwargs):  # noqa: ANN002, ANN003, ANN202
        raise AssertionError("a 16 kHz recording was sent through the resampler")

    monkeypatch.setattr(audio.resample, "to_rate", _must_not_convert)
    rec = Recorder()
    rec.start()
    _installed(module).deliver([0.1, 0.2])
    assert rec.capture_rate == 16_000
    np.testing.assert_allclose(_spoken(rec.stop()), [0.1, 0.2], rtol=1e-6)


def test_a_conversion_that_fails_loses_the_dictation_loudly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Never audio delivered at a rate it is not at — that transcribes as fiction.

    ``RecorderError`` on purpose: both callers already handle one from ``stop``
    (``tersio/daemon.py`` and ``tersio/dictate_cli.py``), and the user's
    dictation is lost the same way it is when the microphone dies.
    """
    module = _install(monkeypatch, _refuses_16k())

    def _explode(*_args, **_kwargs):  # noqa: ANN002, ANN003, ANN202
        raise resample.ResampleError("no filter graph")

    monkeypatch.setattr(audio.resample, "to_rate", _explode)
    rec = Recorder()
    rec.start()
    _installed(module).deliver([0.1] * 4_800)
    with pytest.raises(RecorderError, match="48000"):
        rec.stop()


def test_a_named_microphone_keeps_its_name_when_only_the_rate_was_wrong(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The rate is tried again on the *same* device before another one is taken.

    Falling back to the system default here would be the wrong-microphone class
    all over again: the chosen device was fine, only the rate was not.
    """
    module = _install(monkeypatch, _refuses_16k())
    rec = Recorder(device_name="Lenovo Performance Camera")
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        rec.start()
    try:
        assert _installed(module).device == 1
        assert rec.active_device == "Lenovo Performance Camera"
        assert "would not open" not in caplog.text
    finally:
        rec.close()


def test_a_device_that_refuses_every_rate_still_falls_back_to_the_default(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    module = _install(monkeypatch, FakeSoundDevice(fail_indices=(1,)))
    rec = Recorder(device_name="Lenovo Performance Camera")
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        rec.start()
    try:
        assert _installed(module).device is None
        assert rec.active_device is None
        assert "would not open" in caplog.text
    finally:
        rec.close()


def test_no_microphone_at_any_rate_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both rates refused on the default device is still a lost dictation."""
    module = _install(
        monkeypatch, FakeSoundDevice(refuse_rates=(audio.SAMPLE_RATE, 48_000))
    )
    with pytest.raises(RecorderError, match="could not open a microphone"):
        Recorder().start()
    assert module.streams == []


def test_a_device_that_will_not_say_its_rate_does_not_get_a_second_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unknown is not 48 kHz. Guessing a rate would be inventing a measurement."""
    devices = [
        {"index": 0, "name": "Mystery", "max_input_channels": 1},  # no rate at all
    ]
    module = _install(
        monkeypatch,
        FakeSoundDevice(devices=devices, refuse_rates=(audio.SAMPLE_RATE,)),
    )
    with pytest.raises(RecorderError, match="could not open a microphone"):
        Recorder().start()


def test_a_nonsense_rate_from_the_device_is_not_believed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    devices = [
        {"index": 0, "name": "Broken", "max_input_channels": 1,
         "default_samplerate": 0.0},
    ]
    module = _install(
        monkeypatch,
        FakeSoundDevice(devices=devices, refuse_rates=(audio.SAMPLE_RATE,)),
    )
    with pytest.raises(RecorderError, match="could not open a microphone"):
        Recorder().start()


def test_the_cap_is_ten_minutes_of_sound_not_of_16k_samples(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A 48 kHz recording must not be cut off after three and a bit minutes.

    The cap counts what the sound card delivers, so it has to be measured in the
    card's own samples: a tenth of a second is 4 800 of them, not 1 600.  Left
    counting output samples, two thirds of every long dictation would go
    missing on a 48 kHz microphone.
    """
    module = _install(monkeypatch, _refuses_16k())
    rec = Recorder(max_seconds=4_800 / 48_000)  # a tenth of a second
    rec.start()
    stream = _installed(module)
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        # 2 400 of the card's samples is half the cap — and one and a half times
        # what the cap would be if it were still counted at 16 kHz.
        stream.deliver([0.1] * 2_400)
        assert "no longer capturing" not in caplog.text
        stream.deliver([0.2] * 2_400)  # reaches the cap
        stream.deliver([0.3] * 2_400)  # dropped
        result = rec.stop()

    assert "no longer capturing" in caplog.text
    # 4 800 captured at 48 kHz, handed over at 16 kHz: a third as many samples.
    assert abs(len(result) - 1_600) < 100


def test_capture_rate_before_anything_is_opened_is_nothing(
    fake_sd: FakeSoundDevice,
) -> None:
    assert Recorder().capture_rate is None
