"""``dictate_cli --mode``: the microphone it records from and the options it refuses (GitHub issue #324).

On the ``--mode`` road the transcriber comes from the config, so ``--model`` and
``--language`` can do nothing there, and the recorder must listen to the
microphone the daemon would: ``--device`` if given, else ``input_device_name``.
Only the edges are replaced — the recorder, the transcriber builder and the
pipeline's one-dictation step.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pytest

from tersio import dictate_cli, dictate_run


class _Recorder:
    built: list[str] = []

    sample_rate = 16_000

    def __init__(self, device_name: str = "", **_: object) -> None:
        _Recorder.built.append(device_name)

    def start(self) -> None: ...

    def stop(self) -> np.ndarray:
        return np.zeros(16_000, dtype=np.float32)

    def close(self) -> None: ...


@pytest.fixture
def edges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, list]:
    """A config naming a headset, a fake recorder, and a builder that counts."""
    config_dir = tmp_path / "config" / "tersio"
    config_dir.mkdir(parents=True)
    (config_dir / "config.json").write_text(
        json.dumps({"input_device_name": "Headset"}), encoding="utf-8"
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    _Recorder.built = []
    seen: dict[str, list] = {"builds": [], "runs": []}
    monkeypatch.setattr(dictate_cli, "Recorder", _Recorder)
    monkeypatch.setattr(
        dictate_run, "build_transcriber", lambda cfg: seen["builds"].append(cfg) or object()
    )
    monkeypatch.setattr(
        dictate_run, "run_one", lambda *a, **k: seen["runs"].append(a) or "delivered"
    )
    answers = iter(["", "q"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    return seen


def test_the_mode_road_records_from_the_configured_microphone(edges: dict) -> None:
    assert dictate_cli.main(["--mode", "raw"]) == dictate_cli.EXIT_OK
    assert _Recorder.built == ["Headset"]


def test_an_explicit_device_wins_over_the_configured_microphone(edges: dict) -> None:
    assert dictate_cli.main(["--mode", "raw", "--device", "USB mic"]) == dictate_cli.EXIT_OK
    assert _Recorder.built == ["USB mic"]


@pytest.mark.parametrize("mode", ["raw", "cleaned", "translated"])
@pytest.mark.parametrize(
    ("option", "config_key"),
    [
        (["--language", "en"], "allowed_languages"),
        (["--model", "tiny"], "whisper_model_detecting"),
    ],
)
def test_model_and_language_are_refused_with_mode_before_anything_loads(
    edges: dict,
    caplog: pytest.LogCaptureFixture,
    mode: str,
    option: list[str],
    config_key: str,
) -> None:
    caplog.set_level(logging.ERROR, logger="tersio")

    code = dictate_cli.main(["--mode", mode, *option])

    assert code == dictate_cli.EXIT_FAILURE
    assert config_key in caplog.text
    assert edges["builds"] == []
    assert _Recorder.built == []


def test_without_mode_model_and_language_still_reach_the_transcriber(
    monkeypatch: pytest.MonkeyPatch, edges: dict
) -> None:
    got: dict[str, str] = {}

    class _Transcriber:
        def __init__(self, model_size: str, language: str) -> None:
            got.update(model=model_size, language=language)

        def transcribe(self, audio: np.ndarray) -> object:  # noqa: ARG002
            raise AssertionError("no round runs: input ends at once")

    monkeypatch.setattr(dictate_cli, "Transcriber", _Transcriber)
    monkeypatch.setattr("builtins.input", lambda prompt="": "q")

    assert dictate_cli.main(["--language", "sv", "--model", "tiny"]) == dictate_cli.EXIT_OK
    assert got == {"model": "tiny", "language": "sv"}
    assert _Recorder.built == [""]


def test_without_any_option_the_defaults_reach_the_transcriber_and_recorder(
    monkeypatch: pytest.MonkeyPatch, edges: dict
) -> None:
    """The defaults for ``--model``, ``--language`` and ``--device`` live in ``main`` (issue #335)."""
    got: dict[str, str] = {}

    class _Transcriber:
        def __init__(self, model_size: str, language: str) -> None:
            got.update(model=model_size, language=language)

    monkeypatch.setattr(dictate_cli, "Transcriber", _Transcriber)
    monkeypatch.setattr("builtins.input", lambda prompt="": "q")

    assert dictate_cli.main([]) == dictate_cli.EXIT_OK
    assert got == {"model": dictate_cli.DEFAULT_SWEDISH_MODEL, "language": "sv"}
    # The config names "Headset", but off the --mode road only --device counts.
    assert _Recorder.built == [""]
