"""A short, silent hold of the revision key, then Ctrl+V into the field (GitHub #694 with #688).

The two tickets meet here.  #694 reads a short, silent hold as a tap: the
recording runs on and the box keeps listening.  #688 lets a Ctrl+V paste into
the empty instruction field while the revision key may read as held on a
desktop that can lose its release.  This test runs both at once: the hold is
let go after half a second with no speech in it, on a desktop that says Ctrl
and Alt can lose the key's release, and the user then pastes the instruction
with Ctrl+V and presses Enter.

The daemon, the box presenter and the field are the real ones, built by
``tests/hold_scenarios.py``; only the silence check is stubbed.
"""

from __future__ import annotations

import asyncio

import pytest

from hold_scenarios import REVISE, hold, stub_the_check
from test_cap_ends_dictation import _until
from test_revision_key import PICKED_UP
from test_revision_typed_instruction import TYPED
from test_silent_short_hold import Typing, _after_hold
from tersio.desktop import copykeys

# GDK's own value for the letter v (gdk/gdkkeysyms.h).
KEY_V = 0x76


def test_a_paste_is_taken_after_a_short_silent_hold_on_a_desktop_that_loses_releases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red if the half-second silent hold ends the revision (*No instruction
    heard*, nothing sent) instead of leaving the box listening, or if the box,
    listening as after a tap, reads the revision key as still held and takes
    the pasted line out again.  The second cannot happen today: the hold's
    release was heard, so the key reads as let go and #688's paste rule is
    never asked (made a paste refuse everywhere, this test stays green).  The
    expected value is the tickets': the pasted line, and only it, reaches the
    engine."""
    typing = Typing()
    parts = typing.parts
    parts.listener.losing = frozenset({"CTRL", "ALT"})
    stub_the_check(monkeypatch, speech=False)

    async def go() -> None:
        await hold(parts, REVISE, 0.5)
        _after_hold(typing)
        typing.field.key_pressed(copykeys.CONTROL_MASK, KEY_V)
        typing.entry.set_text(TYPED)
        await _until(lambda: parts.recorder.stops == 1)
        typing.entry.enter()
        await _until(lambda: len(parts.engine.sent) == 1)

    asyncio.run(go())

    assert (typing.entry.text, parts.engine.sent) == (TYPED, [(PICKED_UP, TYPED)])
    assert parts.transcriber.heard == 0
