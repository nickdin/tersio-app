"""#723 and #725: with pasting off, a dictation key pressed while a box stands never
carries a reading taken while that box has the keyboard.

The desk here answers *the box* while a box is up (``drawing.shown >
drawing.hides``), as ``tests/test_revision_pasted.py``'s own desk does, which is
what KWin and Hyprland are inferred to do for a box that holds the keyboard.  A
dictation begun over a standing box carries the window that box carries (a
revision's box: the window read at its press), never the box.
"""

from __future__ import annotations

import asyncio

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_key import REVISE
from test_revision_pasted import THE_BOX
from test_window_read_at_every_press import KATE, MAIL, RAW, Desk, _dictate, _wired


class BoxDesk(Desk):
    """The focus reading names the box while a box is up."""

    def box_up(self) -> bool:
        return len(self.parts.drawing.shown) > self.parts.drawing.hides

    async def current(self):  # noqa: ANN202
        answer = await super().current()
        return THE_BOX if self.box_up() else answer

    async def start(self) -> bool:
        return await super().start()

    async def close(self) -> None:
        return await super().close()

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        return await super().bring_forward(window)

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        return await super().wait_for_focus(window, timeout=timeout)


def test_a_dictation_over_a_standing_dictation_box_does_not_carry_the_box() -> None:
    """Breaks if a dictation key pressed while an earlier dictation's box stands
    reads the window then: the desk answers the box, and the second dictation
    would carry Tersio's own box as the window it was spoken into (#725)."""
    parts, desk = _wired(desk=BoxDesk())

    async def go() -> None:
        await _dictate(parts, RAW)
        assert parts.box.window_carried() == KATE
        desk.window = MAIL
        await _dictate(parts, RAW, at=10.0)

    asyncio.run(go())

    assert parts.box.window_carried() != THE_BOX
    assert parts.box.window_carried() == KATE, (
        "the box that stood carried KATE; nothing was read while it stood"
    )


def test_a_dictation_begun_while_the_instruction_is_heard_does_not_carry_the_box() -> None:
    """Breaks if a dictation key pressed while a revision's spoken instruction is
    being transcribed (its box holds the keyboard) reads the window then (#723):
    the dictation would carry the box instead of the window read at the
    revision's press, KATE."""
    from test_fix_722_pasting_on_press_window import HoldsTheSecond

    heard = HoldsTheSecond()
    parts, desk = _wired(desk=BoxDesk(), transcriber=heard)

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await _settle()
        desk.window = MAIL
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: heard.heard == 1)
        await parts.tap(RAW, 4.0)
        heard.release.set()
        await ending
        await _settle()
        await parts.tap(RAW, 6.0)
        await _until(lambda: heard.heard >= 2)
        await _settle()

    asyncio.run(go())

    assert parts.box.window_carried() != THE_BOX
    assert parts.box.window_carried() == KATE


def test_a_dictation_over_a_revisions_standing_box_does_not_carry_the_box() -> None:
    """Breaks if a dictation key pressed while a revision's box stands reads the
    window then (#723): the dictation would carry the box, which #712's Paste
    button would aim at.  The revision was begun in KATE."""
    parts, desk = _wired(desk=BoxDesk())

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await _settle()
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()
        desk.window = MAIL
        await _dictate(parts, RAW, at=10.0)

    asyncio.run(go())

    assert parts.box.window_carried() != THE_BOX
    assert parts.box.window_carried() == KATE
