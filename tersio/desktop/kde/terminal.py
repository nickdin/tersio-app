"""How KDE Plasma finds its terminal (GitHub issue #699).

Plasma keeps the user's choice of terminal in ``kdeglobals``, under
``[General]`` as ``TerminalApplication`` (what System Settings → Default
Applications writes).  That comes first; ``konsole``, Plasma's own, next; then
the terminals any desktop might have (:data:`tersio.desktop.terminal.COMMON_TERMINALS`).
A file that cannot be read is no choice, said in the log, and the search goes on.
"""

from __future__ import annotations

import configparser
import logging
import os
import shutil
from collections.abc import Mapping
from pathlib import Path

from tersio.desktop import terminal
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

LOOKED_FOR = "Plasma's TerminalApplication setting, konsole, and the usual terminals"


def configured_terminal(env: Mapping[str, str]) -> str | None:
    """The terminal named in ``kdeglobals``, or ``None`` when none is."""
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME", "~")).expanduser() / ".config")
    path = Path(base) / "kdeglobals"
    parser = configparser.RawConfigParser(strict=False, interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except (OSError, configparser.Error, UnicodeDecodeError) as exc:
        logger.warning("could not read %s for the terminal setting: %s", path, exception_text(exc))
        return None
    value = parser.get("General", "TerminalApplication", fallback="").strip()
    return value or None


def open_terminal(
    command: str,
    folder: "Path | None",
    *,
    env: Mapping[str, str] | None = None,
    which: terminal.Which = shutil.which,
    spawn: terminal.Spawn = terminal.spawn_detached,
) -> None:
    """Open a terminal running *command*; raises ``TerminalNotFound`` with none."""
    chosen = configured_terminal(os.environ if env is None else env)
    terminal.open_in_terminal(
        command,
        folder,
        [*([chosen] if chosen else []), "konsole", *terminal.COMMON_TERMINALS],
        looked_for=LOOKED_FOR,
        which=which,
        spawn=spawn,
    )
