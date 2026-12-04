"""A profile whose name is a list or an object, on every road (issue #422).

``Config.load`` skips such an entry (#374): the other profiles load and the
start-up card says the entry "is skipped".  The roads that only read the file
used to give the whole file up instead, so a session that started fine never
saw another edit to ``profiles`` and the profile window would not open.  They
now skip the entry as ``load`` does, and the entry stays in the file, as
written, through every action the window offers on the other profiles.

Every file is written into ``tmp_path`` and the window reads it through
``XDG_CONFIG_HOME``.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import pytest

from test_profile_window_edit import _Drawing
from test_tray_profiles import _entries, _open, _tray
from tersio import profile_window, tray
from tersio.config import Config, config_path, profile_names_in, read_profile_names
from tersio.profile_edit import DELETE
from tersio.profile_window import ProfileWindow

#: The wrong kinds of name.  Each is a JSON value that cannot be looked up.
NOT_A_NAME = [
    pytest.param([], id="a-list"),
    pytest.param({}, id="an-object"),
]


def _terse(**changed: object) -> dict:
    return {"name": "Terse", "polish": 3, **changed}


def _file(path: Path, bad: object, *, others: tuple = (), **top: object) -> str:
    """Write a settings file holding a profile named *bad*, then Terse and
    *others*, and return the text written."""
    text = json.dumps(
        {
            "sounds": False,
            "profiles": [{"name": bad, "polish": 1}, _terse(), *others],
            "active_profile": "Terse",
            "a_key_of_my_own": ["å", 1],
            **top,
        },
        indent=4,
        ensure_ascii=False,
    )
    path.write_text(text, encoding="utf-8")
    return text


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    config_path().parent.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# The re-read at each dictation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", NOT_A_NAME)
def test_a_reread_skips_the_entry_and_logs_no_refusal(
    caplog: pytest.LogCaptureFixture, bad: object
) -> None:
    path = config_path()
    path.write_text(
        json.dumps({"profiles": [_terse()], "active_profile": "Terse"}),
        encoding="utf-8",
    )
    cfg = Config.load(path)
    written = _file(path, bad)

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg.reread_profiles()

    assert [p.name for p in cfg.profiles] == ["Terse"]
    assert cfg.active_profile == "Terse"
    assert "keeping the profiles last read" not in caplog.text
    assert "was not read as this dictation began" not in caplog.text
    assert "skipping a profile whose name is not text" in caplog.text
    assert cfg.repairs == []
    assert path.read_text(encoding="utf-8") == written


@pytest.mark.parametrize("bad", NOT_A_NAME)
def test_an_edit_to_another_profile_reaches_the_next_dictation(bad: object) -> None:
    path = config_path()
    _file(path, bad)
    cfg = Config.load(path)
    assert [p.name for p in cfg.profiles] == ["Terse"]
    assert cfg.get_active_profile().polish == 3

    path.write_text(
        path.read_text(encoding="utf-8").replace('"polish": 3', '"polish": 0'),
        encoding="utf-8",
    )
    cfg.reread_profiles()

    assert cfg.get_active_profile().polish == 0


# ---------------------------------------------------------------------------
# The tray's listing and the window's reading
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", NOT_A_NAME)
def test_the_names_are_listed_without_the_skipped_entry(bad: object) -> None:
    path = config_path()
    _file(path, bad)

    assert read_profile_names(path) == (("Terse",), "Terse")
    assert profile_names_in(json.loads(path.read_text(encoding="utf-8")), path=path) == (
        ("Terse",),
        "Terse",
    )


@pytest.mark.parametrize("bad", NOT_A_NAME)
def test_the_tray_lists_the_good_profiles_and_leaves_the_file_alone(
    caplog: pytest.LogCaptureFixture, bad: object
) -> None:
    path = config_path()
    written = _file(path, bad)
    obj = _tray(path)

    with caplog.at_level(logging.WARNING):
        listed = list(_open(obj))

    assert listed == ["Profile: Terse (active)"]
    assert "the tray menu cannot list the profiles" not in caplog.text
    assert path.read_text(encoding="utf-8") == written
    # A click on another profile still works beside the skipped entry.
    path.write_text(
        _with_a_second(path, bad), encoding="utf-8"
    )
    obj = _tray(path)
    _open(obj)
    asyncio.run(obj.clicked(_entries(obj)["Profile: Kort"]))
    after = json.loads(path.read_text(encoding="utf-8"))
    assert after["active_profile"] == "Kort"
    assert after["profiles"][0] == {"name": bad, "polish": 1}


def _with_a_second(path: Path, bad: object) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["profiles"].append({"name": "Kort", "polish": 0})
    return json.dumps(data, indent=4, ensure_ascii=False)


@pytest.mark.parametrize("bad", NOT_A_NAME)
def test_the_window_lists_the_good_profiles_and_carries_no_problem(
    bad: object,
) -> None:
    path = config_path()
    written = _file(path, bad)

    shown = profile_window.view(profile_window.read_config(), tray.CleanupState())

    assert [p.name for p in shown.profiles] == ["Terse"]
    assert shown.problem is None
    assert path.read_text(encoding="utf-8") == written


# ---------------------------------------------------------------------------
# Every window action leaves the skipped entry as written
# ---------------------------------------------------------------------------


def _opened_on(monkeypatch: pytest.MonkeyPatch, name: str, nth: int = 0):
    """The window opened, with the *nth* profile called *name* shown."""
    monkeypatch.setattr(profile_window, "_import_window", lambda: _Drawing)
    window = ProfileWindow(cleanup=tray.CleanupState())
    window.open()
    names = [p.name for p in window.editor.content.profiles]
    index = [i for i, n in enumerate(names) if n == name][nth]
    assert window.editor.request_profile(index)
    return window.editor


def _on_disk() -> dict:
    return json.loads(config_path().read_text(encoding="utf-8"))


@pytest.mark.parametrize("bad", NOT_A_NAME)
def test_save_lands_on_terse_and_keeps_the_skipped_entry(
    monkeypatch: pytest.MonkeyPatch, bad: object
) -> None:
    _file(config_path(), bad)
    editor = _opened_on(monkeypatch, "Terse")

    editor.set_dial("polish", "Minimal")
    assert editor.save() is True

    written = _on_disk()
    assert written["profiles"][0] == {"name": bad, "polish": 1}
    assert written["profiles"][1] == _terse(polish=0)
    assert written["a_key_of_my_own"] == ["å", 1]


@pytest.mark.parametrize("bad", NOT_A_NAME)
def test_rename_lands_on_terse_and_keeps_the_skipped_entry(
    monkeypatch: pytest.MonkeyPatch, bad: object
) -> None:
    _file(config_path(), bad)
    editor = _opened_on(monkeypatch, "Terse")

    assert editor.rename("Kort") is True

    written = _on_disk()
    # Terse has no id, so Rename gives it a fresh one (#408).
    new_id = written["profiles"][1]["id"]
    assert written["profiles"] == [
        {"name": bad, "polish": 1},
        _terse(name="Kort", id=new_id),
    ]
    assert written["active_profile"] == "Kort"


@pytest.mark.parametrize("bad", NOT_A_NAME)
def test_copy_lands_on_terse_and_keeps_the_skipped_entry(
    monkeypatch: pytest.MonkeyPatch, bad: object
) -> None:
    _file(config_path(), bad)
    editor = _opened_on(monkeypatch, "Terse")

    assert editor.copy("Kopia") is True

    written = _on_disk()
    assert written["profiles"][:2] == [{"name": bad, "polish": 1}, _terse()]
    copy = written["profiles"][2]
    assert (copy["name"], copy["polish"]) == ("Kopia", 3)
    assert len(written["profiles"]) == 3


@pytest.mark.parametrize("bad", NOT_A_NAME)
def test_delete_lands_on_terse_and_keeps_the_skipped_entry(
    monkeypatch: pytest.MonkeyPatch, bad: object
) -> None:
    _file(config_path(), bad)
    editor = _opened_on(monkeypatch, "Terse")

    assert editor.request_delete() is True
    editor.answer(DELETE)

    written = _on_disk()
    # Deleting the active profile makes Standard active, and the file then
    # gets the shipped Standard first (keep_standard); the skipped entry
    # follows it, as written, and Terse is gone.
    assert written["profiles"][1:] == [{"name": bad, "polish": 1}]
    assert written["profiles"][0]["name"] == "Standard"
    assert written["active_profile"] == "Standard"


def test_the_second_of_two_profiles_with_one_name_is_found_past_skipped_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Skipped entries sit before and between two Tersos; the second one shown
    is the second one in the file that is a profile."""
    path = config_path()
    path.write_text(
        json.dumps(
            {
                "profiles": [
                    {"name": []},
                    _terse(polish=1),
                    {"name": {"x": 1}},
                    _terse(polish=2),
                ],
                "active_profile": "Terse",
            },
            indent=4,
        ),
        encoding="utf-8",
    )
    editor = _opened_on(monkeypatch, "Terse", nth=1)
    assert editor.profile.name == "Terse"

    editor.set_dial("polish", "Minimal")
    assert editor.save() is True

    assert _on_disk()["profiles"] == [
        {"name": []},
        _terse(polish=1),
        {"name": {"x": 1}},
        _terse(polish=0),
    ]
