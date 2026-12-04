"""Turning a recording made at the microphone's rate into the rate Whisper wants.

One function, :func:`to_rate`.  It exists because the microphone does not get a
vote about what Whisper needs and Whisper does not get a vote about what the
microphone can do: this laptop's built-in microphone runs at 48 kHz and nothing
else, and Whisper is trained on 16 kHz (GitHub issue #6).

Before this module, the two were reconciled *outside* Tersio, by the Debian
package ``pipewire-alsa`` putting a converting ``default`` device in front of
the sound card.  When that package was missing every dictation died at the
stream open with ``Invalid sample rate [PaErrorCode -9997]``, and nothing in
Tersio could say so, because the failure happened before Tersio had any audio
to talk about.  Recording at whatever rate the device offers and converting here
moves that reconciliation inside the program, where it can be tested and where
its failure has a name.

**Why the conversion has to be loud rather than skipped.** Audio played at the
wrong rate is not noise, and it does not sound broken to a machine: it is the
same sentence at the wrong speed. Whisper transcribes it happily and returns
words nobody said. So every way this can fail raises :class:`ResampleError`, and
:class:`tersio.audio.Recorder` turns that into a lost dictation the user is told
about — never into a recording delivered at a rate it is not actually at.

The library is ``av``, the Python binding to FFmpeg's own resampler.  It arrives
with ``faster-whisper`` and is also named directly in ``requirements.txt``, for
the reason ``httpx`` is: a dependency that only arrives by accident is one an
unrelated upgrade can take away.

**Does converting cost accuracy?**  ``tersio/audio.py`` used to carry a comment
saying resampling would be "a second source of error on the accuracy line this
whole project is measured against", and that comment is what this module
replaces, so it deserves an answer rather than a deletion.  The answer is that
on a 48 kHz microphone the conversion was *already happening* — ``pipewire-alsa``
was doing it, one layer down, which is the only reason Tersio could ask for
16 kHz at all.  What changed is which library does it and where the failure
shows up, not whether the audio is converted.  ``UNVERIFIED:`` nobody has
compared transcription accuracy before and after, and nobody has a reason to
expect a difference; FFmpeg's ``swresample`` and PipeWire's converter are both
ordinary high-quality resamplers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np

from tersio import road

if TYPE_CHECKING:  # pragma: no cover - typing only
    import av  # noqa: F401

#: What ``av`` calls a packed 32-bit float, which is the shape numpy already
#: holds the recording in.
_AV_FORMAT = "flt"
_AV_LAYOUT = "mono"

#: Below this much audio, a conversion that comes back empty is the library
#: working as designed rather than a fault.
#:
#: FFmpeg's resampler holds a few samples back to have a window to filter in, so
#: an input shorter than that window converts to nothing at all.  Measured here
#: 2026-08-27 with ``av`` 18.1.0: 48 kHz to 16 kHz yields its first sample at an
#: input of 128 samples, which is 2.7 ms — 64 samples yields nothing.  Fifty
#: milliseconds is twenty times that margin and still far below anything a
#: person can say, so a recording longer than it that converts to nothing is a
#: real failure and is raised as one.
_TOO_SHORT_TO_CONVERT_S = 0.05


class ResampleError(Exception):
    """The recording could not be converted to the rate it has to be at."""


def _import_av() -> Any:
    """Import and return the ``av`` module.

    A module-level function on purpose: the tests replace it to exercise the
    failure paths without breaking the installed library, which the rest of the
    tests here use for real.
    """
    import av  # noqa: PLC0415

    return av


def to_rate(
    samples: np.ndarray, source_rate: int, target_rate: int
) -> np.ndarray:
    """Return *samples* re-timed from *source_rate* to *target_rate*.

    Parameters
    ----------
    samples:
        Mono float32, shape ``(N,)`` — what :meth:`tersio.audio.Recorder.stop`
        has just concatenated.
    source_rate:
        The rate the microphone actually delivered at.
    target_rate:
        The rate the caller needs, which for Tersio is always
        :data:`tersio.audio.SAMPLE_RATE`.

    Returns
    -------
    np.ndarray
        Mono float32, shape ``(M,)``, roughly ``N * target_rate / source_rate``
        long.  When the two rates are equal the input object is handed straight
        back, untouched and without importing anything.

    Raises
    ------
    ResampleError
        The rates are not usable, the library is absent, it threw, or it
        produced no audio at all from a recording long enough to have some.
        Never a partial conversion and never the original at a rate it is not
        at.  A recording too short to convert at all comes back empty rather
        than raising — see :data:`_TOO_SHORT_TO_CONVERT_S`.
    """
    if source_rate <= 0 or target_rate <= 0:
        raise ResampleError(
            f"cannot convert {source_rate} Hz to {target_rate} Hz: "
            f"neither is a sample rate"
        )
    if source_rate == target_rate:
        return samples
    if samples.size == 0:
        # Nothing recorded is nothing recorded at any rate.  Converting it would
        # be inventing a failure rather than finding one.
        return samples

    try:
        av = _import_av()
    except Exception as exc:  # noqa: BLE001 - the import can fail several ways
        raise ResampleError(
            f"the recording was made at {source_rate} Hz and has to be converted "
            f"to {target_rate} Hz, but the av library could not be loaded: {exc}. "
            f"{road.missing_library_remedy()}"
        ) from exc

    flat = np.ascontiguousarray(samples, dtype=np.float32).reshape(1, -1)
    try:
        resampler = av.AudioResampler(
            format=_AV_FORMAT, layout=_AV_LAYOUT, rate=target_rate
        )
        frame = av.AudioFrame.from_ndarray(
            flat, format=_AV_FORMAT, layout=_AV_LAYOUT
        )
        frame.sample_rate = source_rate
        # Flushed with a None frame, or the resampler keeps its tail: FFmpeg's
        # converter buffers a few samples to have a window to work in, and they
        # are the end of the last word the user said.
        converted = list(resampler.resample(frame)) + list(resampler.resample(None))
        pieces = [
            out.to_ndarray().reshape(-1).astype(np.float32, copy=False)
            for out in converted
        ]
    except Exception as exc:  # noqa: BLE001 - av raises its own family of errors
        raise ResampleError(
            f"the recording could not be converted from {source_rate} Hz to "
            f"{target_rate} Hz: {exc}"
        ) from exc

    if not pieces or sum(len(piece) for piece in pieces) == 0:
        if samples.size / source_rate < _TOO_SHORT_TO_CONVERT_S:
            # Too short to have a conversion at all — a tap of the key rather
            # than a dictation.  Empty is the truthful answer, and the caller
            # already has one for it: nothing was heard.  See
            # :data:`_TOO_SHORT_TO_CONVERT_S`.
            return np.zeros(0, dtype=np.float32)
        raise ResampleError(
            f"converting the recording from {source_rate} Hz to {target_rate} Hz "
            f"produced no audio at all from {samples.size} samples"
        )
    return np.concatenate(pieces)


__all__ = ["ResampleError", "to_rate"]
