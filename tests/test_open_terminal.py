"""How each desktop finds a terminal, and what none found looks like (issue #699).

No test starts a real terminal: the environment, the settings file, the
program lookup and the spawn are all replaced.  The expected command lines are
written here from what the terminals take, not read back from the code.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tersio.desktop import Desktop, TerminalNotFound, cannot_open_terminal
from tersio.desktop import hyprland, kde, terminal
from tersio.desktop.hyprland import terminal as hypr_terminal
from tersio.desktop.kde import terminal as kde_terminal

SCRIPT = "./run.sh setup; printf '\\nPress Enter to close this window. '; read _unused"


def unscoped(argv: list[str]) -> list[str]:
    """What a launch would run, without ``systemd-run … --`` in front (#728)."""
    return argv[argv.index("--") + 1 :] if argv[0] == "systemd-run" else argv


class _Machine:
    """Which programs exist, and what was started."""

    def __init__(self, *installed: str) -> None:
        self.installed = set(installed)
        self.started: list[tuple[list[str], Path | None]] = []
        self.refuse: set[str] = set()

    def which(self, name: str) -> str | None:
        return f"/usr/bin/{name}" if name in self.installed else None

    def spawn(self, argv: list[str], folder: Path | None) -> None:
        # The terminal is launched inside a systemd scope since #728; these
        # tests are about *which terminal and which flags*, so they see the
        # terminal's own argv, with the scope launcher's words taken off.
        argv = unscoped(argv)
        if Path(argv[0]).name in self.refuse:
            raise PermissionError("not allowed")
        self.started.append((argv, folder))


def _kde(machine: _Machine, home: Path, **env: str) -> None:
    kde_terminal.open_terminal(
        "./run.sh setup",
        Path("/clone"),
        env={"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), **env},
        which=machine.which,
        spawn=machine.spawn,
    )


def _hypr(machine: _Machine, **env: str) -> None:
    hypr_terminal.open_terminal(
        "./run.sh setup",
        Path("/clone"),
        env=env,
        which=machine.which,
        spawn=machine.spawn,
    )


def _kdeglobals(home: Path, text: str) -> None:
    (home / ".config").mkdir(parents=True, exist_ok=True)
    (home / ".config" / "kdeglobals").write_text(text, encoding="utf-8")


# --- KDE ---------------------------------------------------------------------


def test_kde_uses_the_terminal_the_user_chose_in_kdeglobals(tmp_path: Path) -> None:
    """Break: the setting is ignored and konsole is always taken."""
    _kdeglobals(tmp_path, "[General]\nTerminalApplication=kitty\n")
    machine = _Machine("kitty", "konsole")

    _kde(machine, tmp_path)

    assert machine.started == [(["/usr/bin/kitty", "sh", "-c", SCRIPT], Path("/clone"))]


def test_kde_falls_back_to_konsole_when_nothing_is_chosen(tmp_path: Path) -> None:
    """Break: no setting is treated as no terminal."""
    machine = _Machine("konsole", "xterm")

    _kde(machine, tmp_path)

    assert machine.started == [(["/usr/bin/konsole", "-e", "sh", "-c", SCRIPT], Path("/clone"))]


def test_kde_skips_a_chosen_terminal_that_is_not_installed(tmp_path: Path) -> None:
    """Break: a stale setting hides every working terminal."""
    _kdeglobals(tmp_path, "[General]\nTerminalApplication=gone\n")
    machine = _Machine("xterm")

    _kde(machine, tmp_path)

    assert machine.started[0][0][0] == "/usr/bin/xterm"


def test_kde_with_an_unreadable_settings_file_still_finds_konsole(tmp_path: Path) -> None:
    """The odd input: ``kdeglobals`` holding bytes that are no text.  Break: the
    decoding error escapes and the click fails instead of opening konsole."""
    (tmp_path / ".config").mkdir()
    (tmp_path / ".config" / "kdeglobals").write_bytes(b"\xff\xfe\x00[General\n")
    machine = _Machine("konsole")

    _kde(machine, tmp_path)

    assert machine.started[0][0][0] == "/usr/bin/konsole"


def test_kde_with_no_terminal_at_all_is_a_named_failure(tmp_path: Path) -> None:
    """Break: the call returns as if it had opened something."""
    with pytest.raises(TerminalNotFound, match="no terminal found"):
        _kde(_Machine(), tmp_path)


# --- Hyprland ----------------------------------------------------------------


def test_hyprland_uses_the_terminal_variable_with_its_own_arguments() -> None:
    """Break: the variable is ignored, or its arguments are glued into the
    program name."""
    machine = _Machine("kitty", "alacritty")

    _hypr(machine, TERMINAL="kitty --single-instance")

    assert machine.started == [
        (["/usr/bin/kitty", "--single-instance", "sh", "-c", SCRIPT], Path("/clone"))
    ]


def test_hyprland_then_tries_xdg_terminal_exec() -> None:
    """Break: the freedesktop helper is not tried and a machine with only it
    finds no terminal."""
    machine = _Machine("xdg-terminal-exec")

    _hypr(machine)

    assert machine.started == [(["/usr/bin/xdg-terminal-exec", "sh", "-c", SCRIPT], Path("/clone"))]


def test_hyprland_gives_the_arguments_a_terminal_needs_to_run_a_program() -> None:
    """Break: every terminal is given ``-e``, which foot and kitty read as
    something else."""
    machine = _Machine("alacritty")

    _hypr(machine)

    assert machine.started[0][0] == ["/usr/bin/alacritty", "-e", "sh", "-c", SCRIPT]


def test_hyprland_with_an_empty_terminal_variable_and_nothing_installed_names_what_it_tried() -> None:
    """Break: an empty ``$TERMINAL`` is looked up as a program called ``""``, or
    the failure does not say where it looked."""
    with pytest.raises(TerminalNotFound, match=r"\$TERMINAL, xdg-terminal-exec"):
        _hypr(_Machine(), TERMINAL="")


def test_hyprland_with_a_garbled_terminal_variable_goes_on_to_the_next() -> None:
    """The odd input: ``TERMINAL='kitty "'`` cannot be split.  Break: the
    quoting error escapes."""
    machine = _Machine("xterm")

    _hypr(machine, TERMINAL='kitty "')

    assert machine.started[0][0][0] == "/usr/bin/xterm"


# --- Both ---------------------------------------------------------------------


def test_a_terminal_that_will_not_start_does_not_hide_the_next_one() -> None:
    """Break: the first spawn failure aborts the search."""
    machine = _Machine("kitty", "xterm")
    machine.refuse = {"kitty"}

    _hypr(machine, TERMINAL="kitty")

    assert machine.started[0][0][0] == "/usr/bin/xterm"


def test_when_every_terminal_found_will_not_start_it_says_so() -> None:
    """Break: the failure claims none was found, sending the user to install
    one they have."""
    machine = _Machine("kitty")
    machine.refuse = {"kitty"}

    with pytest.raises(TerminalNotFound, match="would not start: not allowed|PermissionError"):
        _hypr(machine, TERMINAL="kitty")


def test_the_command_is_one_argument_and_the_terminal_stays_open() -> None:
    """Break: the command is glued into the terminal's own words, or the window
    closes the moment setup ends, taking what it printed with it."""
    machine = _Machine("foot")

    _hypr(machine, TERMINAL="foot")

    *_, script = machine.started[0][0]
    assert script.startswith("./run.sh setup; ")
    assert "read " in script


def test_each_desktop_hands_the_layer_its_own_opener() -> None:
    """Break: a desktop is built without its opener and silently has the
    default, which only ever fails."""
    class Bus:
        """Just what building a desktop reads from the bus: its name, and a place
        to register a handler.  Nothing is sent."""

        unique_name = ":1.7"

        def add_message_handler(self, handler: object) -> None:
            pass

    kde_desktop = kde.build(Bus())  # type: ignore[arg-type]
    hypr_desktop = hyprland.build(Bus())  # type: ignore[arg-type]

    assert kde_desktop.open_terminal is kde_terminal.open_terminal
    assert hypr_desktop.open_terminal is hypr_terminal.open_terminal


def test_a_desktop_nobody_taught_says_so_rather_than_doing_nothing() -> None:
    """Break: the default returns quietly."""
    assert Desktop.__dataclass_fields__["open_terminal"].default is cannot_open_terminal
    with pytest.raises(TerminalNotFound, match="no way"):
        cannot_open_terminal("./run.sh setup", None)


def test_the_shared_search_skips_a_name_it_has_already_tried() -> None:
    """Break: a terminal named twice is started twice when the first fails to
    start (``$TERMINAL`` is often also a common terminal)."""
    machine = _Machine("kitty")
    machine.refuse = {"kitty"}
    attempts: list[str] = []

    def spawn(argv: list[str], folder: Path | None) -> None:
        attempts.append(unscoped(argv)[0])
        raise PermissionError("no")

    with pytest.raises(TerminalNotFound):
        terminal.open_in_terminal(
            "x", None, ["kitty", "kitty", *terminal.COMMON_TERMINALS],
            looked_for="x", which=machine.which, spawn=spawn,
        )

    # Once in a scope and once bare (#728): one terminal, never a second name.
    assert attempts == ["/usr/bin/kitty", "/usr/bin/kitty"]
