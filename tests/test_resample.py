"""Converting a recording's sample rate, exercised against the real library.

``av`` is a pure-CPU codec library: no device, no network, no model.  So these
tests run the actual conversion rather than a stub of it, because the thing
worth proving is that the audio survives — a stub would only prove that a
function was called.

The failure path is the exception: :func:`tersio.resample._import_av` is
replaced with something that fails, which is the reason that function exists.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from tersio import resample
from tersio.resample import ResampleError, to_rate


def _tone(seconds: float, rate: int, hz: float = 440.0) -> np.ndarray:
    """A sine wave, which is what a resampler can be caught mangling."""
    t = np.arange(int(seconds * rate), dtype=np.float32) / float(rate)
    return np.sin(2.0 * np.pi * hz * t).astype(np.float32)


def _dominant_hz(samples: np.ndarray, rate: int) -> float:
    """The loudest frequency in *samples*, read off a spectrum."""
    spectrum = np.abs(np.fft.rfft(samples.astype(np.float64)))
    return float(np.fft.rfftfreq(len(samples), 1.0 / rate)[int(np.argmax(spectrum))])


# ---------------------------------------------------------------------------
# What comes back
# ---------------------------------------------------------------------------


def test_48k_becomes_16k_a_third_as_long() -> None:
    out = to_rate(_tone(1.0, 48_000), source_rate=48_000, target_rate=16_000)
    assert out.dtype == np.float32
    assert out.ndim == 1
    # A resampler's tail is a handful of samples either way, never a third.
    assert abs(len(out) - 16_000) < 100


def test_the_tone_survives_the_conversion() -> None:
    """The audible check: a 440 Hz tone is still 440 Hz afterwards.

    This is the failure that would otherwise be silent.  Audio handed to Whisper
    at the wrong rate is not noise — it is the same sentence played too fast or
    too slow, which transcribes as words nobody said.
    """
    out = to_rate(_tone(1.0, 48_000), source_rate=48_000, target_rate=16_000)
    assert abs(_dominant_hz(out, 16_000) - 440.0) < 5.0


def test_44100_also_converts() -> None:
    """Not every microphone is a multiple of 16 kHz."""
    out = to_rate(_tone(1.0, 44_100), source_rate=44_100, target_rate=16_000)
    assert abs(len(out) - 16_000) < 100
    assert abs(_dominant_hz(out, 16_000) - 440.0) < 5.0


def test_the_same_rate_is_handed_straight_back() -> None:
    """No conversion, and no import of the library either."""
    samples = _tone(0.1, 16_000)
    out = to_rate(samples, source_rate=16_000, target_rate=16_000)
    assert out is samples


def test_the_same_rate_does_not_need_the_library(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _no_library() -> Any:
        raise AssertionError("the library must not be reached for a no-op")

    monkeypatch.setattr(resample, "_import_av", _no_library)
    samples = _tone(0.1, 16_000)
    assert to_rate(samples, source_rate=16_000, target_rate=16_000) is samples


def test_nothing_recorded_stays_nothing() -> None:
    empty = np.zeros(0, dtype=np.float32)
    out = to_rate(empty, source_rate=48_000, target_rate=16_000)
    assert len(out) == 0


def test_a_key_tapped_rather_than_held_comes_back_empty_not_broken() -> None:
    """FFmpeg's resampler needs a couple of milliseconds before it yields any.

    Sixty-four samples at 48 kHz is 1.3 ms — nobody said anything, and the
    library returns nothing.  That is the library working, not a fault, and
    calling it a fault would put "the microphone failed" on screen for a key
    press that was never a dictation.  Measured 2026-08-27 with av 18.1.0: the
    first output sample appears at an input of 128 samples.
    """
    out = to_rate(
        np.zeros(64, dtype=np.float32), source_rate=48_000, target_rate=16_000
    )
    assert len(out) == 0
    assert out.dtype == np.float32


# ---------------------------------------------------------------------------
# When it cannot be done
# ---------------------------------------------------------------------------


def test_a_missing_library_is_one_named_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _absent() -> Any:
        raise ImportError("No module named 'av'")

    monkeypatch.setattr(resample, "_import_av", _absent)
    with pytest.raises(ResampleError) as caught:
        to_rate(_tone(0.1, 48_000), source_rate=48_000, target_rate=16_000)
    assert "av" in str(caught.value)


def test_a_library_that_throws_mid_conversion_is_a_named_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Never a half-converted recording, and never the original at a lying rate."""

    class Exploding:
        def AudioResampler(self, **_kwargs: Any) -> Any:  # noqa: N802
            raise RuntimeError("no filter graph")

    monkeypatch.setattr(resample, "_import_av", Exploding)
    with pytest.raises(ResampleError):
        to_rate(_tone(0.1, 48_000), source_rate=48_000, target_rate=16_000)


class _BareFrame:
    """Enough of ``av.AudioFrame`` for a library that converts nothing."""

    sample_rate = 0

    @classmethod
    def from_ndarray(cls, array: np.ndarray, format: str, layout: str) -> Any:  # noqa: A002, ARG003
        return cls()


class _SilentResampler:
    """A resampler that accepts every frame and hands back none."""

    def resample(self, _frame: Any) -> list[Any]:
        return []


class _SilentLibrary:
    """Stands in for ``av`` itself, minus everything but the two names used."""

    AudioFrame = _BareFrame

    @staticmethod
    def AudioResampler(**_kwargs: Any) -> _SilentResampler:  # noqa: N802
        return _SilentResampler()


def test_a_conversion_that_yields_nothing_is_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty out of a non-empty recording reads as "the microphone heard nothing"."""
    monkeypatch.setattr(resample, "_import_av", _SilentLibrary)
    with pytest.raises(ResampleError):
        to_rate(_tone(0.1, 48_000), source_rate=48_000, target_rate=16_000)


@pytest.mark.parametrize(("source", "target"), [(0, 16_000), (48_000, 0), (-1, 16_000)])
def test_a_rate_that_is_not_a_rate_is_refused(source: int, target: int) -> None:
    with pytest.raises(ResampleError):
        to_rate(_tone(0.1, 48_000), source_rate=source, target_rate=target)
