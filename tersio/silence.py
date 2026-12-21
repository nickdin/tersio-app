"""Whether a stretch of audio has any speech in it, by Whisper's own silence filter.

GitHub issue #694.  A short hold of a dictating key is read as a tap when it has
no speech in it, and "no speech" has to mean exactly what it means when the
recording is transcribed: :meth:`tersio.transcribe.Transcriber.transcribe` runs
faster-whisper with ``vad_filter=True`` and no ``vad_parameters``, which makes
faster-whisper call ``get_speech_timestamps(audio, VadOptions())`` and drop every
stretch that is not in the list it returns.  A recording the filter removes
entirely is the one that ends with *No instruction heard* or ``empty``.  This asks
the same function with the same default options, so *silent* here is *the filter
removed everything* there, and nothing else.

Kept out of :mod:`tersio.transcribe` because it loads no Whisper model and needs
no :class:`~tersio.transcribe.Transcriber`: the filter is a small separate model
(Silero) that faster-whisper ships and loads on first use.
"""

from __future__ import annotations

from typing import Any


def _import_vad() -> Any:
    """The seam: faster-whisper's voice-activity module, imported when first needed.

    Imported here rather than at the top because faster-whisper is slow to load
    and a daemon that never has a short hold should not pay for it.
    """
    from faster_whisper import vad  # noqa: PLC0415

    return vad


def audio_has_speech(audio: Any) -> bool:
    """Whether Whisper's silence filter finds speech in *audio*.

    *audio* is float32 at 16 kHz, mono: what :meth:`tersio.audio.Recorder.audio_so_far`
    hands over.  Raises whatever the filter raises (a model that will not load, a
    library that is missing); the caller ends the press as an ordinary hold and
    logs it, so nothing here swallows a failure.
    """
    import numpy as np  # noqa: PLC0415

    vad = _import_vad()
    if audio.dtype != np.float32:
        audio = audio.astype(np.float32)
    return len(vad.get_speech_timestamps(audio, vad.VadOptions())) > 0
