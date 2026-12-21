"""The revision key, end to end (GitHub issue #629, spec #624).

The tracer bullet: a fifth shortcut, ``tersio-revise``, held or tapped like a
dictation key.  At the press Tersio checks, in order, the pause, the cleanup
key, the marked text and its length; then the box comes up at once with the
picked-up text, the instruction is recorded and heard as a dictation is, sent
to the engine's revision call, and the revised text comes back into the box,
where Copy and Dismiss judge it through the one ``Marker``.

The main test point is the daemon receiving the key (spec § Testing
Decisions): real gesture machines, a pretend marked-text read, the fake
recorder and transcriber, a fake engine, the real box presenter over the fake
drawing, and a real ``Marker`` and record in ``tmp_path``.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from cleanupsources import FakeCleanupSource
from test_box import FakeBox, FakeDelivery
from test_cap_ends_dictation import _settle, _until
from test_daemon import FakeNotifier, FakePresenter, FakeRecorder, _paused
from tersio import audiostore, box, daemon, pipeline, revision
from tersio.cleanup import CleanerError, CleanupUnavailable, CredentialError
from tersio.config import Config
from tersio.desktop import Marked, MiddleClickOff, NothingMarked, Unreadable
from tersio.revision_reply import NothingToChange, Refusal, Revised
from tersio.shortcuts import (
    SHORTCUT_ID,
    SHORTCUT_ID_REVISE,
    START_GENERATION,
    Gesture,
    default_shortcuts,
)
from tersio.transcribe import Transcription
from tersio.verdict import Marker

REVISE = SHORTCUT_ID_REVISE
CLEANED = SHORTCUT_ID
PICKED_UP = "The meeting is on Tuesday at ten, and everyone should bring the report."
SPOKEN = "make it shorter"
REVISED_TEXT = "Meeting Tuesday at ten; bring the report."


# --- the parts ---------------------------------------------------------------


class FakeTranscriber:
    """Hears every recording as *text*, routed as Swedish or English would be."""

    first_pass_model = "detecting-model"

    def __init__(self, text: str = SPOKEN, error: Exception | None = None) -> None:
        self.text = text
        self.error = error
        self.heard = 0

    def transcribe(self, audio):  # noqa: ANN001, ANN201
        self.heard += 1
        if self.error is not None:
            raise self.error
        return Transcription(
            text=self.text, language="en", confidence=0.97, detected=True,
            model="heard-by-model",
        )


class FakeEngine:
    """The engine's revision call: answers *reply*, or raises *error*."""

    def __init__(self, reply=None, error: Exception | None = None) -> None:  # noqa: ANN001
        self.reply = reply if reply is not None else Revised(REVISED_TEXT)
        self.error = error
        self.sent: list[tuple[str, str]] = []

    def revise(self, text: str, instruction: str):  # noqa: ANN201
        self.sent.append((text, instruction))
        if self.error is not None:
            raise self.error
        return self.reply


class Listener:
    """The listener's half that matters: one real gesture machine per key."""

    def __init__(self) -> None:
        self.gestures = {REVISE: Gesture(), CLEANED: Gesture()}

    def reset(self, shortcut_id: str, generation: "int | None" = None) -> None:
        self.gestures[shortcut_id].reset(generation)

    def held(self, shortcut_id: str) -> bool:
        gesture = self.gestures.get(shortcut_id)
        return gesture is not None and gesture.held


