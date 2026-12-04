"""Evidence for ticket #262: two sentences that said something untrue.

README's tray paragraph counted two greyed menu lines after issue #57 added a
third (the chosen microphone is missing and the system default is in use), and
the recorder's cap warning claimed the dictation *is being ended* even when the
daemon, told of the cap, has no dictation to end.  Both checks read text and
fail when the sentence they guard is put back.  No network, no process, no
desktop.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pytest

from tersio.audio import Recorder
from tests.test_audio import _installed, fake_sd  # noqa: F401  (fixture)

REPO = Path(__file__).resolve().parent.parent
README = (REPO / "README.md").read_text(encoding="utf-8")


def _tray_paragraph() -> str:
    """The README paragraph that opens with the tray icon."""
    for paragraph in README.split("\n\n"):
        if paragraph.startswith("**The tray icon**"):
            return paragraph
    raise AssertionError("README has no paragraph opening with **The tray icon**")


def _greyed_conditional_sentence() -> str:
    """The sentence naming the greyed lines that show only while they are true."""
    match = re.search(
        r"[^.]*greyed lines show only while they are true[^.]*\.",
        _tray_paragraph(),
    )
    assert match, "the tray paragraph no longer says which greyed lines are conditional"
    return match.group(0)


def test_the_tray_paragraph_counts_three_conditional_greyed_lines() -> None:
    sentence = _greyed_conditional_sentence()
    assert sentence.lstrip().startswith("Three more greyed lines"), sentence


def test_the_tray_paragraph_names_the_microphone_fallback_line() -> None:
    sentence = _greyed_conditional_sentence().lower()
    assert "microphone" in sentence and "system default" in sentence, sentence


def test_the_tray_paragraph_still_names_the_other_two_conditional_lines() -> None:
    sentence = _greyed_conditional_sentence()
    assert "Cleaned dictation is off" in sentence
    assert "shortcut that is still missing" in sentence


def test_the_cap_warning_does_not_claim_an_ending_it_cannot_know_happened(
    fake_sd,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The recorder only knows it asked; the daemon says what it then did."""
    rec = Recorder(max_seconds=2 / 16_000, on_cap=lambda: None)
    rec.start()
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        for _ in range(10):
            _installed(fake_sd).deliver([0.1])
    rec.stop()
    assert "no longer capturing" in caplog.text
    assert "is being ended" not in caplog.text
    assert "will end the dictation" in caplog.text
