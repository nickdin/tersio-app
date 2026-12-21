"""With pasting on, the revised text replaces the marking (GitHub issue #637).

The main test point is the daemon receiving the revision key, through both
roads, spoken and typed, over the parts of ``test_revision_key``.  The paster
is the real :class:`tersio.present.PastingPresenter` over a pretend desktop
whose focus reading answers **the box** for as long as a revision's box is up,
as the real one does: the box holds the keyboard.
"""

from __future__ import annotations

import asyncio
import functools
import json
import time
from pathlib import Path

import pytest

import test_tray_in_the_daemon as harness
from test_cap_ends_dictation import _settle, _until
from test_revision_key import (
    CLEANED,
    PICKED_UP,
    REVISE,
    REVISED_TEXT,
    FakeEngine,
    Parts,
    _revision_lines,
    _verdicts,
)
from test_unguarded_paste_warning import _start
from tersio import daemon, revision
from tersio.cleanup import CleanerError
from tersio.desktop import DeliveryError, Window
from tersio.present import PASTE_FAILED, PASTED_UNCHECKED_NOTICE, PastingPresenter
from tersio.revision_reply import Refusal
from tersio.shortcuts import Gesture
from tersio.verdict import Marker

KATE = Window("uuid-a", "org.kde.kate", "notes.md — Kate")
MAIL = Window("uuid-b", "firefox", "Inbox")
THE_BOX = Window("uuid-box", "tersio", "the box")
TYPED = "make it more formal"
#: The box fades this long, after it is told to hide, before its window goes.
BOX_FADE_S = 0.12


class Desk:
    """The pretend desktop's focus: the box while a revision's box is up."""

    def __init__(self) -> None:
        self.window: "Window | None" = KATE
        self.parts: "Parts"
        #: One entry per reading: when it was taken and what it answered.
        self.readings: "list[tuple[float, Window | None]]" = []
        self.hidden_at: "float | None" = None

    def box_up(self) -> bool:
        return len(self.parts.drawing.shown) > self.parts.drawing.hides

    async def current(self) -> "Window | None":
        answer = THE_BOX if self.box_up() else self.window
        self.readings.append((time.monotonic(), answer))
        return answer

    async def start(self) -> bool:
        return True

    async def close(self) -> None:
        return None

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


class Keyboard:
    """The paster's delivery: what was pasted, and whether a box was in the way."""

    def __init__(self, desk: Desk, error: Exception | None = None) -> None:
        self.desk = desk
        self.error = error
        self.pasted: list[str] = []
        self.copied: list[str] = []
        self.box_was_up: list[bool] = []

    async def deliver(self, text: str) -> None:
        self.box_was_up.append(self.desk.box_up())
        if self.error is not None:
            raise self.error
        self.pasted.append(text)

    async def copy(self, text: str) -> None:
        self.copied.append(text)