class Parts:
    """Everything one revision touches, built for one test."""

    def __init__(
        self,
        *,
        read=None,  # noqa: ANN001
        engine: FakeEngine | None = None,
        no_key: bool = False,
        transcriber: FakeTranscriber | None = None,
        paused: bool = False,
    ) -> None:
        self.marked = read if read is not None else Marked(PICKED_UP)
        self.reads = 0
        self.engine = engine if engine is not None else FakeEngine()
        self.cfg = Config._defaults()
        self.notifier = FakeNotifier()
        self.drawing = FakeBox()
        self.marker = Marker()
        self.delivery = FakeDelivery()
        self.box = box.BoxPresenter(
            delivery=self.delivery, notifier=self.notifier, box=self.drawing,
            marker=self.marker,
        )
        #: The daemon's own presenter, which raises the sign: a revision must
        #: never tell it anything (spec #624 § The box).
        self.sign = FakePresenter()
        self.recorder = FakeRecorder()
        self.transcriber = transcriber if transcriber is not None else FakeTranscriber()

        def build(_cfg):  # noqa: ANN001, ANN202
            if no_key:
                raise CredentialError("nothing is stored for it")
            return self.engine

        self.source = FakeCleanupSource(build)

        async def read_marked_text():  # noqa: ANN202
            self.reads += 1
            return self.marked

        self.revisions = revision.Revisions(
            cfg=self.cfg,
            transcriber=self.transcriber,
            cleanup=self.source,
            box=self.box,
            notifier=self.notifier,
            read_marked_text=read_marked_text,
            marker=self.marker,
        )
        self.dictation = daemon.Dictation(
            cfg=self.cfg,
            recorder=self.recorder,
            transcriber=self.transcriber,
            cleanup=self.source,
            presenter=self.sign,
            delivery=self.delivery,
            notifier=self.notifier,
            focus=None,
            marker=self.marker,
            pause=_paused() if paused else None,
            revisions=self.revisions,
        )
        self.listener = Listener()
        self.dictation.attach(self.listener)

    async def deliver(self, key: str, action: "str | None") -> None:
        if action is None:
            return
        token = START_GENERATION.set(self.listener.gestures[key].generation)
        try:
            await self.dictation.on_gesture(key, action)
        finally:
            START_GENERATION.reset(token)

    async def tap(self, key: str, at: float) -> None:
        gesture = self.listener.gestures[key]
        action = gesture.pressed(at)
        if action == Gesture.STOP_TOGGLE:
            # The key is let go while the ending is still being worked on, as
            # a real tap is: an engine answers long after the release.
            gesture.released(at + 0.05)
            await self.deliver(key, action)
            return
        await self.deliver(key, action)
        await self.deliver(key, gesture.released(at + 0.05))


def _lines(tmp_path: Path) -> list[dict]:
    path = tmp_path / "empirics.jsonl"
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]


def _messages(parts: Parts) -> list[str]:
    """What the box's one message place has shown, in order."""
    return [ly.message for ly in parts.drawing.layouts if ly is not None and ly.message]


def _kept(tmp_path: Path) -> list[str]:
    folder = tmp_path / "audio"
    return sorted(p.name for p in folder.rglob("*.wav")) if folder.exists() else []


# --- the set -----------------------------------------------------------------


def test_the_set_has_five_ids_and_the_revision_key_is_holdable() -> None:
    """Breaks if the fifth id is missing, renamed, or registered as a press-only key."""
    ids = [s.id for s in default_shortcuts()]

    assert ids == [
        "tersio-dictate",
        "tersio-dictate-raw",
        "tersio-mark-wrong",
        "tersio-translate",
        "tersio-revise",
    ]
    revise = default_shortcuts()[4]
    assert revise.holdable, "the revision key gets the tap-and-hold machine"
    assert revise.trigger == "CTRL+ALT+R"


def test_the_revision_key_is_not_paired_with_a_dictation_mode() -> None:
    """Breaks if the revision key is quietly paired with a mode (spec § The key)."""
    assert SHORTCUT_ID_REVISE not in daemon.MODE_BY_SHORTCUT
    assert sorted(daemon.MODE_BY_SHORTCUT.values()) == sorted(
        (pipeline.MODE_CLEANED, pipeline.MODE_RAW, pipeline.MODE_TRANSLATED)
    )


# --- refused at the press ----------------------------------------------------


def _refused_at_the_press(parts: Parts, tmp_path: Path) -> None:
    """No box, no recording, no sound of a recording, nothing in the record."""
    assert parts.drawing.shown == []
    assert parts.recorder.starts == 0
    assert parts.engine.sent == []
    assert _lines(tmp_path) == []
    assert parts.sign.states == []


@pytest.mark.parametrize(
    ("read", "words"),
    [
        (NothingMarked(), "Nothing is marked. Mark the text to revise, then press the key."),
        (
            MiddleClickOff("misc:middle_click_paste"),
            "Tersio cannot see marked text while middle-click paste is switched "
            "off. misc:middle_click_paste",
        ),
        (
            Unreadable("the helper did not answer within 2 s"),
            "Tersio could not read the marked text. the helper did not answer within 2 s",
        ),
        (
            Marked("x" * 4001),
            "The marked text is too long to revise: 4,001 characters, and the "
            "limit is 4,000 (about a page). Mark less and press again.",
        ),
    ],
    ids=["nothing-marked", "middle-click-off", "unreadable", "too-long"],
)
def test_a_read_that_gives_no_text_to_revise_is_a_card_and_nothing_else(
    tmp_path: Path, read, words: str  # noqa: ANN001
) -> None:
    """Breaks if any of the four is shown in a box, starts the microphone, or is written."""
    parts = Parts(read=read)

    asyncio.run(parts.tap(REVISE, 1.0))

    assert parts.notifier.said == [words]
    _refused_at_the_press(parts, tmp_path)


