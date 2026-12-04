"""Findings #305 and #312 against the command-line dictation tool (issue #298).

Driven through ``dictate_cli.main`` on a WAV the test writes.  Only the Whisper
models (a ``build=`` seam on the real :class:`tersio.route.RoutedTranscriber`, or
a fake transcriber) are replaced; the pipeline and the record are real, and
``conftest.py`` has pointed the record at the test's own directory.
"""

from __future__ import annotations

import json
import wave
from pathlib import Path

import numpy as np
import pytest

from tersio import dictate_cli, dictate_run, emplog
from tersio.route import RoutedTranscriber
from tersio.transcribe import Transcription

from test_pipeline import SECOND_PASS_MODEL, FakeTranscriber


def _write_wav(path: Path) -> Path:
    samples = (0.3 * np.sin(np.linspace(0, 440, 16_000)) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16_000)
        out.writeframes(samples.tobytes())
    return path


def _lines() -> list[dict]:
    text = emplog.log_path().read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_a_command_line_dictation_is_never_shown_and_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """#305: a terminal print is not a box; the record must not claim one."""
    heard = FakeTranscriber(
        text="öppna terminalen",
        language="sv",
        confidence=None,
        detected=False,
        delivered_by=SECOND_PASS_MODEL,
    )
    monkeypatch.setattr(dictate_run, "build_transcriber", lambda cfg: heard)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    wav = _write_wav(tmp_path / "a.wav")

    assert dictate_cli.main(["--mode", "raw", "--wav", str(wav)]) == dictate_cli.EXIT_OK

    dictation, verdict = _lines()
    assert not dictation["outcome"].startswith("boxed_")
    assert dictation["outcome"] == "pasted_raw"
    assert verdict["verdict"] == emplog.VERDICT_NEVER_SHOWN
    assert verdict["dictation"] == dictation["timestamp"]


class _Model:
    """A stand-in for one loaded Whisper model; answers the same each time."""

    def __init__(self, language: str, model: str) -> None:
        self._language = language
        self.model = model

    def transcribe(self, audio, language=None):  # noqa: ANN001, ANN201, ARG002
        return Transcription(
            "hej",
            language=self._language,
            confidence=0.9,
            detected=True,
            model=self.model,
            language_scores=((self._language, 0.9),),
        )


def test_the_command_line_record_holds_the_routers_checked_allowed_languages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """#312: the daemon writes the router's normalised list back; so must this."""
    config_dir = tmp_path / "config" / "tersio"
    config_dir.mkdir(parents=True)
    (config_dir / "config.json").write_text(
        json.dumps({"allowed_languages": ["SV", "sv", "en"]}), encoding="utf-8"
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    ready: dict[str, _Model] = {}

    def build(model_id, language):  # noqa: ANN001, ANN202, ARG001
        return ready.setdefault(model_id, _Model("sv", model_id))

    real = RoutedTranscriber
    monkeypatch.setattr("tersio.route.RoutedTranscriber", lambda **kw: real(**kw, build=build))
    wav = _write_wav(tmp_path / "a.wav")

    assert dictate_cli.main(["--mode", "raw", "--wav", str(wav)]) == dictate_cli.EXIT_OK

    assert _lines()[0]["allowed_languages"] == ["sv", "en"]
