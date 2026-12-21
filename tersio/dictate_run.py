"""One dictation through the real pipeline, from a terminal (GitHub issue #298).

:mod:`tersio.dictate_cli` used to be a listening tool: record, transcribe, print.
This is its other half, reached with ``--mode``: the same recording, or a WAV
file, goes through :func:`tersio.pipeline.process` in one of the three modes —
raw, cleaned or translated — with the real routing between the two Whisper
models, the real cleanup, the real output guards and the real record line.  It
exists so the translated mode can be driven end to end without a hotkey, a box
or a desktop.

What the desktop provides is replaced by the smallest honest thing:

* the presenter prints the finished text to standard output.  It answers
  ``pasted``, not ``boxed`` (finding #305): the text reached the user, and
  there is no box, ``Marker`` or thumbs-down key in this process to judge it
  with.  The record therefore names no box, and the dictation ends as
  ``never_shown``, filed before the process exits, exactly as a pasted
  dictation's is;
* the notifier prints each statement to standard error;
* there is no clipboard, so the delivery stub refuses and says so.

Nothing here decides anything the pipeline decides.  The record line is written
to the real record, exactly as a dictation spoken on a hotkey would be.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import wave
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from tersio import pipeline
from tersio.cleanup import CleanupSource
from tersio.desktop import DeliveryError
from tersio.present import Delivered, FinishedDictation
from tersio.verdict import Marker

if TYPE_CHECKING:
    from tersio.config import Config
    from tersio.route import RoutedTranscriber

logger = logging.getLogger("tersio")

#: The three modes the command line accepts, as the pipeline names them.
MODES = (pipeline.MODE_RAW, pipeline.MODE_CLEANED, pipeline.MODE_TRANSLATED)

#: The only recording format :func:`read_wav` accepts, and the reason: a file at
#: another rate read as 16 kHz still transcribes — at the wrong speed — into
#: words nobody said (``tersio/audio.py``, the resample notes).
WAV_RATE = 16_000


class WavError(Exception):
    """The recording could not be read in the one format this tool accepts."""


def read_wav(path: Path) -> np.ndarray:
    """Read a 16 kHz, 16-bit, mono WAV into float32 samples in [-1, 1].

    The format :mod:`tersio.audiostore` keeps every dictation in, so a recording
    kept by a hotkey dictation can be fed back through here.  Anything else is
    refused, not converted.
    """
    try:
        with wave.open(str(path), "rb") as src:
            channels, width, rate = src.getnchannels(), src.getsampwidth(), src.getframerate()
            frames = src.readframes(src.getnframes())
    except (OSError, wave.Error) as exc:
        raise WavError(f"could not read {path}: {exc}") from exc
    if channels != 1 or width != 2 or rate != WAV_RATE:
        raise WavError(
            f"{path.name} is {channels}-channel {width * 8}-bit audio at {rate} Hz; "
            f"this tool reads 1-channel 16-bit {WAV_RATE} Hz files"
        )
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


class PrintingPresenter:
    """Shows the finished text on standard output, and nothing else.

    It answers the whole of :class:`tersio.present.Presenter`: the sign states
    are silent, because a terminal has no sign.
    """

    def __init__(self, out=None, marker: Marker | None = None) -> None:  # noqa: ANN001
        self._out = out if out is not None else sys.stdout
        self._marker = marker if marker is not None else Marker()

    async def listening(self) -> None:
        return None

    async def transcribing(self) -> None:
        return None

    async def cleaning(self) -> None:
        return None

    async def translating(self) -> None:
        return None

    async def present(self, dictation: FinishedDictation) -> Delivered:
        print(dictation.text, file=self._out)
        # The nearest existing road to "reached the user, no box": the pasted
        # outcome names, whose notice is empty.  ``clipboard_*`` would claim the
        # text is one Ctrl+V away and say "you changed window".
        return Delivered(pasted=True, unchecked=False)

    async def ended(self) -> None:
        return None

    async def recorded(self, stamp: str | None) -> None:
        logger.info("the record line is %s", stamp)
        self._marker.never_shown(stamp)


class PrintingNotifier:
    """Says each statement on standard error.  Answers the whole of :class:`tersio.notify.Notifier`."""

    def __init__(self, err=None) -> None:  # noqa: ANN001
        self._err = err if err is not None else sys.stderr

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        print(f"note: {message}", file=self._err)

    async def stay(self, message: str) -> None:
        print(f"note: {message}", file=self._err)


class NoClipboard:
    """The delivery of a tool that has no desktop: it refuses, loudly."""

    async def start(self) -> None:
        return None

    async def deliver(self, text: str) -> None:  # noqa: ARG002
        raise DeliveryError("the command-line tool has no window to paste into")

    async def copy(self, text: str) -> None:  # noqa: ARG002
        raise DeliveryError("the command-line tool has no clipboard")


def build_transcriber(cfg: "Config") -> "RoutedTranscriber":
    """The daemon's own router, loaded the way the daemon loads it.

    A seam: loading both Whisper models takes seconds and reaches the disk, so
    the tests replace this function.

    Like the daemon's ``_load_the_models`` it writes the router's checked list
    back into *cfg* (GitHub issue #113, finding #312): the record copies that
    field and a later reading divides by it.  The line is copied rather than
    shared because the daemon's builder is wrapped in the download card.
    """
    from tersio.route import RoutedTranscriber  # noqa: PLC0415

    router = RoutedTranscriber(
        detecting_model=cfg.whisper_model_detecting,
        swedish_model=cfg.whisper_model_swedish,
        allowed_languages=cfg.allowed_languages,
    )
    cfg.allowed_languages = router.allowed_languages
    return router


def run_one(audio: np.ndarray, mode: str, cfg: "Config", transcriber: "RoutedTranscriber") -> str:
    """Send *audio* through :func:`tersio.pipeline.process` in *mode*; return the outcome.

    The cleanup key is asked for the way the daemon asks, per dictation, and
    only for the modes that send text to the engine.
    """
    cleaner = CleanupSource(cfg).current() if mode in pipeline.CLEANING_MODES else None

    marker = Marker()

    async def go() -> str:
        return await pipeline.process(
            audio,
            mode,
            cfg=cfg,
            profile=cfg.get_active_profile(),
            transcriber=transcriber,
            cleaner=cleaner,
            presenter=PrintingPresenter(marker=marker),
            delivery=NoClipboard(),
            notifier=PrintingNotifier(),
        )

    try:
        return asyncio.run(go())
    finally:
        # One dictation per process: nobody will log a next one to file the
        # waiting ``never_shown``, so file it before leaving.
        marker.settle_at_shutdown()
