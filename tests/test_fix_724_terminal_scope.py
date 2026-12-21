"""The setup terminal runs in a systemd scope of its own (GitHub issue #728).

Spawned inside Tersio's own unit, the terminal kept that unit ``active
(running)`` after Quit and a stop of Tersio killed setup mid key entry — issue
#94's bug for ``wl-copy``.  It is launched the way ``wl-copy`` is: through
``systemd-run --user --scope``, under a unit name that never begins ``app-``
(``xdg-desktop-portal`` reads an app id from that prefix).

No test starts a real terminal or a real ``systemd-run``: the program lookup
and the spawn are replaced.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

from tersio.desktop import terminal

SCOPE_LAUNCHER = ["systemd-run", "--user", "--scope", "--quiet", "--collect"]


class _Machine:
    """Which programs exist, and every argv the spawn was handed, in order."""

    def __init__(self, *installed: str, scope_refused: bool = False) -> None:
        self.installed = set(installed)
        self.scope_refused = scope_refused
        self.argvs: list[list[str]] = []

    def which(self, name: str) -> str | None:
        return f"/usr/bin/{name}" if name in self.installed else None

    def spawn(self, argv: list[str], folder: Path | None) -> None:
        self.argvs.append(argv)
        if argv[0] == "systemd-run" and self.scope_refused:
            raise FileNotFoundError("systemd-run")


def _open(machine: _Machine) -> None:
    terminal.open_in_terminal(
        "./run.sh setup",
        Path("/clone"),
        ["kitty"],
        looked_for="test",
        which=machine.which,
        spawn=machine.spawn,
    )


def test_the_terminal_is_launched_through_a_scope_not_under_a_prefix_of_apps() -> None:
    """Break: the terminal is spawned bare, so it sits in Tersio's own control
    group, or its scope is named ``app-…``, which the portal reads as an app id."""
    machine = _Machine("kitty")

    _open(machine)

    argv = machine.argvs[0]
    assert argv[: len(SCOPE_LAUNCHER)] == SCOPE_LAUNCHER
    unit = [word for word in argv if word.startswith("--unit=")]
    assert len(unit) == 1
    assert unit[0].startswith("--unit=tersio-terminal-")
    assert not unit[0].startswith("--unit=app-")
    assert argv[argv.index("--") + 1] == "/usr/bin/kitty"


def test_two_terminals_get_two_unit_names() -> None:
    """Break: one name for every launch; ``systemd-run`` refuses a name that is
    taken while the first terminal is still open."""
    machine = _Machine("kitty")

    _open(machine)
    _open(machine)

    names = [next(w for w in argv if w.startswith("--unit=")) for argv in machine.argvs]
    assert len(set(names)) == 2


def test_a_scope_that_cannot_be_made_falls_back_to_the_plain_spawn_loudly(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Break: the terminal does not open at all when ``systemd-run`` is missing
    or refuses, or it opens bare and says nothing."""
    machine = _Machine("kitty", scope_refused=True)

    with caplog.at_level(logging.WARNING, logger="tersio.desktop.terminal"):
        _open(machine)

    assert machine.argvs[0][0] == "systemd-run"
    assert machine.argvs[1][0] == "/usr/bin/kitty"
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("systemd-run" in text and "#728" in text for text in warnings)


def test_a_launcher_that_exits_nonzero_at_once_is_a_failure_to_start() -> None:
    """Break: a refused ``systemd-run`` (no user manager, a name taken) looks
    like a started terminal, so no fallback runs and nothing opens.  Runs the
    Python interpreter, never a terminal or a real ``systemd-run``."""
    with pytest.raises(OSError, match="exited 3"):
        terminal.spawn_detached([sys.executable, "-c", "raise SystemExit(3)"], None)


def test_a_launcher_that_ends_cleanly_is_not_a_failure() -> None:
    """Break: every launch that ends inside the watch window is called refused."""
    terminal.spawn_detached([sys.executable, "-c", "pass"], None)


def test_a_terminal_that_fails_in_a_scope_and_bare_is_still_a_named_failure() -> None:
    """Break: the fallback swallows the second failure and reports success."""

    def spawn(argv: list[str], folder: Path | None) -> None:
        raise PermissionError("no")

    with pytest.raises(terminal.TerminalNotFound):
        terminal.open_in_terminal(
            "x", None, ["kitty"], looked_for="t", which=lambda n: f"/usr/bin/{n}", spawn=spawn
        )
