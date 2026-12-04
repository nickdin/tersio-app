"""#516: a clone built by uv has no ``.venv/bin/pip``, and the missing-library
sentence must name a command that exists there.

The clone folders are built the way ``tests/test_road_commands.py`` builds its
road fixtures: ``<clone>/tersio/road.py`` with a ``run.sh`` beside the package.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from tersio import road


def _clone(tmp_path: Path, *, with_pip: bool) -> Path:
    """A clone with a ``.venv/bin/python`` and, if asked, a ``.venv/bin/pip``;
    returns the file inside its ``tersio`` package that the road is read from."""
    clone = tmp_path / "clone"
    (clone / "tersio").mkdir(parents=True)
    (clone / "run.sh").write_text("")
    (clone / ".venv" / "bin").mkdir(parents=True)
    (clone / ".venv" / "bin" / "python").write_text("")
    if with_pip:
        (clone / ".venv" / "bin" / "pip").write_text("")
    here = clone / "tersio" / "road.py"
    here.write_text("")
    return here


def test_a_clone_without_pip_is_told_the_uv_command(tmp_path: Path) -> None:
    """The break: always answering the pip sentence, which names a command a
    uv-built environment does not have."""
    here = _clone(tmp_path, with_pip=False)
    assert road.missing_library_remedy(here) == road.SCRIPT_UV_MISSING_LIBRARY_REMEDY
    assert (
        road.SCRIPT_UV_MISSING_LIBRARY_REMEDY
        == "Run: uv pip install --python .venv/bin/python -r requirements.txt"
    )


def test_a_clone_with_pip_is_still_told_the_pip_command(tmp_path: Path) -> None:
    """The break: always answering the uv sentence, which changes what a clone
    with its own pip has been told since #511."""
    here = _clone(tmp_path, with_pip=True)
    assert road.missing_library_remedy(here) == road.SCRIPT_MISSING_LIBRARY_REMEDY


def test_an_unreadable_check_is_not_taken_for_no_pip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The break: treating a check that failed for another reason as "no pip"
    (unknown is not absent), which would name uv to a clone that may have pip."""
    here = _clone(tmp_path, with_pip=True)
    real_stat = os.stat

    def refuse(path: object, *args: object, **kwargs: object) -> os.stat_result:
        if str(path).endswith(os.path.join(".venv", "bin", "pip")):
            raise PermissionError("no access")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", refuse)
    with caplog.at_level(logging.WARNING, logger="tersio.road"):
        sentence = road.missing_library_remedy(here)
    assert sentence == road.SCRIPT_MISSING_LIBRARY_REMEDY
    assert "no access" in caplog.text
