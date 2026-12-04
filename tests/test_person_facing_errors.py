"""Text a person reads shows an error's own message, never its class name (GitHub issue #386).

``exception_text`` puts the Python class in front of the message, which is right
for a log line and means nothing to someone reading a window.  Every site that
builds text a person reads uses ``exception_message`` instead, and the log line
beside each one keeps the class name.

Each test drives the real code to the failure and reads what the person would
read, then reads the log beside it.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from tersio import exception_text as exception_text_module
from tersio import mirror, profile_edit, profile_window, tray
from tersio.config import Config, LockedProfile, Profile, config_path
from tersio.profile_edit import ProfileEditor
from tersio.profile_window import ProfileWindow, view


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test here may read or write the user's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


class _Drawing:
    """Stands in for the profile window's drawing: keeps what it is shown."""

    def __init__(self, editor: ProfileEditor) -> None:
        self.editor = editor
        self.shown: list = []

    def show(self, content) -> None:  # noqa: ANN001
        self.shown.append(content)


def _put_settings() -> None:
    standard = {
        "name": "Standard",
        "polish": 1,
        "written_language": 1,
        "freedom": 0,
        "structure": 0,
        "emoji": 0,
        "addition_swedish": "",
        "addition_english": "",
    }
    formell = {**standard, "name": "Formell", "polish": 2, "freedom": 2}
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "cleanup_model": "claude-haiku-4-5",
                "profiles": [standard, formell],
                "active_profile": "Formell",
            },
            indent=4,
        ),
        encoding="utf-8",
    )


def _opened(monkeypatch: pytest.MonkeyPatch) -> ProfileEditor:
    monkeypatch.setattr(profile_window, "_import_window", lambda: _Drawing)
    window = ProfileWindow(cleanup=tray.CleanupState())
    window.open()
    return window.editor


# ---------------------------------------------------------------------------
# The helper
# ---------------------------------------------------------------------------


def test_the_message_is_the_exceptions_own_words() -> None:
    said = exception_text_module.exception_message(OSError(28, "No space left on device"))

    assert said == "[Errno 28] No space left on device"


def test_an_exception_with_no_message_still_names_its_cause() -> None:
    """A class name says more than nothing (the ticket's own decision)."""
    assert exception_text_module.exception_message(OSError()) == "OSError"


def test_an_exception_whose_message_cannot_be_read_still_names_its_cause() -> None:
    class Unprintable(Exception):
        def __str__(self) -> str:
            raise RuntimeError("no")

    assert exception_text_module.exception_message(Unprintable()) == "Unprintable"


# ---------------------------------------------------------------------------
# The profile window
# ---------------------------------------------------------------------------


def test_the_windows_line_for_a_missing_file_has_no_class_name_and_the_log_has(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _put_settings()
    config_path().unlink()
    monkeypatch.setattr(profile_window, "_import_window", lambda: _Drawing)
    shown: list = []
    monkeypatch.setattr(_Drawing, "show", lambda self, content: shown.append(content))

    with caplog.at_level(logging.ERROR):
        ProfileWindow(cleanup=tray.CleanupState()).open()

    assert "ConfigNotUpdatable" not in shown[0].problem
    assert "ConfigNotUpdatable: " in caplog.text


def test_reload_after_the_file_went_away_says_why_without_a_class_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put_settings()
    editor = _opened(monkeypatch)
    config_path().unlink()

    assert editor.reload() is False

    assert "is missing" in editor.notice
    assert "ConfigNotUpdatable" not in editor.notice


def test_a_prompt_that_cannot_be_built_says_so_without_a_class_name(
    caplog: pytest.LogCaptureFixture,
) -> None:
    profile = Profile(name="Hand", freedom="2")  # type: ignore[arg-type]
    cfg = Config(profiles=[profile], active_profile="Hand")

    with caplog.at_level(logging.ERROR):
        shown = view(cfg, tray.CleanupState()).profiles[0]

    said = shown.prompts[0].text
    assert said.startswith("This prompt cannot be built: ")
    assert "TypeError" not in said
    assert "TypeError: " in caplog.text


# ---------------------------------------------------------------------------
# The editor's notices
# ---------------------------------------------------------------------------


def test_a_save_that_ran_out_of_room_says_so_in_the_errors_own_words(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _put_settings()
    editor = _opened(monkeypatch)
    editor.set_dial("polish", "Hard")

    def no_room(*_args: object, **_kwargs: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(profile_edit, "write_profiles", no_room)
    with caplog.at_level(logging.ERROR):
        assert editor.save() is False

    assert editor.notice == "Not saved: [Errno 28] No space left on device. Your edits are still here."
    assert "OSError: [Errno 28] No space left on device" in caplog.text


def test_a_change_the_writer_refused_says_so_without_a_class_name(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _put_settings()
    editor = _opened(monkeypatch)
    assert editor.request_profile(1)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise LockedProfile("Standard is locked, and nothing in it can change")

    monkeypatch.setattr(profile_edit, "write_profiles", refuse)
    with caplog.at_level(logging.ERROR):
        assert editor.rename("Annan") is False

    assert editor.notice == "Nothing was changed: Standard is locked, and nothing in it can change."
    assert "LockedProfile: " in caplog.text


# ---------------------------------------------------------------------------
# The mirror page
# ---------------------------------------------------------------------------


def test_a_read_failure_with_a_message_has_no_class_name_on_the_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from datetime import datetime, timezone

    record = tmp_path / "empirics.jsonl"
    record.write_text("")

    def refuse(self: Path, *args: object, **kwargs: object) -> str:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_text", refuse)
    with caplog.at_level(logging.ERROR):
        page = mirror.build_page(
            record=record,
            page=tmp_path / "mirror.html",
            now=datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc),
        )
    monkeypatch.undo()  # the page itself is read back through the real read_text

    text = page.read_text()
    assert "could not be read: [Errno 13] Permission denied" in text
    assert "PermissionError" not in text
    assert "PermissionError: [Errno 13] Permission denied" in caplog.text
