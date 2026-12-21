"""The revision key while the box holds a text (GitHub issue #636, spec #624).

The box's whole text is the text, as it stands with the user's corrections, and
the desktop is not read.  The text under the revision's box is judged only when
it is really gone; until then *Dismiss* and Escape bring its box back.

The same main test point as ``tests/test_revision_key.py``: the daemon
receiving the key, over the real box presenter, ``Marker`` and record.
"""

from __future__ import annotations

import asyncio
import dataclasses
import threading
from pathlib import Path

import pytest

from test_box import _dictation
from test_cap_ends_dictation import _settle, _until
from test_revision_key import (
    CLEANED,
    PICKED_UP,
    REVISE,
    REVISED_TEXT,
    SPOKEN,
    FakeEngine,
    FakeTranscriber,
    Parts,
    _lines,
    _messages,
)
from test_revision_pasted import KATE, Pasting
from test_revision_result_in_the_box import _layershell
from test_revision_walking_away import SlowEngine, SlowTranscriber
from tersio import audiostore, box, emplog, revision
from tersio.revision_reply import Refusal, Revised
from tersio.word_changes import compare

QUESTION = Refusal("question", None)
HEARD = "See you on Tuesday at ten."
CORRECTED = "See you on Tuesday at eleven."
TOO_LONG = (
    "The text is too long to revise: 4,001 characters, and the limit is "
    "4,000 (about a page)."
)


@pytest.fixture(autouse=True)
def _fresh_budgets():  # noqa: ANN202
    emplog.reset_first_error_flag()
    audiostore.reset_first_error_flag()
    yield
    emplog.reset_first_error_flag()
    audiostore.reset_first_error_flag()


def _write_dictation(text: str = HEARD) -> str:
    stamp = emplog.write_entry(
        mode="cleaned", outcome="ok", raw_text=text, whisper_model="m"
    )
    assert stamp is not None
    return stamp


async def _dictated(parts: Parts, text: str = HEARD) -> str:
    """A dictation's box, its line written and told."""
    stamp = _write_dictation(text)
    await parts.box.present(_dictation(text))
    await parts.box.recorded(stamp)
    return stamp


def _judgments(tmp_path: Path) -> list[tuple[str, str]]:
    return [(ln["dictation"], ln["verdict"]) for ln in _lines(tmp_path) if "verdict" in ln]


def _revisions(tmp_path: Path) -> list[dict]:
    return [ln for ln in _lines(tmp_path) if ln.get("kind") == "revision"]


def _shown(parts: Parts) -> list[str]:
    return [text for text, *_ in parts.drawing.shown]


def _back(parts: Parts) -> str:
    """The text of the box brought back: on screen, and not a revision's box,
    which shows the same text over an instruction field."""
    layout = parts.drawing.layouts[-1]
    assert layout is not None and layout.field is None, "still the revision's box"
    assert layout.message is None and layout.copy and layout.editable
    return _shown(parts)[-1]


async def _press_and_speak(parts: Parts, at: float) -> None:
    done = len(_shown(parts))
    await parts.tap(REVISE, at)
    await _settle()
    assert len(_shown(parts)) == done + 1, "the revision's box did not come up"
    await parts.tap(REVISE, at + 2)
    await _settle()


# --- the chain -----------------------------------------------------------------


