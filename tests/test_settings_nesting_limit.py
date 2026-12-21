"""Tersio refuses a settings file nested past 1,000 levels, on every Python (GitHub issue #556).

Whether Python's own JSON parser gives up on a deep file depends on the Python
and the machine (3.13 at depth 9,999; 3.14 only when the C stack runs out, at
65,166 on one machine and past 100,000 on another).  Tersio therefore sets its
own limit, 1,000 levels, and every reading of the settings file applies it and
refuses a deeper file with the words *nested too deeply*.

A file nested 2,000 deep parses on every Python this project runs on, so the
only thing that can refuse it is Tersio's own check.  **The break these tests
forbid: a road reading the settings text with plain ``json.loads``, or the
depth check removed so that only the parser's own ``RecursionError`` refuses.**
The tests refusing a file 2,000 or 1,001 levels deep (the ``_TOO_DEEP``
cases and the comparison test) go red on 3.13 as well when that happens.  The
rest are guards that stay green there: the tests at exactly 1,000 levels go red
only if the check is made to refuse too early (``>=``), and the list at the
limit and the parser's own ``RecursionError`` hold what was already true.  The
expected values are written from the ticket (1,000 levels; the words *nested
too deeply*), never computed by the code under test.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from tersio import config, profile_window
from tersio.config import Config, ConfigNotUpdatable, config_path

LIMIT = 1_000  # the ticket's number, written here on purpose


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))


def _a_list(depth: int) -> str:
    return "[" * depth + "]" * depth


def _an_object(depth: int) -> str:
    """A settings object nested *depth* levels deep, the outermost included."""
    return '{"a":' * (depth - 1) + "{}" + "}" * (depth - 1)


_TOO_DEEP = [
    pytest.param(_a_list(2_000), id="list-2000"),
    pytest.param(_an_object(2_000), id="object-2000"),
    pytest.param(_a_list(LIMIT + 1), id="list-one-past-the-limit"),
    pytest.param(_an_object(LIMIT + 1), id="object-one-past-the-limit"),
]


def _put(text: str) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("text", _TOO_DEEP)
def test_the_read_for_an_update_refuses_a_file_nested_past_the_limit(text: str) -> None:
    path = _put(text)

    with pytest.raises(ConfigNotUpdatable) as refused:
        config.read_settings_for_update(path)

    assert "nested too deeply" in str(refused.value)
    assert str(path) in str(refused.value)


@pytest.mark.parametrize("text", _TOO_DEEP)
def test_the_profile_names_reading_refuses_a_file_nested_past_the_limit(
    text: str,
) -> None:
    path = _put(text)

    with pytest.raises(ConfigNotUpdatable) as refused:
        config.read_profile_names(path)

    assert "nested too deeply" in str(refused.value)


@pytest.mark.parametrize("text", _TOO_DEEP)
def test_the_setup_command_refuses_a_file_nested_past_the_limit(text: str) -> None:
    from tersio import setup_cli

    _put(text)

    with pytest.raises(setup_cli._Refused) as refused:
        setup_cli._run()

    assert str(refused.value).startswith("Nothing was changed. ")
    assert "nested too deeply" in str(refused.value)


@pytest.mark.parametrize("text", _TOO_DEEP)
def test_the_profile_window_refuses_a_file_nested_past_the_limit(text: str) -> None:
    path = _put(text)

    with pytest.raises(ConfigNotUpdatable) as refused:
        profile_window.read_config()

    assert "nested too deeply" in str(refused.value)
    assert str(path) in str(refused.value)
    assert path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("text", _TOO_DEEP)
def test_start_up_sets_a_file_nested_past_the_limit_aside(
    text: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "config.json"
    path.write_text(text, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg = Config.load(path)

    assert (tmp_path / "config.json.corrupt").read_text(encoding="utf-8") == text
    assert "nested too deeply" in caplog.text
    assert [r.setting for r in cfg.repairs] == ["config.json"]
    assert cfg.active_profile == "Standard"


@pytest.mark.parametrize("text", _TOO_DEEP)
def test_a_re_read_keeps_the_profiles_when_the_file_is_nested_past_the_limit(
    text: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "config.json"
    cfg = Config.load(path)
    kept = cfg.profiles
    path.write_text(text, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg.reread_profiles()

    assert cfg.profiles is kept
    assert "nested too deeply" in caplog.text
    assert path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(_an_object(2_000), id="object-2000"),
        pytest.param(_an_object(LIMIT + 1), id="object-one-past-the-limit"),
    ],
)
def test_the_comparison_of_two_readings_gives_up_on_a_file_nested_past_the_limit(
    text: str,
) -> None:
    """Whether the file changed since it was read: a file this deep is not one
    to compare, so the answer is "cannot say", as a parser ``RecursionError``
    gives today."""
    fine = json.dumps({"profiles": []})

    assert config._unchanged_but_for_the_active_profile(text, fine) is None
    assert config._unchanged_but_for_the_active_profile(fine, text) is None
    assert config._settings_object(text) is None


def _a_settings_file_exactly_at_the_limit() -> str:
    """A settings object with one profile, Terse, nested exactly LIMIT levels:
    the outer object is level 1, a padding key holds the other LIMIT - 1."""
    return json.dumps(
        {"profiles": [{"name": "Terse", "polish": 3}], "active_profile": "Terse"}
    )[:-1] + ', "pad": ' + _an_object(LIMIT - 1) + "}"


_AT_THE_LIMIT = _a_settings_file_exactly_at_the_limit()


def test_the_fixture_is_exactly_at_the_limit() -> None:
    """The fixture sits on the boundary: one level more and it is refused."""
    assert config.loads_settings(_AT_THE_LIMIT)["profiles"][0]["name"] == "Terse"
    with pytest.raises(RecursionError):
        config.loads_settings(_AT_THE_LIMIT.replace(_an_object(LIMIT - 1), _an_object(LIMIT)))


def test_the_read_for_an_update_accepts_a_file_nested_exactly_at_the_limit() -> None:
    """The break this forbids: the limit check refusing at LIMIT (``>=``)."""
    path = _put(_AT_THE_LIMIT)

    assert config.read_settings_for_update(path)["active_profile"] == "Terse"


def test_the_profile_names_reading_accepts_a_file_nested_exactly_at_the_limit() -> None:
    """The break this forbids: the limit check refusing at LIMIT (``>=``)."""
    path = _put(_AT_THE_LIMIT)

    assert "Terse" in config.read_profile_names(path)


def test_the_setup_command_goes_on_past_a_file_nested_exactly_at_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The break this forbids: the limit check refusing at LIMIT (``>=``), which
    would stop the setup command before its first question."""
    from tersio import setup_cli

    class _AskedFirstQuestion(Exception):
        pass

    def _first_question(prompt: str) -> str:
        raise _AskedFirstQuestion

    monkeypatch.setattr(setup_cli, "_read_line", _first_question)
    _put(_AT_THE_LIMIT)

    with pytest.raises(_AskedFirstQuestion):
        setup_cli._run()


