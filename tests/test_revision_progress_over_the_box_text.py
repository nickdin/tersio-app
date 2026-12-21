"""Where the field's progress and a revision of the box's text meet.

GitHub issues #633 and #636: Escape brings the box back to its own text, whose
box has no instruction field, so no moving graphic may be left for it; the next
press starts at *Listening* again.  The parts are the two tickets' own.
"""

from __future__ import annotations

import asyncio

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_key import REVISE, SPOKEN, FakeEngine, FakeTranscriber, Parts
from test_revision_of_the_box_text import HEARD, QUESTION, _back, _dictated
from test_revision_progress import LISTENING, NONE, REVISING, TRANSCRIBING, _stages
from test_revision_walking_away import SlowEngine, SlowTranscriber


@pytest.mark.parametrize(
    ("stage", "graphic"),
    [("listening", LISTENING), ("hearing", TRANSCRIBING), ("sending", REVISING)],
)
def test_escape_back_to_the_boxs_text_leaves_no_graphic(stage: str, graphic) -> None:  # noqa: ANN001
    """Breaks if the box's text comes back with that stage's graphic still
    running, or if a late answer starts one over it."""
    transcriber = SlowTranscriber(SPOKEN) if stage == "hearing" else FakeTranscriber()
    engine = SlowEngine() if stage == "sending" else FakeEngine()
    parts = Parts(engine=engine, transcriber=transcriber)

    async def go() -> None:
        await _dictated(parts)
        await parts.tap(REVISE, 1.0)
        await _settle()
        ending = None
        if stage != "listening":
            ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
            await _until(
                transcriber.started.is_set
                if stage == "hearing"
                else lambda: bool(engine.sent)
            )
        assert parts.drawing.progress[-1] == graphic
        parts.drawing.press_escape()
        await _settle()
        assert (_back(parts), parts.drawing.progress[-1]) == (HEARD, NONE)
        if ending is not None:
            (transcriber if stage == "hearing" else engine).go.set()
            await ending
            await _settle()
        assert parts.drawing.progress[-1] == NONE

    asyncio.run(go())


def test_a_message_then_escape_then_the_key_listens_afresh() -> None:
    """Breaks if the message or the text brought back keeps a graphic, or if
    the revision begun on that text does not show *Listening*."""
    parts = Parts(engine=FakeEngine(reply=QUESTION))

    async def go() -> None:
        await _dictated(parts)
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _settle()
        assert parts.drawing.progress[-1] == NONE
        parts.drawing.press_escape()
        await _settle()
        assert (_back(parts), parts.drawing.progress[-1]) == (HEARD, NONE)
        await parts.tap(REVISE, 11.0)
        await _settle()

    asyncio.run(go())

    assert _stages(parts) == [
        NONE, LISTENING, TRANSCRIBING, REVISING, NONE, LISTENING,
    ]