def test_a_dictation_in_the_box_is_revised_and_then_the_revision_is(
    tmp_path: Path,
) -> None:
    """Breaks if the desktop is read, the dictation is judged at the press, the
    user's correction is lost, the first round is sent again, or a revision
    points anywhere but at the line of the text it revised."""
    engine = FakeEngine()
    parts = Parts(engine=engine)

    async def go() -> str:
        stamp = await _dictated(parts)
        parts.drawing.typed = CORRECTED
        await parts.tap(REVISE, 1.0)
        await _settle()
        assert _judgments(tmp_path) == []
        assert _shown(parts)[-1] == CORRECTED
        parts.drawing.typed = None
        await parts.tap(REVISE, 3.0)
        await _until(lambda: _judgments(tmp_path))
        await _settle()
        assert _judgments(tmp_path) == [(stamp, "unjudged")]
        parts.transcriber.text = "make it longer"
        engine.reply = Revised("Longer text.")
        await _press_and_speak(parts, 5.0)
        await _until(lambda: len(_judgments(tmp_path)) == 2)
        return stamp

    stamp = asyncio.run(go())

    first, second = _revisions(tmp_path)
    assert engine.sent == [(CORRECTED, SPOKEN), (REVISED_TEXT, "make it longer")]
    assert parts.reads == 0
    assert (first["source"], first["points_at"], first["text"]) == ("box", stamp, CORRECTED)
    assert (second["source"], second["points_at"]) == ("box", first["timestamp"])
    assert _judgments(tmp_path) == [
        (stamp, "unjudged"), (first["timestamp"], "unjudged")
    ]


def test_a_revision_begun_before_the_dictations_line_is_written_waits_for_it(
    tmp_path: Path,
) -> None:
    """Breaks if the revision's line is written with no pointer because the box's
    line did not exist at the press."""
    parts = Parts()

    async def go() -> str:
        await parts.box.present(_dictation(HEARD))
        await parts.tap(REVISE, 1.0)
        send = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: parts.engine.sent)
        await _settle()
        assert _revisions(tmp_path) == []
        stamp = _write_dictation()
        await parts.box.recorded(stamp)
        await send
        await _until(lambda: _judgments(tmp_path))
        return stamp

    stamp = asyncio.run(go())

    assert _revisions(tmp_path)[0]["points_at"] == stamp
    assert _judgments(tmp_path) == [(stamp, "unjudged")]


# --- Dismiss and Escape bring it back ------------------------------------------


def test_escape_after_a_refusal_brings_the_dictation_back_and_a_second_closes_it(
    tmp_path: Path,
) -> None:
    """Breaks if Escape on the message closes the box, if the dictation comes
    back without the user's correction, or is judged before it is really gone."""
    parts = Parts(engine=FakeEngine(reply=QUESTION))

    async def go() -> str:
        stamp = await _dictated(parts)
        parts.drawing.typed = CORRECTED
        await _press_and_speak(parts, 1.0)
        assert _messages(parts)
        hides = parts.drawing.hides
        parts.drawing.press_escape()
        await _settle()
        assert (_back(parts), parts.drawing.hides) == (CORRECTED, hides)
        assert parts.drawing.shown[-1][1] == parts.drawing.shown[0][1]
        assert _judgments(tmp_path) == []
        parts.drawing.press_escape()
        await _until(lambda: _judgments(tmp_path))
        await _settle()
        assert parts.drawing.hides == hides + 1
        return stamp

    stamp = asyncio.run(go())

    assert _judgments(tmp_path) == [(stamp, "unjudged")]


def test_the_key_on_a_message_listens_again_for_the_same_box_text(
    tmp_path: Path,
) -> None:
    """Breaks if a second try over a box text drops the text under it (so Escape
    closes the box), points elsewhere, or reads the desktop."""
    parts = Parts(engine=FakeEngine(reply=QUESTION))

    async def go() -> str:
        stamp = await _dictated(parts)
        await _press_and_speak(parts, 1.0)
        await _press_and_speak(parts, 5.0)
        parts.drawing.press_escape()
        await _settle()
        assert _back(parts) == HEARD
        return stamp

    stamp = asyncio.run(go())

    assert [ln["points_at"] for ln in _revisions(tmp_path)] == [stamp, stamp]
    assert (parts.reads, _judgments(tmp_path)) == (0, [])