class Pasting:
    """A daemon with pasting on, over a desk and a keyboard."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *,
        guard: bool = True,
        error: Exception | None = None,
        **kwargs: object,
    ) -> None:
        self.desk = Desk()
        self.keyboard = Keyboard(self.desk, error)
        paster = PastingPresenter(
            delivery=self.keyboard, focus=self.desk if guard else None
        )
        monkeypatch.setattr(
            revision, "Revisions", functools.partial(revision.Revisions, paste=paster)
        )
        self.parts = self.desk.parts = Parts(**kwargs)  # type: ignore[arg-type]
        hide = self.parts.drawing.hide

        def timed_hide() -> None:
            self.desk.hidden_at = time.monotonic()
            hide()

        self.parts.drawing.hide = timed_hide  # type: ignore[method-assign]

    async def revise(self, road: str, meanwhile=lambda: None) -> None:  # noqa: ANN001
        """Press, give the instruction by *road*, run *meanwhile* before it is sent."""
        parts = self.parts
        await parts.tap(REVISE, 1.0)
        if road == "spoken":
            meanwhile()
            await parts.tap(REVISE, 3.0)
        else:
            buttons = parts.drawing.shown[-1][2]
            buttons.typed(lambda: None)
            await _until(lambda: parts.recorder.stops == 1)
            meanwhile()
            buttons.entered(TYPED)
        await _until(lambda: bool(_revision_lines_now()))
        await _until(lambda: not parts.revisions._typed_sends)
        await _settle()


def _revision_lines_now() -> list[dict]:
    from tersio import emplog  # noqa: PLC0415

    return _revision_lines(Path(emplog.log_path()).parent)


ROADS = pytest.mark.parametrize("road", ["spoken", "typed"])


@ROADS
def test_the_same_window_gets_the_revised_text_pasted_once_the_box_is_gone(
    monkeypatch: pytest.MonkeyPatch, road: str
) -> None:
    """Breaks if the window is read after the box took the keyboard, if the
    second reading or the paste happens while the box is up or still fading, if
    the revised text also goes in a box or on the clipboard, or if the box's
    leaving is taken for the user walking away."""
    pasting = Pasting(monkeypatch)

    asyncio.run(pasting.revise(road))

    assert pasting.keyboard.pasted == [REVISED_TEXT]
    assert pasting.keyboard.box_was_up == [False]
    assert [answer for _, answer in pasting.desk.readings] == [KATE, KATE]
    assert pasting.desk.hidden_at is not None
    assert pasting.desk.readings[1][0] - pasting.desk.hidden_at >= BOX_FADE_S
    assert [shown[0] for shown in pasting.parts.drawing.shown] == [PICKED_UP]
    assert pasting.keyboard.copied == pasting.parts.delivery.copied == []
    assert pasting.parts.notifier.said == []
    assert [ln["outcome"] for ln in _revision_lines_now()] == [revision.REVISED]


@ROADS
def test_a_changed_window_keeps_the_text_in_the_box(
    monkeypatch: pytest.MonkeyPatch, road: str
) -> None:
    """Breaks if the text is pasted into the window moved to, put on the
    clipboard in place of the box, or the box is not brought back with it."""
    pasting = Pasting(monkeypatch)

    def move() -> None:
        pasting.desk.window = MAIL

    asyncio.run(pasting.revise(road, move))

    assert pasting.keyboard.pasted == []
    assert pasting.keyboard.copied == pasting.parts.delivery.copied == []
    assert pasting.parts.drawing.shown[-1][0] == REVISED_TEXT
    assert pasting.desk.box_up()
    assert _verdicts_now() == []


def _verdicts_now() -> list[tuple[str, str]]:
    from tersio import emplog  # noqa: PLC0415

    return _verdicts(Path(emplog.log_path()).parent)


@ROADS
@pytest.mark.parametrize("unknown", ["at-the-press", "at-the-paste", "no-guard"])
def test_an_unknown_window_pastes_and_says_it_was_not_checked(
    monkeypatch: pytest.MonkeyPatch, road: str, unknown: str
) -> None:
    """Breaks if a missing reading is taken for a changed window and the paste
    is withheld (never guard on a missing fact), or if it pastes unchecked
    without the dictation's note."""
    pasting = Pasting(monkeypatch, guard=unknown != "no-guard")
    if unknown == "at-the-press":
        pasting.desk.window = None

    def after_the_press() -> None:
        pasting.desk.window = None if unknown == "at-the-paste" else MAIL

    asyncio.run(pasting.revise(road, after_the_press))

    assert pasting.keyboard.pasted == [REVISED_TEXT]
    assert pasting.parts.notifier.said == [PASTED_UNCHECKED_NOTICE]
    assert len(pasting.parts.drawing.shown) == 1


@ROADS
@pytest.mark.parametrize(
    "answer",
    [
        {"reply": Refusal("question", None)},
        {"error": CleanerError("the engine timed out")},
    ],
    ids=["refusal", "failure"],
)
def test_a_refusal_or_a_failure_pastes_nothing_and_leaves_the_clipboard(
    monkeypatch: pytest.MonkeyPatch, road: str, answer: dict
) -> None:
    """Breaks if anything but a revised text is pasted, or reaches the clipboard."""
    pasting = Pasting(monkeypatch, engine=FakeEngine(**answer))

    asyncio.run(pasting.revise(road))

    assert pasting.keyboard.pasted == []
    assert pasting.keyboard.copied == pasting.parts.delivery.copied == []


