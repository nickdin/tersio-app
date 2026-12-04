"""The records a benchmark run writes, built by hand for the tests.

One home rather than one per test file, because these three build the *same*
shape from both sides of the split: :func:`scripts.bench_models.append_result`
writes it and :func:`scripts.bench_report.render_report` reads it back.  A field
added to a measurement changes both files for the one reason, which is what
makes this a shared home rather than the wrong abstraction.

Imported bare — ``from benchrecords import heard`` — the way
:mod:`tests.cleanup_checks` already is: ``tests/`` is not a package, and pytest
puts the directory holding the test module on ``sys.path``.
"""

from __future__ import annotations

from pathlib import Path

from scripts.clipstore import Clip


def clip(
    clip_id: str,
    said: str | None = None,
    seconds: float = 5.0,
    language: str | None = None,
) -> Clip:
    """One recorded clip, with no file behind it — nothing here reads the audio."""
    return Clip(
        clip_id=clip_id,
        wav_path=Path(f"{clip_id}.wav"),
        said=said,
        seconds=seconds,
        language=language,
    )


def clip_record(candidate: str, clip_id: str, text: str, seconds: float = 1.0) -> dict:
    """A measurement from before the language report existed — no language keys."""
    return {
        "kind": "clip",
        "candidate": candidate,
        "model": f"model/{candidate}",
        "clip": clip_id,
        "speech_seconds": 5.0,
        "seconds": seconds,
        "text": text,
    }


def heard(
    candidate: str,
    clip_id: str,
    text: str,
    language: str | None = "sv",
    confidence: float | None = 0.97,
    detected: bool = True,
) -> dict:
    """A measurement that carries what Whisper reported about the language."""
    return clip_record(candidate, clip_id, text) | {
        "language": language,
        "confidence": confidence,
        "detected": detected,
    }
