"""What a shutdown's card says about a revision of the box's own text (GitHub issue #686, spec #624).

Nicklas's words, 2026-12-11, for a revision whose source is the box: "Tersio was
shut down during a revision, and it is lost. The text in the box is gone; the
dictation is in History."  A revision of marked text keeps "Your marked text
was not changed.", because there something was marked and is untouched.

Both expected strings are written out here from the ticket, never read from the
constants under test.  The same main test point as
``tests/test_revision_lost_at_shutdown.py``: the daemon's own report over the
real box presenter and the real revisions flow.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_key import REVISE, FakeEngine, Parts
from test_revision_of_the_box_text import _dictated, _fresh_budgets  # noqa: F401
from test_revision_walking_away import SlowEngine, SlowTranscriber

FROM_THE_BOX = (
    "Tersio was shut down during a revision, and it is lost. "
    "The text in the box is gone; the dictation is in History."
)
FROM_MARKED_TEXT = (
    "Tersio was shut down during a revision, and it is lost. "
    "Your marked text was not changed."
)


async def _begin(parts: Parts, source: str) -> None:
    """Put the box's own text up first for the box source, so the key takes it."""
    if source == "box":
        await _dictated(parts)


@pytest.mark.parametrize(
    ("source", "expected"), [("box", FROM_THE_BOX), ("marked", FROM_MARKED_TEXT)]
)
def test_a_shutdown_while_the_instruction_is_recorded_names_what_was_lost(
    tmp_path: Path, source: str, expected: str
) -> None:
    """Breaks if the card gives one sentence to every revision: the box's text
    told 'Your marked text was not changed' when nothing was marked, or marked
    text told 'The text in the box is gone' when the box held nothing of it."""
    parts = Parts()

    async def go() -> "str | None":
        await _begin(parts, source)
        await parts.tap(REVISE, 1.0)
        await _settle()
        return parts.dictation.report_lost_dictations()

    assert asyncio.run(go()) == expected


@pytest.mark.parametrize(
    ("source", "expected"), [("box", FROM_THE_BOX), ("marked", FROM_MARKED_TEXT)]
)
def test_a_shutdown_while_the_instruction_is_heard_names_what_was_lost(
    tmp_path: Path, source: str, expected: str
) -> None:
    """Breaks if the words are chosen only for the first stage, so a revision
    already past its recording is told the wrong sentence."""
    transcriber = SlowTranscriber(text="make it shorter")
    parts = Parts(transcriber=transcriber)

    async def go() -> "str | None":
        await _begin(parts, source)
        await parts.tap(REVISE, 1.0)
        await _settle()
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(transcriber.started.is_set)
        notice = parts.dictation.report_lost_dictations()
        transcriber.go.set()
        await ending
        return notice

    assert asyncio.run(go()) == expected


@pytest.mark.parametrize(
    ("source", "expected"), [("box", FROM_THE_BOX), ("marked", FROM_MARKED_TEXT)]
)
def test_a_shutdown_while_the_engine_answers_names_what_was_lost(
    tmp_path: Path, source: str, expected: str
) -> None:
    """Breaks if the words are chosen only for the first stage, so a revision
    already sent is told the wrong sentence."""
    engine = SlowEngine()
    parts = Parts(engine=engine)

    async def go() -> "str | None":
        await _begin(parts, source)
        await parts.tap(REVISE, 1.0)
        await _settle()
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: engine.sent)
        notice = parts.dictation.report_lost_dictations()
        engine.go.set()
        await ending
        return notice

    assert asyncio.run(go()) == expected


def test_the_box_texts_card_is_not_the_marked_texts_card_in_one_run(
    tmp_path: Path,
) -> None:
    """Breaks if the source is remembered from an earlier revision: a box-text
    revision that ended, then a marked-text one lost at shutdown, must say the
    marked text's words."""
    parts = Parts(engine=FakeEngine())

    async def go() -> "str | None":
        await _dictated(parts)
        await parts.tap(REVISE, 1.0)
        await _settle()
        await parts.tap(REVISE, 3.0)
        await _settle()
        parts.drawing.press_dismiss()
        await _settle()
        await parts.tap(REVISE, 10.0)
        await _settle()
        return parts.dictation.report_lost_dictations()

    assert asyncio.run(go()) == FROM_MARKED_TEXT
