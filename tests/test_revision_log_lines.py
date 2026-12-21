"""Three log lines that read wrong (GitHub issues #690 and #709).

* a revision writes ``revision ended: <outcome>`` **once**, on every road out;
* the tray's *Finish the instruction* names the revision's instruction where it
  used to print ``?``;
* the Hyprland warning says "has" and "it" when one hotkey is missing.

Every expected line is written from the tickets, never from what the code
produced.  The revision is driven as ``tests/test_revision_key.py`` and
``tests/test_revision_typed_instruction.py`` drive it: the real daemon, the
real gesture machines, the real box presenter over a fake drawing.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from pathlib import Path

import pytest

from test_cap_ends_dictation import _settle, _until
from test_desktop_hyprland import SHORTCUTS, _binds, _Listener, _start
from test_revision_key import (
    CLEANED,
    REVISE,
    FakeEngine,
    FakeTranscriber,
    Parts,
    _messages,
)
from test_revision_typed_instruction import TYPED, Typing
from tersio.shortcuts import Gesture
from tersio.audio import RecorderError
from tersio.cleanup import CleanerError, CredentialError
from tersio.desktop.hyprland import hotkeys as hk
from tersio.revision_reply import Refusal, Revised

#: What the engine answers, and the outcome the record names for it.
ANSWERS = {
    "revised": FakeEngine(reply=Revised("Meeting Tuesday at ten.")),
    "question": FakeEngine(reply=Refusal("question", None)),
    "does_not_fit": FakeEngine(reply=Refusal("does_not_fit", None)),
    "engine_unreachable": FakeEngine(error=CleanerError("timed out")),
}


def _ended(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Every ``revision ended`` line the revision logged, in order."""
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "tersio.revision" and r.getMessage().startswith("revision ended")
    ]


def _engine(outcome: str) -> FakeEngine:
    """A fresh engine for *outcome*, since an engine keeps what it was sent."""
    template = ANSWERS[outcome]
    return FakeEngine(reply=template.reply, error=template.error)


async def _spoken(parts: Parts) -> None:
    await parts.tap(REVISE, 1.0)
    await parts.tap(REVISE, 3.0)
    await _settle()


async def _typed(typing: Typing, line: str = TYPED) -> None:
    await typing.tap()
    # The first character stops the microphone; the line is then what is left.
    typing.entry.type("a")
    await _until(lambda: typing.parts.recorder.stops == 1)
    typing.entry.set_text(line)
    typing.entry.enter()
    await _settle()


@pytest.mark.parametrize("road", ["spoken", "typed"])
@pytest.mark.parametrize("outcome", [*ANSWERS, "no_instruction"])
def test_every_revision_logs_how_it_ended_exactly_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path, outcome: str, road: str
) -> None:
    """Breaks if a second ``revision ended`` call sits on the refusal road: the
    engine answered, the line is written, and ``_fail`` logs the outcome again
    (the doubled line of 2026-12-12), or if the one call that is left is lost
    from a road that never passed the first."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    silent = outcome == "no_instruction"
    if road == "spoken":
        parts = Parts(
            transcriber=FakeTranscriber(text="   ") if silent else FakeTranscriber(),
            engine=None if silent else _engine(outcome),
        )
        asyncio.run(_spoken(parts))
    else:
        typing = Typing(engine=None if silent else _engine(outcome))
        asyncio.run(_typed(typing, "" if silent else TYPED))
        parts = typing.parts

    assert _ended(caplog) == [f"revision ended: {outcome}"]
    assert bool(parts.engine.sent) is not silent, "the road did not reach the engine as meant"


@pytest.mark.parametrize(
    ("heard", "outcome"),
    [
        (FakeTranscriber(error=RuntimeError("the model fell over")), "instruction_unheard"),
    ],
)
def test_an_instruction_that_could_not_be_heard_logs_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path, heard: FakeTranscriber, outcome: str
) -> None:
    """Breaks if the road that never reaches the engine loses its line (it is
    reached only through ``_fail``) or gains a second one."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    parts = Parts(transcriber=heard)

    asyncio.run(_spoken(parts))

    assert _ended(caplog) == [f"revision ended: {outcome}"]
    assert parts.engine.sent == []


def test_a_typed_line_that_is_too_long_logs_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Breaks if the too-long road, which only ``_fail`` reaches, logs nothing or twice."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    typing = Typing()

    asyncio.run(_typed(typing, "x" * 1001))

    assert _ended(caplog) == ["revision ended: instruction_too_long"]
    assert typing.parts.engine.sent == []


class _SlowEngine(FakeEngine):
    """Answers only once the test lets it, so the box can be dismissed meanwhile."""

    def __init__(self, reply) -> None:  # noqa: ANN001
        super().__init__(reply=reply)
        self.go = threading.Event()

    def revise(self, text: str, instruction: str):  # noqa: ANN201
        self.sent.append((text, instruction))
        assert self.go.wait(5), "the test never let the engine answer"
        return self.reply


