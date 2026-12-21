"""Print the Hyprland config lines that give Tersio's shortcuts their keys.

    .venv/bin/python -m tersio.desktop.hyprland

Two sets are printed, one for each of Hyprland's config formats, and the header
over each says which file it goes in: use the one for yours.  Written from
Tersio's own shortcut names and the keys in ``config.json``
(``hotkey_cleaned``, ``hotkey_raw``, ``hotkey_mark_wrong``,
``hotkey_translate``, and ``hotkey_revise`` while ``revision_key`` is on) — the
same shortcuts the daemon registers — so they cannot drift from what Tersio
asks for.

**The one module in the layer that reads the config**, and it may: it is an
entry point a person runs, not part of choosing a desktop, which is what
``tests/test_desktop_layer.py`` keeps settings away from.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from tersio.config import Config
from tersio.desktop.hyprland.hotkeys import config_blocks
from tersio.identity import APP_ID
from tersio.shortcuts import registered_shortcuts


def main(argv: Sequence[str] = ()) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--app-id",
        default=APP_ID,
        help=(
            "the app id the lines are written for; Tersio's startup card names it "
            "when Hyprland holds the shortcuts under another one"
        ),
    )
    args = parser.parse_args(argv)
    cfg = Config.load()
    # The keys the daemon claims, from the same one place: the revision key
    # only when `revision_key` is on.
    shortcuts = registered_shortcuts(cfg)
    # Nothing outside the two sets: each line printed is a bind, a comment, or
    # the one blank line between the sets.
    print(config_blocks(shortcuts, args.app_id))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
