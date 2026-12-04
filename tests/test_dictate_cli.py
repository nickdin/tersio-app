"""The command-line loop, with the microphone and the model replaced.

Only the loop is tested — what starts a recording, what stops one, and what
ends the session.  The recording and the transcription have their own files.
"""

from __future__ import annotations

import numpy as np
import pytest

from tersio import dictate_cli
from tersio.transcribe import Transcription


#: Distinct from None, which is a Recorder's real "nothing was captured" answer
#: and has to stay reachable from a test.
_ONE_SECOND = object()


class FakeRecorder:
    """Counts rounds and hands back a fixed second of audio."""

    sample_rate = 16_000

    def __init__(self, audio: object = _ONE_SECOND) -> None:
        self.audio = (
            np.zeros(16_000, dtype=np.float32) if audio is _ONE_SECOND else audio
        )
        self.starts = 0
        self.closed = False

    def start(self) -> None:
        self.starts += 1

    def stop(self) -> np.ndarray | None:
        return self.audio

    def close(self) -> None:
        self.closed = True


class FakeTranscriber:
    def __init__(self, text: str = "hej") -> None:
        self.text = text
        self.calls = 0

    def transcribe(self, audio: np.ndarray) -> Transcription:  # noqa: ARG002
        self.calls += 1
        return Transcription(self.text, language="sv")


def _answers(monkeypatch: pytest.MonkeyPatch, answers: list[str]) -> None:
    """Feed *answers* to `input()` in order; EOFError once they run out."""
    queue = list(answers)

    def fake_input(prompt: str = "") -> str:  # noqa: ARG001
        if not queue:
            raise EOFError
        return queue.pop(0)

    monkeypatch.setattr("builtins.input", fake_input)


def test_quitting_at_the_stop_prompt_ends_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The banner says "Type q to quit"; it must mean it at both prompts.

    Before this was fixed, `q` at the stop prompt stopped the recording and then
    dropped straight back into the loop as though Enter had been pressed.
    """
    # One round consumes exactly one answer: the stop prompt's.
    _answers(monkeypatch, ["q"])
    recorder, transcriber = FakeRecorder(), FakeTranscriber()

    assert dictate_cli._one_round(recorder, transcriber) is False
    assert recorder.starts == 1


def test_quitting_still_transcribes_what_was_already_said(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """They have already spoken. Throwing the sentence away is the wrong read of q."""
    _answers(monkeypatch, ["q"])
    transcriber = FakeTranscriber("det här ska ändå skrivas ut")

    dictate_cli._one_round(FakeRecorder(), transcriber)

    assert transcriber.calls == 1
    assert "det här ska ändå skrivas ut" in capsys.readouterr().out


def test_enter_at_the_stop_prompt_keeps_the_session_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _answers(monkeypatch, [""])
    assert dictate_cli._one_round(FakeRecorder(), FakeTranscriber()) is True


def test_a_recording_with_no_audio_says_so_and_carries_on(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _answers(monkeypatch, [""])
    transcriber = FakeTranscriber()

    assert dictate_cli._one_round(FakeRecorder(audio=None), transcriber) is True
    assert "nothing was captured" in capsys.readouterr().out
    assert transcriber.calls == 0


def test_silence_is_reported_as_nothing_heard(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """An empty transcription is a real outcome, not a failure."""
    _answers(monkeypatch, [""])
    assert dictate_cli._one_round(FakeRecorder(), FakeTranscriber("")) is True
    assert "nothing was heard" in capsys.readouterr().out


def test_a_closed_stdin_ends_the_session_rather_than_crashing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ctrl+D, or the command being run from a pipe that has run dry."""
    _answers(monkeypatch, [])
    assert dictate_cli._prompt("anything ") is False
