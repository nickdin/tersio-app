"""A short silent hold of the revision key over the box's own text, and after a message (GitHub issue #741).

#694 reads a hold of the revision key under 1.0 s whose audio has no speech as a
tap.  ``tests/test_silent_short_hold.py`` drives that over *marked* text.  Two
more roads end in the same place and are driven here, each with the daemon, the
box presenter and ``Marker`` real and only the silence check stubbed:

* a revision of the box's own text (#636): the key pressed with a dictation's
  box standing takes the box's text, never the desktop's;
* listening again after a message (#635): the box shows Tersio's words and the
  key pressed over it listens for a new instruction (``Revisions._may_type``
  answers ``True`` early there), the second try over the same box text.

Every expected value is written from the ticket, never computed by the code under
test.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from hold_scenarios import REVISE, build, press, release, stub_the_check
from test_cap_ends_dictation import _settle, _until
from test_revision_key import SPOKEN, FakeEngine, _lines
from test_revision_of_the_box_text import (  # noqa: F401 — the fixture is autouse there
    HEARD,
    QUESTION,
    _dictated,
    _fresh_budgets,
    _press_and_speak,
)


def _what_stands(parts) -> tuple:  # noqa: ANN001
    """What the box shows and how: every text shown, every layout asked for, the
    hides, the stage words, and the revision's own stage."""
    session = parts.revisions._session  # noqa: SLF001
    return (
        [shown[0] for shown in parts.drawing.shown],
        list(parts.drawing.layouts),
        parts.drawing.hides,
        list(parts.drawing.progress),
        session.stage,
        session.listening_over,
    )


def test_a_short_silent_hold_over_the_boxs_own_text_keeps_listening_and_the_text(
    monkeypatch, tmp_path: Path  # noqa: ANN001
) -> None:
    """Red if a 0.5 s silent hold of the revision key over a dictation's box stops
    the recording, changes the box's stage or layout, closes or empties the box, or
    reads the desktop (the box's own text is the text): the box must go on
    listening, the text under the field must stay the dictation's, and the next
    tap must send *that* text with the spoken instruction."""
    parts = build()
    asked = stub_the_check(monkeypatch, speech=False)

    async def go() -> None:
        await _dictated(parts)
        await press(parts, REVISE, 1.0)
        await _settle()
        before = _what_stands(parts)
        assert before[4] == "listening"
        assert parts.drawing.shown[-1][0] == HEARD, "the revision's box shows the box's text"
        await release(parts, REVISE, 1.5)
        await _settle()
        assert asked == [16000], "the audio recorded so far was checked, once"
        assert _what_stands(parts) == before, "the box changed after a silent hold"
        assert (parts.recorder.starts, parts.recorder.stops) == (1, 0)
        assert parts.sign.states == []
        await press(parts, REVISE, 5.0)
        await release(parts, REVISE, 5.05)
        await _until(lambda: len(parts.drawing.shown) == 3)

    asyncio.run(go())

    assert parts.engine.sent == [(HEARD, SPOKEN)], "the box's own text, as the text"
    assert parts.reads == 0, "the desktop was not read"
    assert parts.transcriber.heard == 1
    assert [ln["instruction_by"] for ln in _lines(tmp_path) if ln.get("kind") == "revision"] == [
        "spoken"
    ]


def test_a_short_silent_hold_after_a_message_listens_again_and_the_text_stays(
    monkeypatch, tmp_path: Path  # noqa: ANN001
) -> None:
    """Red if a 0.5 s silent hold of the revision key over a box that shows a
    message (the engine answered with a question) ends the second listening: the
    recording must run on, the box must stay the listening box over the same
    text, no second message or *No instruction heard* may appear, and the next tap
    must send the same text again."""
    parts = build(engine=FakeEngine(reply=QUESTION))
    asked = stub_the_check(monkeypatch, speech=False)

    async def go() -> None:
        await _dictated(parts)
        await _press_and_speak(parts, 1.0)
        assert parts.drawing.layouts[-1].message is not None, "a message stands"
        stops = parts.recorder.stops
        await press(parts, REVISE, 5.0)
        await _settle()
        before = _what_stands(parts)
        assert before[4] == "listening"
        assert parts.drawing.shown[-1][0] == HEARD
        messages = [ly.message for ly in parts.drawing.layouts if ly and ly.message]
        await release(parts, REVISE, 5.5)
        await _settle()
        assert asked == [16000]
        assert _what_stands(parts) == before, "the box changed after a silent hold"
        assert parts.recorder.stops == stops, "the second recording was not stopped"
        assert [ly.message for ly in parts.drawing.layouts if ly and ly.message] == messages
        await press(parts, REVISE, 9.0)
        await release(parts, REVISE, 9.05)
        await _until(lambda: parts.engine.sent and len(parts.engine.sent) == 2)
        await _settle()

    asyncio.run(go())

    assert parts.engine.sent == [(HEARD, SPOKEN), (HEARD, SPOKEN)]
    assert parts.reads == 0
    assert [shown[0] for shown in parts.drawing.shown][:2] == [HEARD, HEARD]
    assert parts.sign.states == []
