"""The two parts of the silent-short-hold check that are not the daemon (GitHub issue #694).

``Recorder.audio_so_far`` hands over the audio recorded so far without stopping
anything, and ``tersio.silence.audio_has_speech`` asks Whisper's own silence
filter whether that audio holds speech.  The daemon's use of both is in
``tests/test_silent_short_hold.py``.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from test_audio import (  # noqa: F401 — the fixture, and the helpers that read it
    FakeSoundDevice,
    _install,
    _installed,
    _refuses_16k,
    _spoken,
    fake_sd,
)
from test_transcribe import _stub_transcriber
from tersio import silence
from tersio.audio import Recorder

# --- the recorder -------------------------------------------------------------


def test_the_audio_so_far_is_what_has_arrived_and_the_recording_goes_on(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    """Red if reading the audio so far stops the stream, closes the microphone,
    empties the buffer, or leaves the blocks that arrive afterwards out of the
    recording the later stop hands over."""
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    stream.deliver([0.1, 0.2])

    so_far = rec.audio_so_far()

    assert so_far is not None
    assert so_far.dtype == np.float32
    np.testing.assert_allclose(_spoken(so_far), [0.1, 0.2], rtol=1e-6)
    assert (stream.active, stream.closed) == (True, False)
    stream.deliver([0.3])
    final = rec.stop()
    np.testing.assert_allclose(_spoken(final), [0.1, 0.2, 0.3], rtol=1e-6)
    assert len(so_far) == len(final) - 1, "the copy did not grow with the buffer"


def test_there_is_no_audio_so_far_when_nothing_is_recording(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    """Red if a recorder that is not recording answers with audio, or raises."""
    rec = Recorder()
    assert rec.audio_so_far() is None
    rec.start()
    rec.stop()
    assert rec.audio_so_far() is None


def test_the_audio_so_far_is_handed_over_at_16k_whatever_the_card_ran_at(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red if a card that only runs at 48 kHz hands its samples to the silence
    check unconverted: a second would look three seconds long, and the filter
    would hear the sentence at three times the speed."""
    module = _install(monkeypatch, _refuses_16k())
    rec = Recorder()
    rec.start()
    _installed(module).deliver([0.002] * 48_000)

    so_far = rec.audio_so_far()
    rec.close()

    assert so_far is not None
    assert abs(len(so_far) - 16_000) < 200


# --- the silence filter -------------------------------------------------------


class _Vad:
    """Stands in for ``faster_whisper.vad``, and remembers how it was asked."""

    def __init__(self, found: list[dict]) -> None:
        self.found = found
        self.asked: list[tuple[np.ndarray, object]] = []
        self.VadOptions = lambda: SimpleNamespace(defaults=True)  # noqa: N815

    def get_speech_timestamps(self, audio, options):  # noqa: ANN001, ANN201
        self.asked.append((audio, options))
        return self.found


def test_the_filter_is_asked_with_the_default_options_the_transcriber_uses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red if the transcriber starts giving ``WhisperModel.transcribe`` its own
    ``vad_parameters`` (or turns the filter off) while the check keeps asking with
    default options: *silent* here would then no longer mean what it means when
    the recording is transcribed.  The expected options are read from the keyword
    arguments a stub model really receives from ``Transcriber.transcribe``, never
    from the check's own fake.  A float64 recording reaches the filter as float32."""
    pytest.importorskip("faster_whisper")
    from faster_whisper.vad import VadOptions  # noqa: PLC0415

    transcriber = _stub_transcriber(["hello"], language=None)
    transcriber.transcribe(np.full(16_000, 0.1, dtype=np.float32))
    [given] = transcriber._model.calls  # noqa: SLF001
    assert given["vad_filter"] is True, "the transcriber runs the silence filter"
    # faster-whisper turns "no vad_parameters" into its own default options and a
    # dict into VadOptions(**dict), so the options the filter uses on a
    # transcription are the ones these keyword arguments name.
    expected = VadOptions(**(given.get("vad_parameters") or {}))

    vad = _Vad([{"start": 0, "end": 8000}])
    vad.VadOptions = VadOptions
    monkeypatch.setattr(silence, "_import_vad", lambda: vad)
    audio = np.full(16_000, 0.1, dtype=np.float64)

    assert silence.audio_has_speech(audio) is True

    [(heard, options)] = vad.asked
    assert heard.dtype == np.float32 and len(heard) == 16_000
    assert options == expected


def test_nothing_found_by_the_filter_is_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    """Red if an empty answer from the filter is read as speech."""
    monkeypatch.setattr(silence, "_import_vad", lambda: _Vad([]))

    assert silence.audio_has_speech(np.zeros(16_000, dtype=np.float32)) is False


def test_a_filter_that_cannot_load_is_not_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    """Red if the failure is turned into an answer: the daemon must see it, log
    it, and end the press as an ordinary hold."""

    def broken() -> object:
        raise ImportError("no faster_whisper")

    monkeypatch.setattr(silence, "_import_vad", broken)

    with pytest.raises(ImportError):
        silence.audio_has_speech(np.zeros(16_000, dtype=np.float32))


def test_the_real_filter_calls_a_second_of_silence_silent() -> None:
    """Red if the default filter finds speech in digital silence, which would make
    every silent hold a real hold.  The silence filter is faster-whisper's small
    Silero model, shipped with the library: it is not either Whisper model.  Skips
    when the library or its runtime (``onnxruntime``) is not installed."""
    pytest.importorskip("faster_whisper")
    pytest.importorskip("onnxruntime")

    assert silence.audio_has_speech(np.zeros(16_000, dtype=np.float32)) is False


def test_segments_found_by_the_real_filter_module_are_speech(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red if the check answers *silent* whatever the filter finds (an
    ``audio_has_speech`` that always says False passes the silence test above).
    No recorded voice is checked into ``tests/`` and none may be added, so the
    filter's own answer is stood in for: the real ``faster_whisper.vad`` module,
    with only ``get_speech_timestamps`` handing back one segment."""
    pytest.importorskip("faster_whisper")
    vad = silence._import_vad()  # noqa: SLF001
    asked: list[object] = []

    def found(audio, options):  # noqa: ANN001, ANN202
        asked.append(options)
        return [{"start": 4000, "end": 12000}]

    monkeypatch.setattr(vad, "get_speech_timestamps", found)

    assert silence.audio_has_speech(np.zeros(16_000, dtype=np.float32)) is True
    assert asked == [vad.VadOptions()]
