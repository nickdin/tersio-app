"""A swallowed press says so, and an empty cap ending swallows nothing (GitHub issue #290).

Seen on the laptop on 2026-10-29: a raw dictation whose release was lost ran to
the ten-minute cap and ended empty, so no box was shown.  The swallow armed by
the cap ending (#243, #258, #263, #264) stood until the next press, five
minutes later, which started nothing and left no line in the journal.

Nicklas decided two things in triage that day.  **Every swallowed press logs one
INFO line** naming its shortcut, so a press that did nothing is never silent.
And **a cap-ended dictation that turns out empty ends its key's swallow**: ten
silent minutes means nobody is mid-sentence, so the next press is meant as a
new start.  Every other cap ending keeps the swallow as it was.

The daemon is driven end to end with the real gesture machine and the real
pipeline over ``tests/test_pipeline.py``'s fake transcriber, because the outcome
the swallow turns on is the pipeline's to decide.
"""

from __future__ import annotations

import asyncio
import logging
import threading

import pytest

from test_cap_ends_dictation import _fire_from_the_audio_thread, _settle, _until
from test_cap_swallow_ends_with_box import TwoKeyListener, _running_state
from test_hotkey_shortcuts import FakeBus, FakePortal, FakeSignal
from test_lost_release import (
    _dictation,
    _never_the_real_log,  # noqa: F401  (autouse fixture, reused by import)
)
from test_pipeline import FakeTranscriber
from tersio import pipeline
from tersio.audio import CapSignal
from tersio.desktop.portal_hotkeys import HotkeyListener
from tersio.shortcuts import (
    SHORTCUT_ID as SHORTCUT_ID_CLEANED,
    START_GENERATION,
    EndedAtCap,
    Gesture,
    HeardNothing,
)
from tersio.transcribe import Substitution

SHORTCUTS_LOGGER = "tersio.shortcuts"

#: Long after the cap ending, as on the laptop: five minutes.
LATER = 300.0


def _swallow_lines(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        r for r in caplog.records
        if r.name == SHORTCUTS_LOGGER and "ten-minute cap" in r.getMessage()
    ]


def _driven(transcriber):  # noqa: ANN001, ANN202
    """A Dictation over the real pipeline, with real gesture machines for both keys."""
    cap = CapSignal()
    obj, parts, _, _, _ = _dictation(cap=cap, transcriber=transcriber)
    listener = TwoKeyListener()
    # Named, as the real listener names it, so its log line can be read.
    gesture = listener.gestures[SHORTCUT_ID_CLEANED] = Gesture(
        shortcut_id=SHORTCUT_ID_CLEANED
    )
    obj.attach(listener)

    async def deliver(action: "str | None") -> None:
        if action is None:
            return
        token = START_GENERATION.set(gesture.generation)
        try:
            await obj.on_gesture(SHORTCUT_ID_CLEANED, action)
        finally:
            START_GENERATION.reset(token)

    return obj, parts, cap, listener, gesture, deliver


async def _tap_then_cap(obj, parts, cap, gesture, deliver) -> None:  # noqa: ANN001
    """Tap to start, let the cap end it, and wait for the pipeline to finish."""
    await deliver(gesture.pressed(0.0))
    await deliver(gesture.released(0.1))
    _fire_from_the_audio_thread(cap)
    # Transcribed, and no longer in flight: the whole ending has run.
    await _until(lambda: parts["transcriber"].calls == 1 and not obj._in_flight)  # noqa: SLF001
    await _settle()


def _empty() -> FakeTranscriber:
    return FakeTranscriber(text="")


def _empty_after_substitution() -> FakeTranscriber:
    """Heard as German, which is not allowed, and heard again as Swedish: nothing."""
    return FakeTranscriber(
        text="",
        language="sv",
        confidence=0.15,
        detected=True,
        substituted=Substitution(language="de", confidence=0.80),
    )


