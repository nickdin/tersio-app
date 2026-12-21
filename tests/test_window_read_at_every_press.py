"""The focused window is read at every press, whatever the paste setting (GitHub issue #711).

Part two of #693.  With ``paste_into_focused_window`` off, a press of each
dictation key and of the revision key reads the focused window *before the box
takes the keyboard*, and the finished text reaches the box carrying it
(:meth:`tersio.box.BoxPresenter.window_carried`, which the Paste button's ticket
reads).  A reading that fails carries *unknown*; a revision of the box's own
text carries the window of the dictation it came from.  Automatic delivery with
pasting off is unchanged (``tests/goldens/711-pasting-off-delivery.json``).

The parts are those of the revision's own tests: the real :class:`Dictation`,
:class:`~tersio.revision.Revisions` and :class:`~tersio.box.BoxPresenter` over a
drawing that draws nothing, and a desk whose focus reading is the thing under
test.
"""

from __future__ import annotations

import asyncio
import dataclasses
import inspect
import json
import os
from pathlib import Path

import pytest

import test_tray_in_the_daemon as harness
from cleanupsources import always
from desktops import PARTS, fake_detect
from lostrelease import FakeLostReleaseWatch
from test_box import FakeBox, _dictation
from test_cap_ends_dictation import _settle, _until
from test_revision_key import (
    CLEANED,
    PICKED_UP,
    REVISE,
    FakeEngine,
    Parts,
)
from test_unguarded_paste_warning import _start
from tersio import daemon, emplog, revision
from tersio.box import BoxPresenter
from tersio.desktop import Window
from tersio.present import PastingPresenter
from tersio.shortcuts import (
    SHORTCUT_ID_RAW,
    SHORTCUT_ID_TRANSLATE,
    Gesture,
)

RAW = SHORTCUT_ID_RAW
TRANSLATE = SHORTCUT_ID_TRANSLATE
KATE = Window("uuid-a", "org.example.editor", "notes.md — Editor")
MAIL = Window("uuid-b", "example-mail", "Inbox")
HEARD = "See you on Tuesday at ten."
GOLDEN = Path(__file__).parent / "goldens" / "711-pasting-off-delivery.json"


class Desk:
    """The focus reading: a window the test sets, or nothing when it fails.

    Every reading notes how many boxes had been drawn and whether the
    microphone was open, which is how "before the box takes the keyboard" is
    checked rather than claimed.
    """

    def __init__(self) -> None:
        self.window: "Window | None" = KATE
        self.parts: "Parts"
        #: One entry per reading: (boxes drawn so far, recorder starts so far).
        self.readings: "list[tuple[int, int]]" = []
        self.starts = 0

    async def start(self) -> bool:
        self.starts += 1
        return True

    async def close(self) -> None:
        return None

    async def current(self) -> "Window | None":
        self.readings.append(
            (len(self.parts.drawing.shown), self.parts.recorder.starts)
        )
        return self.window

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


def _wired(
    *, engine: "FakeEngine | None" = None, desk: "Desk | None" = None,
    transcriber=None,  # noqa: ANN001
) -> "tuple[Parts, Desk]":
    """Parts with pasting off, the daemon's own wiring of the window reading:
    the started reading goes to the dictation and the revision, and the
    dictation's presenter is the box.  *desk* is the reading's own fake, when a
    test needs one that behaves differently (#723, #727)."""
    parts = Parts(engine=engine, transcriber=transcriber)
    desk = desk if desk is not None else Desk()
    desk.parts = parts
    assert parts.cfg.paste_into_focused_window is False
    # The code before #711 has no ``window_reader`` and gave the dictation only
    # the guard, which is ``None`` with pasting off.  Leaving out what the class
    # lacks lets ``tests/goldens/record_711_golden.sh`` record the golden there
    # (GitHub issue #729).
    reads = "window_reader" in inspect.signature(revision.Revisions).parameters
    parts.revisions = revision.Revisions(
        cfg=parts.cfg,
        transcriber=parts.transcriber,
        cleanup=parts.source,
        box=parts.box,
        notifier=parts.notifier,
        read_marked_text=parts.revisions._read,  # noqa: SLF001
        marker=parts.marker,
        **({"window_reader": desk} if reads else {}),
    )
    parts.dictation = daemon.Dictation(
        cfg=parts.cfg,
        recorder=parts.recorder,
        transcriber=parts.transcriber,
        cleanup=parts.source,
        presenter=parts.box,
        delivery=parts.delivery,
        notifier=parts.notifier,
        focus=desk if reads else None,
        marker=parts.marker,
        revisions=parts.revisions,
    )
    for key in (RAW, TRANSLATE):
        parts.listener.gestures[key] = Gesture()
    parts.dictation.attach(parts.listener)
    return parts, desk


