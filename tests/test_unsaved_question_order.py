"""The unsaved-edits question names its choices in the buttons' order (GitHub
issue #512, Nicklas's decision of 2026-12-03 in #477 step 7).

The buttons beside the question read Stay, Discard, Save; the sentence says
"Stay, discard them, or save them?".  Each road that raises the question is
driven on a real :class:`tersio.profile_edit.ProfileEditor`, reached through a
real :class:`tersio.profile_window.ProfileWindow` over a settings file in the
test's own folder, with only the drawing replaced, and the sentence is compared
with a literal: a test that formatted ``UNSAVED_QUESTION`` itself would pass
whatever the sentence said.

Each test is red when the sentence is put back as it was ("Save them, discard
them, or stay?").  Every road reads the one ``ProfileEditor.question``, so no
road can build a sentence of its own; what a test catches is the sentence on
that road differing from the one the buttons' order asks for.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from tersio import profile_window, tray
from tersio.cleanup import SWEDISH
from tersio.config import config_path
from tersio.profile_edit import ANSWERS, ProfileEditor
from tersio.profile_window import ProfileWindow
from tersio.tray import QUIT_ITEM, Pause, Tray

THE_SENTENCE = "Formell has unsaved edits. Stay, discard them, or save them?"


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test here may read or write the user's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


class _Drawing:
    """Stands in for the drawing: keeps the question on screen each time it is
    asked to show."""

    instances: "list[_Drawing]" = []

    def __init__(self, editor: ProfileEditor) -> None:
        self.editor = editor
        self.questions: "list[str | None]" = []
        _Drawing.instances.append(self)

    def show(self, content) -> None:  # noqa: ANN001
        self.questions.append(self.editor.question)


def _profile(name: str, polish: int) -> dict:
    return {
        "name": name,
        "polish": polish,
        "written_language": 1,
        "freedom": 0,
        "structure": 0,
        "emoji": 0,
        "addition_swedish": "",
        "addition_english": "",
    }


def _window_on_formell(
    monkeypatch: pytest.MonkeyPatch,
) -> "tuple[ProfileWindow, ProfileEditor]":
    _Drawing.instances = []
    monkeypatch.setattr(profile_window, "_import_window", lambda: _Drawing)
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "cleanup_model": "claude-haiku-4-5",
                "profiles": [_profile("Standard", 1), _profile("Formell", 2)],
                "active_profile": "Formell",
            },
            indent=4,
        ),
        encoding="utf-8",
    )
    window = ProfileWindow(cleanup=tray.CleanupState())
    window.open()
    assert window.editor.request_profile(1)
    assert window.editor.profile.name == "Formell"
    window.editor.set_dial("polish", "Hard")
    window.editor.set_addition(SWEDISH, "Skriv Åsa med å.")
    assert window.editor.dirty
    return window, window.editor


def test_leaving_for_another_profile_asks_in_the_buttons_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red when the sentence names Save first again: what this road leaves in
    ``editor.question`` then differs from the one the buttons' order asks for."""
    _, editor = _window_on_formell(monkeypatch)

    assert editor.request_profile(0) is False

    assert editor.question == THE_SENTENCE


def test_closing_the_window_asks_in_the_buttons_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red when the sentence names Save first again: what this road leaves in
    ``editor.question`` then differs from the one the buttons' order asks for."""
    _, editor = _window_on_formell(monkeypatch)

    assert editor.request_close() is False

    assert editor.question == THE_SENTENCE


def test_quit_in_the_tray_asks_in_the_buttons_order_and_draws_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red when the sentence names Save first again: what the tray's road leaves
    in ``editor.question``, and what the drawing was handed, then differ from the
    one the buttons' order asks for."""
    window, editor = _window_on_formell(monkeypatch)
    stops: "list[int]" = []

    async def click_quit() -> None:
        obj = Tray(
            pause=Pause(), stop=lambda: stops.append(1), ask_to_quit=window.ask_to_quit
        )
        await obj.clicked(QUIT_ITEM)

    asyncio.run(click_quit())

    assert stops == []
    assert editor.question == THE_SENTENCE
    # The drawing here is a stand-in that records ``editor.question`` itself,
    # so this checks the sentence the drawing was handed, not what a real
    # drawing put on the screen.
    assert _Drawing.instances[0].questions[-1] == THE_SENTENCE


def test_the_sentence_names_the_answers_in_the_order_the_buttons_stand(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sentence's three choices come in the order of the three buttons:
    Stay, Discard, Save.  Red when the sentence or the buttons' order is
    changed without the other, and also when both change together: the
    expected list of answers is written out in the test."""
    _, editor = _window_on_formell(monkeypatch)
    editor.request_close()

    words = [words for _, words in ANSWERS]
    assert words == ["Stay", "Discard", "Save"]
    sentence = editor.question
    assert sentence is not None
    # Only the choices are searched: "unsaved" holds "save" before they begin.
    choices = sentence.split("edits.", 1)[1].lower()
    places = [choices.index(word.lower()) for word in words]
    assert places == sorted(places)
