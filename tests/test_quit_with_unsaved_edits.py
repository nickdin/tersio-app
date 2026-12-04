"""Choosing *Quit* in the tray with unsaved profile edits asks first (GitHub
issue #379).

The road is driven the way the program drives it: a real
:class:`tersio.tray.Tray` clicked on *Quit*, handed the real
:class:`tersio.profile_window.ProfileWindow`'s ``ask_to_quit``, over a real
settings file in the test's own folder, with only the drawing replaced.  The
answer is given on a thread that is not the event loop's, as the GTK thread
gives it, and ``stop`` is a list or an :class:`asyncio.Event`, as in the daemon.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path

import pytest

from tersio import profile_window, tray
from tersio.cleanup import SWEDISH
from tersio.config import config_path
from tersio.profile_edit import (
    CHANGED_NOTE,
    DELETE,
    DISCARD,
    KEEP,
    SAVE,
    STAY,
    UNSAVED_QUESTION,
    ProfileEditor,
)
from tersio.profile_window import ProfileWindow
from tersio.tray import PAUSE_ITEM, QUIT_ITEM, Pause, Tray


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test here may read or write the user's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


class _Drawing:
    """Stands in for the drawing: keeps what it was asked to show and the
    question on screen each time, and fails when told to."""

    fail: "Exception | None" = None
    instances: "list[_Drawing]" = []

    def __init__(self, editor: ProfileEditor) -> None:
        self.editor = editor
        self.shown: list = []
        self.questions: "list[str | None]" = []
        _Drawing.instances.append(self)

    def show(self, content) -> None:  # noqa: ANN001
        if _Drawing.fail is not None:
            raise _Drawing.fail
        self.shown.append(content)
        self.questions.append(self.editor.question)


@pytest.fixture(autouse=True)
def _drawing(monkeypatch: pytest.MonkeyPatch) -> "type[_Drawing]":
    _Drawing.fail = None
    _Drawing.instances = []
    monkeypatch.setattr(profile_window, "_import_window", lambda: _Drawing)
    return _Drawing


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


def _put() -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "cleanup_model": "claude-haiku-4-5",
                "profiles": [
                    _profile("Standard", 1),
                    _profile("Formell", 2),
                    _profile("Vardaglig", 0),
                ],
                "active_profile": "Formell",
            },
            indent=4,
        ),
        encoding="utf-8",
    )


def _edit(editor: ProfileEditor) -> None:
    editor.set_dial("polish", "Hard")
    editor.set_addition(SWEDISH, "Skriv Åsa med å.")


def _window_on_formell() -> "tuple[ProfileWindow, ProfileEditor]":
    _put()
    window = ProfileWindow(cleanup=tray.CleanupState())
    window.open()
    assert window.editor.request_profile(1)
    assert window.editor.profile.name == "Formell"
    return window, window.editor


class _Stops:
    """What ``stop`` is, for a test that counts it.  Remembers what the settings
    file said when it was called, so *Save, then quit* is an order."""

    def __init__(self) -> None:
        self.calls = 0
        self.file_when_called: "list[bytes]" = []

    def __call__(self) -> None:
        self.calls += 1
        self.file_when_called.append(config_path().read_bytes())


async def _scenario(
    window: "ProfileWindow | None", stop, *, answer: "str | None" = None  # noqa: ANN001
) -> "bool | None":
    """Click *Quit* on a real tray, then answer the question on a thread that is
    not the loop's.  Returns what ``answer`` returned, after the loop has run
    whatever the answer handed it."""
    obj = Tray(
        pause=Pause(),
        stop=stop,
        ask_to_quit=None if window is None else window.ask_to_quit,
    )
    await obj.clicked(QUIT_ITEM)
    if answer is None:
        return None
    result = await asyncio.to_thread(window.editor.answer, answer)
    # A quit the answer ended in is scheduled before the thread returns, so it
    # has run by now; the short wait shows nothing else is coming.
    await asyncio.sleep(0.05)
    return result


def _run(window, stop, *, answer=None):  # noqa: ANN001, ANN202
    return asyncio.run(_scenario(window, stop, answer=answer))


# ---------------------------------------------------------------------------
# Quit with nothing to ask
# ---------------------------------------------------------------------------


def test_quit_with_no_unsaved_edits_stops_once_and_asks_nothing() -> None:
    window, editor = _window_on_formell()
    drawn_before = len(_Drawing.instances[0].shown)
    stops = _Stops()

    _run(window, stops)

    assert stops.calls == 1
    assert editor.question is None
    assert len(_Drawing.instances[0].shown) == drawn_before


def test_quit_with_a_window_never_opened_stops_once_and_draws_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    built: list[bool] = []

    def refuse() -> type:
        built.append(True)
        raise AssertionError("the window must not be built just to quit")

    monkeypatch.setattr(profile_window, "_import_window", refuse)
    window = ProfileWindow(cleanup=tray.CleanupState())
    calls: list[bool] = []

    with caplog.at_level(logging.WARNING):
        _run(window, lambda: calls.append(True))

    assert calls == [True]
    assert built == []
    # No "could not ask, quitting anyway" either: nothing was asked.
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []
    assert window.editor.question is None


def test_a_tray_with_no_window_quits_at_once() -> None:
    calls: list[bool] = []

    _run(None, lambda: calls.append(True))

    assert calls == [True]


def test_a_pending_delete_question_with_no_edits_does_not_block_quit() -> None:
    window, editor = _window_on_formell()
    editor.request_delete()
    assert editor.question is not None
    stops = _Stops()

    _run(window, stops)

    assert stops.calls == 1


# ---------------------------------------------------------------------------
# Quit with unsaved edits asks
# ---------------------------------------------------------------------------


def test_quit_with_unsaved_edits_does_not_stop_and_asks_for_the_profile_shown() -> None:
    window, editor = _window_on_formell()
    _edit(editor)
    stops = _Stops()
    shown_before = len(_Drawing.instances[0].shown)

    _run(window, stops)

    assert stops.calls == 0
    assert editor.question == UNSAVED_QUESTION.format(name="Formell")
    # The window was brought forward with the question already on it.
    drawing = _Drawing.instances[0]
    assert len(drawing.shown) == shown_before + 1
    assert drawing.questions[-1] == UNSAVED_QUESTION.format(name="Formell")
    assert editor.dirty is True


def test_save_writes_the_file_and_then_stops() -> None:
    window, editor = _window_on_formell()
    before = config_path().read_bytes()
    _edit(editor)
    stops = _Stops()

    _run(window, stops, answer=SAVE)

    assert stops.calls == 1
    # The file was already written when stop was called.
    assert stops.file_when_called[0] != before
    saved = json.loads(stops.file_when_called[0])
    formell = next(p for p in saved["profiles"] if p["name"] == "Formell")
    assert formell["polish"] == 3
    assert formell["addition_swedish"] == "Skriv Åsa med å."
    assert editor.dirty is False


def test_discard_drops_the_edits_writes_nothing_and_then_stops() -> None:
    window, editor = _window_on_formell()
    before = config_path().read_bytes()
    polish_in_the_file = editor.dial("polish")
    _edit(editor)
    assert editor.dial("polish") != polish_in_the_file
    stops = _Stops()

    _run(window, stops, answer=DISCARD)

    assert stops.calls == 1
    assert stops.file_when_called[0] == before
    assert editor.dirty is False
    assert editor.dial("polish") == polish_in_the_file
    assert editor.question is None


def test_stay_calls_nothing_and_keeps_the_edits() -> None:
    window, editor = _window_on_formell()
    before = config_path().read_bytes()
    _edit(editor)
    stops = _Stops()

    _run(window, stops, answer=STAY)

    assert stops.calls == 0
    assert editor.dirty is True
    assert editor.dial("polish") == "Hard"
    assert editor.question is None
    assert config_path().read_bytes() == before


def test_a_save_that_fails_does_not_stop_and_keeps_the_edits_and_the_notice() -> None:
    window, editor = _window_on_formell()
    _edit(editor)
    # Something else changes the file after the window read it.  #390: a
    # newline added at the end is no change in what the file holds, so the
    # change made here is a value.
    on_disk = json.loads(config_path().read_text(encoding="utf-8"))
    on_disk["sounds"] = not on_disk.get("sounds", True)
    config_path().write_text(json.dumps(on_disk), encoding="utf-8")
    changed = config_path().read_bytes()
    stops = _Stops()

    _run(window, stops, answer=SAVE)

    assert stops.calls == 0
    assert editor.dirty is True
    assert editor.dial("polish") == "Hard"
    assert editor.notice == CHANGED_NOTE
    assert config_path().read_bytes() == changed


# ---------------------------------------------------------------------------
# Another question already pending
# ---------------------------------------------------------------------------


def test_quit_while_a_close_question_is_pending_makes_it_the_quit_question() -> None:
    window, editor = _window_on_formell()
    _edit(editor)
    assert editor.request_close() is False
    stops = _Stops()

    window_to_close = _run(window, stops, answer=DISCARD)

    assert stops.calls == 1
    # Discard led to quitting, not to closing the window.
    assert window_to_close is False


def test_quit_while_a_switch_question_is_pending_makes_it_the_quit_question() -> None:
    window, editor = _window_on_formell()
    _edit(editor)
    assert editor.request_profile(2) is False
    stops = _Stops()

    _run(window, stops, answer=DISCARD)

    assert stops.calls == 1
    # Discard led to quitting, not to showing the other profile.
    assert editor.profile.name == "Formell"


# ---------------------------------------------------------------------------
# A window that cannot be drawn
# ---------------------------------------------------------------------------


def test_when_the_window_cannot_be_drawn_quit_stops_and_a_warning_names_the_profile(
    caplog: pytest.LogCaptureFixture,
) -> None:
    window, editor = _window_on_formell()
    _edit(editor)
    _Drawing.fail = RuntimeError("no display")
    stops = _Stops()

    with caplog.at_level(logging.WARNING):
        _run(window, stops)

    assert stops.calls == 1
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "'Formell'" in warnings[0].getMessage()
    assert "no display" in warnings[0].getMessage()


# ---------------------------------------------------------------------------
# The answer reaches stop on the event loop
# ---------------------------------------------------------------------------


def test_an_answer_given_on_another_thread_reaches_stop_on_the_loop() -> None:
    window, editor = _window_on_formell()
    _edit(editor)
    outcome: dict = {}

    async def main() -> None:
        outcome["loop"] = threading.get_ident()
        event = asyncio.Event()
        seen: list[int] = []

        def stop() -> None:
            seen.append(threading.get_ident())
            event.set()

        obj = Tray(pause=Pause(), stop=stop, ask_to_quit=window.ask_to_quit)
        await obj.clicked(QUIT_ITEM)
        assert not event.is_set()
        answered: dict = {}

        def answer() -> None:
            answered["thread"] = threading.get_ident()
            editor.answer(DISCARD)

        thread = threading.Thread(target=answer)
        thread.start()
        # ``run`` waits on this event: a quit that did not wake the loop would
        # leave it waiting.
        await asyncio.wait_for(event.wait(), 2)
        thread.join()
        outcome["seen"] = seen
        outcome["answered_on"] = answered["thread"]

    asyncio.run(main())

    assert outcome["answered_on"] != outcome["loop"]
    assert outcome["seen"] == [outcome["loop"]]


def test_a_held_quit_leaves_the_tray_working() -> None:
    window, editor = _window_on_formell()
    _edit(editor)
    pause = Pause()
    stops = _Stops()
    obj = Tray(pause=pause, stop=stops, ask_to_quit=window.ask_to_quit)

    async def main() -> None:
        await obj.clicked(QUIT_ITEM)
        await obj.clicked(PAUSE_ITEM)

    asyncio.run(main())

    assert stops.calls == 0
    assert pause.paused is True


# ---------------------------------------------------------------------------
# An answer to a question that is not the one asked (#411)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("stale", [KEEP, DELETE])
def test_an_answer_about_a_delete_does_not_answer_the_quit_question(stale: str) -> None:
    """Only Discard discards and quits.  A Keep or Delete that reaches the quit
    question (a stale button) does nothing and leaves the question standing."""
    window, editor = _window_on_formell()
    _edit(editor)
    quits: list[bool] = []
    assert editor.request_quit(lambda: quits.append(True)) is False
    question = editor.question
    assert question == UNSAVED_QUESTION.format(name="Formell")
    before = config_path().read_bytes()

    window_to_close = editor.answer(stale)

    assert window_to_close is False
    assert quits == []
    assert editor.dirty is True
    assert editor.dial("polish") == "Hard"
    assert editor.question == question
    assert config_path().read_bytes() == before
    # The question still stands, so the real answer still works.
    editor.answer(DISCARD)
    assert quits == [True]
    assert editor.dirty is False
