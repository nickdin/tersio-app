"""Wave 3's fixes to the text under a revision's box (GitHub issues #675-#682).

One rule settles them: the text under a revision's box is the user's.  It is
either on screen again as it was, or really gone and judged exactly once, and
what the user sees is never replaced or closed by something older.

The same main test point as ``tests/test_revision_of_the_box_text.py``.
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
    REVISE,
    REVISED_TEXT,
    SPOKEN,
    FakeEngine,
    FakeTranscriber,
    Parts,
)
from test_revision_of_the_box_text import (
    CORRECTED,
    HEARD,
    _back,
    _dictated,
    _judgments,
    _press_and_speak,
    _revisions,
    _shown,
    _write_dictation,
)
from test_revision_walking_away import SlowEngine, SlowTranscriber
from tersio import box
from tersio.revision_reply import Refusal

QUESTION = Refusal("question", None)
NEXT = "Another one."


# --- #675: the key again over a box text -----------------------------------------


@pytest.mark.parametrize("moment", ["typing", "transcribing", "on its way back"])
def test_675_the_key_again_over_a_box_text_keeps_that_text(
    tmp_path: Path, moment: str
) -> None:
    """Breaks if the second press reads the desktop and revises whatever is
    marked there: the box's text is then judged and dropped, and Escape no
    longer brings it back."""
    transcriber = SlowTranscriber(SPOKEN) if moment == "transcribing" else None
    parts = Parts(
        transcriber=transcriber,
        engine=FakeEngine(reply=QUESTION) if moment == "on its way back" else None,
    )

    async def go() -> str:
        stamp = await _dictated(parts)
        parts.drawing.typed = CORRECTED
        await parts.tap(REVISE, 1.0)
        await _settle()
        if moment == "on its way back":
            await parts.tap(REVISE, 2.0)
            await _settle()
        ending = None
        if moment == "typing":
            parts.drawing.shown[-1][2].typed(lambda: None)
            await _until(lambda: parts.recorder.stops == 1)
        elif moment == "transcribing":
            ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
            await _until(transcriber.started.is_set)
        else:
            parts.drawing.press_escape()
        parts.drawing.typed = None
        await parts.tap(REVISE, 5.0)
        await _settle()
        assert parts.reads == 0, "the desktop was read"
        assert _judgments(tmp_path) == []
        if transcriber is not None:
            transcriber.go.set()
        if ending is not None:
            await ending
        await _settle()
        shown = len(_shown(parts))
        parts.drawing.press_escape()
        await _settle()
        assert len(_shown(parts)) == shown + 1, "Escape did not bring a box back"
        assert _back(parts) == CORRECTED
        return stamp

    stamp = asyncio.run(go())

    assert _judgments(tmp_path) == []
    # Only the first round of the third moment was ever sent.
    assert [text for text, _ in parts.engine.sent] == (
        [CORRECTED] if moment == "on its way back" else []
    )
    assert stamp


# --- #676: Escape just as a newer box comes up -------------------------------------


def test_676_the_old_text_is_never_drawn_over_a_newer_box(tmp_path: Path) -> None:
    """Breaks if Escape's drawing of the old text goes up over a dictation's box
    that was numbered in between: the dictation's box is then closed when the
    old text turns out to be gone, and the dictation gets no judgment."""
    parts = Parts(engine=FakeEngine(reply=QUESTION))

    async def go() -> tuple[str, str]:
        first = await _dictated(parts)
        await _press_and_speak(parts, 1.0)
        hides = parts.drawing.hides
        parts.drawing.press_escape()
        second = _write_dictation(NEXT)
        # Before the loop has turned: the dictation's box is numbered now.
        assert (await parts.box.present(_dictation(NEXT))).boxed
        await _settle()
        assert _shown(parts)[-1] == NEXT, "the old text was drawn over the new box"
        await parts.box.recorded(second)
        assert parts.drawing.hides == hides, "the new dictation's box was closed"
        parts.drawing.press_copy()
        await _until(lambda: len(_judgments(tmp_path)) == 2)
        return first, second

    first, second = asyncio.run(go())

    assert sorted(_judgments(tmp_path)) == sorted(
        [(first, "unjudged"), (second, "copied")]
    )


# --- #677: a text lost with the message ----------------------------------------------


def test_677_a_text_whose_message_and_return_both_fail_reaches_the_clipboard(
    tmp_path: Path,
) -> None:
    """Breaks if the box's own text, with the user's corrections, is neither on
    screen nor on the clipboard when "No instruction heard" cannot be drawn and
    the box cannot be drawn back: it is then lost with no word said."""
    parts = Parts(transcriber=FakeTranscriber(text="   "))

    async def go() -> str:
        stamp = await _dictated(parts)
        parts.drawing.typed = CORRECTED
        await parts.tap(REVISE, 1.0)
        await _settle()
        parts.drawing.appears = False
        await parts.tap(REVISE, 3.0)
        await _until(lambda: parts.delivery.copied)
        await _settle()
        return stamp

    stamp = asyncio.run(go())

    assert parts.delivery.copied == [CORRECTED]
    assert box.BOX_FAILED in parts.notifier.said
    assert _judgments(tmp_path) == [(stamp, "unjudged")]


# --- #678: judged twice, or judged while still in the box ----------------------------


def test_678_a_copy_then_an_abandoned_revision_does_not_judge_the_text_twice(
    tmp_path: Path,
) -> None:
    """Breaks if a text that already has its ``copied`` judgment is filed
    ``unjudged`` too, because the abandoned revision's late ``never_shown``
    took the marker's one slot of claims."""
    engine = SlowEngine()
    parts = Parts(engine=engine)
    release = threading.Event()
    copied = parts.delivery.copy

    async def held_copy(text: str) -> None:
        # The clipboard answers only when the test lets it.
        await asyncio.to_thread(release.wait, 5)
        await copied(text)

    parts.delivery.copy = held_copy

    async def go() -> str:
        stamp = await _dictated(parts)
        parts.drawing.press_copy()
        await _settle()
        await parts.tap(REVISE, 1.0)
        await _settle()
        sending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: engine.sent)
        parts.drawing.press_escape()
        await _settle()
        engine.go.set()
        await sending
        await _until(lambda: len(_judgments(tmp_path)) >= 1)
        await _settle()
        release.set()
        await _until(lambda: parts.delivery.copied)
        await _settle()
        parts.drawing.press_escape()
        await _settle()
        await asyncio.sleep(0.2)
        return stamp

    stamp = asyncio.run(go())

    assert [v for who, v in _judgments(tmp_path) if who == stamp].count("unjudged") <= 1
    assert len([1 for who, _ in _judgments(tmp_path) if who == stamp]) == 1


