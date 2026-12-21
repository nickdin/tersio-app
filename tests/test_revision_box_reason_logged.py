"""With pasting on, every road that puts a revised text in the box says why in
the log (GitHub issue #692).  With pasting off the box is the ordinary road and
nothing is said.

The same main test point as ``tests/test_revision_pasted.py``: the daemon over
the real box presenter, record and paster.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from test_cap_ends_dictation import _settle
from test_revision_key import CLEANED, REVISE, REVISED_TEXT, Parts
from test_revision_of_the_box_text import _dictated, _press_and_speak
from test_revision_pasted import Pasting

#: One phrase each; the log line must carry it.
KEY_REASON = "the key may still have been down"
BOX_REASON = "the box's own text"


def _reasons(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "tersio.revision"
        and r.levelno == logging.INFO
        and (KEY_REASON in r.getMessage() or BOX_REASON in r.getMessage())
    ]


def test_a_spoken_instruction_ended_with_a_key_possibly_down_logs_that_reason(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Breaks if the held-key road that keeps the text in the box (the daemon's
    ``key_may_be_held``) logs nothing, or logs a reason other than the key, or
    more than one line."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    pasting = Pasting(monkeypatch)
    parts = pasting.parts

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(CLEANED, 3.0)
        await _settle()

    asyncio.run(go())

    assert pasting.keyboard.pasted == []
    reasons = _reasons(caplog)
    assert len(reasons) == 1 and KEY_REASON in reasons[0], reasons


def test_a_revision_of_the_boxs_own_text_logs_that_reason(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Breaks if a revised box text, never pasted, goes to the box with no line
    saying the text was the box's own, or with the key's reason instead."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    pasting = Pasting(monkeypatch)
    parts = pasting.parts

    async def go() -> None:
        await _dictated(parts)
        await _press_and_speak(parts, 1.0)

    asyncio.run(go())

    assert pasting.keyboard.pasted == []
    assert parts.drawing.shown[-1][0] == REVISED_TEXT
    reasons = _reasons(caplog)
    assert len(reasons) == 1 and BOX_REASON in reasons[0], reasons


def test_a_pasted_revision_logs_neither_reason(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Breaks if the reason is logged on a road where the text was pasted over
    the marking (a typed line, no key down)."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    pasting = Pasting(monkeypatch)

    asyncio.run(pasting.revise("typed"))

    assert pasting.keyboard.pasted == [REVISED_TEXT]
    assert _reasons(caplog) == []


@pytest.mark.parametrize("road", ["held", "box-text"])
def test_with_pasting_off_no_reason_is_logged(
    caplog: pytest.LogCaptureFixture, road: str
) -> None:
    """Breaks if the box, the ordinary road with pasting off, is explained as if
    a paste had been refused."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    parts = Parts()

    async def go() -> None:
        if road == "held":
            await parts.tap(REVISE, 1.0)
            await parts.tap(CLEANED, 3.0)
            await _settle()
        else:
            await _dictated(parts)
            await _press_and_speak(parts, 1.0)

    asyncio.run(go())

    assert parts.drawing.shown[-1][0] == REVISED_TEXT
    assert _reasons(caplog) == []