@pytest.mark.parametrize(
    ("press", "typed", "verdict"),
    [
        ("press_copy", None, "copied"),
        ("press_copy", CORRECTED, "edited"),
        ("press_wrong", None, "wrong"),
    ],
)
def test_a_text_brought_back_is_judged_as_if_nothing_had_happened(
    tmp_path: Path, press: str, typed: "str | None", verdict: str
) -> None:
    """Breaks if the dictation was judged at the press (so the copy or the
    thumbs-down on the box brought back files nothing), or if a copy is compared
    with the corrected text and not with what the box first showed."""
    parts = Parts()

    async def go() -> str:
        stamp = await _dictated(parts)
        parts.drawing.typed = typed
        await parts.tap(REVISE, 1.0)
        await _settle()
        parts.drawing.press_dismiss()
        await _settle()
        if press == "press_copy":
            parts.drawing.press_copy(typed)
        else:
            parts.drawing.press_wrong()
        await _until(lambda: _judgments(tmp_path))
        await _settle()
        return stamp

    stamp = asyncio.run(go())

    assert _judgments(tmp_path) == [(stamp, verdict)]
    assert parts.engine.sent == []
    assert _revisions(tmp_path) == []


def test_the_thumbs_down_key_judges_the_text_brought_back(tmp_path: Path) -> None:
    """Breaks if the box brought back is not registered with the one Marker."""
    parts = Parts()

    async def go() -> str:
        stamp = await _dictated(parts)
        await parts.tap(REVISE, 1.0)
        await _settle()
        parts.drawing.press_escape()
        await _settle()
        assert parts.marker.mark().written
        return stamp

    stamp = asyncio.run(go())

    assert _judgments(tmp_path) == [(stamp, "wrong")]


@pytest.mark.parametrize("stage", ["listening", "typing", "hearing", "sending"])
def test_escape_at_every_stage_brings_the_text_back(tmp_path: Path, stage: str) -> None:
    """Breaks if Escape at that stage closes the box, sends or says anything
    after it, shows the late answer, or judges the dictation."""
    transcriber = SlowTranscriber(SPOKEN) if stage == "hearing" else FakeTranscriber()
    engine = SlowEngine() if stage == "sending" else FakeEngine()
    parts = Parts(engine=engine, transcriber=transcriber)

    async def go() -> None:
        await _dictated(parts)
        parts.drawing.typed = CORRECTED
        await parts.tap(REVISE, 1.0)
        await _settle()
        ending = None
        if stage == "typing":
            parts.drawing.shown[-1][2].typed(lambda: None)
            await _until(lambda: parts.recorder.stops == 1)
        elif stage == "hearing":
            ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
            await _until(transcriber.started.is_set)
        elif stage == "sending":
            ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
            await _until(lambda: engine.sent)
        parts.drawing.press_escape()
        await _settle()
        assert _back(parts) == CORRECTED
        assert parts.drawing.layouts[-1].escape_dismisses
        if stage == "hearing":
            transcriber.go.set()
        elif stage == "sending":
            engine.go.set()
        if ending is not None:
            await ending
        await _settle()
        assert _back(parts) == CORRECTED, "the late answer was shown"

    asyncio.run(go())

    assert parts.notifier.said == []
    if stage == "sending":
        line = _revisions(tmp_path)[0]
        assert _judgments(tmp_path) == [(line["timestamp"], "never_shown")]
    else:
        assert _judgments(tmp_path) == []
        assert engine.sent == []


# --- the box goes for good -----------------------------------------------------


def test_a_dictations_box_replacing_the_revisions_judges_the_text_once(
    tmp_path: Path,
) -> None:
    """Breaks if the text under a revision's box is left with no judgment when
    another box takes the revision's place, or is brought back over it."""
    parts = Parts(engine=FakeEngine(reply=QUESTION))

    async def go() -> str:
        stamp = await _dictated(parts)
        await _press_and_speak(parts, 1.0)
        await parts.box.present(_dictation("Another one."))
        await _until(lambda: _judgments(tmp_path))
        await _settle()
        return stamp

    stamp = asyncio.run(go())

    assert _judgments(tmp_path) == [(stamp, "unjudged")]
    assert _shown(parts)[-1] == "Another one."