@pytest.mark.parametrize(
    ("reply", "outcome"),
    [
        (Refusal("question", None), "question"),
        (Revised("Meeting Tuesday at ten."), "revised"),
    ],
)
def test_a_revision_walked_away_from_after_the_engine_answered_logs_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path, reply: object, outcome: str
) -> None:
    """Breaks if the abandoned road logs the outcome twice, or, once the
    refusal road's own call is the one that stays, not at all."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    engine = _SlowEngine(reply)
    parts = Parts(engine=engine)

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: engine.sent)
        parts.drawing.press_dismiss()
        engine.go.set()
        await ending
        await _settle()

    asyncio.run(go())

    assert _ended(caplog) == [f"revision ended: {outcome}"]
    assert _messages(parts) == [], "the answer of a box put away is never said"


# ---------------------------------------------------------------------------
# The finish-elsewhere line
# ---------------------------------------------------------------------------


def _finished(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "tersio.daemon" and " finished the " in r.getMessage()
    ]


def test_the_tray_finishing_an_instruction_names_the_revision_and_no_question_mark(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Breaks if the finish-elsewhere line looks the mode up in
    ``MODE_BY_SHORTCUT`` alone: the revision key is not in it, so the line
    reads ``the ? recording`` (2026-12-12)."""
    caplog.set_level(logging.INFO, logger="tersio.daemon")
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.dictation.finish_from_tray()
        await _until(lambda: parts.engine.sent)
        await _settle()

    asyncio.run(go())

    (line,) = _finished(caplog)
    assert "?" not in line
    assert line.startswith(
        "the tray menu finished the revision instruction recording of tersio-revise"
    )


def test_a_dictation_key_finishing_an_instruction_names_the_revision_too(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Breaks if only the tray road was mended: a dictation key pressed during
    the instruction ends it by the same method."""
    caplog.set_level(logging.INFO, logger="tersio.daemon")
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.deliver(CLEANED, parts.listener.gestures[CLEANED].pressed(3.0))
        await _until(lambda: parts.engine.sent)
        await _settle()

    asyncio.run(go())

    (line,) = _finished(caplog)
    assert "?" not in line
    assert "finished the revision instruction recording of tersio-revise" in line


def test_guard_the_tray_finishing_a_dictation_still_names_its_mode(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Guard.  Breaks if the revision's wording leaks to a dictation key: its
    line still names the mode the table gives it."""
    caplog.set_level(logging.INFO, logger="tersio.daemon")
    parts = Parts()

    async def go() -> None:
        await parts.deliver(CLEANED, parts.listener.gestures[CLEANED].pressed(1.0))
        await parts.dictation.finish_from_tray()
        await _settle()

    asyncio.run(go())

    (line,) = _finished(caplog)
    assert line.startswith(
        "the tray menu finished the cleaned recording of tersio-dictate"
    )


# ---------------------------------------------------------------------------
# The Hyprland warning
# ---------------------------------------------------------------------------


def _registered_in(app_id: str = "io.github.nickdin.Tersio") -> str:
    from test_desktop_hyprland import _registered

    return _registered(app_id)


def _warning(caplog: pytest.LogCaptureFixture) -> str:
    (record,) = [
        r
        for r in caplog.records
        if r.levelno == logging.WARNING and "hotkeys" in r.getMessage()
        and "no key yet" in r.getMessage()
    ]
    return record.getMessage()


def test_one_missing_hotkey_is_said_with_has_and_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Breaks if the warning says ``1 … hotkeys have`` or ``nothing for them``
    for a single hotkey."""
    present = _binds(*(hk.description_for(s) for s in SHORTCUTS[:4]))

    _start(_Listener(), {"globalshortcuts": _registered_in(), "binds": present}, caplog)

    text = _warning(caplog)
    assert "1 of Tersio's 5 hotkeys has no key yet" in text
    assert "hotkeys have" not in text
    assert "pressing anything does nothing for it." in text
    assert "for them" not in text


def test_guard_two_missing_hotkeys_keep_the_plural_wording(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Guard.  Breaks if the plural wording is lost to the singular fix."""
    present = _binds(*(hk.description_for(s) for s in SHORTCUTS[:3]))

    _start(_Listener(), {"globalshortcuts": _registered_in(), "binds": present}, caplog)

    text = _warning(caplog)
    assert "2 of Tersio's 5 hotkeys have no key yet" in text
    assert "pressing anything does nothing for them." in text
    assert "has no key yet" not in text


# ---------------------------------------------------------------------------
# A revision walked away from before the engine answers (#734)
# ---------------------------------------------------------------------------


def test_a_box_dismissed_while_the_instruction_is_spoken_logs_abandoned_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Breaks if ``_walked_away`` logs its own "abandoned while …" line and no
    ``revision ended`` line, so a revision the user left before the send has
    no ending in the log (today: ``[]``)."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        parts.drawing.press_dismiss()
        await parts.tap(REVISE, 3.0)
        await _settle()

    asyncio.run(go())

    assert _ended(caplog) == ["revision ended: abandoned"]
    assert parts.engine.sent == []


def test_a_box_dismissed_while_the_instruction_is_heard_logs_abandoned_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Breaks if the road out of ``_hear`` after a dismissal (the transcription
    finished, or failed, for a box already put away) writes no ending."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    parts = Parts()
    heard = threading.Event()
    transcribe = parts.transcriber.transcribe

    def slow(audio):  # noqa: ANN001, ANN202
        assert heard.wait(5), "the test never let the transcription finish"
        return transcribe(audio)

    parts.transcriber.transcribe = slow

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: parts.revisions._session is None)
        parts.drawing.press_dismiss()
        heard.set()
        await ending
        await _settle()

    asyncio.run(go())

    assert _ended(caplog) == ["revision ended: abandoned"]
    assert parts.engine.sent == []


