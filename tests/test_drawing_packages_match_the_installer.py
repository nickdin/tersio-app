"""The "cannot be drawn" message names the installer's drawing packages (#577).

On the script road the box, the sign and the profile window end their message on
``road.cannot_draw_remedy()``, which says what to install.  ``./install.sh``
keeps its own two lists, ``DEBIAN_PACKAGES`` and ``ARCH_PACKAGES``.  A package
on one side only sends a person to install, run the installer and be stopped
again, so the two are compared for equality: the installer's list, read from
``install.sh`` itself, minus the packages that have nothing to do with drawing.

A package added to ``install.sh`` turns this red until it is either named in the
message or listed below as one that does not draw.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tersio import road

INSTALL_SH = Path(__file__).resolve().parent.parent / "install.sh"


@pytest.mark.parametrize(
    "command, variable, not_for_drawing",
    [
        ("sudo apt install", "DEBIAN_PACKAGES", {"python3-venv", "wl-clipboard", "libportaudio2"}),
        ("sudo pacman -S", "ARCH_PACKAGES", {"wl-clipboard", "portaudio"}),
    ],
    ids=["debian", "arch"],
)
def test_the_message_names_exactly_the_installers_drawing_packages(
    tmp_path: Path, command: str, variable: str, not_for_drawing: set[str]
) -> None:
    """Turns red when a drawing package is on one side only: left out of or
    added to the message alone, or left out of or added to ``install.sh``'s
    list alone."""
    listed = re.search(rf'^{variable}="([^"]*)"', INSTALL_SH.read_text(encoding="utf-8"), re.M)
    assert listed is not None, f"install.sh no longer sets {variable}"

    # A source folder with no package marker: the script road.
    message = road.cannot_draw_remedy(tmp_path / "clone" / "tersio" / "road.py")

    # The run of package names after the command; the sentence's punctuation ends it.
    named = re.search(rf"{command} ((?:[a-z0-9][a-z0-9.+-]* ?)+)", message)
    assert named is not None, f"the message has no `{command}`: {message}"

    assert set(named.group(1).split()) == set(listed.group(1).split()) - not_for_drawing
