"""A revision the shutdown takes with it is named (GitHub issue #643).

``tests/test_shutdown_names_what_it_loses.py`` holds this for dictations.  A
revision was on none of its roads: quitting while its instruction was being
transcribed or the engine was answering said nothing, and quitting while the
instruction was being **recorded** said *1 dictation was lost*, which was false.

The card's words are Nicklas's (2026-12-10).  The report is the same synchronous
one the dictations get, so it can never turn into waiting for the engine.
"""

from __future__ import annotations

import asyncio
import logging
import threading

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_during_dictation import SlowCleaner, _parts
from test_revision_key import CLEANED, REVISE, FakeEngine, Parts
from test_revision_walking_away import SlowEngine, SlowTranscriber
from tersio import daemon

LOST = (
    "Tersio was shut down during a revision, and it is lost. "
    "Your marked text was not changed."
)


def _errors(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if "when Tersio was shut down" in r.getMessage()]


def test_shut_down_while_the_instruction_is_recorded_it_is_a_revision_that_is_lost(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Breaks if the running recording is counted as a dictation, which is what
    the card said before this ticket, or if the revision goes unnamed."""
    parts = Parts()

    async def go() -> "str | None":
        await parts.tap(REVISE, 1.0)
        return parts.dictation.report_lost_dictations()

    assert asyncio.run(go()) == LOST
    (line,) = _errors(caplog)
    assert line.startswith("a revision was lost")
    assert "listening" in line


def test_shut_down_while_the_instruction_is_transcribed_it_is_named(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Breaks if the revision is forgotten once its recording has ended."""
    transcriber = SlowTranscriber(text="make it shorter")
    parts = Parts(transcriber=transcriber)

    async def go() -> "str | None":
        await parts.tap(REVISE, 1.0)
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(transcriber.started.is_set)
        notice = parts.dictation.report_lost_dictations()
        transcriber.go.set()
        await ending
        return notice

    assert asyncio.run(go()) == LOST
    assert "hearing" in _errors(caplog)[0]


def test_shut_down_while_the_engine_answers_it_is_named_without_waiting(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Breaks if a sent revision goes unnamed, or the report waits for the answer:
    the engine here answers only after the report has returned."""
    engine = SlowEngine()
    parts = Parts(engine=engine)

    async def go() -> "str | None":
        await parts.tap(REVISE, 1.0)
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: engine.sent)
        notice = parts.dictation.report_lost_dictations()
        engine.go.set()
        await ending
        return notice

    assert asyncio.run(go()) == LOST
    assert "sending" in _errors(caplog)[0]


@pytest.mark.parametrize("ending", ["shown", "refused", "never-begun"])
def test_a_shutdown_after_a_revision_has_ended_says_nothing(ending: str) -> None:
    """Breaks if an ended revision is remembered: every later quit of the run
    would announce a loss that never happened."""
    parts = Parts(
        engine=FakeEngine(error=None)
        if ending == "shown"
        else FakeEngine(reply=daemon.revision.Refusal("question", None))
    )
    parts.drawing.appears = ending != "never-begun"

    async def go() -> "str | None":
        await parts.tap(REVISE, 1.0)
        if ending != "never-begun":
            await parts.tap(REVISE, 3.0)
        return parts.dictation.report_lost_dictations()

    assert asyncio.run(go()) is None


def test_a_shutdown_after_the_user_walked_away_says_nothing() -> None:
    """Breaks if a revision the user dismissed while the engine answered is called
    lost: they threw it away themselves."""
    engine = SlowEngine()
    parts = Parts(engine=engine)

    async def go() -> "str | None":
        await parts.tap(REVISE, 1.0)
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: engine.sent)
        parts.drawing.press_dismiss()
        notice = parts.dictation.report_lost_dictations()
        engine.go.set()
        await ending
        return notice

    assert asyncio.run(go()) is None


def test_a_dictation_and_a_revision_lost_together_share_one_card() -> None:
    """Breaks if either hides the other.  A dictation key works while a message
    stands, and Enter can send the line while that dictation records, so both
    can be lost."""
    engine = SlowEngine()
    parts = Parts(engine=engine)

    async def go() -> "str | None":
        engine.go.set()
        engine.reply = daemon.revision.Refusal("question", None)
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        engine.go.clear()
        await parts.tap(CLEANED, 4.0)
        parts.drawing.shown[-1][2].entered("make it shorter")
        await _until(lambda: len(engine.sent) == 2)
        notice = parts.dictation.report_lost_dictations()
        engine.go.set()
        await _settle()
        return notice

    notice = asyncio.run(go())

    assert notice is not None
    assert notice.startswith("1 dictation was lost when Tersio shut down.")
    assert notice.endswith(" " + LOST)


def test_a_lost_dictation_alone_says_nothing_of_a_revision() -> None:
    """Breaks if the revision's sentence is put on every loss card."""
    engine = SlowCleaner()
    parts = _parts(engine)

    async def go() -> "str | None":
        await parts.tap(CLEANED, 1.0)
        ending = asyncio.ensure_future(parts.tap(CLEANED, 3.0))
        await _until(engine.cleaning.is_set)
        notice = parts.dictation.report_lost_dictations()
        engine.go.set()
        await ending
        return notice

    notice = asyncio.run(go())

    assert notice is not None
    assert notice.startswith("1 dictation was lost")
    assert "revision" not in notice


def test_the_teardown_puts_it_on_a_card_that_stays(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Breaks if the sentence never reaches the screen, or reaches it on a card
    that expires while Tersio is disappearing."""

    class Guard:
        async def close(self) -> None:
            return None

    released = threading.Event()
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await daemon._report_and_shut_down(
            dictation=parts.dictation,
            notifier=parts.notifier,
            release=released.set,
            recorder=parts.recorder,
            focus=Guard(),
        )

    with caplog.at_level(logging.DEBUG):
        asyncio.run(go())

    assert parts.notifier.stayed == [LOST]
    assert parts.notifier.said == []
    assert released.is_set()
