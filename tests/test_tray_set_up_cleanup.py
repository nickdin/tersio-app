"""The tray's cleanup-off line is a clickable *Set up cleanup…* (GitHub issue #699).

With cleaned dictation off the line opens a terminal running the running road's
setup command; with it on there is no such line.  Setup stays the one thing that
stores a secret (ADR-0016): the tray only starts it.  Where no terminal can be
opened a card gives the command to copy — a click never does nothing.

The expected words are written here from the ticket, never read back from the
code under test: the source road's command is ``./run.sh setup``, the package
road's ``tersio setup``.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from desktops import PARTS, FakeTerminal
from test_tray import FakeIcon
from test_tray_in_the_daemon import _no_key, _run_until_the_icon_is_up, _wait_until
from tersio import road, tray
from tersio.cleanup import REMEDY_SETUP, CleanupUnavailable
from tersio.desktop import TerminalNotFound
from tersio.tray import Pause, Tray

#: The folder this checkout's code sits in: where ``./run.sh setup`` is run from.
CLONE = Path(__file__).resolve().parent.parent


def _tray(
    terminal: FakeTerminal | None, said: list[str] | None = None
) -> tuple[Tray, FakeIcon, tray.CleanupState]:
    state = tray.CleanupState()

    async def say(message: str) -> None:
        assert said is not None
        said.append(message)

    obj = Tray(
        pause=Pause(),
        stop=lambda: None,
        cleanup=state,
        open_terminal=terminal,
        say=say if said is not None else None,
    )
    icon = FakeIcon()
    obj.attach(icon)
    return obj, icon, state


def _off() -> CleanupUnavailable:
    return CleanupUnavailable("no key anywhere yet", REMEDY_SETUP)


def test_with_cleanup_off_the_menu_holds_a_clickable_set_up_cleanup() -> None:
    """Break: the line stays greyed (``enabled=False``) or keeps the old
    statement as its label, and nobody can click it."""
    obj, _, state = _tray(FakeTerminal())
    asyncio.run(state.record(_off()))

    first = obj.menu()[0]

    assert (first.id, first.label, first.enabled) == (tray.CLEANUP_ITEM, "Set up cleanup…", True)


def test_with_cleanup_on_there_is_no_such_line() -> None:
    """Break: the line shows whatever the state, a standing button for a
    problem that is not there."""
    obj, _, _ = _tray(FakeTerminal())

    assert tray.CLEANUP_ITEM not in [item.id for item in obj.menu()]


def test_clicking_it_asks_the_desktop_for_a_terminal_running_the_source_roads_command() -> None:
    """Break: the click does nothing, or a second spelling of the command
    (anything but ``./run.sh setup``), or the wrong folder: ``./run.sh`` only
    exists in the clone."""
    terminal = FakeTerminal()
    obj, _, state = _tray(terminal)
    asyncio.run(state.record(_off()))

    asyncio.run(obj.clicked(tray.CLEANUP_ITEM))

    assert terminal.calls == [("./run.sh setup", CLONE)]


def test_on_the_package_road_it_runs_tersio_setup_and_needs_no_folder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Break: the package road is told the source road's command, which does
    not exist there."""
    monkeypatch.setattr(road, "started_from_package", lambda source=None: True)
    terminal = FakeTerminal()
    obj, _, state = _tray(terminal)
    asyncio.run(state.record(_off()))

    asyncio.run(obj.clicked(tray.CLEANUP_ITEM))

    assert terminal.calls == [("tersio setup", None)]


def test_a_click_with_cleanup_on_opens_nothing() -> None:
    """The ids arrive off the message bus; a click on the line while it is not
    shown must not start setup.  Break: the click handler forgets to look at
    whether cleanup is off."""
    terminal = FakeTerminal()
    obj, _, _ = _tray(terminal)

    asyncio.run(obj.clicked(tray.CLEANUP_ITEM))

    assert terminal.calls == []


def test_no_terminal_raises_a_card_with_the_command_to_copy() -> None:
    """Break: the failure is only logged and the user sees nothing happen, or
    the card names the failure and no command."""
    terminal = FakeTerminal()
    terminal.error = TerminalNotFound("no terminal found (the usual ones)")
    said: list[str] = []
    obj, _, state = _tray(terminal, said)
    asyncio.run(state.record(_off()))

    asyncio.run(obj.clicked(tray.CLEANUP_ITEM))

    assert len(said) == 1
    assert "could not open a terminal" in said[0]
    assert "no terminal found (the usual ones)" in said[0]
    assert f"cd {CLONE} && ./run.sh setup" in said[0]


def test_the_card_on_the_package_road_is_just_the_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Break: the package road's card carries a ``cd`` into a folder that has
    nothing to run there."""
    monkeypatch.setattr(road, "started_from_package", lambda source=None: True)
    terminal = FakeTerminal()
    terminal.error = TerminalNotFound("none")
    said: list[str] = []
    obj, _, state = _tray(terminal, said)
    asyncio.run(state.record(_off()))

    asyncio.run(obj.clicked(tray.CLEANUP_ITEM))

    assert said[0].endswith("run this in a terminal yourself: tersio setup")


def test_clicking_in_the_running_daemon_reaches_the_desktops_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The wiring: ``daemon.run`` hands the tray the *detected desktop's*
    opener, so the click reaches the fake desktop's terminal.  Break: the
    daemon leaves ``open_terminal`` out and the line stays greyed."""
    terminal = FakeTerminal()
    monkeypatch.setattr(PARTS, "open_terminal", terminal, raising=False)

    async def click(started) -> None:  # noqa: ANN001
        await started.trays[0].clicked(tray.CLEANUP_ITEM)
        await _wait_until(lambda: bool(terminal.calls), "the terminal was asked for")

    _run_until_the_icon_is_up(monkeypatch, click, cleanup=_no_key())

    assert terminal.calls == [("./run.sh setup", CLONE)]