def test_exactly_four_thousand_characters_is_not_too_long(tmp_path: Path) -> None:
    """Breaks if the limit is applied as *at least* rather than *more than* 4,000."""
    parts = Parts(read=Marked("x" * 4000))

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await _settle()

    asyncio.run(go())

    assert parts.notifier.said == []
    assert parts.drawing.shown[0][0] == "x" * 4000


def test_no_cleanup_key_refuses_with_the_existing_message_and_reads_nothing(
    tmp_path: Path,
) -> None:
    """Breaks if the key is checked after the read, a missing key opens a box, or
    the card's words differ in any way from the cleaned key's no-key card, whose
    remedy names the running road's setup command."""
    parts = Parts(no_key=True)

    asyncio.run(parts.tap(REVISE, 1.0))

    existing = CleanupUnavailable.from_error(
        CredentialError("nothing is stored for it")
    ).dictation_notice
    assert parts.notifier.said == [existing]
    assert existing.startswith("Cleanup is off — nothing was delivered. Run '")
    assert "setup' and dictate again" in existing
    assert parts.reads == 0
    _refused_at_the_press(parts, tmp_path)


def test_no_cleanup_key_is_asked_again_at_the_next_press(tmp_path: Path) -> None:
    """Breaks if an absent key is remembered: each press asks the store afresh."""
    parts = Parts(no_key=True)

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)

    asyncio.run(go())

    assert parts.source.asked == 2


def _revision_lines(tmp_path: Path) -> list[dict]:
    return [ln for ln in _lines(tmp_path) if ln.get("kind") == "revision"]


def _verdicts(tmp_path: Path) -> list[tuple[str, str]]:
    return [
        (ln["dictation"], ln["verdict"])
        for ln in _lines(tmp_path)
        if ln.get("kind") == "verdict"
    ]


def test_mark_press_speak_and_the_revised_text_is_in_the_box_then_copied(
    tmp_path: Path,
) -> None:
    """The main test point (spec § Testing Decisions), end to end.

    Breaks if the box does not come up at the press with the picked-up text,
    read-only and *Dismiss* only; if the instruction is not heard and sent with
    the text; if the revised text does not replace it as an editable text with
    *Copy*; if the line is missing, of the wrong kind or lacks what the spec
    names; if the spoken instruction's recording is not kept; or if *Copy*
    files its judgment anywhere but on the revision's line.
    """
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        # At the press: the picked-up text, and nothing sent yet.
        assert len(parts.drawing.shown) == 1
        assert parts.engine.sent == []
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()
        # Pressed on the same event loop the box's buttons cross back to.
        parts.drawing.press_copy()
        await _until(lambda: parts.delivery.copied)
        await _settle()

    asyncio.run(go())

    opening_text, opening_note, _buttons, _mark = parts.drawing.shown[0]
    opening = parts.drawing.layouts[0]
    assert opening_text == PICKED_UP
    assert opening_note == "Marked text · 13 words"
    assert (opening.editable, opening.wrong, opening.copy) == (False, False, False)
    assert opening.field == "Listening. Or type the instruction"
    assert parts.recorder.starts == 1
    assert parts.engine.sent == [(PICKED_UP, SPOKEN)]

    result_text, _note, _buttons, _mark = parts.drawing.shown[1]
    result = parts.drawing.layouts[1]
    assert result_text == REVISED_TEXT
    assert (result.editable, result.wrong, result.copy) == (True, False, True)

    (line,) = _revision_lines(tmp_path)
    assert line["text"] == PICKED_UP
    assert line["instruction_heard"] == SPOKEN
    assert line["instruction_sent"] == SPOKEN
    assert line["instruction_by"] == "spoken"
    assert line["outcome"] == "revised"
    assert line["revised_text"] == REVISED_TEXT
    assert line["source"] == "marked"
    assert line["cleanup_model"] == parts.cfg.cleanup_model
    assert line["cleanup_provider"] == parts.cfg.cleanup_provider
    assert line["whisper_model"] == "heard-by-model"
    assert _kept(tmp_path) == [audiostore.file_name(line["timestamp"])]
    assert parts.delivery.copied == [REVISED_TEXT]
    assert _verdicts(tmp_path) == [(line["timestamp"], "copied")]


def test_a_revision_never_raises_the_sign(tmp_path: Path) -> None:
    """Breaks if any stage of a revision tells the daemon's presenter, which draws the sign."""
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()

    asyncio.run(go())

    assert parts.sign.states == []
    assert parts.sign.presented == []


