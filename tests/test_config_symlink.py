"""Writing the settings file through a symbolic link keeps the link (ticket #380).

A ``config.json`` kept as a link (a dotfiles setup) must stay a link when a tray
switch, a window Save, ``Config.save`` or ``write_cleanup_engine`` writes it; the
file the link points to is the one that changes.  Every path is under
``tmp_path``.
"""

from __future__ import annotations

import errno
import json
import os
from pathlib import Path

import pytest

from tersio.config import (
    Config,
    write_active_profile,
    write_cleanup_engine,
    write_profiles,
)


def _linked_config(tmp_path: Path, data: dict) -> tuple[Path, Path]:
    """A ``config.json`` link in one directory pointing at a file in another."""
    target_dir = tmp_path / "dotfiles"
    target_dir.mkdir()
    target = target_dir / "tersio-config.json"
    target.write_text(json.dumps(data), encoding="utf-8")
    link_dir = tmp_path / "home" / "tersio"
    link_dir.mkdir(parents=True)
    link = link_dir / "config.json"
    link.symlink_to(target)
    return link, target


def test_a_tray_switch_and_a_window_save_keep_the_link(tmp_path: Path) -> None:
    standard = {"name": "Standard"}
    work = {"name": "Work", "polish": 2}
    link, target = _linked_config(
        tmp_path, {"profiles": [standard, work], "active_profile": "Standard"}
    )

    assert write_active_profile("Work", path=link) is True
    assert link.is_symlink()

    read_as = link.read_text(encoding="utf-8")
    edited = [standard, {"name": "Work", "polish": 3}]
    write_profiles(edited, read_as=read_as, path=link)

    assert link.is_symlink()
    assert link.resolve() == target.resolve()
    held = json.loads(target.read_text(encoding="utf-8"))
    assert held["active_profile"] == "Work"
    assert held["profiles"][1]["polish"] == 3


def test_config_save_keeps_the_link(tmp_path: Path) -> None:
    link, target = _linked_config(tmp_path, {})

    Config().save(link)

    assert link.is_symlink()
    assert "sample_rate" in json.loads(target.read_text(encoding="utf-8"))


def test_write_cleanup_engine_keeps_the_link(tmp_path: Path) -> None:
    link, target = _linked_config(tmp_path, {"profiles": []})

    write_cleanup_engine("openrouter", "some-model", path=link)

    assert link.is_symlink()
    held = json.loads(target.read_text(encoding="utf-8"))
    assert held["cleanup_provider"] == "openrouter"
    assert held["cleanup_model"] == "some-model"


def test_a_link_in_a_loop_is_refused_and_left_as_it_is(tmp_path: Path, caplog) -> None:
    """A loop (a -> b -> a) is logged and raised as ``OSError``, never replaced (#424)."""
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.symlink_to(b)
    b.symlink_to(a)

    with caplog.at_level("ERROR", logger="tersio.config"):
        with pytest.raises(OSError):
            Config().save(a)

    assert a.is_symlink()
    assert b.is_symlink()
    assert a.readlink() == b
    assert "failed to save the config" in caplog.text


def test_a_dangling_link_is_written_through_and_stays_a_link(tmp_path: Path) -> None:
    """Guard: a link whose target is missing creates the target (#424)."""
    target = tmp_path / "dotfiles" / "tersio-config.json"
    target.parent.mkdir()
    link = tmp_path / "config.json"
    link.symlink_to(target)

    Config().save(link)

    assert link.is_symlink()
    assert "sample_rate" in json.loads(target.read_text(encoding="utf-8"))


def test_a_first_write_with_no_file_is_written_where_asked(tmp_path: Path) -> None:
    """Guard: nothing there yet; the directory and the file are made (#424)."""
    path = tmp_path / "new" / "config.json"

    Config().save(path)

    assert not path.is_symlink()
    assert "sample_rate" in json.loads(path.read_text(encoding="utf-8"))


def test_a_tray_switch_through_a_link_makes_its_temp_file_beside_the_target(
    tmp_path: Path, monkeypatch
) -> None:
    """The temp file is made beside the target, so a rename never crosses filesystems (#428).

    Under ``tmp_path`` both directories share a filesystem, so a wrong copy that
    makes the temp file beside the link would pass.  ``os.replace`` here refuses
    with ``EXDEV`` when source and destination directories differ, as a rename
    onto another filesystem does.
    """
    link, target = _linked_config(
        tmp_path, {"profiles": [{"name": "Standard"}, {"name": "Work"}], "active_profile": "Standard"}
    )
    real_replace = os.replace

    def replace_like_two_filesystems(src, dst, *args, **kwargs):
        if Path(src).parent != Path(dst).parent:
            raise OSError(errno.EXDEV, "Invalid cross-device link", str(dst))
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr("tersio.config.os.replace", replace_like_two_filesystems)

    assert write_active_profile("Work", path=link) is True

    assert link.is_symlink()
    assert json.loads(target.read_text(encoding="utf-8"))["active_profile"] == "Work"