def test_678_a_text_is_not_judged_while_a_newer_draw_may_yet_give_it_back(
    tmp_path: Path,
) -> None:
    """Breaks if the drawing taking the revision's box down, while a message is
    being drawn that then fails, files the text unjudged although the failure
    draws the text back: a copy from it then writes no ``copied``."""
    parts = Parts(engine=FakeEngine(reply=QUESTION))
    drawn = parts.drawing.show

    def show(text, note, buttons, **kwargs):  # noqa: ANN001, ANN003, ANN202
        layout = kwargs.get("layout")
        if layout is not None and layout.message:
            # The message's draw is numbered; the drawing takes the revision's
            # box down on its own and then reports the message as not shown.
            parts.drawing.shown[-1][2].gone()
            drawn(text, note, buttons, **kwargs)
            return lambda _timeout: False
        return drawn(text, note, buttons, **kwargs)

    async def go() -> str:
        stamp = await _dictated(parts)
        parts.drawing.show = show
        await _press_and_speak(parts, 1.0)
        await _settle()
        assert _back(parts) == HEARD
        assert _judgments(tmp_path) == [], "judged while it is on screen"
        parts.drawing.press_copy()
        await _until(lambda: _judgments(tmp_path))
        await _settle()
        return stamp

    stamp = asyncio.run(go())

    assert _judgments(tmp_path) == [(stamp, "copied")]


# --- #680: a press between the draw and its confirmation -----------------------------


@pytest.mark.parametrize(
    ("press", "verdict"), [("press_escape", "unjudged"), ("press_copy", "copied")]
)
def test_680_a_press_just_as_the_text_comes_back_is_judged_for_that_text(
    tmp_path: Path, press: str, verdict: str
) -> None:
    """Breaks if a second Escape or Copy, pressed before the box's text is
    confirmed back, is held for the next dictation (which is then filed with this
    one's judgment) or if the box closed meanwhile is still believed to stand."""
    parts = Parts()
    drawn = parts.drawing.show
    confirmed = threading.Event()
    held_back = threading.Event()

    def show(text, note, buttons, **kwargs):  # noqa: ANN001, ANN003, ANN202
        confirm = drawn(text, note, buttons, **kwargs)
        layout = kwargs.get("layout")
        if held_back.is_set() and layout is not None and layout.field is None:
            def late(timeout):  # noqa: ANN001, ANN202
                assert confirmed.wait(5), "the test never confirmed the draw"
                return confirm(timeout)

            return late
        return confirm

    async def go() -> tuple[str, str]:
        first = await _dictated(parts)
        parts.drawing.show = show
        await parts.tap(REVISE, 1.0)
        await _settle()
        held_back.set()
        parts.drawing.press_escape()
        await _until(lambda: len(_shown(parts)) == 3)
        getattr(parts.drawing, press)()
        confirmed.set()
        await _until(lambda: _judgments(tmp_path))
        await _settle()
        assert not parts.box.box_text_up(), "a closed box is believed to stand"
        second = await _dictated(parts, NEXT)
        parts.drawing.press_copy(NEXT + " Edited.")
        await _until(lambda: len(_judgments(tmp_path)) == 2)
        return first, second

    first, second = asyncio.run(go())

    assert _judgments(tmp_path) == [(first, verdict), (second, "edited")]


