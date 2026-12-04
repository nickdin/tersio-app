"""Two hand-edited ``config.json`` files that ``Config.load`` raised on (issue #365).

An ``active_profile`` that is not a name takes the road an unknown one takes:
Standard, with a WARNING.  A file that cannot be decoded takes the road a file
that does not parse takes: set aside, with defaults written in its place.

Every file here is in ``tmp_path`` and loaded by that path.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from tersio.config import Config

NOT_UTF_8 = b"\xff\xfe\x00"


@pytest.mark.parametrize("not_a_name", [[], {}], ids=["a-list", "an-object"])
def test_an_active_profile_that_is_not_a_name_gives_standard_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, not_a_name: object
) -> None:
    path = tmp_path / "config.json"
    written = json.dumps(
        {"profiles": [{"name": "Terse"}], "active_profile": not_a_name}
    )
    path.write_text(written, encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg = Config.load(path)

    assert cfg.active_profile == "Standard"
    assert [profile.name for profile in cfg.profiles] == ["Standard", "Terse"]
    assert f"active_profile {not_a_name!r} is not in profiles" in caplog.text
    assert [(r.setting, r.refused) for r in cfg.repairs] == [
        ("active_profile", repr(not_a_name))
    ]
    assert path.read_text(encoding="utf-8") == written


def test_a_file_that_cannot_be_decoded_is_set_aside_like_one_that_does_not_parse(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "config.json"
    path.write_bytes(NOT_UTF_8)

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg = Config.load(path)

    aside = tmp_path / "config.json.corrupt"
    assert aside.read_bytes() == NOT_UTF_8
    assert json.loads(path.read_text(encoding="utf-8"))["active_profile"] == "Standard"
    assert cfg.active_profile == "Standard"
    assert cfg.source == path
    assert [r.setting for r in cfg.repairs] == ["config.json"]
    assert "is unusable" in caplog.text
    assert "utf-8" in caplog.text


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(
            b'{"profiles": [{"name": "Terse"}], "active_profile": []}',
            id="a-list-for-a-name",
        ),
        pytest.param(
            b'{"profiles": [{"name": "Terse"}], "active_profile": {}}',
            id="an-object-for-a-name",
        ),
    ],
)
def test_a_reread_settles_a_list_or_object_active_profile_as_unknown(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, broken: bytes
) -> None:
    """Ticket #393: a re-read takes the road ``Config.load`` takes, not the refusal.

    Standard is active, the repair WARNING is the one ``load`` logs, and nothing
    says the profiles last read were kept.
    """
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"profiles": [{"name": "Terse"}], "active_profile": "Terse"}),
        encoding="utf-8",
    )
    cfg = Config.load(path)
    path.write_bytes(broken)

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg.reread_profiles()

    assert cfg.active_profile == "Standard"
    assert [profile.name for profile in cfg.profiles] == ["Standard", "Terse"]
    assert "is not in profiles — resetting to Standard" in caplog.text
    assert "keeping the profiles last read" not in caplog.text
    assert path.read_bytes() == broken
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config.json"]


@pytest.mark.parametrize(
    "broken",
    [pytest.param(NOT_UTF_8, id="not-utf-8")],
)
def test_a_reread_of_a_file_that_is_not_utf_8_keeps_the_last_profiles_and_says_so(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, broken: bytes
) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"profiles": [{"name": "Terse"}], "active_profile": "Terse"}),
        encoding="utf-8",
    )
    cfg = Config.load(path)
    path.write_bytes(broken)

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg.reread_profiles()

    assert cfg.active_profile == "Terse"
    assert [profile.name for profile in cfg.profiles] == ["Terse"]
    assert "was not read as this dictation began" in caplog.text
    assert path.read_bytes() == broken
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config.json"]
