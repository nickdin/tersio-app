"""Open a terminal window running one command (GitHub issue #699).

The part every desktop shares: given the terminals a desktop would try, in its
order, find the first one installed and start it.  What differs between
desktops is only *which terminals, in which order* — ``kde/terminal.py`` and
``hyprland/terminal.py`` each decide that, and nothing here names a desktop.

**The terminal is left open when the command ends**, behind a line asking for
Enter, because setup prints what it did and a window that vanished with the
answer would be worse than none.  **The command is handed to ``sh -c`` as one
argument**, never glued into a terminal's own command line, so no terminal's
quoting rules touch it.

**None found is a named failure** (:class:`tersio.desktop.TerminalNotFound`),
and so is a terminal that was found but would not start: the caller turns each
into a card that gives the command to copy.
"""

from __future__ import annotations

import itertools
import logging
import os
import shlex
import shutil
import subprocess
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from tersio.desktop import TerminalNotFound
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: What a terminal needs in front of the program it is to run, by its own name.
#: A terminal not in this table is run with ``-e``, which most take.
_RUN_FLAGS: Mapping[str, tuple[str, ...]] = {
    "alacritty": ("-e",),
    "foot": (),
    "footclient": (),
    "ghostty": ("-e",),
    "gnome-terminal": ("--",),
    "kgx": ("--",),
    "kitty": (),
    "konsole": ("-e",),
    "ptyxis": ("--",),
    "wezterm": ("start", "--"),
    "xdg-terminal-exec": (),
    "xfce4-terminal": ("-x",),
    "xterm": ("-e",),
}

#: Terminals tried after the ones a desktop names, in this order, so a machine
#: with any common terminal installed has one.
COMMON_TERMINALS: tuple[str, ...] = (
    "alacritty",
    "kitty",
    "foot",
    "ghostty",
    "wezterm",
    "konsole",
    "gnome-terminal",
    "xfce4-terminal",
    "xterm",
)

#: What puts a program in a systemd scope of its own, so it is not in Tersio's
#: control group (GitHub issue #728, the bug issue #94 fixed for ``wl-copy``):
#: a terminal left in Tersio's unit keeps it ``active (running)`` after Quit,
#: and a stop of Tersio kills setup mid key entry.  **The unit name never
#: begins ``app-``**, which ``xdg-desktop-portal`` reads as an app id.
_SCOPE_LAUNCHER = ("systemd-run", "--user", "--scope", "--quiet", "--collect")

#: Makes each scope name unique inside one run: ``systemd-run`` refuses a name
#: that is taken, and a terminal stays open for as long as the user likes.
_scope_serial = itertools.count()

#: How long a launch is watched for an early refusal.  In scope mode
#: ``systemd-run`` stays until the terminal closes; one that exits non-zero this
#: soon was refused (no user manager, a name taken) and the terminal never ran.
REFUSAL_WINDOW_S = 0.5

#: How a program name is looked up on ``PATH``; replaced by tests.
Which = Callable[[str], "str | None"]
#: How the terminal is started; replaced by tests.  Returns once it has started.
Spawn = Callable[[list[str], "Path | None"], object]


def terminal_name(entry: str) -> str | None:
    """The program in a configured terminal, or ``None`` when there is none.

    A setting may carry arguments (``$TERMINAL`` as ``kitty --single-instance``);
    the name is its first word.  An unreadable quoting is no name.
    """
    try:
        words = shlex.split(entry)
    except ValueError:
        return None
    return words[0] if words else None


def scope_name(pid: int, serial: int) -> str:
    """The unit name one terminal's scope is given: ``tersio-terminal-<pid>-<serial>``."""
    return f"tersio-terminal-{pid}-{serial}"


def scoped(argv: list[str]) -> list[str]:
    """*argv* run inside a transient systemd scope of its own (#728)."""
    unit = scope_name(os.getpid(), next(_scope_serial))
    return [*_SCOPE_LAUNCHER, f"--unit={unit}", "--", *argv]


def spawn_detached(argv: list[str], folder: "Path | None") -> object:
    """Start *argv* detached from Tersio, so closing Tersio leaves the window.

    **Raises** ``OSError`` when the program is missing or exits non-zero within
    :data:`REFUSAL_WINDOW_S`, which is how a refused scope looks from here.
    """
    process = subprocess.Popen(  # noqa: S603 — argv is a list, never a shell string
        argv,
        cwd=folder,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        code = process.wait(timeout=REFUSAL_WINDOW_S)
    except subprocess.TimeoutExpired:
        return process
    if code != 0:
        raise OSError(f"{argv[0]} exited {code} at once")
    return process


def script_for(command: str) -> str:
    """The shell text a terminal runs: the command, then a wait for Enter."""
    return f"{command}; printf '\\nPress Enter to close this window. '; read _unused"


def open_in_terminal(
    command: str,
    folder: "Path | None",
    candidates: Iterable[str],
    *,
    looked_for: str,
    which: Which = shutil.which,
    spawn: Spawn = spawn_detached,
) -> None:
    """Start the first of *candidates* that is installed, running *command*.

    *candidates* are program names in the desktop's order; *looked_for* is the
    desktop's own words for where it looked, which the failure carries.
    **Raises** :class:`TerminalNotFound` with none installed; a terminal that
    is found and will not start is logged, and the next is tried, so one broken
    entry never hides a working one.  If every one that was found failed, the
    failure says so and names the last reason.
    """
    last_failure: str | None = None
    seen: set[str] = set()
    for entry in candidates:
        name = terminal_name(entry)
        if name is None or name in seen:
            continue
        seen.add(name)
        found = which(name)
        if found is None:
            continue
        extra = shlex.split(entry)[1:]
        flags = _RUN_FLAGS.get(Path(name).name, ("-e",))
        argv = [found, *extra, *flags, "sh", "-c", script_for(command)]
        try:
            try:
                spawn(scoped(argv), folder)
            except OSError as scope_exc:
                logger.warning(
                    "could not start %s in a scope of its own (%s), so it is "
                    "started inside Tersio's control group: Quit will leave "
                    "Tersio's unit running while the window is open, and a stop "
                    "of Tersio would take setup with it (GitHub issue #728)",
                    name,
                    exception_text(scope_exc),
                )
                spawn(argv, folder)
        except OSError as exc:
            last_failure = f"{name} would not start: {exception_text(exc)}"
            logger.warning("terminal %s would not start: %s", name, exception_text(exc))
            continue
        logger.info("opened %s running the command", name)
        return
    if last_failure is not None:
        raise TerminalNotFound(f"no terminal would start ({last_failure})")
    raise TerminalNotFound(f"no terminal found ({looked_for})")


__all__ = [
    "COMMON_TERMINALS",
    "open_in_terminal",
    "scope_name",
    "scoped",
    "spawn_detached",
    "script_for",
    "terminal_name",
]
