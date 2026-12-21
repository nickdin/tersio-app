"""A revision the user walks away from, and a revision whose record is lost.

GitHub issue #629, spec #624 § The revision's flow, and the review of the
first build.  The main test point is the same as ``tests/test_revision_key.py``'s
(the daemon receiving the key, the real box presenter over the fake drawing, a
real ``Marker`` and record in ``tmp_path``); these are the roads it left
untested:

* the box dismissed **while the instruction is heard**: nothing sent, nothing
  written, and no card follows the user who left, whatever was heard;
* the box dismissed **while the engine answers**: the line is written, the
  answer is never shown, and it is judged ``never_shown`` (spec story 79);
* the box dismissed **after the answer, before it is shown**: still never
  shown (spec: "a late answer is discarded");
* an answer of no usable form: said, written as ``unusable_answer``;
* a box that cannot come up at the press: said, and nothing recorded;
* a dictation's box standing at the press: replaced, and judged ``unjudged``;
* a record line or a recording that cannot be written: said once, as a
  dictation's is.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import pytest

from test_box import FakeBox, _dictation
from test_cap_ends_dictation import _settle, _until
from test_revision_key import (
    PICKED_UP,
    REVISE,
    FakeEngine,
    FakeTranscriber,
    Parts,
    _kept,
    _lines,
    _messages,
    _revision_lines,
    _verdicts,
)
from tersio import audiostore, box, emplog, revision
from tersio.revision_reply import BROKEN_MISSING_KIND, Broken


class SlowEngine(FakeEngine):
    """Answers only once the test lets it, so the box can be dismissed meanwhile."""

    def __init__(self) -> None:
        super().__init__()
        self.go = threading.Event()

    def revise(self, text: str, instruction: str):  # noqa: ANN201
        self.sent.append((text, instruction))
        assert self.go.wait(5), "the test never let the engine answer"
        return self.reply


class SlowTranscriber(FakeTranscriber):
    """Hears only once the test lets it, so the box can be dismissed meanwhile."""

    def __init__(self, text: str, error: Exception | None = None) -> None:
        super().__init__(text=text, error=error)
        self.started = threading.Event()
        self.go = threading.Event()

    def transcribe(self, audio):  # noqa: ANN001, ANN201
        self.started.set()
        assert self.go.wait(5), "the test never let the transcription finish"
        return super().transcribe(audio)


@pytest.fixture(autouse=True)
def _fresh_budgets():  # noqa: ANN202
    """Each test may spend the once-per-run cards; none inherits another's."""
    emplog.reset_first_error_flag()
    audiostore.reset_first_error_flag()
    yield
    emplog.reset_first_error_flag()
    audiostore.reset_first_error_flag()


@pytest.mark.parametrize(
    "heard",
    [
        FakeTranscriber(text="   "),
        FakeTranscriber(error=RuntimeError("the model fell over")),
        FakeTranscriber(text="make it shorter"),
    ],
    ids=["silence", "transcription-failed", "an-instruction"],
)
def test_dismissed_while_the_instruction_is_heard_nothing_is_sent_said_or_written(
    tmp_path: Path, heard: FakeTranscriber
) -> None:
    """Breaks if the walk-away check comes after the checks for an empty or
    unheard instruction (a card would follow the user who left), or after the
    send (the engine would be asked)."""
    transcriber = SlowTranscriber(text=heard.text, error=heard.error)
    parts = Parts(transcriber=transcriber)

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        # The second tap is answered only once the whole revision has run, so
        # it runs beside the test, which dismisses the box meanwhile.
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await asyncio.to_thread(transcriber.started.wait, 5)
        parts.drawing.press_dismiss()
        transcriber.go.set()
        await ending
        await _settle()

    asyncio.run(go())

    assert parts.engine.sent == []
    assert parts.notifier.said == []
    assert _lines(tmp_path) == []
    assert _kept(tmp_path) == []
    assert len(parts.drawing.shown) == 1


def test_dismissed_while_the_engine_answers_the_line_is_written_and_never_shown(
    tmp_path: Path,
) -> None:
    """Breaks if a revised text the user dismissed before it came is brought back
    up, goes unwritten, or is judged anything but ``never_shown`` (spec story 79)."""
    engine = SlowEngine()
    parts = Parts(engine=engine)

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        # As above: the second tap returns only when the revision has ended.
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: engine.sent)
        parts.drawing.press_dismiss()
        engine.go.set()
        await ending
        await _settle()

    asyncio.run(go())

    assert len(parts.drawing.shown) == 1, "the dismissed answer is never shown"
    (line,) = _revision_lines(tmp_path)
    assert line["outcome"] == "revised"
    assert _verdicts(tmp_path) == [(line["timestamp"], "never_shown")]
    assert parts.notifier.said == []
    assert parts.delivery.copied == []