@pytest.mark.parametrize("ending", ["the-other-key", "stranded"])
def test_an_instruction_ended_while_a_key_may_be_held_is_not_pasted(
    monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    """Breaks if the daemon does not tell the flow that a key may be down, so
    Ctrl+V is sent behind it."""
    pasting = Pasting(monkeypatch)
    parts = pasting.parts

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        if ending == "stranded":
            await parts.deliver(REVISE, Gesture.STOP_STRANDED)
        else:
            await parts.tap(CLEANED, 3.0)
        await _settle()

    asyncio.run(go())

    assert pasting.keyboard.pasted == []
    assert parts.drawing.shown[-1][0] == REVISED_TEXT
    assert pasting.desk.box_up()


def test_an_instruction_finished_from_the_tray_is_pasted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if every ending but the revision key's own is kept from pasting:
    a tray click holds no key."""
    pasting = Pasting(monkeypatch)
    parts = pasting.parts

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.dictation.finish_from_tray()
        await _settle()

    asyncio.run(go())

    assert pasting.keyboard.pasted == [REVISED_TEXT]


@pytest.mark.parametrize(
    ("saved", "said"), [(True, [PASTE_FAILED]), (False, [])], ids=["keystroke", "clipboard"]
)
def test_a_paste_that_fails_puts_the_text_in_the_box(
    monkeypatch: pytest.MonkeyPatch, saved: bool, said: list[str]
) -> None:
    """Breaks if a failed paste loses the text, or the user is told it is on a
    clipboard that refused it."""
    pasting = Pasting(
        monkeypatch, error=DeliveryError("no keyboard", text_saved=saved)
    )

    asyncio.run(pasting.revise("spoken"))

    assert pasting.parts.drawing.shown[-1][0] == REVISED_TEXT
    assert pasting.desk.box_up()
    assert pasting.parts.notifier.said == said


def test_the_thumbs_down_key_judges_a_pasted_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if a pasted revision is not what the mark key judges next, or is
    filed as never shown before it can."""
    pasting = Pasting(monkeypatch)

    async def go() -> None:
        await pasting.revise("spoken")
        assert _verdicts_now() == []
        pasting.parts.marker.mark()
        pasting.parts.marker.flush_never_shown()

    asyncio.run(go())

    [line] = _revision_lines_now()
    assert _verdicts_now() == [(line["timestamp"], "wrong")]


def _judgment_lines() -> list[dict]:
    from tersio import emplog  # noqa: PLC0415

    path = Path(emplog.log_path())
    lines = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]
    return [ln for ln in lines if ln.get("kind") == "verdict"]


@pytest.mark.parametrize(
    "filed_by", ["a-later-line", "the-shutdown", "arriving-after-the-shutdown"]
)
def test_a_pasted_revisions_never_shown_line_says_it_was_pasted(
    monkeypatch: pytest.MonkeyPatch, filed_by: str
) -> None:
    """Breaks if the revision does not say it was pasted, or the note loses that
    between the paste and whichever filing writes its line."""
    pasting = Pasting(monkeypatch)
    marker = pasting.parts.marker

    async def go() -> None:
        if filed_by == "arriving-after-the-shutdown":
            marker.settle_at_shutdown()
        await pasting.revise("spoken")
        if filed_by == "a-later-line":
            marker.remember("2099-01-01T00:00:00.000+00:00")
        elif filed_by == "the-shutdown":
            marker.settle_at_shutdown()

    asyncio.run(go())

    [line] = _judgment_lines()
    assert line["verdict"] == "never_shown"
    assert line["pasted"] is True


def test_a_note_put_back_after_a_refused_judgment_still_says_pasted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the fact is dropped when it is first read for a write: the
    history's *Wrong* fails to write, and the note that waits again is filed
    without it."""
    pasting = Pasting(monkeypatch)
    marker = pasting.parts.marker
    asyncio.run(pasting.revise("spoken"))
    stamp = marker.waiting_never_shown()
    put = marker._put
    refused: list[str] = []

    def refuse_once(*args: object, **kwargs: object) -> bool:
        if not refused:
            refused.append("once")
            monkeypatch.setattr(marker, "_path", Path("/dev/null/not-a-folder"))
            try:
                return put(*args, **kwargs)  # type: ignore[arg-type]
            finally:
                monkeypatch.setattr(marker, "_path", None)
        return put(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(marker, "_put", refuse_once)

    assert not marker.judge_wrong_filing_waiting_note(stamp).written
    assert marker.waiting_never_shown() == stamp
    marker.flush_never_shown()

    [line] = _judgment_lines()
    assert line["verdict"] == "never_shown"
    assert line["pasted"] is True


def test_a_thumbs_down_before_the_note_is_filed_says_nothing_about_pasting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if every line of a pasted revision carries the field, not only
    its never-shown one."""
    pasting = Pasting(monkeypatch)

    async def go() -> None:
        await pasting.revise("spoken")
        pasting.parts.marker.mark()

    asyncio.run(go())

    [line] = _judgment_lines()
    assert line["verdict"] == "wrong"
    assert "pasted" not in line


