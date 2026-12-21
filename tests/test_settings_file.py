"""The settings-file layer lives in :mod:`tersio.settings_file` (GitHub issue #593).

:mod:`tersio.config` imports every name that moved, so each is still read there,
and what the program does with the file is unchanged.
"""
from __future__ import annotations

import ast
import json
import logging
from pathlib import Path

import pytest

from tersio import config

# ``tersio.settings_file`` is imported inside the two tests that are about it, so
# that the two about behaviour that did not change can also run against the code
# from before the move.

MOVED = (
    "_write_atomically",
    "ConfigNotUpdatable",
    "what_the_file_holds",
    "not_an_object_message",
    "_not_an_object",
    "SETTINGS_NESTING_LIMIT",
    "SettingsNestedTooDeeply",
    "loads_settings",
    "_parse_settings_file",
)


@pytest.mark.parametrize("name", MOVED)
def test_a_moved_name_is_the_same_object_on_both_modules(name: str) -> None:
    """Red if either module defines the name a second time: a second refusal
    class would get past the ``except`` that names the other one."""
    from tersio import settings_file

    assert getattr(config, name) is getattr(settings_file, name)


def _imported_modules(source: str) -> "set[str]":
    """Every module *source* imports, wherever the statement stands."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            # A relative import in a module of ``tersio`` starts at ``tersio``.
            parts = ["tersio"] if node.level else []
            parts += [node.module] if node.module else []
            base = ".".join(parts)
            found.add(base)
            found.update(f"{base}.{alias.name}" for alias in node.names)
    return found


def test_the_settings_file_module_never_imports_config() -> None:
    """Red if ``tersio/settings_file.py`` imports ``tersio.config`` anywhere,
    inside a function included, in any spelling of the statement."""
    from tersio import settings_file

    source = Path(settings_file.__file__).read_text(encoding="utf-8")

    imported = _imported_modules(source)

    assert not {
        name
        for name in imported
        if name == "tersio.config" or name.startswith("tersio.config.")
    }


def test_a_save_that_meets_a_tray_switch_leaves_active_profile_first(
    tmp_path: Path,
) -> None:
    """Red if ``active_profile`` is popped from what is written and added back,
    which moves it to the end of the user's file."""
    path = tmp_path / "config.json"
    profiles = [{"name": "Standard"}, {"name": "Formell"}]
    read_as = json.dumps(
        {"active_profile": "Standard", "profiles": profiles, "sounds": False}
    )
    # The tray switches: only that one value differs from what was read.
    path.write_text(
        json.dumps(
            {"active_profile": "Formell", "profiles": profiles, "sounds": False}
        ),
        encoding="utf-8",
    )
    entries = [{"name": "Standard"}, {"name": "Formell", "polish": 3}]

    config.write_profiles(entries, read_as=read_as, path=path)

    written = json.loads(path.read_text(encoding="utf-8"))
    assert list(written) == ["active_profile", "profiles", "sounds"]
    assert written["active_profile"] == "Formell"
    assert written["profiles"] == entries


def test_a_failed_write_is_logged_by_tersio_config(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Red if the moved write logs through the new module's own name."""
    not_a_directory = tmp_path / "taken"
    not_a_directory.write_text("", encoding="utf-8")

    with caplog.at_level(logging.ERROR), pytest.raises(OSError):
        config._write_atomically(not_a_directory / "config.json", "{}")

    assert [
        record.name for record in caplog.records if record.levelno == logging.ERROR
    ] == ["tersio.config"]