def test_held_and_released_the_revision_key_sends_the_instruction(tmp_path: Path) -> None:
    """Breaks if the hold gesture is not the revision key's as it is a dictation key's."""
    parts = Parts()

    async def go() -> None:
        gesture = parts.listener.gestures[REVISE]
        await parts.deliver(REVISE, gesture.pressed(1.0))
        await parts.deliver(REVISE, gesture.released(2.0))
        await _until(lambda: len(parts.drawing.shown) == 2)

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, SPOKEN)]


@pytest.mark.parametrize("how", ["escape", "dismiss"])
def test_escape_or_dismiss_before_sending_sends_and_writes_nothing(
    tmp_path: Path, how: str
) -> None:
    """Breaks if an abandoned revision reaches the engine, the record or the disk,
    or leaves the recording running or the key believing it still holds one."""
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        if how == "escape":
            parts.drawing.press_escape()
        else:
            parts.drawing.press_dismiss()
        await _until(lambda: parts.recorder.stops == 1)
        await _settle()

    asyncio.run(go())

    assert parts.engine.sent == []
    assert parts.transcriber.heard == 0
    assert _lines(tmp_path) == []
    assert _kept(tmp_path) == []
    assert parts.drawing.hides == 1
    assert not parts.listener.gestures[REVISE].active
    assert parts.notifier.said == []


def test_a_dictation_key_finishes_the_instruction_and_starts_nothing(
    tmp_path: Path,
) -> None:
    """Breaks if a dictation key pressed while an instruction is heard starts a
    dictation, or fails to send the instruction (spec § The key and the gesture)."""
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.deliver(CLEANED, parts.listener.gestures[CLEANED].pressed(3.0))
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()

    asyncio.run(go())

    assert parts.engine.sent == [(PICKED_UP, SPOKEN)]
    assert parts.recorder.starts == 1
    assert parts.sign.states == []


def test_the_thumbs_down_key_judges_the_revised_text_in_the_box(tmp_path: Path) -> None:
    """Breaks if the mark key and the box disagree about which line is up: the
    revision's judgment goes through the one ``Marker``."""
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()
        await parts.dictation.on_gesture("tersio-mark-wrong", "press")
        await _settle()

    asyncio.run(go())

    (line,) = _revision_lines(tmp_path)
    assert _verdicts(tmp_path) == [(line["timestamp"], "wrong")]


@pytest.mark.parametrize(
    ("engine", "words", "outcome"),
    [
        (
            FakeEngine(reply=Refusal("question", None)),
            "That is a question. A revision changes the text; it does not answer.",
            "question",
        ),
        (
            FakeEngine(reply=NothingToChange()),
            "Nothing to change. The text is already as the instruction asks.",
            "nothing_to_change",
        ),
        (
            FakeEngine(error=CleanerError("timed out")),
            "The engine could not be reached. Press Enter to try again.",
            "engine_unreachable",
        ),
    ],
    ids=["refusal", "nothing-to-change", "unreachable"],
)
def test_an_answer_that_is_not_a_revised_text_is_said_written_and_never_judged(
    tmp_path: Path, engine: FakeEngine, words: str, outcome: str
) -> None:
    """Breaks if a refusal or failure after sending shows a stand-in text, goes
    unwritten, or is judged (spec § The record: a line naming the case, no judgment)."""
    parts = Parts(engine=engine)

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: _messages(parts))
        await _settle()

    asyncio.run(go())

    assert _messages(parts) == [words]
    assert parts.notifier.said == []
    assert [shown[0] for shown in parts.drawing.shown] == [PICKED_UP, PICKED_UP], (
        "never a stand-in text"
    )
    (line,) = _revision_lines(tmp_path)
    assert line["outcome"] == outcome
    assert line["revised_text"] is None
    assert _verdicts(tmp_path) == []
    assert parts.delivery.copied == []


def test_silence_sends_nothing_and_writes_nothing(tmp_path: Path) -> None:
    """Breaks if an empty instruction reaches the engine or the record."""
    parts = Parts(transcriber=FakeTranscriber(text="   "))

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: _messages(parts))
        await _settle()

    asyncio.run(go())

    assert _messages(parts) == ["No instruction heard. Press the key and speak, or type."]
    assert parts.notifier.said == []
    assert parts.engine.sent == []
    assert _lines(tmp_path) == []
    assert _kept(tmp_path) == []


def test_a_paused_tersio_does_nothing_at_the_revision_key(tmp_path: Path) -> None:
    """Breaks if the pause lets the revision key begin, card or box or read."""
    parts = Parts(paused=True)

    asyncio.run(parts.tap(REVISE, 1.0))

    assert parts.notifier.said == []
    assert parts.reads == 0
    assert parts.source.asked == 0
    _refused_at_the_press(parts, tmp_path)
