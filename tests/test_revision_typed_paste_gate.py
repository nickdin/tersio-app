"""A typed revision pastes although the revision key's release was lost
(GitHub issue #708).

With pasting on, the paste gate (``Revisions._send_over_marking``) asks
``Session.keys_in_use``.  A revision key whose release the desktop lost reads as
held until the next press, and a typed instruction was entered by hand, so no
key can still be down for it: it now pastes.  Everything else the gate checks
still keeps the text in the box, and a **spoken** instruction after a lost
release still goes to the box (Nicklas, 2026-12-14, standing for that road).

The same test point as ``tests/test_revision_pasted.py``: the daemon over the
real box presenter, record and paster.  A lost release is a press the fake
listener's gesture is never told the end of, as ``tests/test_lost_release.py``
does.  The expected values are written from the ticket, not read from the code.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_key import CLEANED, PICKED_UP, REVISE, REVISED_TEXT
from test_revision_pasted import TYPED, Pasting
from tersio.shortcuts import Gesture, default_shortcuts

#: What the gate writes when it keeps the text in the box.
GATE_LINE = "a Tersio key is down or a recording runs"
OTHER_KEYS = [s.id for s in default_shortcuts() if s.id != REVISE]


async def _press_and_lose_the_release(parts, key: str, at: float) -> None:  # noqa: ANN001
    """The key goes down and the desktop never says it came up."""
    await parts.deliver(key, parts.listener.gestures[key].pressed(at))


def _revision_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "tersio.revision"]


def _gate_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [m for m in _revision_lines(caplog) if GATE_LINE in m]


async def _typed_after_a_lost_release(
    pasting: Pasting, between=lambda: None  # noqa: ANN001
) -> None:
    """The revision key pressed and never released; an instruction typed, and
    Enter pressed after *between* has run."""
    parts = pasting.parts
    await _press_and_lose_the_release(parts, REVISE, 1.0)
    buttons = parts.drawing.shown[-1][2]
    buttons.typed(lambda: None)
    await _until(lambda: parts.recorder.stops == 1)
    between()
    assert parts.listener.held(REVISE), "the lost release is the case under test"
    buttons.entered(TYPED)
    await _until(lambda: bool(parts.engine.sent))
    await _until(lambda: not parts.revisions._typed_sends)
    await _settle()


def test_a_typed_instruction_pastes_although_the_revision_keys_release_was_lost(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Breaks if the gate asks the full ``_a_key_or_recording`` for a typed line:
    the revision key's own held reading then keeps the text in the box and logs
    the gate's line."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    pasting = Pasting(monkeypatch)

    asyncio.run(_typed_after_a_lost_release(pasting))

    assert pasting.keyboard.pasted == [REVISED_TEXT]
    assert _gate_lines(caplog) == []
    assert [shown[0] for shown in pasting.parts.drawing.shown] == [PICKED_UP]


@pytest.mark.parametrize("other", OTHER_KEYS)
def test_a_typed_instruction_stays_in_the_box_while_another_shortcut_reads_as_held(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, other: str
) -> None:
    """Breaks if the gate leaves out every held shortcut for a typed line rather
    than only ``tersio-revise``'s own: the text is then pasted behind a key that
    is down."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    pasting = Pasting(monkeypatch)
    gestures = pasting.parts.listener.gestures
    gestures.setdefault(other, Gesture())

    asyncio.run(_typed_after_a_lost_release(pasting, lambda: gestures[other].pressed(2.0)))

    assert pasting.parts.listener.held(other)
    assert pasting.keyboard.pasted == []
    assert pasting.parts.drawing.shown[-1][0] == REVISED_TEXT
    assert len(_gate_lines(caplog)) == 1


@pytest.mark.parametrize("state", ["a-recording-runs", "a-recording-is-opening"])
def test_a_typed_instruction_stays_in_the_box_while_a_recording_runs_or_opens(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, state: str
) -> None:
    """Breaks if the gate leaves out the recording and state-lock checks for a
    typed line: a recording, or one opening, when the revised text is ready
    would take Ctrl+V.

    No key can begin a recording while a revision is typed or sent, so the
    daemon's own state is set as the engine answers, which is the moment the
    ticket's race lives in.
    """
    caplog.set_level(logging.INFO, logger="tersio.revision")
    pasting = Pasting(monkeypatch)
    parts = pasting.parts
    answer = parts.engine.revise

    def revise_while_the_state_changes(text: str, instruction: str):  # noqa: ANN202
        if state == "a-recording-runs":
            parts.dictation._recording_for = CLEANED
        else:
            parts.dictation._state_lock._locked = True
        return answer(text, instruction)

    parts.engine.revise = revise_while_the_state_changes  # type: ignore[method-assign]

    asyncio.run(_typed_after_a_lost_release(pasting))

    assert not parts.listener.held(CLEANED)
    assert pasting.keyboard.pasted == []
    assert parts.drawing.shown[-1][0] == REVISED_TEXT
    assert len(_gate_lines(caplog)) == 1


def test_a_spoken_instruction_after_a_lost_release_stays_in_the_box(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Breaks if the revision key's held reading is left out of the gate for a
    spoken instruction too: it would paste after a lost release, against
    Nicklas's rule of 2026-12-14 that stands for the spoken road."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    pasting = Pasting(monkeypatch)
    parts = pasting.parts

    async def go() -> None:
        await _press_and_lose_the_release(parts, REVISE, 1.0)
        # Ended from the tray, so no key's ending sends the text to the box
        # before the gate is asked (that road is ``paste_key_held``'s): the
        # revision key still reads as held, its release lost.
        await parts.dictation.finish_from_tray()
        await _until(lambda: bool(parts.engine.sent))
        await _settle()

    asyncio.run(go())

    assert parts.listener.held(REVISE)
    assert pasting.keyboard.pasted == []
    assert parts.drawing.shown[-1][0] == REVISED_TEXT
    assert len(_gate_lines(caplog)) == 1
