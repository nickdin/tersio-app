"""Fixes to the box's copy keys, from the reviews of issue #151.

Finding #171: extra modifiers on Ctrl+C still copy, as they did before #151.
"""

from __future__ import annotations

import pytest

from tersio.desktop import copykeys
from tersio.desktop.copykeys import (
    ALT_MASK,
    CONTROL_MASK,
    KEY_C_LOWER,
    KEY_C_UPPER,
    SHIFT_MASK,
    SUPER_MASK,
    copy_key,
)


@pytest.mark.parametrize(
    "state",
    [
        CONTROL_MASK | ALT_MASK,
        CONTROL_MASK | SUPER_MASK,
        CONTROL_MASK | ALT_MASK | SHIFT_MASK,
    ],
)
def test_ctrl_c_with_extra_modifiers_still_copies(state):
    # The old check was `state & CONTROL_MASK`; wrongly refusing these
    # returns None.
    assert copy_key(KEY_C_LOWER, state) == copykeys.CTRL_C
    assert copy_key(KEY_C_UPPER, state) == copykeys.CTRL_C


@pytest.mark.parametrize("state", [0, SHIFT_MASK, ALT_MASK, ALT_MASK | SHIFT_MASK])
def test_c_without_ctrl_or_super_stays_out(state):
    assert copy_key(KEY_C_LOWER, state) is None


def test_a_copy_names_the_key_that_arrived():
    # Finding #170: a fixed or empty name fails the equality.
    assert copykeys.ARRIVED % copykeys.SUPER_C == "copy key arrived: Super+C"


def test_the_drawing_logs_the_key_before_answering_the_press():
    from pathlib import Path

    text = (Path(__file__).parent.parent / "tersio/desktop/layershell.py").read_text()
    body = text.split("def _key_pressed", 1)[1].split("def _whole_text", 1)[0]
    code = body.split('"""', 2)[2]
    assert "logger.info(ARRIVED, key)" in code
    assert code.index("logger.info(ARRIVED, key)") < code.index("self._press(key,")


def test_keypad_insert_and_the_copy_key_are_copy_keys():
    # Finding #172: both fell through to GTK's own copy, which dies with Tersio.
    assert copykeys.KEY_KP_INSERT == 0xFF9E
    assert copykeys.KEY_XF86_COPY == 0x1008FF57
    assert copy_key(copykeys.KEY_KP_INSERT, CONTROL_MASK) == copykeys.CTRL_KP_INSERT
    assert copy_key(copykeys.KEY_XF86_COPY, 0) == copykeys.COPY_KEY


def test_keypad_insert_without_ctrl_and_the_copy_key_with_modifiers_stay_out():
    assert copy_key(copykeys.KEY_KP_INSERT, 0) is None
    assert copy_key(copykeys.KEY_KP_INSERT, SHIFT_MASK) is None
    assert copy_key(copykeys.KEY_XF86_COPY, ALT_MASK) is None
