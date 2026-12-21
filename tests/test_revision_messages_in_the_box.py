"""Refusals and failures told in the box, which stays up (GitHub issue #635).

The daemon, the revision's flow, the box presenter and the record are the real
ones, as in ``tests/test_revision_key.py``, whose parts these tests use.  Every
message is written out here as spec #624 § *Every message, fixed* has it.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from cleanupsources import FakeCleanupSource
from test_cap_ends_dictation import _settle, _until
from test_daemon import FakeRecorder
from test_revision_field_in_the_box import ToolkitEntry
from test_revision_key import (
    CLEANED,
    PICKED_UP,
    REVISE,
    REVISED_TEXT,
    SPOKEN,
    FakeEngine,
    FakeTranscriber,
    Listener,
    Parts,
    _kept,
    _lines,
    _messages,
    _revision_lines,
    _verdicts,
)
from test_revision_result_in_the_box import _layershell
from test_revision_walking_away import SlowEngine
from tersio import box
from tersio.audio import RecorderError
from tersio.cleanup import CleanerError, CredentialError
from tersio.desktop import Marked
from tersio.revision_reply import (
    BROKEN_MISSING_KIND,
    Broken,
    NothingToChange,
    Refusal,
    Revised,
)
from tersio.shortcuts import SHORTCUT_ID_RAW, SHORTCUT_ID_TRANSLATE, Gesture

MARK = "tersio-mark-wrong"
TYPED = "make it more formal"
UNREACHABLE = "The engine could not be reached. Press Enter to try again."
QUESTION = "That is a question. A revision changes the text; it does not answer."


class ScriptedEngine(FakeEngine):
    """Answers the sends in turn; an exception in the script is raised."""

    def __init__(self, *script: object) -> None:
        super().__init__()
        self.script = list(script)

    def revise(self, text: str, instruction: str):  # noqa: ANN201
        self.sent.append((text, instruction))
        answer = self.script.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class AllKeys(Listener):
    """One real gesture machine for each of the four held-or-tapped keys."""

    def __init__(self) -> None:
        super().__init__()
        self.gestures[SHORTCUT_ID_RAW] = Gesture()
        self.gestures[SHORTCUT_ID_TRANSLATE] = Gesture()


def _buttons(parts: Parts):  # noqa: ANN202
    return parts.drawing.shown[-1][2]


def _stands(parts: Parts, words: str, kept: str) -> None:
    """The box stays up with the picked-up text, *words* and *kept*, and
    *Dismiss* only; no card, nothing judged, nothing copied."""
    text = parts.drawing.shown[-1][0]
    layout = parts.drawing.layouts[-1]
    assert _messages(parts)[-1:] == [words]
    assert layout.message == words
    assert text == PICKED_UP
    assert layout.kept_line == kept
    assert (layout.editable, layout.copy, layout.wrong) == (False, False, False)
    assert parts.drawing.hides == 0
    assert parts.notifier.said == []
    assert _verdicts(parts.tmp_path) == []
    assert parts.delivery.copied == []


def _parts(tmp_path: Path, **kwargs: object) -> Parts:
    parts = Parts(**kwargs)  # type: ignore[arg-type]
    parts.tmp_path = tmp_path
    return parts


async def _speak(parts: Parts, at: float = 1.0) -> None:
    """Tap, speak, tap, and wait for the box to say something."""
    said = len(_messages(parts))
    await parts.tap(REVISE, at)
    await parts.tap(REVISE, at + 2.0)
    await _until(lambda: len(_messages(parts)) > said)
    await _settle()


# --- one test per message ----------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "words", "outcome"),
    [
        (
            Refusal("does_not_fit", None),
            "The instruction does not fit this text. Nothing was changed.",
            "does_not_fit",
        ),
        (
            Refusal("two_readings", None),
            "The instruction can be read two ways. Say it more exactly.",
            "two_readings",
        ),
        (
            Refusal("one_part", "shorter"),
            'One part could not be done: "shorter". Nothing was changed.',
            "one_part",
        ),
        (
            Refusal("one_part", None),
            "One part could not be done. Nothing was changed.",
            "one_part",
        ),
        (Refusal("question", None), QUESTION, "question"),
        (
            Refusal("new_text", None),
            "That asks for a new text. A revision only changes the text it is given.",
            "new_text",
        ),
        (
            Refusal("empty_result", None),
            "That would leave no text. Nothing was changed.",
            "empty_result",
        ),
        (
            NothingToChange(),
            "Nothing to change. The text is already as the instruction asks.",
            "nothing_to_change",
        ),
        (CleanerError("timed out"), UNREACHABLE, "engine_unreachable"),
        (
            Broken(BROKEN_MISSING_KIND),
            "The engine's answer could not be used. Press Enter to try again.",
            "unusable_answer",
        ),
    ],
    ids=[
        "does-not-fit", "two-readings", "one-part-quoted", "one-part-unquoted",
        "question", "new-text", "empty-result", "nothing-to-change",
        "unreachable", "unusable",
    ],
)
def test_after_sending_the_message_stands_in_the_box_and_a_line_names_the_case(
    tmp_path: Path, answer: object, words: str, outcome: str
) -> None:
    """Breaks if the message goes on a card, the box is taken down or loses the
    instruction, a stand-in text is shown, or the line is judged."""
    parts = _parts(tmp_path, engine=ScriptedEngine(answer))

    asyncio.run(_speak(parts))

    _stands(parts, words, SPOKEN)
    (line,) = _revision_lines(tmp_path)
    assert line["outcome"] == outcome
    assert line["revised_text"] is None
    assert REVISED_TEXT not in [shown[0] for shown in parts.drawing.shown]


@pytest.mark.parametrize(
    ("setup", "words", "kept"),
    [
        (
            {"transcriber": FakeTranscriber(text="   ")},
            "No instruction heard. Press the key and speak, or type.",
            "",
        ),
        (
            {"transcriber": FakeTranscriber(error=RuntimeError("the model fell over"))},
            "The instruction could not be heard. RuntimeError: the model fell over",
            "",
        ),
        (
            {"recorder": FakeRecorder(stop_error=RecorderError("device gone"))},
            "The instruction could not be heard. the recording could not be "
            "closed (device gone)",
            "",
        ),
        (
            {"transcriber": FakeTranscriber(text="a" * 1001)},
            "The instruction is too long: 1,001 characters, and the limit is "
            "1,000. Shorten it and send again.",
            "a" * 1001,
        ),
    ],
    ids=["silence", "transcription-failed", "recording-lost", "too-long"],
)
def test_a_stop_before_sending_stands_in_the_box_and_leaves_nothing(
    tmp_path: Path, setup: dict, words: str, kept: str
) -> None:
    """Breaks if the message goes on a card or the box is taken down, if
    anything is sent, written or recorded, or a too-long line is not kept."""
    recorder = setup.get("recorder")
    parts = _parts(tmp_path, transcriber=setup.get("transcriber"))
    if recorder is not None:
        parts.recorder = parts.dictation._recorder = recorder

    asyncio.run(_speak(parts))

    _stands(parts, words, kept)
    assert parts.engine.sent == []
    assert _lines(tmp_path) == []
    assert _kept(tmp_path) == []


def test_a_microphone_that_does_not_open_is_told_in_the_box(tmp_path: Path) -> None:
    """Breaks if the microphone's line is said on a card as well as, or instead
    of, in the box, or the box is taken down."""
    parts = _parts(tmp_path)
    parts.dictation._recorder = FakeRecorder(start_error=RecorderError("busy"))

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await _settle()

    asyncio.run(go())

    _stands(
        parts,
        "The instruction could not be heard. The microphone would not open",
        "",
    )
    assert _lines(tmp_path) == []
    assert not parts.listener.gestures[REVISE].active


def test_no_key_at_a_second_send_is_told_in_the_box(tmp_path: Path) -> None:
    """Breaks if the cleaner of the press is used for a retry, if the no-key
    words go on a card, or a line is written for a send that never left."""
    parts = _parts(tmp_path, engine=ScriptedEngine(CleanerError("down")))

    def no_key(_cfg):  # noqa: ANN001, ANN202
        raise CredentialError("nothing is stored for it")

    async def go() -> None:
        await _speak(parts)
        parts.revisions._cleanup = FakeCleanupSource(no_key)
        _buttons(parts).entered(SPOKEN)
        await _until(lambda: len(_messages(parts)) == 2)
        await _settle()

    asyncio.run(go())

    words = _messages(parts)[-1]
    assert words.startswith("Cleanup is off — nothing was delivered. Run '")
    assert "setup' and dictate again" in words
    _stands(parts, words, SPOKEN)
    assert len(parts.engine.sent) == 1
    assert len(_revision_lines(tmp_path)) == 1


def test_a_message_that_cannot_be_drawn_is_said_on_a_card(tmp_path: Path) -> None:
    """Breaks if a box that will not draw swallows the words, or leaves the
    listening box up with nothing coming."""
    engine = SlowEngine()
    engine.reply = Refusal("question", None)
    parts = _parts(tmp_path, engine=engine)

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        ending = asyncio.ensure_future(parts.tap(REVISE, 3.0))
        await _until(lambda: engine.sent)
        parts.drawing.appears = False
        engine.go.set()
        await ending
        await _settle()

    asyncio.run(go())

    assert parts.notifier.said == [QUESTION]
    assert parts.drawing.hides == 1


# --- trying again ------------------------------------------------------------


def test_enter_after_a_failure_sends_again_and_writes_a_second_line(
    tmp_path: Path,
) -> None:
    """Breaks if Enter does nothing after a message, if the edited line is not
    the one sent, if the second send writes no line of its own, or the desktop
    is read again."""
    parts = _parts(
        tmp_path, engine=ScriptedEngine(CleanerError("down"), Revised(REVISED_TEXT))
    )

    async def go() -> None:
        await _speak(parts)
        parts.marked = Marked("something else marked since")
        _buttons(parts).typed()
        await _settle()
        _buttons(parts).entered(TYPED)
        await _until(lambda: parts.drawing.shown[-1][0] == REVISED_TEXT)
        await _settle()

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, SPOKEN), (PICKED_UP, TYPED)]
    first, second = _revision_lines(tmp_path)
    assert (first["outcome"], second["outcome"]) == ("engine_unreachable", "revised")
    assert (second["instruction_by"], second["instruction_sent"]) == ("typed", TYPED)
    assert parts.reads == 1
    assert parts.source.asked == 2
    assert parts.notifier.said == []


def test_enter_on_the_untouched_line_sends_it_again(tmp_path: Path) -> None:
    """Breaks if Enter only works once the line has been changed, or the old
    message stays in the box while the engine is asked again."""
    parts = _parts(
        tmp_path,
        engine=ScriptedEngine(CleanerError("down"), CleanerError("down")),
    )

    async def go() -> None:
        await _speak(parts)
        _buttons(parts).entered(SPOKEN)
        await _until(lambda: len(_messages(parts)) == 2)
        await _settle()

    asyncio.run(go())

    assert [layout.message for layout in parts.drawing.layouts] == [
        None, UNREACHABLE, None, UNREACHABLE,
    ]
    assert len(_revision_lines(tmp_path)) == 2


def test_the_key_after_a_message_listens_again_for_the_same_text(
    tmp_path: Path,
) -> None:
    """Breaks if the key reads the desktop again, or the second spoken
    instruction is not sent with the first picked-up text."""
    parts = _parts(
        tmp_path, engine=ScriptedEngine(Refusal("question", None), Revised(REVISED_TEXT))
    )

    async def go() -> None:
        await _speak(parts)
        parts.marked = Marked("something else marked since")
        parts.transcriber.text = "make it longer"
        await parts.tap(REVISE, 5.0)
        listening = parts.drawing.layouts[-1]
        assert (listening.field, listening.message) == (
            "Listening. Or type the instruction", None,
        )
        await parts.tap(REVISE, 7.0)
        await _until(lambda: parts.drawing.shown[-1][0] == REVISED_TEXT)
        await _settle()

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, SPOKEN), (PICKED_UP, "make it longer")]
    assert parts.reads == 1
    assert len(_revision_lines(tmp_path)) == 2
    assert parts.recorder.starts == 2


def test_silence_on_a_second_try_keeps_the_instruction_in_the_field(
    tmp_path: Path,
) -> None:
    """Breaks if a failed new attempt empties the field the user could still
    have sent with Enter."""
    parts = _parts(tmp_path, engine=ScriptedEngine(Refusal("question", None)))

    async def go() -> None:
        await _speak(parts)
        parts.transcriber.text = "  "
        await _speak(parts, 5.0)

    asyncio.run(go())

    _stands(parts, "No instruction heard. Press the key and speak, or type.", SPOKEN)


@pytest.mark.parametrize("pasting", [False, True], ids=["box", "pasting"])
def test_a_dictation_key_works_while_an_untouched_message_stands(
    tmp_path: Path, pasting: bool
) -> None:
    """Breaks if a standing message counts as an instruction being typed, or if,
    with pasting on, the message's box stays up holding the keyboard the paste
    needs."""
    parts = _parts(tmp_path, engine=ScriptedEngine(Refusal("question", None)))
    parts.cfg.paste_into_focused_window = pasting

    async def go() -> None:
        await _speak(parts)
        await parts.tap(CLEANED, 5.0)

    asyncio.run(go())

    assert parts.dictation._recording_for == CLEANED
    assert parts.drawing.hides == (1 if pasting else 0)


def test_a_changed_line_is_an_instruction_being_typed(tmp_path: Path) -> None:
    """Breaks if a dictation key can still replace the box once the user has
    changed the line, or the revision key then reads the desktop again."""
    parts = _parts(tmp_path, engine=ScriptedEngine(Refusal("question", None)))

    async def go() -> None:
        await _speak(parts)
        _buttons(parts).typed()
        await _settle()
        await parts.tap(CLEANED, 5.0)
        assert parts.dictation._recording_for is None
        await parts.tap(REVISE, 7.0)

    asyncio.run(go())

    assert parts.dictation._recording_for == REVISE
    assert parts.reads == 1


# --- leaving -----------------------------------------------------------------


@pytest.mark.parametrize("press", ["press_escape", "press_dismiss"])
def test_dismiss_after_a_message_closes_and_judges_nothing(
    tmp_path: Path, press: str
) -> None:
    """Breaks if the message's box files a judgment, or the key still holds the
    old text after the user has put it away."""
    parts = _parts(tmp_path, engine=ScriptedEngine(Refusal("question", None)))

    async def go() -> None:
        await _speak(parts)
        getattr(parts.drawing, press)()
        await _settle()
        await parts.tap(REVISE, 5.0)

    asyncio.run(go())

    assert parts.drawing.hides == 1
    assert _verdicts(tmp_path) == []
    assert parts.reads == 2


@pytest.mark.parametrize("press", ["press_escape", "press_dismiss"])
def test_dismissed_during_a_second_wait_the_answer_is_never_shown(
    tmp_path: Path, press: str
) -> None:
    """Breaks if a wait started by Enter brings the late answer up, or leaves
    its line unjudged."""
    engine = SlowEngine()
    parts = _parts(tmp_path, engine=engine)

    async def go() -> None:
        engine.reply = Refusal("question", None)
        engine.go.set()
        await _speak(parts)
        engine.go.clear()
        engine.reply = Revised(REVISED_TEXT)
        _buttons(parts).entered(SPOKEN)
        await _until(lambda: len(engine.sent) == 2)
        getattr(parts.drawing, press)()
        engine.go.set()
        await _until(lambda: _verdicts(tmp_path))
        await _settle()

    asyncio.run(go())

    _first, second = _revision_lines(tmp_path)
    assert _verdicts(tmp_path) == [(second["timestamp"], "never_shown")]
    assert REVISED_TEXT not in [shown[0] for shown in parts.drawing.shown]
    assert parts.delivery.copied == []
    assert parts.drawing.hides == 1


def test_a_shutdown_while_only_a_message_stands_says_nothing(tmp_path: Path) -> None:
    """Breaks if a message in the box is called a lost revision."""
    parts = _parts(tmp_path, engine=ScriptedEngine(Refusal("question", None)))

    async def go() -> "str | None":
        await _speak(parts)
        return parts.dictation.report_lost_dictations()

    assert asyncio.run(go()) is None


# --- every key is dead while Revising shows ----------------------------------


async def _into_the_wait(parts: Parts, engine: SlowEngine, how: str) -> list:
    """Leave an instruction sent and unanswered; answers the tasks to await."""
    if how.startswith("second"):
        engine.reply = Refusal("question", None)
        engine.go.set()
        await _speak(parts)
        engine.go.clear()
        engine.reply = Revised(REVISED_TEXT)
    sends = len(engine.sent) + 1
    tasks = []
    if how == "first-spoken":
        await parts.tap(REVISE, 5.0)
        tasks.append(asyncio.ensure_future(parts.tap(REVISE, 7.0)))
    elif how == "first-typed":
        await parts.tap(REVISE, 5.0)
        _buttons(parts).typed()
        await _until(lambda: parts.recorder.stops == 1)
        _buttons(parts).entered(TYPED)
    elif how == "second-spoken":
        await parts.tap(REVISE, 5.0)
        tasks.append(asyncio.ensure_future(parts.tap(REVISE, 7.0)))
    else:
        _buttons(parts).entered(SPOKEN)
    await _until(lambda: len(engine.sent) == sends)
    return tasks


@pytest.mark.parametrize(
    "how", ["first-spoken", "first-typed", "second-spoken", "second-typed"]
)
@pytest.mark.parametrize(
    "key", [REVISE, CLEANED, SHORTCUT_ID_RAW, SHORTCUT_ID_TRANSLATE]
)
def test_a_key_pressed_during_the_wait_starts_nothing(
    tmp_path: Path, key: str, how: str
) -> None:
    """Breaks if a key records, reads, draws or says a card while *Revising*
    shows, or is left believing it holds a recording, so that its next press
    ends nothing and starts nothing."""
    engine = SlowEngine()
    parts = _parts(tmp_path, engine=engine)
    parts.listener = AllKeys()
    parts.dictation.attach(parts.listener)

    async def go() -> None:
        tasks = await _into_the_wait(parts, engine, how)
        before = (
            parts.recorder.starts, parts.reads, len(parts.drawing.shown),
            parts.drawing.hides,
        )
        await parts.tap(key, 20.0)
        await _settle()
        assert before == (
            parts.recorder.starts, parts.reads, len(parts.drawing.shown),
            parts.drawing.hides,
        )
        assert parts.notifier.said == []
        assert not parts.listener.gestures[key].active
        engine.go.set()
        for task in tasks:
            await task
        await _until(lambda: parts.drawing.shown[-1][0] == REVISED_TEXT)
        await _settle()
        await parts.tap(key, 30.0)
        assert parts.recorder.starts == before[0] + 1
        assert parts.dictation._recording_for == key

    asyncio.run(go())


@pytest.mark.parametrize("how", ["first-spoken", "second-typed"])
def test_thumbs_down_during_the_wait_does_nothing(tmp_path: Path, how: str) -> None:
    """Breaks if the mark key writes a judgment or says a card while *Revising*
    shows."""
    engine = SlowEngine()
    parts = _parts(tmp_path, engine=engine)

    async def go() -> None:
        tasks = await _into_the_wait(parts, engine, how)
        await parts.dictation.on_gesture(MARK, "press")
        await _settle()
        assert parts.notifier.said == []
        assert _verdicts(tmp_path) == []
        engine.go.set()
        for task in tasks:
            await task
        await _until(lambda: parts.drawing.shown[-1][0] == REVISED_TEXT)
        await _settle()
        await parts.dictation.on_gesture(MARK, "press")
        await _settle()

    asyncio.run(go())

    assert [verdict for _, verdict in _verdicts(tmp_path)] == ["wrong"]


def test_the_keys_work_again_once_the_wait_is_dismissed(tmp_path: Path) -> None:
    """Breaks if a slow engine keeps the keys dead after the box is gone."""
    engine = SlowEngine()
    parts = _parts(tmp_path, engine=engine)

    async def go() -> None:
        tasks = await _into_the_wait(parts, engine, "first-spoken")
        parts.drawing.press_dismiss()
        await parts.tap(CLEANED, 20.0)
        assert parts.dictation._recording_for == CLEANED
        engine.go.set()
        for task in tasks:
            await task

    asyncio.run(go())


# --- through the real box ----------------------------------------------------


def _real_box(monkeypatch):  # noqa: ANN001, ANN202
    """A ``GtkBox`` through its own constructor, over the stand-in toolkit."""
    module = _layershell(monkeypatch)
    module.Gtk.Entry = ToolkitEntry
    monkeypatch.setattr(module, "_animations_on", lambda: False)
    the_box = module.GtkBox()
    the_box._motion = SimpleNamespace(
        arriving=lambda animate: None,
        leave=lambda animate, finish: finish(),
        end_the_other_leaves=lambda: None,
    )
    return the_box


def test_the_real_box_shows_the_message_keeps_the_line_and_sends_it_again(
    tmp_path: Path, monkeypatch
) -> None:
    """Breaks if ``GtkBox`` draws no message or leaves it up on a result, loses
    the instruction, or its Enter does not send the kept line again."""
    parts = _parts(
        tmp_path, engine=ScriptedEngine(CleanerError("down"), Revised(REVISED_TEXT))
    )
    the_box = _real_box(monkeypatch)
    parts.box._box = the_box
    entry = the_box._field.entry

    def label():  # noqa: ANN202
        return the_box._revision_result._message

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: label() is not None and label().get_text())
        await _settle()
        assert (label().get_text(), label().visible) == (UNREACHABLE, True)
        assert entry.text == SPOKEN
        entry.enter()
        await _until(lambda: len(parts.engine.sent) == 2)
        await _until(lambda: len(_revision_lines(tmp_path)) == 2)
        await _settle()

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, SPOKEN), (PICKED_UP, SPOKEN)]
    assert (label().get_text(), label().visible) == ("", False)


def test_the_real_boxs_first_change_to_a_kept_line_is_typing(
    tmp_path: Path, monkeypatch
) -> None:
    """Breaks if editing the kept instruction is never reported, so a dictation
    key would still replace the box the user is typing in."""
    parts = _parts(tmp_path, engine=ScriptedEngine(Refusal("question", None)))
    the_box = _real_box(monkeypatch)
    parts.box._box = the_box
    entry = the_box._field.entry

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: entry.text == SPOKEN)
        await _settle()
        assert not parts.revisions.being_typed()
        entry.type("!")
        await _settle()

    asyncio.run(go())

    assert parts.revisions.being_typed()
    assert entry.text == SPOKEN + "!"
