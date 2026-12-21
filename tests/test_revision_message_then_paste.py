"""Where a message, a paste and the History meet (GitHub issues #635, #637, #638).

With pasting on, a refusal stands in the box and nothing is pasted, and the
revised text of a second try goes over the marking, in the window that had the
focus at the **first** press.  What was pasted has a row in the History.  The
parts are the ones the three tickets' own tests use.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_key import PICKED_UP, REVISE, REVISED_TEXT, _messages
from test_revision_messages_in_the_box import QUESTION, TYPED, ScriptedEngine
from test_revision_pasted import (
    KATE,
    MAIL,
    ROADS,
    Pasting,
    _revision_lines_now,
    _verdicts_now,
)
from tersio import emplog, mirror, revision
from tersio.history import build
from tersio.revision_reply import Refusal, Revised


def _pasting(monkeypatch: pytest.MonkeyPatch) -> Pasting:
    """A refusal, then a revised text, on a desk whose box is up from its last
    drawing until its next hide: a message is one more drawing with no hide."""
    pasting = Pasting(
        monkeypatch,
        engine=ScriptedEngine(Refusal("question", None), Revised(REVISED_TEXT)),
    )
    drawing = pasting.parts.drawing
    seen = {"shown": 0}
    hide = drawing.hide

    def noting_hide() -> None:
        seen["shown"] = len(drawing.shown)
        hide()

    drawing.hide = noting_hide  # type: ignore[method-assign]
    pasting.desk.box_up = (  # type: ignore[method-assign]
        lambda: len(drawing.shown) > seen["shown"]
    )
    return pasting


async def _refused(pasting: Pasting) -> None:
    parts = pasting.parts
    await parts.tap(REVISE, 1.0)
    await parts.tap(REVISE, 3.0)
    await _until(lambda: bool(_messages(parts)))
    await _settle()


async def _again(pasting: Pasting, road: str) -> None:
    parts = pasting.parts
    if road == "typed":
        parts.drawing.shown[-1][2].entered(TYPED)
    else:
        await parts.tap(REVISE, 11.0)
        await parts.tap(REVISE, 13.0)
    await _until(lambda: len(_revision_lines_now()) == 2)
    await _until(
        lambda: bool(pasting.keyboard.pasted)
        or parts.drawing.shown[-1][0] == REVISED_TEXT
    )
    await _settle()


def test_a_refusal_with_pasting_on_stands_in_the_box_and_pastes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if a refusal takes the box down as a paste does, pastes its
    words or the picked-up text, or is said on a card as well."""
    pasting = _pasting(monkeypatch)

    asyncio.run(_refused(pasting))

    parts = pasting.parts
    assert _messages(parts) == [QUESTION]
    assert parts.drawing.shown[-1][0] == PICKED_UP
    assert pasting.desk.box_up()
    assert parts.drawing.hides == 0
    assert pasting.keyboard.pasted == []
    assert pasting.keyboard.copied == parts.delivery.copied == []
    assert parts.notifier.said == []


@ROADS
def test_the_second_try_is_pasted_into_the_window_of_the_first_press(
    monkeypatch: pytest.MonkeyPatch, road: str
) -> None:
    """Breaks if the window is read again at the second try, when the box has
    the focus, if the second try forgets it, or if a text that came after a
    message is never pasted."""
    pasting = _pasting(monkeypatch)

    async def go() -> None:
        await _refused(pasting)
        await _again(pasting, road)

    asyncio.run(go())

    assert pasting.keyboard.pasted == [REVISED_TEXT]
    assert pasting.keyboard.box_was_up == [False]
    assert [answer for _, answer in pasting.desk.readings] == [KATE, KATE]
    assert pasting.parts.notifier.said == []
    assert [line["outcome"] for line in _revision_lines_now()] == [
        "question",
        revision.REVISED,
    ]


@ROADS
def test_a_window_changed_before_the_second_try_keeps_the_text_in_the_box(
    monkeypatch: pytest.MonkeyPatch, road: str
) -> None:
    """Breaks if the second try takes the window focused now for the one the
    text was marked in, and pastes into it."""
    pasting = _pasting(monkeypatch)

    async def go() -> None:
        await _refused(pasting)
        pasting.desk.window = MAIL
        await _again(pasting, road)

    asyncio.run(go())

    assert pasting.keyboard.pasted == []
    assert pasting.parts.drawing.shown[-1][0] == REVISED_TEXT
    assert pasting.desk.box_up()
    assert _verdicts_now() == []


def test_a_pasted_revision_has_a_row_once_its_judgment_is_filed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the word the paste writes on its never-shown line is not the
    one the History reads, so a text that reached the user has no row."""
    pasting = _pasting(monkeypatch)

    async def go() -> None:
        await _refused(pasting)
        await _again(pasting, "typed")
        pasting.parts.marker.settle_at_shutdown()

    asyncio.run(go())

    assert [word for _, word in _verdicts_now()] == ["never_shown"]
    record = mirror.read_record(Path(emplog.log_path()))
    (row,) = build(record, datetime.now(timezone.utc)).rows
    assert row.text == REVISED_TEXT
    assert row.judgment == "never_shown"
