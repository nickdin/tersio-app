"""The running daemon hands the history the one shared ``Marker`` (#502, #476).

``HistoryPart`` judges only through the marker it is given; every test of its
judging builds the part with a marker itself, so this file takes the real
daemon run (``tests/test_tray_in_the_daemon.py``'s faked desktop, whose helper
replaces the cleanup source) far enough to build the history and reads the part the profile window was handed.
"""
from __future__ import annotations

import pytest

from test_tray_in_the_daemon import _run_until_the_icon_is_up, _Started
from tersio import history_window
from tersio.verdict import Marker


def test_502_the_history_the_daemon_builds_judges_through_the_marker_the_dictations_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: "dict[str, object]" = {}

    async def look(started: _Started) -> None:
        _window, given = started.windows[0]
        part = given["history"]
        seen["part"] = part
        seen["part_marker"] = part._marker  # noqa: SLF001 — the thing under test
        seen["dictation_marker"] = started.dictations[0].marker

    _run_until_the_icon_is_up(monkeypatch, look)

    assert isinstance(seen["part"], history_window.HistoryPart)
    assert isinstance(seen["part_marker"], Marker)
    assert seen["part_marker"] is seen["dictation_marker"]


def test_502_a_judgment_the_shared_marker_writes_tells_the_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The daemon already told the history of a judgment; handing it the same
    marker must not drop that wiring."""
    seen: "dict[str, bool]" = {}

    async def look(started: _Started) -> None:
        part = started.windows[0][1]["history"]
        marker = started.dictations[0].marker
        seen["listening"] = part.logged in marker.judged_listeners

    _run_until_the_icon_is_up(monkeypatch, look)

    assert seen["listening"] is True
