"""Setting aside an unusable ``config.json`` that is a link keeps the link (#426).

``config.json`` kept as a symbolic link (a dotfiles setup) whose target does not
parse must stay a link at start-up: the target's bytes are copied to
``config.json.corrupt`` (a plain file beside the link) and the defaults are
written through the link.  Every path is under ``tmp_path``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tersio import config as config_module
from tersio.config import Config, default_profile


def _shipped_defaults() -> Config:
    """What a rescue must hand back, built without anything from the result.

    A bare ``Config()`` carries no profiles; the config a rescue returns carries
    the shipped Standard profile and names it active (``Config._defaults``).
    Both parts are spelled out here from ``default_profile()``, so a rescue that
    returned other profiles, or another active one, would differ.
    """
    return Config(profiles=[default_profile()], active_profile="Standard")


GOLDEN = Path(__file__).parent / "goldens" / "501-shipped-defaults.json"


def _shipped_defaults_parsed(tmp_path: Path) -> object:
    """The shipped defaults as a file must hold them: the hand-kept golden.

    Never ``Config.save``'s output: the rescue writes through ``save`` too, so a
    ``save`` that dropped or renamed a field would agree with itself and stay
    green.  Red under the break ``Config.save`` dropping one field (#501).
    """
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def _linked(tmp_path: Path, payload: bytes) -> tuple[Path, Path]:
    """A ``config.json`` link in one folder, pointing at a file in another."""
    target_dir = tmp_path / "dotfiles"
    target_dir.mkdir()
    target = target_dir / "tersio-config.json"
    target.write_bytes(payload)
    link_dir = tmp_path / "home" / "tersio"
    link_dir.mkdir(parents=True)
    link = link_dir / "config.json"
    link.symlink_to(target)
    return link, target


UNUSABLE = [
    pytest.param(b"{not json", id="does not parse"),
    pytest.param(b"\xff\xfe\x00not utf-8 \xc3\x28", id="not UTF-8"),
    pytest.param(b'["a", "list"]', id="JSON but not an object"),
]


@pytest.mark.parametrize("original", UNUSABLE)
def test_an_unusable_target_is_copied_aside_and_the_defaults_go_through_the_link(
    tmp_path: Path, original: bytes
) -> None:
    link, target = _linked(tmp_path, original)
    corrupt = link.with_name("config.json.corrupt")

    cfg = Config.load(link)

    assert cfg == _shipped_defaults()
    assert link.is_symlink()
    assert link.resolve() == target.resolve()
    assert json.loads(target.read_text(encoding="utf-8")) == _shipped_defaults_parsed(tmp_path)
    assert not corrupt.is_symlink()
    assert corrupt.is_file()
    assert corrupt.read_bytes() == original


def test_an_earlier_copy_is_replaced_not_piled_up(tmp_path: Path) -> None:
    link, _ = _linked(tmp_path, b"second broken")
    corrupt = link.with_name("config.json.corrupt")
    corrupt.write_bytes(b"first broken")

    Config.load(link)

    assert corrupt.read_bytes() == b"second broken"
    assert sorted(p.name for p in link.parent.iterdir()) == ["config.json", "config.json.corrupt"]


def test_an_earlier_copy_that_is_itself_a_link_is_replaced_not_written_through(
    tmp_path: Path,
) -> None:
    link, _ = _linked(tmp_path, b"{not json")
    kept = tmp_path / "somewhere-else.txt"
    kept.write_bytes(b"not Tersio's to touch")
    corrupt = link.with_name("config.json.corrupt")
    corrupt.symlink_to(kept)

    Config.load(link)

    assert kept.read_bytes() == b"not Tersio's to touch"
    assert not corrupt.is_symlink()
    assert corrupt.read_bytes() == b"{not json"


def test_a_copy_that_fails_writes_nothing_through_the_link(tmp_path: Path) -> None:
    link, target = _linked(tmp_path, b"{not json")
    # A directory in the way of the .corrupt name makes the copy fail.
    link.with_name("config.json.corrupt").mkdir()

    cfg = Config.load(link)

    assert target.read_bytes() == b"{not json"
    assert link.is_symlink()
    assert cfg == _shipped_defaults()


def test_a_write_that_fails_after_the_copy_keeps_the_copy_and_does_not_raise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    link, target = _linked(tmp_path, b"{not json")
    corrupt = link.with_name("config.json.corrupt")

    def refuse(path: Path, payload: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(config_module, "_write_atomically", refuse)

    with caplog.at_level("WARNING"):
        cfg = Config.load(link)

    assert corrupt.read_bytes() == b"{not json"
    assert target.read_bytes() == b"{not json"
    assert link.is_symlink()
    assert cfg == _shipped_defaults()
    assert str(corrupt) in caplog.text


def test_guard_a_link_whose_target_is_missing_is_still_the_missing_file_road(
    tmp_path: Path,
) -> None:
    """Guard (passes on the base): this is not the rescue road, and stays as it is."""
    link = tmp_path / "config.json"
    target = tmp_path / "dotfiles" / "tersio-config.json"
    target.parent.mkdir()
    link.symlink_to(target)

    Config.load(link)

    assert link.is_symlink()
    assert json.loads(target.read_text(encoding="utf-8")) == _shipped_defaults_parsed(tmp_path)
    assert not link.with_name("config.json.corrupt").exists()


def test_a_link_to_its_own_corrupt_name_writes_nothing_and_keeps_the_text(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The target IS ``config.json.corrupt``: copying onto it and writing the
    defaults through the link would both land on the one file holding the only
    copy of the unusable text (#454)."""
    folder = tmp_path / "tersio"
    folder.mkdir()
    corrupt = folder / "config.json.corrupt"
    corrupt.write_bytes(b"{not json, the user's only copy")
    link = folder / "config.json"
    link.symlink_to(corrupt)

    with caplog.at_level("WARNING"):
        cfg = Config.load(link)

    assert corrupt.read_bytes() == b"{not json, the user's only copy"
    assert link.is_symlink()
    assert cfg == _shipped_defaults()
    assert "leaving the file untouched" in caplog.text