# --- #679: proofs that a text brought back is the text that was shown ----------------


def test_679_a_revised_text_is_brought_back_with_its_text_note_and_whole_layout(
    tmp_path: Path,
) -> None:
    """Breaks if a revised text brought back by Escape has lost its underlines,
    its *Show changes* or its note: the layout is compared with what the user
    saw before the press, field by field, not built by the test."""
    parts = Parts()

    async def go() -> tuple:
        await _dictated(parts)
        await _press_and_speak(parts, 1.0)
        await _settle()
        before = parts.drawing.shown[-1], parts.drawing.layouts[-1]
        assert before[0][0] == REVISED_TEXT, "the revised text is not on screen"
        assert before[1].changes, "the revised text has no changes to show"
        await parts.tap(REVISE, 5.0)
        await _settle()
        shown = len(_shown(parts))
        parts.drawing.press_escape()
        await _settle()
        assert len(_shown(parts)) == shown + 1
        return before, (parts.drawing.shown[-1], parts.drawing.layouts[-1])

    shown_before, shown_after = asyncio.run(go())
    (text, note, _buttons, mark), layout = shown_before
    (after_text, after_note, _b, after_mark), after_layout = shown_after
    assert (after_text, after_note, after_mark) == (text, note, mark)
    assert dataclasses.replace(after_layout, escape_dismisses=layout.escape_dismisses) == layout
    assert after_layout.escape_dismisses


def test_679_a_dictation_with_a_caution_is_brought_back_with_it(
    tmp_path: Path,
) -> None:
    """Breaks if the caution line of a dictation (its numbers changed) is dropped
    when its box is drawn back after Escape."""
    parts = Parts()

    async def go() -> tuple:
        stamp = _write_dictation()
        await parts.box.present(_dictation(HEARD, numbers_changed=True))
        await parts.box.recorded(stamp)
        first = parts.drawing.shown[-1]
        assert first[3], "the dictation has no caution to bring back"
        await parts.tap(REVISE, 1.0)
        await _settle()
        parts.drawing.press_escape()
        await _settle()
        return first, parts.drawing.shown[-1]

    first, back = asyncio.run(go())

    assert back[3] == first[3]
    assert (back[0], back[1]) == (first[0], first[1])


# --- #682: the thumbs-down key after an abandoned revision ---------------------------


def test_682_thumbs_down_after_an_abandoned_revision_marks_the_dictation(
    tmp_path: Path,
) -> None:
    """Breaks if the late answer of a revision the user left is remembered as the
    thumbs-down key's target: the key then marks a revised text nobody saw."""
    engine = SlowEngine()
    parts = Parts(engine=engine)

    async def go() -> str:
        stamp = await _dictated(parts)
        # What the pipeline does for every dictation it logs.
        parts.marker.remember(stamp)
        await parts.tap(REVISE, 1.0)
        await _settle()
        sending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: engine.sent)
        parts.drawing.press_escape()
        await _settle()
        engine.go.set()
        await sending
        await _until(lambda: _judgments(tmp_path))
        await _settle()
        parts.drawing.press_escape()
        await _until(lambda: len(_judgments(tmp_path)) == 2)
        await _settle()
        await asyncio.to_thread(parts.marker.mark)
        return stamp

    stamp = asyncio.run(go())

    revision_line = _revisions(tmp_path)[0]["timestamp"]
    assert ("wrong" in [v for who, v in _judgments(tmp_path) if who == stamp])
    assert [v for who, v in _judgments(tmp_path) if who == revision_line] == [
        "never_shown"
    ]


# --- #681: a text let go of before its line is written -------------------------------


@pytest.mark.parametrize("road", ["a failed redraw", "the drawing's own take-down"])
def test_681_a_text_let_go_before_its_line_is_written_is_judged_when_it_is(
    tmp_path: Path, road: str
) -> None:
    """Breaks if the text under a revision's box, let go of before the dictation's
    line exists, is dropped with no judgment: the dictation then ends in none of
    the five."""
    parts = Parts()

    async def go() -> str:
        await parts.box.present(_dictation(HEARD))
        await parts.tap(REVISE, 1.0)
        await _settle()
        if road == "a failed redraw":
            parts.drawing.appears = False
            parts.drawing.press_escape()
            await _until(lambda: parts.delivery.copied)
        else:
            parts.drawing.shown[-1][2].gone()
        await _settle()
        assert _judgments(tmp_path) == []
        stamp = _write_dictation()
        await parts.box.recorded(stamp)
        await _until(lambda: _judgments(tmp_path))
        return stamp

    stamp = asyncio.run(go())

    assert _judgments(tmp_path) == [(stamp, "unjudged")]