def test_a_typed_line_whose_box_is_put_away_before_the_send_logs_abandoned_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Breaks if a typed revision dismissed before Enter ends with no line."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.type(TYPED)
        await _until(lambda: parts.recorder.stops == 1)
        buttons = typing.buttons()
        parts.drawing.press_dismiss()
        buttons.entered(TYPED)
        await _settle()

    asyncio.run(go())

    assert _ended(caplog) == ["revision ended: abandoned"]
    assert parts.engine.sent == []


# ---------------------------------------------------------------------------
# A revision lost at shutdown (#737)
# ---------------------------------------------------------------------------


def test_a_revision_lost_at_shutdown_logs_one_ending_line(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Breaks if ``report_lost`` logs only its ERROR: a revision the shutdown
    takes has no ``revision ended`` line (today: ``[]``)."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    typing = Typing()
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        typing.entry.type(TYPED)
        await _until(lambda: parts.recorder.stops == 1)
        await _settle()
        assert parts.revisions.report_lost() is not None

    asyncio.run(go())

    assert _ended(caplog) == ["revision ended: lost_at_shutdown"]


# ---------------------------------------------------------------------------
# Every listed road logs exactly once (#736)
# ---------------------------------------------------------------------------


def test_the_no_cleanup_key_road_logs_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Breaks if the no-key road of a second send, which only ``_fail``
    reaches, logs nothing or its outcome twice.  (At the press, a missing key
    refuses the revision before any begins and writes no ending: nothing is
    stored for a refusal there.)"""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    typing = Typing(engine=_engine("question"))
    parts = typing.parts

    def gone(_cfg):  # noqa: ANN001, ANN202
        raise CredentialError("nothing is stored for it")

    async def go() -> None:
        await _typed(typing)
        assert _ended(caplog) == ["revision ended: question"]
        parts.source._build = gone
        typing.entry.set_text(TYPED)
        typing.entry.enter()
        await _settle()

    asyncio.run(go())

    assert _ended(caplog) == [
        "revision ended: question",
        "revision ended: no_cleanup_key",
    ]
    assert len(parts.engine.sent) == 1


def test_a_microphone_that_will_not_open_logs_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Breaks if ``not_heard``'s road to ``_fail`` loses its line or gains one."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    parts = Parts()
    parts.recorder._start_error = RecorderError("no card to open")

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await _settle()

    asyncio.run(go())

    assert _ended(caplog) == ["revision ended: instruction_unheard"]
    assert parts.engine.sent == []


def test_audio_lost_when_the_recording_is_closed_logs_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Breaks if the road where the recording cannot be handed over (``lost``)
    logs nothing or both here and in ``_hear``."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    parts = Parts()
    parts.recorder._stop_error = RecorderError("the card went away")

    asyncio.run(_spoken(parts))

    assert _ended(caplog) == ["revision ended: instruction_unheard"]
    assert parts.engine.sent == []


def test_finishing_the_instruction_from_the_tray_logs_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Breaks if the finish-elsewhere road ends the revision twice (once as
    the finish, once as the stop) or not at all."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.dictation.finish_from_tray()
        await _until(lambda: parts.engine.sent)
        await _settle()

    asyncio.run(go())

    assert _ended(caplog) == ["revision ended: revised"]


def test_a_lost_release_of_the_revision_key_logs_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """Breaks if the stranded ending (the key's release never came) ends the
    revision twice or leaves it with no line."""
    caplog.set_level(logging.INFO, logger="tersio.revision")
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.deliver(REVISE, Gesture.STOP_STRANDED)
        await _until(lambda: parts.engine.sent)
        await _settle()

    asyncio.run(go())

    assert _ended(caplog) == ["revision ended: revised"]