def test_the_profile_window_opens_on_a_file_nested_exactly_at_the_limit() -> None:
    """The break this forbids: the limit check refusing at LIMIT (``>=``)."""
    _put(_AT_THE_LIMIT)

    assert [p.name for p in profile_window.read_config().profiles] == ["Terse"]


def test_start_up_reads_a_file_nested_exactly_at_the_limit(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The break this forbids: the limit check refusing at LIMIT (``>=``), which
    sets the file aside as ``.corrupt`` and starts on defaults."""
    path = tmp_path / "config.json"
    path.write_text(_AT_THE_LIMIT, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg = Config.load(path)

    assert not (tmp_path / "config.json.corrupt").exists()
    assert "nested too deeply" not in caplog.text
    assert cfg.active_profile == "Terse"
    assert path.read_text(encoding="utf-8") == _AT_THE_LIMIT


def test_a_re_read_takes_the_profiles_from_a_file_nested_exactly_at_the_limit(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The break this forbids: the limit check refusing at LIMIT (``>=``), which
    keeps the profiles last read instead of taking the new ones."""
    path = tmp_path / "config.json"
    cfg = Config.load(path)
    assert cfg.active_profile == "Standard"
    path.write_text(_AT_THE_LIMIT, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg.reread_profiles()

    assert cfg.active_profile == "Terse"
    assert "Terse" in [p.name for p in cfg.profiles]
    assert "nested too deeply" not in caplog.text


def test_the_comparison_of_two_readings_accepts_a_file_nested_exactly_at_the_limit() -> None:
    """The break this forbids: the limit check refusing at LIMIT (``>=``), which
    makes the comparison answer "cannot say" (``None``) for a readable file."""
    other = json.dumps(json.loads(_AT_THE_LIMIT), indent=1)  # same contents, other bytes
    different_pointer = _AT_THE_LIMIT.replace(
        '"active_profile": "Terse"', '"active_profile": "Standard"'
    )

    assert isinstance(config._settings_object(_AT_THE_LIMIT), dict)
    assert isinstance(
        config._unchanged_but_for_the_active_profile(_AT_THE_LIMIT, other), dict
    )
    assert isinstance(
        config._unchanged_but_for_the_active_profile(different_pointer, _AT_THE_LIMIT),
        dict,
    )


def test_a_list_at_the_limit_is_refused_for_what_it_is_not_for_its_depth() -> None:
    path = _put(_a_list(LIMIT))

    with pytest.raises(ConfigNotUpdatable) as refused:
        config.read_settings_for_update(path)

    assert "nested too deeply" not in str(refused.value)


def test_the_parsers_own_recursion_error_is_still_refused_as_nested_too_deeply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A machine whose stack runs out before 1,000 levels still gets the words."""

    def _runs_out_of_stack(text: str) -> object:
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(config.json, "loads", _runs_out_of_stack)
    path = _put("{}")

    with pytest.raises(ConfigNotUpdatable) as refused:
        config.read_settings_for_update(path)

    assert "nested too deeply" in str(refused.value)
