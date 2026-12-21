"""The revision key while a dictation is still being worked on (GitHub issue #642).

A dictation whose recording has ended is transcribed and cleaned for seconds
before its box comes up.  A revision begun in that gap lost its instruction: the
dictation's box replaced the revision's, which reads as the user walking away.
So the press is refused, on a card, until the dictation's text has reached the
user (Nicklas, 2026-12-10).

The same main test point as ``tests/test_revision_key.py``: the daemon receiving
the key.  The daemon's presenter is the **real box presenter** here, as it is in
a running Tersio, so a dictation's box and a revision's really compete.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_key import CLEANED, PICKED_UP, REVISE, FakeEngine, Parts
from tersio import emplog, revision

UNDERWAY = "A dictation is still being worked on. Press the key again when it is done."
DICTATED = "The dictated text."


class SlowCleaner(FakeEngine):
    """The engine both keys use; its cleanup answers once the test lets it."""

    def __init__(self) -> None:
        super().__init__()
        self.cleaning = threading.Event()
        self.go = threading.Event()

    def clean(self, text, profile, *, language, translate):  # noqa: ANN001, ANN201, ARG002
        self.cleaning.set()
        assert self.go.wait(5), "the test never let the cleanup finish"
        return DICTATED


def _parts(engine: SlowCleaner) -> Parts:
    parts = Parts(engine=engine)
    parts.dictation._presenter = parts.box
    return parts


def test_the_words_are_the_approved_ones() -> None:
    """Breaks if the card drifts from the words Nicklas approved."""
    assert revision.notice(revision.DICTATION_UNDERWAY) == UNDERWAY


def test_pressed_while_a_dictation_is_cleaned_the_revision_is_refused(
    tmp_path: Path,
) -> None:
    """Breaks if the press begins a revision: its box would come up, record, and
    be replaced by the dictation's, and the instruction thrown away unsaid."""
    engine = SlowCleaner()
    parts = _parts(engine)

    async def go() -> None:
        await parts.tap(CLEANED, 1.0)
        dictation = asyncio.ensure_future(parts.tap(CLEANED, 3.0))
        await _until(engine.cleaning.is_set)
        try:
            await parts.tap(REVISE, 4.0)
            assert parts.notifier.said == [UNDERWAY]
            assert parts.reads == 0, "refused before the marked text is read"
            assert parts.drawing.shown == []
            assert parts.recorder.starts == 1, "the dictation's recording only"
            assert not parts.listener.gestures[REVISE].active
        finally:
            engine.go.set()
            await dictation
        await _settle()

    asyncio.run(go())

    assert [text for text, *_ in parts.drawing.shown] == [DICTATED]
    assert engine.sent == []


def test_a_dictation_that_got_underway_during_the_checks_refuses_it_too(
    tmp_path: Path,
) -> None:
    """Breaks if only the moment of the press is looked at: the checks at the
    press can take seconds, and a whole recording fits inside them."""
    engine = SlowCleaner()
    parts = _parts(engine)

    async def go() -> None:
        reading, read_on = asyncio.Event(), asyncio.Event()
        read = parts.revisions._read

        async def slow_read():  # noqa: ANN202
            reading.set()
            await read_on.wait()
            return await read()

        parts.revisions._read = slow_read
        press = asyncio.ensure_future(parts.tap(REVISE, 1.0))
        await reading.wait()
        await parts.tap(CLEANED, 2.0)
        dictation = asyncio.ensure_future(parts.tap(CLEANED, 4.0))
        await _until(engine.cleaning.is_set)
        try:
            read_on.set()
            await press
            assert parts.notifier.said == [UNDERWAY]
            assert parts.drawing.shown == []
            assert parts.recorder.starts == 1
            assert not parts.listener.gestures[REVISE].active
        finally:
            engine.go.set()
            await dictation

    asyncio.run(go())


def test_once_the_dictations_text_is_up_the_revision_begins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Breaks if the refusal outlasts the gap: after the box is up, Tersio still
    writes the line and the recording, and the key must not be refused for that."""
    engine = SlowCleaner()
    parts = _parts(engine)
    write, writing, write_on = emplog.write_entry, threading.Event(), threading.Event()

    def slow_write(**fields):  # noqa: ANN003, ANN202
        writing.set()
        assert write_on.wait(5), "the test never let the line be written"
        return write(**fields)

    monkeypatch.setattr(emplog, "write_entry", slow_write)

    async def go() -> None:
        await parts.tap(CLEANED, 1.0)
        dictation = asyncio.ensure_future(parts.tap(CLEANED, 3.0))
        engine.go.set()
        await _until(writing.is_set)
        try:
            await parts.tap(REVISE, 4.0)
            assert parts.notifier.said == []
            # The box is up, so its own text is revised (GitHub issue #636).
            assert [text for text, *_ in parts.drawing.shown] == [DICTATED, DICTATED]
            assert parts.recorder.starts == 2
        finally:
            write_on.set()
            await dictation

    asyncio.run(go())
