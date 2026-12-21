"""#722: with pasting on, a dictation begun while a revision of the box's own text
hears its instruction is guarded against the window read at the revision press,
not against the window the box's old text came from.

The box carries the old dictation's window (#711's criterion); the *pasting
target* is the user's window at the press (#711's *Out of scope*: nothing
pasted with pasting on changes).
"""

from __future__ import annotations

import asyncio

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_and_dictation_paste import Desktop, Gated
from test_revision_key import REVISE, REVISED_TEXT, SPOKEN, _messages
from test_revision_messages_in_the_box import ScriptedEngine
from test_revision_pasted import KATE, MAIL
from tersio.revision_reply import Refusal, Revised
from tersio.shortcuts import SHORTCUT_ID_RAW

RAW = SHORTCUT_ID_RAW


class HoldsTheSecond(Gated):
    """Holds the second recording it hears (the revision's instruction)."""

    def transcribe(self, audio):  # noqa: ANN001, ANN201
        second = self.heard == 1
        heard = super(Gated, self).transcribe(audio)
        if second:
            assert self.release.wait(5), "the instruction was never released"
        return heard


def test_a_dictation_over_a_box_text_revision_is_guarded_against_the_press_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the revision of the box's own text hands the dictation begun
    while its instruction is heard the window the old text came from (KATE)
    instead of the window read at the revision press (MAIL): the guard then
    withholds a paste into the very window the user is in."""
    heard = HoldsTheSecond()
    desktop = Desktop(
        monkeypatch,
        transcriber=heard,
        engine=ScriptedEngine(Revised(REVISED_TEXT), Refusal("question", None)),
    )
    parts = desktop.parts
    # The reading is of the user's window, never of the box (that is #723's).
    desktop.desk.box_up = lambda: False  # type: ignore[method-assign]

    async def go() -> None:
        # A revised text of the marking in KATE stands in the box, carrying KATE.
        await parts.tap(REVISE, 1.0)
        desktop.desk.window = MAIL
        await parts.tap(REVISE, 3.0)
        await _until(lambda: bool(parts.drawing.shown) and parts.box.box_text_up())
        await _settle()
        assert parts.box.window_carried() == KATE
        # The user is in MAIL and revises the box's own text, speaking.
        await parts.tap(REVISE, 10.0)
        ending = asyncio.ensure_future(parts.tap(REVISE, 12.0))
        await _until(lambda: heard.heard == 2)
        # A dictation begins while the instruction is heard, then finishes
        # over the message that follows.
        await parts.tap(RAW, 13.0)
        heard.release.set()
        await ending
        await _until(lambda: bool(_messages(parts)))
        await parts.tap(RAW, 15.0)
        await _settle()

    asyncio.run(go())

    assert desktop.keyboard.pasted == [SPOKEN], (
        "the dictation is guarded against MAIL, where the user is, and pastes"
    )