def test_a_pasted_dictations_never_shown_line_has_no_pasted_field() -> None:
    """Guard: breaks if every never-shown line, or every judgment line, gets
    the key."""
    marker = Marker()
    stamp = "2026-12-11T10:00:00.000+01:00"
    presenter = PastingPresenter(
        delivery=Keyboard(Desk()), focus=None, marker=marker
    )

    async def go() -> None:
        await presenter.recorded(stamp)

    asyncio.run(go())
    marker.flush_never_shown()

    [line] = _judgment_lines()
    assert line["verdict"] == "never_shown"
    assert "pasted" not in line


@pytest.mark.parametrize("ending", ["dismissed", "box-not-drawn"])
def test_an_unpasted_revisions_never_shown_line_has_no_pasted_field(
    ending: str,
) -> None:
    """Guard: breaks if a revision that was not pasted (dismissed, or its box not
    drawn and its text on the clipboard) is filed as pasted, or its line gets the
    key with ``false``."""
    parts = Parts()

    class Meanwhile(FakeEngine):
        def revise(self, text: str, instruction: str):  # noqa: ANN201
            if ending == "dismissed":
                parts.drawing.press_dismiss()
            else:
                parts.drawing.appears = False
            return super().revise(text, instruction)

    parts.engine = Meanwhile()  # what the source builds at the press

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _settle()
        parts.marker.flush_never_shown()

    asyncio.run(go())

    [line] = _judgment_lines()
    assert line["verdict"] == "never_shown"
    assert "pasted" not in line


def test_with_pasting_off_the_revised_text_goes_in_the_box_and_nowhere_else() -> None:
    """Guard: breaks if pasting off reads a window, pastes, or hides the box
    before the revised text is in it."""
    parts = Parts()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _settle()

    asyncio.run(go())

    assert parts.delivery.pasted == parts.delivery.copied == []
    assert parts.drawing.shown[-1][0] == REVISED_TEXT
    assert parts.drawing.hides == 0


@pytest.mark.parametrize("pasting", [True, False], ids=["on", "off"])
def test_run_hands_the_revision_the_dictations_guard_only_with_pasting_on(
    monkeypatch: pytest.MonkeyPatch, pasting: bool
) -> None:
    """Breaks if ``run`` builds the flow without a paster while pasting is on,
    with one while it is off, or behind some other reading than the guard's."""
    built: list[object] = []

    class Recorded(revision.Revisions):
        def __init__(self, **kwargs: object) -> None:
            built.append(kwargs.get("paste"))
            super().__init__(**kwargs)  # type: ignore[arg-type]

    async def current(_self: object) -> Window:
        return KATE

    monkeypatch.setattr(daemon.revision, "Revisions", Recorded)
    monkeypatch.setattr(harness.FakeFocusGuard, "current", current)
    fake_desktop = harness._fake_the_whole_desktop

    def with_the_real_paster(mp, error=None, cleanup=None):  # noqa: ANN001, ANN202
        started = fake_desktop(mp, error, cleanup)
        # The harness stubs the paster out; the revision's is what is under test.
        mp.setattr(daemon, "PastingPresenter", PastingPresenter)
        return started

    monkeypatch.setattr(harness, "_fake_the_whole_desktop", with_the_real_paster)

    _start(monkeypatch, pasting=pasting, guard_on=True)

    [paster] = built
    if not pasting:
        assert paster is None
        return
    assert asyncio.run(paster.window_now()) == KATE  # type: ignore[attr-defined]
