"""The box's copy keys (GitHub issue #151).

The drawing is never imported by the suite, so the decision lives in
``tersio/desktop/copykeys.py`` and is tested there; one test reads
``layershell.py`` as text to hold the drawing to it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tersio.desktop.copykeys import (
    ALT_MASK,
    CONTROL_MASK,
    KEY_C_LOWER,
    KEY_C_UPPER,
    KEY_INSERT,
    SHIFT_MASK,
    SUPER_MASK,
    copy_key,
)

LAYERSHELL = Path(__file__).parent.parent / "tersio" / "desktop" / "layershell.py"
CAPS_LOCK = 1 << 1
NUM_LOCK = 1 << 4


def test_the_numbers_are_gdks_own():
    assert (KEY_C_LOWER, KEY_C_UPPER, KEY_INSERT) == (0x63, 0x43, 0xFF63)
    assert (SHIFT_MASK, CONTROL_MASK, ALT_MASK, SUPER_MASK) == (1, 4, 8, 1 << 26)


@pytest.mark.parametrize(
    ("keyval", "state", "name"),
    [
        (KEY_C_LOWER, CONTROL_MASK, "Ctrl+C"),
        (KEY_C_UPPER, CONTROL_MASK | SHIFT_MASK, "Ctrl+C"),
        (KEY_INSERT, CONTROL_MASK, "Ctrl+Insert"),
        (KEY_C_LOWER, SUPER_MASK, "Super+C"),
        (KEY_C_UPPER, SUPER_MASK, "Super+C"),
        (KEY_C_LOWER, CONTROL_MASK | CAPS_LOCK | NUM_LOCK, "Ctrl+C"),
        (KEY_C_LOWER, SUPER_MASK | NUM_LOCK, "Super+C"),
    ],
)
def test_these_presses_are_copy_keys(keyval, state, name):
    assert copy_key(keyval, state) == name


@pytest.mark.parametrize(
    ("keyval", "state"),
    [
        (KEY_C_LOWER, 0),
        (KEY_C_UPPER, SHIFT_MASK),
        (KEY_C_LOWER, ALT_MASK),
        (KEY_C_LOWER, SUPER_MASK | SHIFT_MASK),
        (KEY_INSERT, 0),
        (KEY_INSERT, SHIFT_MASK),  # paste, not copy
        (KEY_INSERT, CONTROL_MASK | SHIFT_MASK),
        (KEY_INSERT, SUPER_MASK),
        (ord("v"), CONTROL_MASK),
        (ord("v"), SUPER_MASK),
    ],
)
def test_these_presses_are_not(keyval, state):
    assert copy_key(keyval, state) is None


def test_the_drawing_asks_this_module_and_logs_the_key_that_arrived():
    text = LAYERSHELL.read_text()
    assert "from tersio.desktop.copykeys import copy_key" in text
    body = text.split("def _key_pressed", 1)[1].split("def _whole_text", 1)[0]
    code = body.split('"""', 2)[2]
    assert "copy_key(" in code
    assert "self._press(key," in code
    assert '"Ctrl+C"' not in code
    assert "return True" in code
