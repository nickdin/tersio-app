"""The command-line dictation tool in the translated mode (GitHub issue #298).

Driven on a Swedish WAV the test writes, with only the two edges replaced: the
Whisper models (a fake router that hears Swedish) and the provider's SDK (a fake
engine that answers in English).  Everything between runs for real — the key
check, the prompt, the framing, the output guards, the pipeline, the numbers
guard and the record line.  ``conftest.py`` has already pointed the record and
the kept audio at the test's own directory.
"""

from __future__ import annotations

import json
import wave
from pathlib import Path

import numpy as np
import pytest

from tersio import cleanup, dictate_cli, dictate_run, emplog

from test_cleanup import FAKE_KEY, _FakeAnthropicModule
from test_pipeline import SECOND_PASS_MODEL, FakeTranscriber

_SWEDISH = "jag tänkte att vi skulle ses klockan 40 på fredag"
_ENGLISH = "I was thinking that we should meet at 40 on Friday."


def _write_wav(path: Path, *, rate: int = 16_000, channels: int = 1) -> Path:
    samples = (0.3 * np.sin(np.linspace(0, 440, rate)) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.tobytes())
    return path


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _FakeAnthropicModule:
    """A fake provider that answers in English, behind a key that passes the shape check."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    fake = _FakeAnthropicModule(_ENGLISH)
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake)
    return fake


def _hear(monkeypatch: pytest.MonkeyPatch, *, language: str | None, text: str) -> FakeTranscriber:
    heard = FakeTranscriber(
        text=text,
        language=language,
        confidence=None if language == "sv" else 0.9,
        detected=language != "sv",
        delivered_by=SECOND_PASS_MODEL,
    )
    monkeypatch.setattr(dictate_run, "build_transcriber", lambda cfg: heard)
    return heard


def _record() -> list[dict]:
    path = emplog.log_path()
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    # Finding #305: every dictation now also ends with a ``never_shown`` judgment
    # line; these tests are about the dictation lines.
    return [line for line in lines if line.get("kind") != "verdict"]


def test_a_swedish_wav_in_translated_mode_prints_english_and_writes_sv_to_en(
    engine: _FakeAnthropicModule,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    heard = _hear(monkeypatch, language="sv", text=_SWEDISH)
    wav = _write_wav(tmp_path / "swedish.wav")

    code = dictate_cli.main(["--mode", "translated", "--wav", str(wav)])

    assert code == dictate_cli.EXIT_OK
    assert capsys.readouterr().out.strip() == _ENGLISH
    assert heard.calls == 1
    (line,) = _record()
    assert line["mode"] == "translated"
    assert line["language"] == "sv"
    assert line["target_language"] == "en"
    assert line["raw_text"] == _SWEDISH
    assert line["cleaned_text"] == _ENGLISH
    assert line["whisper_model"] == SECOND_PASS_MODEL
    sent = engine.requests[0]
    assert "Translate the text between the markers into English." in sent["messages"][0]["content"]
    assert "dictation translation tool" in sent["system"]


def test_the_same_wav_in_cleaned_mode_is_not_translated(
    engine: _FakeAnthropicModule,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    engine.reply = "Jag tänkte att vi skulle ses klockan 40 på fredag."
    _hear(monkeypatch, language="sv", text=_SWEDISH)
    wav = _write_wav(tmp_path / "swedish.wav")

    assert dictate_cli.main(["--mode", "cleaned", "--wav", str(wav)]) == dictate_cli.EXIT_OK

    (line,) = _record()
    assert line["mode"] == "cleaned"
    assert line["target_language"] is None
    assert "Städa texten" in engine.requests[0]["messages"][0]["content"]


def test_german_in_translated_mode_is_printed_raw_with_the_card_and_never_sent(
    engine: _FakeAnthropicModule,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _hear(monkeypatch, language="de", text="guten tag alle zusammen")
    wav = _write_wav(tmp_path / "german.wav")

    assert dictate_cli.main(["--mode", "translated", "--wav", str(wav)]) == dictate_cli.EXIT_OK

    captured = capsys.readouterr()
    assert captured.out.strip() == "guten tag alle zusammen"
    assert "Cleanup was skipped" in captured.err
    assert engine.requests == []
    (line,) = _record()
    assert line["target_language"] is None
    assert cleanup.NO_PROMPT_REASON in line["fallback_reason"]


def test_a_wav_needs_a_mode(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as stopped:
        dictate_cli.main(["--wav", str(tmp_path / "a.wav")])

    assert stopped.value.code != 0
    assert "--wav needs --mode" in capsys.readouterr().err


def test_a_recording_in_another_format_is_refused_not_guessed_at(
    engine: _FakeAnthropicModule,  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _hear(monkeypatch, language="sv", text=_SWEDISH)
    wav = _write_wav(tmp_path / "fast.wav", rate=44_100)

    assert dictate_cli.main(["--mode", "translated", "--wav", str(wav)]) == dictate_cli.EXIT_FAILURE
    assert not emplog.log_path().exists()


def test_without_a_mode_the_tool_is_the_listening_tool_it_was() -> None:
    args = dictate_cli._parse_args([])

    assert args.mode is None
    assert args.wav is None
