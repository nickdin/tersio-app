"""Which key presses in the box mean *copy* (GitHub issue #151).

A pure function over a key value and a modifier mask, kept out of
``layershell.py`` because the suite never imports the GTK drawing
(``tests/test_overlay.py::test_nothing_in_the_test_suite_imports_the_drawing``)
and a decision only the drawing could reach would be a decision no test could
fail.  The numbers are GDK's own, spelled out here so this module imports
nothing; ``tests/test_copy_keys.py`` pins them.

A modifier mask names no desktop, so this stays in the shared drawing
(ADR-0003).
"""

from __future__ import annotations

from collections.abc import Callable

# GDK key values (gdk/gdkkeysyms.h).
KEY_C_LOWER = 0x63
KEY_C_UPPER = 0x43
KEY_V_LOWER = 0x76
KEY_V_UPPER = 0x56
KEY_INSERT = 0xFF63
KEY_KP_INSERT = 0xFF9E  # keypad Insert, Num Lock off
KEY_XF86_COPY = 0x1008FF57  # the dedicated Copy key

# GDK modifier bits (Gdk.ModifierType).  Caps Lock (LOCK) and Num Lock (MOD2)
# are left out of the comparison on purpose: a lock being on changes no
# meaning of a copy key.
SHIFT_MASK = 1 << 0
CONTROL_MASK = 1 << 2
ALT_MASK = 1 << 3
SUPER_MASK = 1 << 26

_DECIDING = SHIFT_MASK | CONTROL_MASK | ALT_MASK | SUPER_MASK

CTRL_C = "Ctrl+C"
CTRL_INSERT = "Ctrl+Insert"
SUPER_C = "Super+C"
CTRL_KP_INSERT = "Ctrl+KP_Insert"
COPY_KEY = "Copy"

# The log line every recognised copy press writes, with the key name (finding
# #170): the laptop drive reads it to learn which key Omarchy delivered.
ARRIVED = "copy key arrived: %s"


def copy_key(keyval: int, state: int) -> str | None:
    """The name of the copy key this press is, or ``None`` if it is not one.

    Three keys are one gesture: ``Ctrl+C``, ``Ctrl+Insert`` (the standard
    Linux copy key, and what Omarchy is believed to send for Super+C) and
    ``Super+C``.  ``C`` with Ctrl held is ``Ctrl+C`` whatever else is held —
    ``Ctrl+Shift+C``, ``Ctrl+Alt+C`` and ``Ctrl+Super+C`` copied before this
    function existed, and #151 promised ``Ctrl+C`` unchanged (finding #171).
    ``Alt+C`` and ``Shift+C`` without Ctrl stay out, as do extra modifiers on
    ``Super+C`` and ``Ctrl+Insert``, which are new keys with no history to keep.
    """
    held = state & _DECIDING
    if keyval in (KEY_C_LOWER, KEY_C_UPPER):
        if held & CONTROL_MASK:
            return CTRL_C
        if held == SUPER_MASK:
            return SUPER_C
    elif keyval == KEY_INSERT and held == CONTROL_MASK:
        return CTRL_INSERT
    elif keyval == KEY_KP_INSERT and held == CONTROL_MASK:
        return CTRL_KP_INSERT
    elif keyval == KEY_XF86_COPY and held == 0:
        return COPY_KEY
    return None


def is_paste_key(keyval: int, state: int) -> bool:
    """Whether this press is Ctrl+V, the paste key (GitHub issue #688).

    Shift may be down (``Ctrl+Shift+V`` pastes in a text entry too); Alt and
    Super may not: ``Ctrl+Alt+V`` pastes nothing.
    """
    held = state & _DECIDING & ~SHIFT_MASK
    return keyval in (KEY_V_LOWER, KEY_V_UPPER) and held == CONTROL_MASK


def routed(
    key: str,
    selection: str | None,
    whole_text: Callable[[], str],
) -> Callable:
    """Which gesture a copy key becomes, given what the user has selected.

    *key* is a name :func:`copy_key` answered.  *selection* is the selected
    text, or ``None`` for none — the one fact only the GTK buffer knows, so the
    drawing reads it and passes it in.  The answer takes the box's ``Buttons``
    and returns the call to make: with a selection the user is taking a piece
    (``take_part``, the box stays up), with none they are copying the dictation
    (``copy``, the box closes).  Every copy key takes the same road; the key
    only decided *whether* this was a copy.
    """
    if selection:
        return lambda buttons: lambda: buttons.take_part(selection)
    return lambda buttons: lambda: buttons.copy(whole_text())