@pytest.fixture(autouse=True)
def _fresh_budgets():  # noqa: ANN202
    emplog.reset_first_error_flag()
    yield
    emplog.reset_first_error_flag()


async def _dictate(parts: Parts, key: str, at: float = 1.0) -> None:
    await parts.tap(key, at)
    await parts.tap(key, at + 2)
    await _until(lambda: bool(parts.drawing.shown))
    await _settle()


# --- each dictation key ------------------------------------------------------


@pytest.mark.parametrize("key", [CLEANED, RAW, TRANSLATE])
def test_a_dictation_key_reads_the_window_at_the_press_and_before_the_box(
    key: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pasting off, each dictation key: the window read at the press reaches the box.

    With pasting off the reading starts at the press and is done before the box
    takes the keyboard; the microphone does not wait for it, so no order against
    the microphone is asserted (#727, covered by
    ``tests/test_fix_722_slow_reading.py``).

    Red if the window is read only when pasting is on (the box then carries
    ``None``: the first assertion fails), if it is read after the box was drawn
    (the reading's own record fails), or if the box carries a window other than
    the one the desk had at the press.
    """
    parts, desk = _wired()
    if key == TRANSLATE:
        monkeypatch.setattr(parts.cfg, "translation_target", "en", raising=False)

    async def go() -> None:
        await _dictate(parts, key)

    asyncio.run(go())

    assert parts.drawing.shown, "the dictation never reached the box"
    assert parts.box.window_carried() == KATE
    assert [boxes for boxes, _starts in desk.readings] == [0], (
        "the window is read once, at the press, before any box is drawn"
    )
    assert parts.delivery.pasted == [], "pasting is off: nothing is pasted"


def test_the_window_of_one_dictation_is_not_the_next_ones() -> None:
    """Each dictation carries its own press's window.

    Red if the box keeps the first dictation's window for the second (a stale
    carry): the desk moves to MAIL between the two presses, and the box must
    carry MAIL after the second.
    """
    parts, desk = _wired()

    async def go() -> None:
        await _dictate(parts, RAW)
        assert parts.box.window_carried() == KATE
        # The first box is put away: a press over a standing box reads nothing
        # (``tests/test_fix_722_box_standing.py``, GitHub issues #723, #725).
        parts.drawing.press_dismiss()
        await _settle()
        desk.window = MAIL
        await _dictate(parts, RAW, at=10.0)

    asyncio.run(go())

    assert parts.box.window_carried() == MAIL


def test_a_reading_that_fails_carries_unknown_and_delays_nothing() -> None:
    """A press whose window could not be read: ``None``, never a guess, and the
    dictation is delivered to the box all the same.

    Red if a failed reading carries the previous dictation's window or a
    placeholder (``window_carried() is None`` fails), or if the dictation is
    refused or never reaches the box.
    """
    parts, desk = _wired()

    async def go() -> None:
        await _dictate(parts, RAW)
        assert parts.box.window_carried() == KATE
        parts.drawing.press_dismiss()
        await _settle()
        desk.window = None
        await _dictate(parts, RAW, at=10.0)

    asyncio.run(go())

    assert len(parts.drawing.shown) == 2, "the second dictation reached the box"
    assert parts.box.window_carried() is None


# --- the revision key --------------------------------------------------------


def test_the_revision_key_reads_the_window_before_its_box_and_carries_it() -> None:
    """Pasting off: the revision of a marking reads the window at the press, before
    the box takes the keyboard, and its result box carries it.

    Red if the revision reads the window only when a paste road exists (the
    result box then carries ``None``), or reads it after its own box is drawn
    (the reading's record shows a box already shown).
    """
    parts, desk = _wired()

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await _settle()
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()

    asyncio.run(go())

    assert [text for text, *_ in parts.drawing.shown][0] == PICKED_UP
    assert parts.box.window_carried() == KATE
    assert desk.readings == [(0, 0)], "read once, before the revision's box was drawn"
    assert parts.delivery.pasted == []


def test_a_revision_with_an_unreadable_window_carries_unknown() -> None:
    """Red if the revision refuses, hangs or guesses when the reading fails."""
    parts, desk = _wired()
    desk.window = None

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await _settle()
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()

    asyncio.run(go())

    assert len(parts.drawing.shown) == 2, "the revised text reached the box"
    assert parts.box.window_carried() is None


def test_a_revision_of_the_boxs_own_text_carries_the_dictations_window() -> None:
    """The source is the box, so nothing is marked and nothing is read: the result
    carries the window of the dictation's own press.

    Red if the revision reads the desk again (the desk has moved to MAIL, so the
    result would carry MAIL, and the reading count would grow) or loses the
    window (``None``).
    """
    parts, desk = _wired()

    async def go() -> None:
        await _dictate(parts, RAW)
        assert parts.box.window_carried() == KATE
        reads = len(desk.readings)
        desk.window = MAIL
        await parts.tap(REVISE, 20.0)
        await _settle()
        await parts.tap(REVISE, 22.0)
        await _until(lambda: len(parts.drawing.shown) == 3)
        await _settle()
        assert len(desk.readings) == reads, "the box's own text reads no window"

    asyncio.run(go())

    assert parts.box.window_carried() == KATE


def test_the_box_brought_back_by_dismiss_keeps_its_window() -> None:
    """Dismissing a revision's box brings the dictation's box back, and it still
    belongs in the dictation's window.

    Red if the box comes back with ``None`` or with the revision's reading.
    """
    parts, desk = _wired()

    async def go() -> None:
        await _dictate(parts, RAW)
        desk.window = MAIL
        await parts.tap(REVISE, 20.0)
        await _settle()
        parts.drawing.shown[-1][2].dismiss()
        await _settle()

    asyncio.run(go())

    assert parts.box.window_carried() == KATE


# --- the guard and the box are still decided by the one setting --------------


@pytest.mark.parametrize("pasting", [False, True])
def test_the_two_halves_read_together_with_the_reading_started(
    pasting: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reading is started whichever way pasting is set; what compares windows
    (the guard, the pasting presenter) exists only with pasting on.

    Red if pasting off turns the guard on (it would refuse nothing but would
    read as a guard in the log), if pasting on leaves it off, or if the two
    halves disagree about the one setting.
    """
    from test_what_the_user_sees import FakeDelivery, FakeNotifier, _no_drawing

    _no_drawing(monkeypatch)
    cfg = daemon.Config._defaults()
    cfg.paste_into_focused_window = pasting
    desk = Desk()
    desk.parts = Parts()

    reader = asyncio.run(daemon._window_reader_for(desk))
    guard = daemon._focus_guard_for(cfg, reader)
    presenter = daemon._what_the_user_sees(
        cfg, delivery=FakeDelivery(), notifier=FakeNotifier(), focus=guard
    )

    assert reader is desk and desk.starts == 1
    assert (guard is not None) is pasting
    inner = getattr(presenter, "_inner", presenter)
    assert isinstance(inner, PastingPresenter) is pasting
    assert isinstance(inner, BoxPresenter) is (not pasting)


def test_a_reading_that_would_not_start_is_no_reader() -> None:
    """Red if a desktop whose reading will not start still hands out a reader
    (every press would then ask something that can only answer ``None``)."""

    class Dead(Desk):
        async def start(self) -> bool:
            return False

    desk = Dead()
    desk.parts = Parts()

    assert asyncio.run(daemon._window_reader_for(desk)) is None


def test_run_hands_the_started_reading_to_the_dictation_and_the_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Through a real ``run()`` with pasting off: the focus is started once and is
    what the dictation and the revision read the press's window from.

    Red if ``run`` hands them the guard (``None`` with pasting off): then no
    press reads a window on the box road.
    """
    _, _, guard = _start(monkeypatch, pasting=False, guard_on=True)

    assert guard.starts == 1
    dictation = _started_dictations[0]
    assert dictation._focus is guard  # noqa: SLF001
    assert dictation._revisions._window_reader is guard  # noqa: SLF001


_started_dictations: "list[daemon.Dictation]" = []


@pytest.fixture(autouse=True)
def _remember_the_dictation(monkeypatch: pytest.MonkeyPatch) -> None:
    _started_dictations.clear()
    original = daemon.Dictation.__init__

    def noting(self, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        original(self, *args, **kwargs)
        _started_dictations.append(self)

    monkeypatch.setattr(daemon.Dictation, "__init__", noting)


# --- through a real daemon.run() ---------------------------------------------


class _ListenerWithNoKeys(harness.SilentListener):
    """The hotkey listener of ``run()``: claims nothing, and no key is held."""

    def held(self, shortcut_id: str) -> bool:  # noqa: ARG002
        return False


def _through_run(monkeypatch: pytest.MonkeyPatch, drive):  # noqa: ANN001, ANN202
    """A real ``run()`` with pasting off, the box real over a drawing that draws
    nothing, and ``drive(dictation, drawing, box)`` pressing keys on it.

    Replaces ``daemon.overlay.wrap``, ``daemon.box.build`` and
    ``daemon.profile_window.build`` as the other ``run()`` tests do
    (``tests/test_box.py`` fails a test that replaces one and not the others).
    """
    drawing = FakeBox()
    built: list[BoxPresenter] = []
    readings: "list[tuple[int, int]]" = []
    started_holder: list = []

    class RealBox:
        @staticmethod
        def build(**kw):  # noqa: ANN003, ANN205
            made = BoxPresenter(
                delivery=kw["delivery"], notifier=kw["notifier"], box=drawing,
                marker=kw["marker"],
            )
            built.append(made)
            return made

    class RunDesk:
        async def start(self) -> bool:
            return True

        async def close(self) -> None:
            return None

        async def current(self) -> "Window | None":
            recorder_starts = sum(r.starts for r in started_holder[0].recorders)
            readings.append((len(drawing.shown), recorder_starts))
            # A window of its own for each reading, so a box carrying another
            # press's window shows.
            return Window(f"uuid-{len(readings)}", "example", f"window {len(readings)}")

        async def bring_forward(self, window):  # noqa: ANN001, ANN202
            from tersio.desktop import front

            return front.done() if window else front.nothing_to_do()

        async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
            from tersio.desktop import front

            return await front.wait_until_focused(self.current, window, timeout=timeout)

    real = harness._fake_the_whole_desktop

    def fake(monkeypatch, error=None, cleanup=None):  # noqa: ANN001, ANN202
        started = real(monkeypatch, error, always(FakeEngine()))
        started_holder.append(started)
        # Named here as the suite's guards read (they look for these shapes):
        # the cleanup source with an engine that revises, and the watch.
        monkeypatch.setattr(daemon, "CleanupSource", always(FakeEngine()))
        monkeypatch.setattr(daemon, "LostReleaseWatch", FakeLostReleaseWatch)
        monkeypatch.setattr(
            daemon.Config,
            "load",
            classmethod(
                lambda cls, *a: dataclasses.replace(  # noqa: ARG005
                    daemon.Config._defaults(),
                    paste_into_focused_window=False,
                )
            ),
        )
        monkeypatch.setattr(PARTS, "focus", lambda _bus: RunDesk())
        monkeypatch.setattr(PARTS, "listener", _ListenerWithNoKeys)
        monkeypatch.setattr(daemon, "box", RealBox)

        async def detecting(bus):  # noqa: ANN001, ANN202
            from tersio.desktop import Marked

            async def read() -> Marked:
                return Marked(PICKED_UP)

            return dataclasses.replace(await fake_detect(bus), read_marked_text=read)

        monkeypatch.setattr(daemon, "detect", detecting)
        return started

    monkeypatch.setattr(harness, "_fake_the_whole_desktop", fake)

    async def use(started) -> None:  # noqa: ANN001
        await drive(started.dictations[0], drawing, built[0])

    harness._run_until_the_icon_is_up(monkeypatch, use)
    return built[0], drawing, readings


def test_through_run_each_key_reads_the_window_before_the_box_and_carries_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pasting off, a real ``run()``: each dictation key and the revision key read
    the focused window at the press, before the microphone and the box, and the
    finished text reaches the box carrying it.

    Red if ``run`` starts no reading with pasting off, or hands the dictation or
    the revision the guard instead of the reading: the box then carries ``None``
    and no reading is taken.
    """
    carried: list = []

    async def press(dictation, drawing, key, boxes, *, put_away=True) -> None:  # noqa: ANN001
        if put_away and drawing.shown:
            # A press over a standing box reads nothing (GitHub issues #723, #725).
            drawing.press_dismiss()
            await _settle()
        before = len(drawing.shown)
        await dictation.on_gesture(key, Gesture.START)
        await dictation.on_gesture(key, Gesture.STOP_HOLD)
        await _until(lambda: len(drawing.shown) >= before + boxes)
        await _settle()

    async def drive(dictation, drawing, the_box) -> None:  # noqa: ANN001
        # The revision of a marking first: no box stands, so it reads the desktop.
        # It makes two boxes: its own at the press, then the revised text.
        await press(dictation, drawing, REVISE, 2)
        carried.append(the_box.window_carried())
        for key in (CLEANED, RAW, TRANSLATE):
            await press(dictation, drawing, key, 1)
            carried.append(the_box.window_carried())
        # A box stands now: the revision key revises its own text and reads nothing.
        await press(dictation, drawing, REVISE, 2, put_away=False)
        carried.append(the_box.window_carried())

    _, drawing, readings = _through_run(monkeypatch, drive)

    assert carried[:4] == [Window(f"uuid-{i}", "example", f"window {i}") for i in range(1, 5)]
    # A reading each for the revision and the three dictations, every one taken
    # before any box of its own and before its microphone opened.
    # (boxes drawn, microphones opened) at each reading: the revision's own two
    # boxes and one recording come before the first dictation's reading, and so
    # on; each reading sees only the earlier presses' boxes and recordings.
    assert [boxes for boxes, _starts in readings] == [0, 2, 3, 4]
    # The box's own text read nothing and inherited the dictation's window.
    assert len(readings) == 4
    assert carried[4] == carried[3]


# --- the golden --------------------------------------------------------------


def _delivery_as_it_was() -> dict:
    """What automatic delivery did with pasting off, for each key and the revision.

    The presenter's calls in order (the box's shows), every paste (none), the
    focus guard's answer and what ``_what_the_user_sees`` built.  The window
    fields this ticket adds are left out.
    """
    rows: dict = {}

    async def scenario(name: str, steps) -> None:  # noqa: ANN001
        parts, desk = _wired()
        await steps(parts, desk)
        rows[name] = {
            "shown": [
                {"text": text, "note": note, "mark": mark, "layout": layout is None}
                for (text, note, _b, mark), layout in zip(
                    parts.drawing.shown, parts.drawing.layouts
                )
            ],
            "pasted": parts.delivery.pasted,
            "copied": parts.delivery.copied,
        }

    async def dictation(key):  # noqa: ANN001, ANN202
        async def steps(parts, desk):  # noqa: ANN001, ANN202
            await _dictate(parts, key)
        return steps

    async def unreadable(parts, desk):  # noqa: ANN001, ANN202
        desk.window = None
        await _dictate(parts, RAW)

    async def translate(parts, desk):  # noqa: ANN001, ANN202
        parts.cfg.translation_target = "en"
        await _dictate(parts, TRANSLATE)

    async def marked(parts, desk):  # noqa: ANN001, ANN202
        await parts.tap(REVISE, 1.0)
        await _settle()
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()

    async def boxs_own(parts, desk):  # noqa: ANN001, ANN202
        await _dictate(parts, RAW)
        await parts.tap(REVISE, 30.0)
        await _settle()
        await parts.tap(REVISE, 32.0)
        await _until(lambda: len(parts.drawing.shown) == 3)
        await _settle()

    async def go() -> None:
        await scenario("dictate-cleaned", await dictation(CLEANED))
        await scenario("dictate-raw", await dictation(RAW))
        await scenario("dictate-translate", translate)
        await scenario("dictate-with-an-unreadable-window", unreadable)
        await scenario("revision-of-a-marking", marked)
        await scenario("revision-of-the-boxs-own-text", boxs_own)

    asyncio.run(go())
    cfg = daemon.Config._defaults()
    rows["guard"] = repr(_guard_answer(cfg))
    return rows


def _guard_answer(cfg):  # noqa: ANN001, ANN202
    """``_focus_guard_for`` with pasting off, on the base (async, started nothing)
    and now (sync, over a started reading): the answer is ``None`` either way."""
    import inspect

    desk = Desk()
    desk.parts = Parts()
    answer = daemon._focus_guard_for(cfg, desk)
    if inspect.isawaitable(answer):
        answer = asyncio.run(answer)
    return answer


def test_with_pasting_off_automatic_delivery_is_what_it_was() -> None:
    """The golden: recorded on the base ``af0f003``, before #711's change, by
    ``tests/goldens/record_711_golden.sh`` (cleaned, raw, translate, an unreadable
    window, and the revision of a marking and of the box's own text).

    Red if pasting off pastes anything, copies anything on its own, shows a box
    other than the one text per dictation, or the guard turns on: any of them
    differs from the file.  Set ``TERSIO_WRITE_GOLDEN_711`` to write it anew.
    """
    seen = _delivery_as_it_was()
    if os.environ.get("TERSIO_WRITE_GOLDEN_711"):
        GOLDEN.write_text(json.dumps(seen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assert seen == json.loads(GOLDEN.read_text(encoding="utf-8"))
