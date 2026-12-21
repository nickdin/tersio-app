"""The wall round the real settings file (``conftest.py``), seen from every road.

The user's ``~/.config/tersio/config.json`` holds every profile they have, and a
suite run used to overwrite it (GitHub issue #669). These tests never open,
read or write a settings file: they only compare the paths each road answers.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tersio import profile_window
from tersio.config import config_path

REPO = Path(__file__).resolve().parent.parent

#: A child only prints the two paths; it opens neither.
PRINT_PATHS = (
    "from tersio.config import config_path\n"
    "from tersio.emplog import log_path\n"
    "print(config_path())\n"
    "print(log_path())\n"
)


def _paths_in_a_child(env: dict[str, str]) -> list[Path]:
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", PRINT_PATHS],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return [Path(line) for line in done.stdout.splitlines()]


def test_the_settings_file_is_this_tests_own_and_does_not_exist_yet(tmp_path: Path) -> None:
    """Break: take the wall away, and the path is the user's own file."""
    path = config_path()

    assert path.is_relative_to(tmp_path)
    assert not path.exists()


def test_a_module_that_imported_the_function_by_name_is_walled_too(tmp_path: Path) -> None:
    """Break: wall by replacing ``tersio.config.config_path`` only, and the name
    the profile window imported still answers the user's own file."""
    assert profile_window.config_path().is_relative_to(tmp_path)


@pytest.mark.parametrize(
    "make_env",
    [
        pytest.param(lambda: dict(os.environ), id="the-inherited-environment"),
        pytest.param(
            lambda: {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]},
            id="an-environment-of-its-own",
        ),
    ],
)
def test_a_child_process_is_walled_too(tmp_path: Path, make_env) -> None:  # noqa: ANN001
    """Break: wall with a replaced function (a child never sees it), or with the
    ``XDG_`` variables alone (a child given only ``HOME`` falls back to the
    user's own folder)."""
    settings, record = _paths_in_a_child(make_env())

    assert settings.is_relative_to(tmp_path)
    assert record.is_relative_to(tmp_path)
