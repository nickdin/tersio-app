"""A settings file that cannot be used is described in words, never by a Python class (GitHub issue #434).

#386 made the profile window show an exception's own message instead of its
class name.  The message itself was still built with a class name in it, in
three places: ``read_settings_for_update`` and the profile reading in
:mod:`tersio.config` (both say what a file holds with ``type(data).__name__``),
and the profile window's own reading (the same words, and a ``TypeError``
prefixed by :func:`tersio.exception_text.exception_text`).

Each test writes a file that cannot be used, drives the real reading to the
refusal and reads what a person would read.  A file that does not parse is
described in the parser's own words; a file whose top level is not an object
says so in plain words.  The log line beside the window keeps the class name.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import pytest

from tersio import config, profile_window, tray
from tersio.config import ConfigNotUpdatable, config_path
from tersio.profile_edit import ProfileEditor
from tersio.profile_window import ProfileWindow

#: Python's own names for the types a JSON file can hold.  A person who reads
#: any of them in the message is reading code.
_PYTHON_TYPE_NAMES = re.compile(r"\b(list|dict|str|int|float|bool|NoneType)\b")

#: Files whose top level is a value but not an object.
_NOT_OBJECTS = ["[]", '"text"', "3", "null", "true"]

_UNPARSEABLE = '{"profiles": ['


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test here may read or write the user's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


class _Drawing:
    """Stands in for the profile window's drawing: keeps what it is shown."""

    def __init__(self, editor: ProfileEditor) -> None:
        self.editor = editor

    def show(self, content) -> None:  # noqa: ANN001
        pass


def _put(text: str) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _the_parsers_own_words(text: str) -> str:
    with pytest.raises(json.JSONDecodeError) as caught:
        json.loads(text)
    return str(caught.value)


def _problem_line_of_the_window(monkeypatch: pytest.MonkeyPatch) -> str:
    """What the window's problem line says for the file now on disk."""
    shown: list = []
    monkeypatch.setattr(profile_window, "_import_window", lambda: _Drawing)
    monkeypatch.setattr(_Drawing, "show", lambda self, content: shown.append(content))
    ProfileWindow(cleanup=tray.CleanupState()).open()
    return shown[0].problem


def _refusal_of_read_settings_for_update() -> str:
    with pytest.raises(ConfigNotUpdatable) as refused:
        config.read_settings_for_update(config_path())
    return str(refused.value)


def _refusal_of_the_profile_reading() -> str:
    with pytest.raises(ConfigNotUpdatable) as refused:
        config.read_profile_names(config_path())
    return str(refused.value)


def _refusal_of_switching_profile() -> str:
    with pytest.raises(ConfigNotUpdatable) as refused:
        config.write_active_profile("Standard", path=config_path())
    return str(refused.value)


_ROADS = [
    pytest.param(_refusal_of_read_settings_for_update, id="read_settings_for_update"),
    pytest.param(_refusal_of_the_profile_reading, id="the profile reading"),
    pytest.param(_refusal_of_switching_profile, id="switching the active profile"),
]


def _without_the_path(message: str, path: Path) -> str:
    """The message with the file's path taken out: a temporary folder is named
    after the test that made it, and that name may hold ``list``."""
    assert str(path) in message, "the message names the file"
    return message.replace(str(path), "<the file>")


# ---------------------------------------------------------------------------
# A file that does not parse
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("road", _ROADS)
def test_an_unparseable_file_is_refused_with_the_parsers_words_and_no_class(road) -> None:  # noqa: ANN001
    path = _put(_UNPARSEABLE)

    said = _without_the_path(road(), path)

    assert _the_parsers_own_words(_UNPARSEABLE) in said
    assert "not valid settings" in said or "could not be read as settings" in said
    assert "JSONDecodeError" not in said
    assert "Error:" not in said


def test_the_windows_problem_line_for_an_unparseable_file_has_no_class_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _put(_UNPARSEABLE)

    said = _without_the_path(_problem_line_of_the_window(monkeypatch), path)

    assert _the_parsers_own_words(_UNPARSEABLE) in said
    assert "JSONDecodeError" not in said
    assert "Error:" not in said


# ---------------------------------------------------------------------------
# A file whose top level is not an object
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", _NOT_OBJECTS)
@pytest.mark.parametrize("road", _ROADS)
def test_a_file_that_is_not_an_object_says_so_in_words_not_in_python_types(
    road, text: str  # noqa: ANN001
) -> None:
    path = _put(text)

    said = _without_the_path(road(), path)

    assert "object" in said
    assert _PYTHON_TYPE_NAMES.search(said) is None, said


@pytest.mark.parametrize("text", _NOT_OBJECTS)
def test_the_windows_problem_line_for_a_file_that_is_not_an_object_has_no_python_type(
    monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    path = _put(text)

    said = _without_the_path(_problem_line_of_the_window(monkeypatch), path)

    assert "object" in said
    assert _PYTHON_TYPE_NAMES.search(said) is None, said


# ---------------------------------------------------------------------------
# The log keeps the class name
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", [_UNPARSEABLE, "[]"])
def test_the_log_line_beside_the_window_still_names_the_class(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, text: str
) -> None:
    _put(text)

    with caplog.at_level(logging.ERROR):
        _problem_line_of_the_window(monkeypatch)

    assert "ConfigNotUpdatable: " in caplog.text


# ---------------------------------------------------------------------------
# The log keeps what the message leaves out (GitHub issues #458, #459, #460)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "named"), [(_UNPARSEABLE, "JSONDecodeError"), ("[]", "Python list")]
)
def test_the_tray_logs_the_class_the_message_leaves_out(
    caplog: pytest.LogCaptureFixture, text: str, named: str
) -> None:
    import asyncio

    path = _put(text)

    with caplog.at_level(logging.WARNING):
        asyncio.run(tray.ProfileList(path).reread())

    record = " ".join(r.getMessage() for r in caplog.records)
    assert "the tray menu cannot list the profiles" in record
    assert named in record


def _a_file_nested_too_deeply() -> Path:
    return _put("[" * 100_000 + "]" * 100_000)


def test_a_file_nested_too_deeply_is_refused_when_read_for_an_update() -> None:
    path = _a_file_nested_too_deeply()

    said = _refusal_of_read_settings_for_update()

    assert "nested too deeply" in said
    assert str(path) in said


def test_the_setup_command_refuses_a_file_nested_too_deeply_without_a_traceback() -> None:
    from tersio import setup_cli

    _a_file_nested_too_deeply()

    with pytest.raises(setup_cli._Refused) as refused:
        setup_cli._run()

    assert str(refused.value).startswith("Nothing was changed. ")
    assert "nested too deeply" in str(refused.value)


@pytest.mark.parametrize("text", _NOT_OBJECTS)
def test_the_repair_card_names_no_python_type_for_a_file_that_is_not_an_object(
    text: str,
) -> None:
    path = _put(text)

    cfg = config.Config.load(path)

    [repair] = [r for r in cfg.repairs if r.setting == "config.json"]
    sentence = repair.sentence()
    assert not _PYTHON_TYPE_NAMES.search(sentence.replace(str(path), "<the file>"))
    assert "not a JSON object" not in sentence