# ---------------------------------------------------------------------------
# A swallowed press leaves a line
# ---------------------------------------------------------------------------

def test_a_swallowed_press_logs_one_info_line_naming_its_shortcut(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Through the listener, because the listener is what knows the key's id."""
    seen: list[tuple[str, str]] = []

    async def record(shortcut_id: str, action: str) -> None:
        seen.append((shortcut_id, action))

    async def drive() -> None:
        listener = HotkeyListener(FakeBus(), FakePortal(), record)
        await listener.start()
        listener._on_signal(FakeSignal(SHORTCUT_ID_CLEANED))  # noqa: SLF001
        listener._on_signal(FakeSignal(SHORTCUT_ID_CLEANED, "Deactivated"))  # noqa: SLF001
        await asyncio.sleep(0)
        listener.reset(SHORTCUT_ID_CLEANED, EndedAtCap(1))
        listener._on_signal(FakeSignal(SHORTCUT_ID_CLEANED))  # noqa: SLF001
        await asyncio.sleep(0)

    with caplog.at_level(logging.INFO):
        asyncio.run(drive())

    assert seen == [(SHORTCUT_ID_CLEANED, "start")], "the swallowed press dispatched something"
    lines = _swallow_lines(caplog)
    assert len(lines) == 1
    assert lines[0].levelno == logging.INFO
    assert SHORTCUT_ID_CLEANED in lines[0].getMessage()
    assert "started nothing" in lines[0].getMessage()


# ---------------------------------------------------------------------------
# An empty cap ending swallows nothing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("transcriber", "notice"),
    [
        (_empty, pipeline.OUTCOME_NOTICE["empty"]),
        (_empty_after_substitution, pipeline.EMPTY_AFTER_SUBSTITUTION_NOTICE),
    ],
    ids=["empty", "after-substitution"],
)
def test_after_an_empty_cap_ending_the_next_press_starts_a_dictation(
    transcriber,  # noqa: ANN001
    notice: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    obj, parts, cap, listener, gesture, deliver = _driven(transcriber())

    async def drive() -> str | None:
        await _tap_then_cap(obj, parts, cap, gesture, deliver)
        action = gesture.pressed(LATER)
        await deliver(action)
        await _settle()
        return action

    with caplog.at_level(logging.INFO):
        action = asyncio.run(drive())

    assert "dictation ended: empty" in caplog.text
    # The card names which empty this was, so the case is the one it claims.
    assert any(notice in said for said in parts["notifier"].said), parts["notifier"].said
    assert action == Gesture.START
    assert parts["recorder"].starts == 2, "the press after the empty ending did not record"
    assert _swallow_lines(caplog) == []


def test_heard_nothing_changes_only_the_swallow_on_a_gesture_that_is_running() -> None:
    """The machine itself, on a state the daemon's flow cannot reach.

    The same reading as ``BoxLeft``'s in ``tests/test_cap_swallow_ends_with_box.py``:
    a dictation running and a swallow armed, every field but the swallow read back.
    """
    gesture = Gesture()
    assert gesture.pressed(0.0) == Gesture.START
    gesture._swallow_next_press = True  # noqa: SLF001
    gesture._swallow_ends_at_release = True  # noqa: SLF001
    before = _running_state(gesture)
    gesture.reset(HeardNothing(gesture.generation))
    assert _running_state(gesture) == before
    assert gesture._swallow_next_press is False  # noqa: SLF001
    assert gesture._swallow_ends_at_release is False  # noqa: SLF001
    assert gesture.released(0.1) is None
    assert gesture.pressed(5.0) == Gesture.STOP_TOGGLE


def test_heard_nothing_for_an_earlier_start_does_nothing_at_all() -> None:
    gesture = Gesture()
    gesture.pressed(0.0)
    gesture.released(0.1)
    gesture.reset(EndedAtCap(gesture.generation))
    first = gesture.generation
    assert gesture.pressed(10.0) is None  # the swallowed press
    gesture.released(10.1)
    gesture.pressed(20.0)  # a second start
    gesture.released(20.1)
    gesture.reset(EndedAtCap(gesture.generation))  # ... capped as well
    before = dict(vars(gesture))
    gesture.reset(HeardNothing(first))
    assert vars(gesture) == before


# ---------------------------------------------------------------------------
# Every other cap ending keeps the swallow, now logged
# ---------------------------------------------------------------------------

def test_after_a_cap_ending_whose_transcription_failed_the_next_press_is_swallowed_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    obj, parts, cap, listener, gesture, deliver = _driven(
        FakeTranscriber(error=RuntimeError("the model fell over"))
    )

    async def drive() -> str | None:
        await _tap_then_cap(obj, parts, cap, gesture, deliver)
        action = gesture.pressed(LATER)
        await deliver(action)
        await _settle()
        return action

    with caplog.at_level(logging.INFO):
        action = asyncio.run(drive())

    assert "dictation ended: transcription_error" in caplog.text
    assert action is None
    assert parts["recorder"].starts == 1
    lines = _swallow_lines(caplog)
    assert len(lines) == 1 and lines[0].levelno == logging.INFO
    assert SHORTCUT_ID_CLEANED in lines[0].getMessage()


# ---------------------------------------------------------------------------
# An empty ending that lands late leaves a newer start alone
# ---------------------------------------------------------------------------

class HeldTranscriber(FakeTranscriber):
    """Hears nothing, and each call waits until the test lets it go."""

    def __init__(self) -> None:
        super().__init__(text="")
        self.gates = [threading.Event(), threading.Event()]

    def transcribe(self, audio):  # noqa: ANN001, ANN201
        gate = self.gates[self.calls]
        gate.wait(timeout=5)
        return super().transcribe(audio)


def test_an_empty_ending_that_lands_after_a_new_start_leaves_its_swallow_alone(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The key started again and its new dictation was capped too, before the
    first one's empty transcription came back.  The first ending names its own
    start, so the newer cap ending's swallow still stands — that dictation's
    outcome is not known yet, and only it may end its swallow.
    """
    transcriber = HeldTranscriber()
    obj, parts, cap, listener, gesture, deliver = _driven(transcriber)

    def heard_nothing() -> list[object]:
        return [g for _k, g in listener.resets if isinstance(g, HeardNothing)]

    async def drive() -> list[str | None]:
        # First dictation: tapped, capped; its transcription is held.
        await deliver(gesture.pressed(0.0))
        await deliver(gesture.released(0.1))
        _fire_from_the_audio_thread(cap)
        await _until(lambda: parts["recorder"].stops == 1 and obj._in_flight)  # noqa: SLF001
        # The press meant as stop is swallowed; the next one starts again.
        seen = [gesture.pressed(LATER)]
        await deliver(seen[-1])
        gesture.released(LATER + 0.1)
        seen.append(gesture.pressed(LATER + 1.0))
        await deliver(seen[-1])
        gesture.released(LATER + 1.1)
        # The second dictation is capped too; it waits behind the first.
        _fire_from_the_audio_thread(cap)
        await _until(
            lambda: any(isinstance(g, EndedAtCap) and g == 2 for _k, g in listener.resets)
        )
        # Now the first transcription comes back empty.
        transcriber.gates[0].set()
        await _until(lambda: heard_nothing())
        await _settle()
        seen.append(gesture.pressed(LATER + 2.0))
        await deliver(seen[-1])
        transcriber.gates[1].set()
        await _until(lambda: not obj._in_flight)  # noqa: SLF001
        await _settle()
        return seen

    with caplog.at_level(logging.INFO):
        seen = asyncio.run(drive())

    assert seen == [None, Gesture.START, None]
    assert heard_nothing()[0] == 1, "the first empty ending named the wrong start"
    assert parts["recorder"].starts == 2
    assert len(_swallow_lines(caplog)) == 2
