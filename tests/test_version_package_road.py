"""The tray's version line on each road (GitHub issue #558).

The package's program sits in ``<root>/app/`` beside a marker ``<root>/PACKAGE``
holding the package's version; a clone has neither.  Every test builds such a
folder in ``tmp_path`` and calls ``version.running_version`` with a *source*
file inside it, so the code under test finds the road itself.

The break these tests forbid: reading only ``git describe`` (the package road
then says *unversioned*), showing the marker's text without the ``v``, or an
empty marker giving an empty line instead of *unversioned*.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from tersio import road, version


def _source_file(root: Path) -> Path:
    module = root / "app" / "tersio" / "version.py"
    module.parent.mkdir(parents=True)
    module.write_text("")
    return module


def _git_says(monkeypatch: pytest.MonkeyPatch, text: str | None) -> None:
    def fake(folder: Path | None = None) -> str | None:
        return text

    monkeypatch.setattr(version, "git_description", fake)


def test_the_package_road_shows_the_marker_with_a_v(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _git_says(monkeypatch, None)  # git knows nothing here, as in /usr/lib/tersio/app
    module = _source_file(tmp_path)
    (tmp_path / "PACKAGE").write_text("0.1.0\n")
    assert version.running_version(source=module) == "v0.1.0"


def test_a_clone_stays_what_git_describe_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _git_says(monkeypatch, "v0.2.0-3-g0a1b2c3")
    module = _source_file(tmp_path)  # no PACKAGE marker: a clone that sits in app/
    assert version.running_version(source=module) == f"v0.2.0 {version.CHANGED_MARKER}"


@pytest.mark.parametrize("content", ["", "  \n"])
def test_an_empty_marker_gives_unversioned_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, content: str
) -> None:
    _git_says(monkeypatch, "v9.9.9")
    module = _source_file(tmp_path)
    (tmp_path / "PACKAGE").write_text(content)
    with caplog.at_level(logging.INFO):
        line = version.running_version(source=module)
    assert line == "unversioned"
    # An empty marker is a plain answer, not a failed read: ``version`` says it
    # is empty, and ``road`` logs no decode failure and nothing at WARNING.
    # (The break this forbids: an empty marker reported as an unreadable one.)
    assert any("empty" in r.getMessage() for r in caplog.records if r.name == "tersio.version")
    assert not [r for r in caplog.records if r.name == "tersio.road"]
    assert not [r for r in caplog.records if "decode" in r.getMessage().lower()]


def test_an_unreadable_marker_gives_unversioned_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _git_says(monkeypatch, "v9.9.9")
    module = _source_file(tmp_path)
    (tmp_path / "PACKAGE").write_bytes(b"\xff\xfe\x00 not text")
    with caplog.at_level(logging.INFO):
        line = version.running_version(source=module)
    assert line == "unversioned"
    # The reason is the decode failure, said at WARNING by ``tersio.road``.  The
    # break this forbids: ``road.package_version`` logging no reason (the info
    # line in ``version`` holds the word "marker" whatever happens in ``road``).
    reasons = [
        r
        for r in caplog.records
        if r.name == "tersio.road"
        and r.levelno == logging.WARNING
        and "decode" in r.getMessage().lower()
    ]
    assert reasons


def test_the_tray_call_with_no_arguments_shows_the_marker_on_the_package_road(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``version.running_version()`` with no arguments is the call the daemon makes.

    The road is then read from ``tersio.road``'s own location, so this test
    moves that location into a built package.  The break it forbids: reading the
    marker only when *source* is passed, which leaves the package's tray saying
    *unversioned* while every test above stays green.
    """
    module = _source_file(tmp_path)  # <tmp>/app/tersio/version.py
    (module.parent / "road.py").write_text("")
    (tmp_path / "PACKAGE").write_text("0.1.0\n")
    monkeypatch.setattr(road, "__file__", str(module.parent / "road.py"))
    _git_says(monkeypatch, None)
    assert version.running_version() == "v0.1.0"
