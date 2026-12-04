"""Tersio's hotkeys on KDE: the portal listener, and KDE's own record of it.

Route: the **GlobalShortcuts portal** (:mod:`tersio.desktop.portal_hotkeys`).
Tersio asks the desktop for a key combination by name; from then on that
combination is delivered to Tersio no matter which window has focus, and the
focused window never sees it.  No config file is edited and no session restart
is needed (``docs/wayland-input.md`` § Claiming a hotkey system-wide).

**Everything in this file is a measurement of KDE**, and stays true where it
was measured (ADR-0003).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from dbus_fast.aio import MessageBus

from tersio.desktop.portal_hotkeys import HotkeyListener

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from tersio.desktop.portal import Portal
    from tersio.shortcuts import Shortcut

logger = logging.getLogger(__name__)

#: KDE's own record of which key each global shortcut actually holds.
#:
#: **Read only.**  Writing it is forbidden (``CLAUDE.md § Traps``) and would not
#: take effect anyway: KWin serves shortcuts here and does not re-read the file.
KGLOBALSHORTCUTS_FILE = Path.home() / ".config" / "kglobalshortcutsrc"

# Why the default triggers in :mod:`tersio.shortcuts` are what they are —
# measured on this desktop, and kept beside the code that asks for them.
#
# **The cleaned dictation's default is ``LOGO+D`` (Super+D), since issue #240,
# chosen 2026-10-01.**  Omarchy's launcher also holds Windows+Space, which was
# the default before, so that key could not stay.  On KDE Plasma 6 Meta+D is
# believed to be held by Peek at Desktop — inferred, not measured, as
# ``docs/desktops.md`` says — so on KDE it may need choosing by hand.
#
# **History: the two keys swapped on 2026-08-24**, GitHub issue #5: the cleaned
# dictation moved to ``LOGO+SPACE`` (Meta+Space) and the raw one to
# ``CTRL+SPACE``.  Cleaned is the mode Nicklas uses for nearly everything, and
# Meta+Space is where his hand already went.  Both keys were already proven on
# this desktop — they are each other's, traded — so the swap carried no
# question about whether either key was free.  ``LOGO+SPACE`` is no longer the
# default; the reasoning is kept because the identity change below still
# explains why a trigger is only read once.
#
# **The swap had to ride along with the identity change and could not be done
# on its own.**  A trigger is asked for only at the moment a shortcut is first
# registered with the desktop, and Tersio's shortcuts had been registered under
# the launching program's name for months.  Moving to Tersio's own name
# (``tersio/identity.py``) registers all three afresh, which is the one moment
# these values are read at all.  Done at any other time it would have meant two
# passes through System Settings by hand with a temporary key in between,
# because the two shortcuts would each want ``Meta+Space`` at once.
#
# **A free combination is not enough — every combination *inside* it has to be
# free too.**  The raw hotkey was ``CTRL+ALT+SPACE`` until 2026-08-20, chosen
# because ``kglobalshortcutsrc`` had no such line.  It was the worst available
# choice: drop Ctrl and it is Alt+Space, which opens KRunner, and drop Alt and
# it is Ctrl+Space, which was Tersio's *other* hotkey then and is the raw one
# now.  Nicklas found it in use — releasing the keys in a particular order
# raised KRunner, which took the focus, so the focus guard then refused to
# paste and the dictation went to the clipboard instead of the field.
#
# **And ``kglobalshortcutsrc`` cannot answer the question on its own.**  KRunner
# holds Alt+Space without appearing in that file anywhere — measured 2026-08-20,
# and it is not in ``krunnerrc``, ``kwinrc`` or ``plasmashellrc`` either.  The
# file is the honest record of what the desktop stored for *these ids*; it is
# not an inventory of what the desktop has taken.  So a candidate key is checked
# by pressing it, not by grepping.
#
# **The Windows key is spelled ``LOGO``**, and only that.  Measured 2026-08-20
# by binding six probe shortcuts in one call: ``LOGO+F8`` was stored as
# ``Meta+F8``, while ``META+F8``, ``SUPER+F8``, ``Meta+F8`` and ``WIN+F8`` were
# every one of them accepted and then stored as ``none`` — the portal reporting
# success for a key it never attached, for the fourth time.  ``CTRL+F8`` in the
# same call worked, which is what makes it a spelling problem rather than a
# collision.  These are the XDG shortcuts spec's own names, not Qt's or KDE's.
#
# **``CTRL+ALT+B``**, the key that marks the last dictation wrong.  ``B`` for
# *bad*.
#
# Chosen 2026-08-23 under the rule stated above — every combination inside the
# one you pick has to be free too.  ``CTRL+ALT+*`` is nearly empty on this
# desktop: a survey of ``kglobalshortcutsrc`` found only ``Ctrl+Alt+Del``
# taken.  Inside ``CTRL+ALT+B`` are ``Ctrl+B``, which toggles bold in a text
# field — visible, reversible, harmless — and ``Alt+B``, which does nothing.
#
# **``CTRL+ALT+W`` was the obvious choice and was rejected.**  *W* for *wrong*
# reads better, but releasing Alt before Ctrl leaves ``Ctrl+W``, which closes
# a tab or a window in almost everything.  A mis-timed press meant to flag a
# bad dictation would destroy the document it was dictated into — the same
# shape of failure as the ``CTRL+ALT+SPACE`` mistake above, with a worse
# outcome.


def stored_bindings(
    shortcut_id: str,
    path: Path = KGLOBALSHORTCUTS_FILE,
) -> list[tuple[str, str]] | None:
    """Return every ``(component, key)`` the desktop has recorded for this id.

    *key* is the empty string when the shortcut exists but holds no key — which
    is exactly what a silently failed binding looks like.  An empty list means
    the file was read and holds no such shortcut; ``None`` means the file could
    not be read at all, which is a different problem and gets a different
    message.

    **KDE spells "no key" two ways and this normalises them to one.**  Phase 1
    measured the empty field (``,Ctrl+Space``); Phase 5 met the other one, the
    literal string ``none``, when a trigger the portal could not parse was
    accepted and then attached to nothing.  Left as it came, ``none`` is a
    perfectly truthy string, so the liveness check that read this function —
    removed by GitHub issue #4 for being wrong in both directions — reported a
    dead hotkey as live and printed ``hotkey live: … is none``.  Both spellings
    now arrive here as ``""``.

    **Since issue #4 (2026-08-27) nothing in production calls this.**  It stays
    because it is the honest reader of the only honest record (the trap is in
    ``docs/internals/desktop-and-input.md``; the tray's unwell state, issue #43,
    does not read it either: it reads the cleanup key).  The bind decision never used it; that reads the portal's
    ``ListShortcuts`` through ``_already_registered``.

    **Why this reads a KDE file instead of asking the portal.**  Measured
    2026-08-19: the portal does not tell the truth here.  When a shortcut asks
    for a key that some other shortcut already holds, *both* ``BindShortcuts``
    and ``ListShortcuts`` report the requested key back as though it had been
    granted — while the desktop's own record shows no key attached and not one
    press is ever delivered.  This file is the only place the failure is visible,
    so a program that trusts the portal here says "ready" and then does nothing
    for the rest of the day.

    **Why every match, not the first one.**  The desktop files the shortcut
    under the *launching* program's app id, so the same id can appear under more
    than one component — one per way Tersio has ever been started.  Sections are
    written in alphabetical order, so the first match is whichever component
    sorts earliest, which has nothing to do with which one is live.  Returning
    only that one can report a dead hotkey as live, inverting the very check
    this function exists to make.

    The file is KDE's, and its format is KDE's to change; a shape this function
    does not recognise yields no matches and costs a warning, never a crash.
    """
    try:
        # errors="replace" rather than a strict decode: a single non-UTF-8 byte
        # in someone else's friendly name must not take Tersio down, and it
        # cannot affect the fields this function reads.
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    # Sections are `[component]`; entries are `id=active,default,friendly name`.
    found: list[tuple[str, str]] = []
    component = ""
    prefix = f"{shortcut_id}="
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            component = stripped[1:-1]
        elif stripped.startswith(prefix):
            key = stripped[len(prefix):].split(",")[0]
            # "none" is KDE's other way of writing "no key attached"; see above.
            found.append((component, "" if key == "none" else key))
    return found


#: What the log says when KDE is asked to register the shortcuts.
#:
#: **This call opens KDE's Shortcuts settings window**, every single time,
#: measured 2026-08-19 — which is why the listener binds only when something is
#: missing (:meth:`tersio.desktop.portal_hotkeys.HotkeyListener._bind`).
BINDING_NOTE = (
    "KDE will open its Shortcuts settings to show you what was claimed. This "
    "happens once, not on later starts."
)


def listener(
    bus: MessageBus,
    portal: Portal,
    on_gesture: Callable[..., Awaitable[None]],
    shortcuts: Sequence[Shortcut] | None,
) -> HotkeyListener:
    """KDE's hotkeys: the portal listener, with KDE's words for registering."""
    return HotkeyListener(bus, portal, on_gesture, shortcuts, binding_note=BINDING_NOTE)


__all__ = ["BINDING_NOTE", "KGLOBALSHORTCUTS_FILE", "listener", "stored_bindings"]
