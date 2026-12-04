"""A list or an object where ``active_profile`` belongs, on every road (issue #393).

``Config.load`` already settles such a value as an unknown name: Standard is
active and the start-up card gets one repair.  The roads that only read the file
(the re-read at each dictation, the tray's list, the profile window) used to
refuse the whole file instead, so the tray listed nothing and one click could
not repair it.  They now settle it the way ``load`` does, and
``write_active_profile`` writes a listed name over the bad value.

Every file here is written into ``tmp_path``, and the window's reading is pointed
there through ``XDG_CONFIG_HOME``.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import pytest

from test_tray_profiles import _entries, _open, _tray
from tersio import profile_window
from tersio.tray import CleanupState
from tersio.config import (
    Config,
    config_path,
    profile_names_in,
    read_profile_names,
    write_active_profile,
)

NOT_A_NAME = [
    pytest.param(["A"], id="a-list"),
    pytest.param({"x": 1}, id="an-object"),
]


def _file(tmp_path: Path, active: object) -> Path:
    """A settings file with one profile, A, and *active* where the name belongs.

    It has other keys, in an order of their own, so that a write that rewrites
    more than ``active_profile`` shows.
    """
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "sounds": False,
                "profiles": [{"name": "A", "polish": 2}],
                "active_profile": active,
                "a_key_of_my_own": ["å", 1],
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("active", NOT_A_NAME)
def test_a_reread_settles_it_as_unknown_and_logs_no_refusal(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, active: object
) -> None:
    path = _file(tmp_path, "A")
    cfg = Config.load(path)
    assert cfg.active_profile == "A"
    _file(tmp_path, active)

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg.reread_profiles()

    assert [p.name for p in cfg.profiles] == ["Standard", "A"]
    assert cfg.active_profile == "Standard"
    assert "keeping the profiles last read" not in caplog.text


@pytest.mark.parametrize("active", NOT_A_NAME)
def test_the_names_are_listed_with_standard_active(
    tmp_path: Path, active: object
) -> None:
    path = _file(tmp_path, active)

    assert read_profile_names(path) == (("Standard", "A"), "Standard")
    assert profile_names_in(json.loads(path.read_text(encoding="utf-8")), path=path) == (
        ("Standard", "A"),
        "Standard",
    )


@pytest.mark.parametrize("active", NOT_A_NAME)
def test_the_tray_lists_the_profiles_with_standard_active_and_one_click_repairs(
    tmp_path: Path, active: object
) -> None:
    path = _file(tmp_path, active)
    obj = _tray(path)

    assert list(_open(obj)) == ["Profile: Standard (active)", "Profile: A"]

    asyncio.run(obj.clicked(_entries(obj)["Profile: A"]))

    assert json.loads(path.read_text(encoding="utf-8"))["active_profile"] == "A"
    # The file holds only A: Standard was a stand-in for the bad value, not a
    # profile written into the file.
    assert list(_entries(obj)) == ["Profile: A (active)"]


@pytest.mark.parametrize("active", NOT_A_NAME)
def test_the_window_shows_both_profiles_and_no_problem_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, active: object
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    config_path().parent.mkdir(parents=True)
    path = _file(config_path().parent, active)
    assert path == config_path()
    before = path.read_bytes()

    cfg = profile_window.read_config()
    shown = profile_window.view(cfg, CleanupState())

    assert [p.name for p in shown.profiles] == ["Standard", "A"]
    assert [p.active for p in shown.profiles] == [True, False]
    assert path.read_bytes() == before


@pytest.mark.parametrize("active", NOT_A_NAME)
def test_writing_a_listed_name_repairs_the_file_and_changes_nothing_else(
    tmp_path: Path, active: object
) -> None:
    path = _file(tmp_path, active)
    golden = json.loads(path.read_text(encoding="utf-8"))

    assert write_active_profile("A", path=path) is True

    after = json.loads(path.read_text(encoding="utf-8"))
    assert after["active_profile"] == "A"
    # Every other key, whole, and in the order the file had them.
    assert {k: v for k, v in after.items() if k != "active_profile"} == {
        k: v for k, v in golden.items() if k != "active_profile"
    }
    assert list(after) == list(golden)


@pytest.mark.parametrize("active", NOT_A_NAME)
def test_writing_standard_also_repairs_the_file(tmp_path: Path, active: object) -> None:
    path = _file(tmp_path, active)

    assert write_active_profile("Standard", path=path) is True

    assert json.loads(path.read_text(encoding="utf-8"))["active_profile"] == "Standard"


@pytest.mark.parametrize("active", NOT_A_NAME)
def test_choosing_standard_leaves_nothing_for_the_next_load_to_repair(
    tmp_path: Path, active: object
) -> None:
    """Issue #450: Standard is listed for a file that spells out none, so the
    click writes the shipped entry too, as ``write_profiles``' ``keep_standard``
    does, and the next load reports no repair."""
    # No unknown key: that would be a repair of its own, and the test is about
    # the one Standard causes.
    path = _file(tmp_path, active)
    kept = json.loads(path.read_text(encoding="utf-8"))
    del kept["a_key_of_my_own"]
    path.write_text(json.dumps(kept), encoding="utf-8")
    golden = json.loads(path.read_text(encoding="utf-8"))

    assert write_active_profile("Standard", path=path) is True

    after = json.loads(path.read_text(encoding="utf-8"))
    assert after["active_profile"] == "Standard"
    assert [p["name"] for p in after["profiles"]] == ["Standard", "A"]
    assert after["profiles"][1:] == golden["profiles"]
    assert {k: v for k, v in after.items() if k not in ("active_profile", "profiles")} == {
        k: v for k, v in golden.items() if k not in ("active_profile", "profiles")
    }
    cfg = Config.load(path)
    assert cfg.repairs == []
    assert cfg.active_profile == "Standard"


def test_choosing_standard_in_a_file_that_already_has_it_adds_nothing(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {"profiles": [{"name": "Standard"}, {"name": "A"}], "active_profile": ["A"]}
        ),
        encoding="utf-8",
    )

    write_active_profile("Standard", path=path)

    after = json.loads(path.read_text(encoding="utf-8"))
    assert [p["name"] for p in after["profiles"]] == ["Standard", "A"]
    assert Config.load(path).repairs == []
