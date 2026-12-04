"""Which outcomes make ``dictate_cli --wav`` exit with failure (GitHub issue #325).

The grouping of "nothing reached the user" outcomes lives once, in
``tersio.pipeline``, beside ``OUTCOMES``; the command-line tool reads it.
"""

from __future__ import annotations

import ast
import wave
from pathlib import Path

import numpy as np
import pytest

from tersio import dictate_cli, dictate_run, pipeline

from test_pipeline import FakeTranscriber


def _silent_wav(path: Path) -> Path:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16_000)
        out.writeframes(np.zeros(16_000, dtype=np.int16).tobytes())
    return path


@pytest.mark.parametrize("mode", ["raw", "cleaned", "translated"])
def test_a_wav_dictation_that_ends_empty_exits_with_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    heard = FakeTranscriber(text="")
    monkeypatch.setattr(dictate_run, "build_transcriber", lambda cfg: heard)
    outcomes: list[str] = []
    real_run_one = dictate_run.run_one

    def spy(*args, **kwargs):
        outcomes.append(real_run_one(*args, **kwargs))
        return outcomes[-1]

    monkeypatch.setattr(dictate_run, "run_one", spy)

    code = dictate_cli.main(["--mode", mode, "--wav", str(_silent_wav(tmp_path / "silent.wav"))])

    assert outcomes == ["empty"]
    assert code == dictate_cli.EXIT_FAILURE


def test_the_failed_outcomes_are_pipeline_outcomes_and_name_the_five() -> None:
    failed = pipeline.FAILED_OUTCOMES

    assert set(failed) <= set(pipeline.OUTCOMES)
    assert {
        "empty",
        "transcription_error",
        "undelivered",
        "no_cleanup_key",
        "cleanup_server_unreachable",
    } <= set(failed)


def test_dictate_cli_holds_no_outcome_name_as_a_string_literal() -> None:
    source = Path(dictate_cli.__file__).read_text(encoding="utf-8")
    literals = {
        node.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }

    assert literals.isdisjoint(pipeline.OUTCOMES)