@pytest.mark.parametrize("escaped", [False, True])
def test_with_pasting_on_the_boxs_text_is_never_pasted_and_a_dictation_puts_it_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, escaped: bool
) -> None:
    """Breaks if a revision of the box's text is pasted into a window, or if the
    text, under a message box or brought back by Escape, is not judged exactly
    once when it is put away for a dictation."""
    pasting = Pasting(monkeypatch, engine=FakeEngine())
    parts = pasting.parts
    pasting.desk.window = KATE

    async def go() -> str:
        stamp = await _dictated(parts)
        await _press_and_speak(parts, 1.0)
        await _until(lambda: _judgments(tmp_path))
        assert pasting.keyboard.pasted == []
        assert _shown(parts)[-1] == REVISED_TEXT
        parts.engine.reply = QUESTION
        await _press_and_speak(parts, 5.0)
        if escaped:
            parts.drawing.press_escape()
            await _settle()
        assert await parts.revisions.make_way_for_a_paste()
        await _until(lambda: len(_judgments(tmp_path)) == 2)
        await _settle()
        return stamp

    stamp = asyncio.run(go())

    first = _revisions(tmp_path)[0]["timestamp"]
    assert _judgments(tmp_path) == [(stamp, "unjudged"), (first, "unjudged")]


@pytest.mark.parametrize("stage", ["listening", "message"])
def test_a_shutdown_files_the_text_under_the_revisions_box_once(
    tmp_path: Path, stage: str
) -> None:
    """Breaks if a shutdown leaves the text under the revision's box with no
    judgment, whether the revision is on the card or only a message stands."""
    parts = Parts(engine=FakeEngine(reply=QUESTION))

    async def go() -> "tuple[str, str | None]":
        stamp = await _dictated(parts)
        if stage == "message":
            await _press_and_speak(parts, 1.0)
        else:
            await parts.tap(REVISE, 1.0)
            await _settle()
        said = parts.revisions.report_lost()
        parts.revisions.report_lost()
        return stamp, said

    stamp, said = asyncio.run(go())

    assert _judgments(tmp_path) == [(stamp, "unjudged")]
    assert said == (
        # #686: a revision of the box's own text says the box's text is gone.
        revision.LOST_AT_SHUTDOWN_BOX_TEXT if stage == "listening" else None
    )


@pytest.mark.parametrize("comes_back", [True, False])
def test_a_result_that_cannot_be_drawn_gives_the_text_back_or_judges_it_once(
    tmp_path: Path, comes_back: bool
) -> None:
    """Breaks if a revised text that will not draw takes the box's text with it,
    unjudged by nobody, or judges a text that is back on screen."""
    parts = Parts()
    drawn = parts.drawing.show

    def show(text, note, buttons, **kwargs):  # noqa: ANN001, ANN003, ANN202
        if text == REVISED_TEXT:
            parts.drawing.appears = False
        confirm = drawn(text, note, buttons, **kwargs)
        answer = confirm(0)
        if text == REVISED_TEXT and comes_back:
            parts.drawing.appears = True
        return lambda _timeout: answer

    async def go() -> str:
        stamp = await _dictated(parts)
        parts.drawing.show = show
        await _press_and_speak(parts, 1.0)
        await _settle()
        return stamp

    stamp = asyncio.run(go())

    assert parts.delivery.copied == [REVISED_TEXT]
    if comes_back:
        assert _back(parts) == HEARD
        assert _judgments(tmp_path)[:1] != [(stamp, "unjudged")]
        assert all(who != stamp for who, _ in _judgments(tmp_path))
    else:
        assert [v for who, v in _judgments(tmp_path) if who == stamp] == ["unjudged"]


def test_a_text_that_cannot_be_brought_back_goes_to_the_clipboard(
    tmp_path: Path,
) -> None:
    """Breaks if Escape loses the text when its box will not draw again."""
    parts = Parts()

    async def go() -> str:
        stamp = await _dictated(parts)
        await parts.tap(REVISE, 1.0)
        await _settle()
        parts.drawing.appears = False
        parts.drawing.press_escape()
        await _until(lambda: parts.delivery.copied)
        await _settle()
        return stamp

    stamp = asyncio.run(go())

    assert parts.delivery.copied == [HEARD]
    assert parts.notifier.said == [box.BOX_FAILED]
    assert _judgments(tmp_path) == [(stamp, "unjudged")]


