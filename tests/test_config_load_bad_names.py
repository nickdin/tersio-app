"""Two more hand-edited ``config.json`` files that ``Config.load`` raised on (issue #374).

A profile whose name is a list or an object is skipped like a malformed profile:
a WARNING, a repair on the start-up card, the file left as written.  JSON nested
past what the parser can follow takes the road a file that does not parse takes:
set aside as ``config.json.corrupt``, defaults written in its place.

A re-read is not start-up: it still treats a list-named profile as a file it
could not read, and keeps the profiles it last read.

Every file here is in ``tmp_path`` and loaded by that path.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from tersio.config import Config

NESTED_TOO_DEEP = "[" * 10_000 + "]" * 10_000


@pytest.mark.parametrize("not_a_name", [[], {}], ids=["a-list", "an-object"])
def test_a_profile_whose_name_is_not_text_is_skipped_beside_a_good_one(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, not_a_name: object
) -> None:
    path = tmp_path / "config.json"
    written = json.dumps(
        {
            "profiles": [{"name": not_a_name}, {"name": "Terse"}],
            "active_profile": "Terse",
        }
    )
    path.write_text(written, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg = Config.load(path)

    assert cfg.active_profile == "Terse"
    assert [profile.name for profile in cfg.profiles] == ["Terse"]
    assert f"skipping a profile whose name is not text: {not_a_name!r}" in caplog.text
    assert [(r.setting, r.refused) for r in cfg.repairs] == [
        ("profiles", repr({"name": not_a_name}))
    ]
    assert path.read_text(encoding="utf-8") == written


def test_a_file_nested_too_deep_is_set_aside_like_one_that_does_not_parse(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "config.json"
    path.write_text(NESTED_TOO_DEEP, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg = Config.load(path)

    aside = tmp_path / "config.json.corrupt"
    assert aside.read_text(encoding="utf-8") == NESTED_TOO_DEEP
    assert json.loads(path.read_text(encoding="utf-8"))["active_profile"] == "Standard"
    assert cfg.active_profile == "Standard"
    assert cfg.source == path
    assert [r.setting for r in cfg.repairs] == ["config.json"]
    assert "is unusable" in caplog.text


def test_a_number_too_long_to_read_is_set_aside_like_a_file_that_does_not_parse(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Python refuses to turn more than 4,300 digits into an int with a plain
    ``ValueError``, not a ``JSONDecodeError`` (#421): start-up still never
    crashes on a file the parser cannot read."""
    path = tmp_path / "config.json"
    too_long = '{"zz": ' + "1" * 5_000 + "}"
    path.write_text(too_long, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg = Config.load(path)

    aside = tmp_path / "config.json.corrupt"
    assert aside.read_text(encoding="utf-8") == too_long
    assert cfg.active_profile == "Standard"
    assert [r.setting for r in cfg.repairs] == ["config.json"]
    assert "is unusable" in caplog.text


@pytest.mark.parametrize("not_a_name", [[], {}], ids=["a-list", "an-object"])
def test_a_reread_of_a_list_named_profile_skips_it_like_load_and_says_so(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, not_a_name: object
) -> None:
    """Issue #422: this was ``..._keeps_the_last_profiles_and_says_so`` until
    the re-read learned to skip the entry the way ``load`` does."""
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"profiles": [{"name": "Terse"}], "active_profile": "Terse"}),
        encoding="utf-8",
    )
    cfg = Config.load(path)
    broken = json.dumps(
        {"profiles": [{"name": not_a_name}, {"name": "Terse"}], "active_profile": "Terse"}
    )
    path.write_text(broken, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg.reread_profiles()

    assert cfg.active_profile == "Terse"
    assert [profile.name for profile in cfg.profiles] == ["Terse"]
    assert "was not read as this dictation began" not in caplog.text
    assert "keeping the profiles last read" not in caplog.text
    assert "skipping a profile whose name is not text" in caplog.text
    assert path.read_text(encoding="utf-8") == broken
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config.json"]
