"""Reading KDE's own record of which key the hotkey actually holds.

Why Tersio reads a KDE config file at all: the GlobalShortcuts portal reports a
success it did not deliver.  Ask for a key another shortcut already holds and
the portal registers the shortcut, attaches no key, and reports the key you
asked for anyway — from the portal alone, a hotkey that will never fire looks
identical to one that works (``docs/wayland-input.md`` § The portal reports a
success it did not deliver).

The Phase 1 review then found a defect *in that check*: it returned the first
matching line whatever section it sat under, and the shortcut is filed under the
launching program's app id, so several sections can hold the same id.  Sections
are written alphabetically, so a live entry sorting early could mask a dead one
— the check written to catch a silent failure reporting it inverted.  The
several-components test below is that finding, pinned.

The file is KDE's and its shape is KDE's to change, so a shape this parser does
not recognise must cost a missing warning, never a crash.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tersio.shortcuts import SHORTCUT_ID
from tersio.desktop.kde.hotkeys import stored_bindings

# The real shape, copied from ~/.config/kglobalshortcutsrc: the value is
# `active,default,friendly name`, and an empty first field is a dead shortcut.
LIVE = "Ctrl+Space,Ctrl+Space,Dictate with Tersio"
DEAD = ",Ctrl+Space,Dictate with Tersio"


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "kglobalshortcutsrc"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_live_shortcut_reports_its_key(tmp_path: Path) -> None:
    path = _write(tmp_path, f"[org.kde.konsole]\n{SHORTCUT_ID}={LIVE}\n")
    assert stored_bindings(SHORTCUT_ID, path) == [("org.kde.konsole", "Ctrl+Space")]


def test_a_registered_shortcut_holding_no_key_reports_an_empty_key(tmp_path: Path) -> None:
    """This is the whole failure: registered, reported as granted, never fires."""
    path = _write(tmp_path, f"[org.kde.konsole]\n{SHORTCUT_ID}={DEAD}\n")
    assert stored_bindings(SHORTCUT_ID, path) == [("org.kde.konsole", "")]


def test_every_component_is_reported_not_just_the_first(tmp_path: Path) -> None:
    """The Phase 1 review's high finding, pinned.

    ``[org.kde.konsole]`` sorts before ``[tersio]``, so a first-match-wins read
    would report this pair as live and the dead entry would never be seen.
    """
    path = _write(
        tmp_path,
        f"[org.kde.konsole]\n{SHORTCUT_ID}={LIVE}\n\n[tersio]\n{SHORTCUT_ID}={DEAD}\n",
    )
    assert stored_bindings(SHORTCUT_ID, path) == [
        ("org.kde.konsole", "Ctrl+Space"),
        ("tersio", ""),
    ]


def test_a_file_without_the_shortcut_reports_an_empty_list(tmp_path: Path) -> None:
    """Empty list means 'read it, no such shortcut' — a different problem."""
    path = _write(tmp_path, "[kwin]\nSwitch Window Left=Meta+Alt+Left,,Switch\n")
    assert stored_bindings(SHORTCUT_ID, path) == []


def test_a_file_that_cannot_be_read_reports_none(tmp_path: Path) -> None:
    """None means 'no facts', which must not be read as 'no shortcut'."""
    assert stored_bindings(SHORTCUT_ID, tmp_path / "not-there") is None


def test_a_longer_id_starting_with_this_one_is_not_a_match(tmp_path: Path) -> None:
    """Phase 5 adds a second shortcut; the two ids must not read each other's keys."""
    path = _write(tmp_path, f"[org.kde.konsole]\n{SHORTCUT_ID}-raw={LIVE}\n")
    assert stored_bindings(SHORTCUT_ID, path) == []


def test_an_entry_before_any_section_is_still_reported(tmp_path: Path) -> None:
    """Its component is unknown, which is worth saying rather than dropping."""
    path = _write(tmp_path, f"{SHORTCUT_ID}={DEAD}\n")
    assert stored_bindings(SHORTCUT_ID, path) == [("", "")]


def test_a_byte_that_is_not_utf8_does_not_take_tersio_down(tmp_path: Path) -> None:
    """Someone else's friendly name must not be able to abort startup.

    ``UnicodeDecodeError`` is a ``ValueError``, not an ``OSError``, so before the
    Phase 1 review this escaped the guard and crashed the program.
    """
    path = tmp_path / "kglobalshortcutsrc"
    path.write_bytes(
        f"[org.kde.konsole]\n{SHORTCUT_ID}=".encode() + b"Ctrl+Space,Ctrl+Space,caf\xe9\n"
    )
    assert stored_bindings(SHORTCUT_ID, path) == [("org.kde.konsole", "Ctrl+Space")]


def test_a_directory_where_the_file_should_be_reports_none(tmp_path: Path) -> None:
    assert stored_bindings(SHORTCUT_ID, tmp_path) is None


@pytest.mark.parametrize("line", ["", "   ", "# a comment", "[unclosed", "no-equals-here"])
def test_junk_lines_are_skipped(tmp_path: Path, line: str) -> None:
    path = _write(tmp_path, f"[org.kde.konsole]\n{line}\n{SHORTCUT_ID}={LIVE}\n")
    assert stored_bindings(SHORTCUT_ID, path) == [("org.kde.konsole", "Ctrl+Space")]


# ---------------------------------------------------------------------------
# KDE's second spelling of "no key", found in Phase 5
# ---------------------------------------------------------------------------

def test_the_literal_none_is_read_as_no_key_attached(tmp_path) -> None:  # noqa: ANN001
    """KDE writes ``none`` as well as an empty field, and both mean dead.

    Met when a trigger the portal could not parse was accepted and attached to
    nothing. Left as it came, ``none`` is a truthy string, so the liveness
    check that used to read this function (removed by GitHub issue #4)
    reported a dead hotkey as live and printed
    ``hotkey live: tersio-dictate-raw is none``.
    """
    path = tmp_path / "kglobalshortcutsrc"
    path.write_text(
        "[org.kde.konsole]\ntersio-dictate-raw=none,none,Dictate with Tersio\n",
        encoding="utf-8",
    )
    assert stored_bindings("tersio-dictate-raw", path) == [("org.kde.konsole", "")]


def test_a_real_key_is_still_returned_unchanged(tmp_path) -> None:  # noqa: ANN001
    """The control: the normalisation must not eat a working binding."""
    path = tmp_path / "kglobalshortcutsrc"
    path.write_text(
        "[org.kde.konsole]\ntersio-dictate=Ctrl+Space,Ctrl+Space,Dictate\n",
        encoding="utf-8",
    )
    assert stored_bindings("tersio-dictate", path) == [("org.kde.konsole", "Ctrl+Space")]