def test_a_box_text_over_the_limit_is_said_in_the_box_which_stays(
    tmp_path: Path,
) -> None:
    """Breaks if a card says it, if the box is replaced, recorded over or judged,
    or if its presses stop working."""
    parts = Parts()

    async def go() -> str:
        stamp = await _dictated(parts)
        parts.drawing.typed = "x" * 4001
        await parts.tap(REVISE, 1.0)
        await _settle()
        assert _messages(parts) == [TOO_LONG]
        assert _shown(parts)[-1] == "x" * 4001
        assert parts.drawing.layouts[-1].copy and parts.drawing.layouts[-1].editable
        assert (parts.recorder.starts, parts.engine.sent, _judgments(tmp_path)) == (0, [], [])
        parts.drawing.press_copy("x" * 4001)
        await _until(lambda: _judgments(tmp_path))
        return stamp

    stamp = asyncio.run(go())

    assert parts.notifier.said == []
    assert _judgments(tmp_path) == [(stamp, "edited")]


def test_a_box_that_does_not_answer_is_said_and_nothing_is_guessed(
    tmp_path: Path,
) -> None:
    """Breaks if an unanswered read falls back to the text the box was shown with
    or to the marked text."""
    parts = Parts()
    parts.drawing.read_box_text = lambda: lambda _timeout: None

    async def go() -> None:
        await _dictated(parts)
        await parts.tap(REVISE, 1.0)
        await _settle()

    asyncio.run(go())

    assert parts.notifier.said == [
        "Tersio could not read the marked text. The box did not answer."
    ]
    assert (parts.reads, parts.recorder.starts, _shown(parts)) == (0, 0, [HEARD])


def test_a_dictation_still_under_way_refuses_the_press_with_a_box_up(
    tmp_path: Path,
) -> None:
    """Breaks if the box's text is taken while a newer dictation is on its way."""

    class SlowCleaner(FakeEngine):
        def __init__(self) -> None:
            super().__init__()
            self.go = threading.Event()

        def clean(self, text, profile, *, language, translate):  # noqa: ANN001, ANN201, ARG002
            assert self.go.wait(5)
            return "Newer."

    engine = SlowCleaner()
    parts = Parts(engine=engine)
    parts.dictation._presenter = parts.box

    async def go() -> None:
        await _dictated(parts)
        await parts.tap(CLEANED, 1.0)
        dictation = asyncio.ensure_future(parts.tap(CLEANED, 3.0))
        await _settle()
        await parts.tap(REVISE, 4.0)
        engine.go.set()
        await dictation

    asyncio.run(go())

    assert parts.notifier.said == [revision.notice(revision.DICTATION_UNDERWAY)]
    assert PICKED_UP not in _shown(parts)


# --- the real box ----------------------------------------------------------------


def test_the_real_box_reads_what_was_typed_and_takes_it_back_with_its_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if ``GtkBox`` answers with the text it was shown with, or if a
    result put back over a revision's box cannot be typed in or has lost its
    underlines and *Show changes*."""
    drawing = _layershell(monkeypatch).GtkBox()
    old, new = "see you on Tuesday at ten then", "see you on Friday at ten"
    layout = dataclasses.replace(
        box.REVISION_RESULT, changes=compare(old, new), instruction="make it Friday"
    )
    assert drawing.show(new, "a note", object(), layout=layout)(0.1) is True
    drawing._text.get_buffer().set_text("see you on Friday at nine")

    read = drawing.read_box_text()(0.1)

    assert read == "see you on Friday at nine"
    assert drawing.show(PICKED_UP, "n", object(), layout=box.REVISION_OPENING)(0.1)
    assert drawing.show(read, "a note", object(), layout=layout)(0.1) is True
    button = drawing._note.get_parent().children[1]
    assert drawing._text.buffer.tagged("tersio-changed") == ["Friday", "nine"]
    assert (button.text, button.visible, drawing._text.editable) == (
        "Show changes", True, True
    )
