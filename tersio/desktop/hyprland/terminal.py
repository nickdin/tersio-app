"""How Hyprland finds a terminal (GitHub issue #699).

Hyprland has no terminal setting of its own, so the search follows what a
session on it conventionally carries: the ``TERMINAL`` environment variable, then
``xdg-terminal-exec`` (the freedesktop helper that knows the user's choice), then
the terminals any desktop might have
(:data:`tersio.desktop.terminal.COMMON_TERMINALS`).  An unset or empty variable
is no choice.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from pathlib import Path

from tersio.desktop import terminal

LOOKED_FOR = "$TERMINAL, xdg-terminal-exec, and the usual terminals"


def open_terminal(
    command: str,
    folder: "Path | None",
    *,
    env: Mapping[str, str] | None = None,
    which: terminal.Which = shutil.which,
    spawn: terminal.Spawn = terminal.spawn_detached,
) -> None:
    """Open a terminal running *command*; raises ``TerminalNotFound`` with none."""
    source = os.environ if env is None else env
    chosen = source.get("TERMINAL", "").strip()
    terminal.open_in_terminal(
        command,
        folder,
        [*([chosen] if chosen else []), "xdg-terminal-exec", *terminal.COMMON_TERMINALS],
        looked_for=LOOKED_FOR,
        which=which,
        spawn=spawn,
    )