def test_dismissed_after_the_answer_and_before_it_is_shown_it_is_never_shown(
    tmp_path: Path,
) -> None:
    """Breaks if the revision stops watching for a Dismiss before its last wait:
    a Dismiss in the moment between the answer and the box would be ignored, and
    the text the user just put away would come back up."""
    parts = Parts()
    remember = parts.marker.remember

    def remember_then_dismiss(stamp: str) -> None:
        # The last wait before the box: the user dismisses just then, from
        # another thread, as the drawing's own thread would.
        remember(stamp)
        parts.drawing.press_dismiss()

    parts.marker.remember = remember_then_dismiss  # type: ignore[method-assign]

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: _verdicts(tmp_path))
        await _settle()

    asyncio.run(go())

    assert len(parts.drawing.shown) == 1, "the dismissed answer is never shown"
    (line,) = _revision_lines(tmp_path)
    assert _verdicts(tmp_path) == [(line["timestamp"], "never_shown")]


def test_an_answer_of_no_usable_form_is_said_and_written_as_unusable(
    tmp_path: Path,
) -> None:
    """Breaks if a broken reply is shown as a text, goes unwritten, or is written
    under any outcome but ``unusable_answer`` (spec § Every message, fixed)."""
    parts = Parts(engine=FakeEngine(reply=Broken(BROKEN_MISSING_KIND)))

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: _messages(parts))
        await _settle()

    asyncio.run(go())

    assert _messages(parts) == [
        "The engine's answer could not be used. Press Enter to try again."
    ]
    assert parts.notifier.said == []
    assert [shown[0] for shown in parts.drawing.shown] == [PICKED_UP, PICKED_UP]
    (line,) = _revision_lines(tmp_path)
    assert line["outcome"] == "unusable_answer"
    assert line["failure"] == BROKEN_MISSING_KIND
    assert line["revised_text"] is None
    assert _verdicts(tmp_path) == []


def test_a_box_that_cannot_come_up_is_said_and_nothing_is_recorded(
    tmp_path: Path,
) -> None:
    """Breaks if a revision whose box never appeared goes on to record, or ends
    in silence."""
    parts = Parts()
    parts.drawing.appears = False

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await _settle()

    asyncio.run(go())

    assert parts.notifier.said == [revision.BOX_NOT_SHOWN]
    assert parts.recorder.starts == 0
    assert parts.engine.sent == []
    assert _lines(tmp_path) == []
    assert not parts.listener.gestures[REVISE].active


def test_a_dictation_box_standing_at_the_press_gives_its_text_and_is_judged_once_replaced(
    tmp_path: Path,
) -> None:
    """Breaks if the key reads the desktop while a dictation's box is up, if the
    dictation is judged at the press, or if the revised text taking its place
    leaves it without its one ``unjudged`` (GitHub issue #636)."""
    parts = Parts()
    stamp = emplog.write_entry(
        mode="cleaned", outcome="ok", raw_text="Earlier text.", whisper_model="m"
    )

    async def go() -> None:
        await parts.box.present(_dictation("Earlier text."))
        await parts.box.recorded(stamp)
        await parts.tap(REVISE, 1.0)
        await _settle()
        assert _verdicts(tmp_path) == []
        await parts.tap(REVISE, 3.0)
        await _until(lambda: _verdicts(tmp_path))
        await _settle()

    asyncio.run(go())

    assert parts.drawing.shown[1][0] == "Earlier text."
    assert parts.reads == 0
    assert _verdicts(tmp_path) == [(stamp, "unjudged")]


def _unwritable(tmp_path: Path) -> Path:
    """A path whose parent is a regular file, so nothing can be made under it."""
    blocker = tmp_path / "a-file-where-a-folder-should-be"
    blocker.write_text("", encoding="utf-8")
    return blocker / "inside"


def test_a_line_that_cannot_be_written_is_said_as_a_dictations_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Breaks if the revision writes its line without the notifier, so a lost
    record is only logged where a dictation's raises a card."""
    monkeypatch.setattr(emplog, "log_path", lambda: _unwritable(tmp_path) / "e.jsonl")
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()

    asyncio.run(go())

    assert "Empirics log not written — the dictation was fine" in parts.notifier.said


def test_a_recording_that_cannot_be_kept_is_said_as_a_dictations_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Breaks if the revision keeps its recording without the notifier, so a lost
    recording is only logged where a dictation's raises a card."""
    monkeypatch.setattr(audiostore, "audio_dir", lambda: _unwritable(tmp_path))
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()

    asyncio.run(go())

    assert _revision_lines(tmp_path), "the line itself was written"
    assert "Dictation audio not kept — the dictation was fine" in parts.notifier.said


def test_the_box_is_handed_the_layout_every_time(tmp_path: Path) -> None:
    """Breaks if the presenter passes a layout only when there is one: a drawing
    that does not take the argument would then draw a dictation's box and refuse
    a revision's, and the refusal would read as a box that could not be shown."""

    class StrictBox(FakeBox):
        def show(self, text, note, buttons, *, mark, layout):  # noqa: ANN001, ANN201
            return super().show(text, note, buttons, mark=mark, layout=layout)

    drawing = StrictBox()
    presenter = box.BoxPresenter(
        delivery=Parts().delivery, notifier=Parts().notifier, box=drawing,
    )

    async def go() -> None:
        await presenter.present(_dictation("A dictation."))

    asyncio.run(go())

    assert drawing.layouts == [None]
