"""The box, driven without a screen.

GitHub issue #41 replaces pasting with a box the user copies from.  Everything
that decides *what the box says* and *what happens when the button is pressed*
lives in :mod:`tersio.box` and is driven here over a :class:`FakeBox` that
writes down what it was asked to draw.  The drawing itself is
``tersio/desktop/layershell.py``, behind the same import seam
:func:`tersio.overlay._import_sign` uses, and nothing in this file goes near
it — ``tests/test_overlay.py::test_nothing_in_the_test_suite_imports_the_drawing``
is what makes that a failure rather than a habit.

The three things worth checking are the three ways this can lose a dictation:
a box that cannot be drawn, a clipboard that refuses the text when the button
is pressed, and a box that closes on a copy that did not happen.
"""

from __future__ import annotations

import ast
import asyncio
import json
import logging
from concurrent.futures import Future
from pathlib import Path

import pytest

from tests.test_graphite_plate import drawing  # noqa: F401  (fixture, used by name)
from tersio import box
from tersio.desktop import DeliveryError
from tersio.present import FinishedDictation
from tersio.verdict import NOTHING_YET, Marker


class FakeBox:
    """Records what would have been drawn, and draws nothing.

    *show_error* makes the drawing fall over, which is how the ticket's
    "a box that fails to appear degrades to clipboard-only" criterion is
    checked rather than claimed.
    """

    def __init__(
        self,
        show_error: Exception | None = None,
        hide_error: Exception | None = None,
        appears: bool = True,
    ) -> None:
        self._show_error = show_error
        self._hide_error = hide_error
        #: What the confirmation answers.  ``False`` is the failure the real
        #: drawing actually produces: the show queues fine and the draw then
        #: fails on the GTK thread, or the GTK loop never runs the callback
        #: (GitHub issue #82).  Public and mutable, so a test can make one
        #: show fail after an earlier one succeeded.
        self.appears = appears
        #: One entry per :meth:`show`: the text, the line under it, the
        #: :class:`tersio.box.Buttons` this box's presses were given, and the
        #: caution about the text itself if there was one (GitHub issue #24).
        self.shown: list[tuple[str, str, box.Buttons, str | None]] = []
        #: The :class:`tersio.box.Layout` each show asked for, one per entry of
        #: :attr:`shown`; ``None`` where the caller passed none, which is every
        #: dictation's box (GitHub issue #629).
        self.layouts: list[box.Layout | None] = []
        self.hides = 0
        #: What the user has made of the text, or ``None`` for untouched.
        self.typed: str | None = None
        #: Every stage the instruction field was told, with its words
        #: (GitHub issue #633).
        self.progress: list[tuple[str | None, str]] = []

    def show(self, text: str, note: str, buttons, *, mark: str | None = None, layout=None):  # noqa: ANN001, ANN201
        self.shown.append((text, note, buttons, mark))
        self.layouts.append(layout)
        if self._show_error is not None:
            raise self._show_error
        return lambda _timeout: self.appears

    def show_progress(self, stage: str | None, words: str) -> None:
        self.progress.append((stage, words))

    def hide(self) -> None:
        self.hides += 1
        if self._hide_error is not None:
            raise self._hide_error

    def press_copy(self, text: str | None = None) -> None:
        """What the user's click does, from the drawing's own thread.

        *text* is what is in the edit field at the moment of the press (GitHub
        issue #42); the default is the text the box was shown with, which is
        the user who copied without editing.
        """
        shown_text, _note, buttons, _mark = self.shown[-1]
        buttons.copy(shown_text if text is None else text)

    def press_dismiss(self) -> None:
        """The second button, pressed the same way (GitHub issue #86)."""
        self.shown[-1][2].dismiss()

    def press_escape(self) -> None:
        """Escape in the box: the drawing hands it on as *Dismiss* only on a box
        whose layout says so, a revision's (GitHub issue #629); on a dictation's
        box it does nothing, as before."""
        layout = self.layouts[-1]
        if layout is not None and layout.escape_dismisses:
            self.shown[-1][2].dismiss()

    def read_box_text(self):  # noqa: ANN201
        """What is in the edit field: :attr:`typed` when a test put the user's
        typing there, else the text last shown (GitHub issue #636)."""
        shown = self.shown[-1][0] if self.typed is None else self.typed
        return lambda _timeout: shown

    def press_wrong(self) -> None:
        """Thumbs-down on the box (GitHub issue #42)."""
        self.shown[-1][2].wrong()

    def press_ctrl_c(self, selection: str | None = None) -> None:
        """``Ctrl+C`` in the box, which is two gestures wearing one shortcut.

        *selection* is what the user had selected, or ``None`` for nothing —
        the only thing the real drawing decides for itself, because the GTK
        buffer is the only thing that can see a selection
        (``tersio/desktop/layershell.py``).
        """
        shown_text, _note, buttons, _mark = self.shown[-1]
        if selection is None:
            buttons.copy(shown_text)
        else:
            buttons.take_part(selection)


class FakeDelivery:
    """The clipboard and the keystroke, kept apart so a paste can be spotted."""

    def __init__(self, copy_error: Exception | None = None) -> None:
        self._copy_error = copy_error
        self.pasted: list[str] = []
        self.copied: list[str] = []

    async def deliver(self, text: str) -> None:
        self.pasted.append(text)

    async def copy(self, text: str) -> None:
        if self._copy_error is not None:
            raise self._copy_error
        self.copied.append(text)


class FakeNotifier:
    """Collects every statement made to the user."""

    def __init__(self) -> None:
        self.said: list[str] = []
        self.stayed: list[str] = []

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.stayed.append(message)


def _dictation(
    text: str = "Det här är en mening.",
    mode: str = "cleaned",
    language: str | None = "sv",
    confidence: float | None = 0.97,
    numbers_changed: bool = False,
    substituted_from: str | None = None,
    microphone_lost_after_s: float | None = None,
    too_quiet: bool = False,
) -> FinishedDictation:
    return FinishedDictation(
        text=text,
        mode=mode,
        language=language,
        confidence=confidence,
        numbers_changed=numbers_changed,
        substituted_from=substituted_from,
        microphone_lost_after_s=microphone_lost_after_s,
        too_quiet=too_quiet,
    )


def _parts(**kwargs) -> tuple[box.BoxPresenter, FakeBox, FakeDelivery, FakeNotifier]:  # noqa: ANN003
    drawing = FakeBox(**kwargs)
    delivery = FakeDelivery()
    notifier = FakeNotifier()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=notifier, box=drawing
    )
    return presenter, drawing, delivery, notifier


# ---------------------------------------------------------------------------
# The line under the text: what was heard, and how sure
# ---------------------------------------------------------------------------

def test_a_known_language_is_named_in_words_with_its_confidence() -> None:
    """``sv`` means nothing to the person reading it at nine in the morning."""
    assert box.describe_language("sv", 0.97) == "Swedish · 97% sure"


def test_english_is_named_too() -> None:
    assert box.describe_language("en", 0.79) == "English · 79% sure"


def test_the_dangerous_case_shows_a_high_number_beside_the_wrong_language() -> None:
    """The whole reason the confidence is on screen (GitHub issue #41).

    *Stäng fönstret* came back as *Sting from Stutt* at 0.79 — higher than a
    harmless mislabel measured at 0.41.  A confident wrong guess is the
    dangerous kind, and without the number the user cannot tell the two apart.
    """
    assert box.describe_language("en", 0.79) == "English · 79% sure"
    assert box.describe_language("en", 0.41) == "English · 41% sure"


def test_a_language_nobody_wrote_a_name_for_shows_its_code() -> None:
    """Whisper reports dozens of languages and Tersio names two.

    The code is worse than a name and far better than nothing: it still says
    the dictation was not heard as the language the user spoke.
    """
    assert box.describe_language("de", 0.62) == "de · 62% sure"


def test_a_language_with_no_confidence_beside_it_claims_none() -> None:
    """A locked language reports no confidence, and inventing one would lie."""
    assert box.describe_language("sv", None) == "Swedish"


def test_no_language_at_all_says_so_rather_than_guessing() -> None:
    """``None`` is *the model said nothing*, never *English*."""
    assert box.describe_language(None, None) == box.UNKNOWN_LANGUAGE
    assert box.describe_language(None, 0.5) == box.UNKNOWN_LANGUAGE


def test_the_confidence_is_rounded_rather_than_truncated() -> None:
    """0.795 is closer to 80% than to 79%, and the user reads one number."""
    assert box.describe_language("en", 0.795) == "English · 80% sure"
    assert box.describe_language("en", 1.0) == "English · 100% sure"


# ---------------------------------------------------------------------------
# One dictation into the box
# ---------------------------------------------------------------------------

def test_a_finished_dictation_appears_in_the_box() -> None:
    """The ticket's first criterion, from the presenter's side."""
    presenter, drawing, delivery, _ = _parts()

    delivered = asyncio.run(presenter.present(_dictation()))

    assert [text for text, *_rest in drawing.shown] == ["Det här är en mening."]
    assert delivered.boxed is True
    assert delivered.reached is True
    assert delivered.failure is None


def test_nothing_is_pasted_and_nothing_is_copied_when_the_box_appears() -> None:
    """The point of the whole ticket: no text lands in a window on its own.

    The clipboard is not written either — the button is what writes it, and a
    box that copied on sight would overwrite whatever the user had put there
    to paste next.
    """
    presenter, _, delivery, _ = _parts()

    asyncio.run(presenter.present(_dictation()))

    assert delivery.pasted == []
    assert delivery.copied == []


def test_the_box_shows_the_language_and_the_confidence_under_the_text() -> None:
    """The ticket's second criterion."""
    presenter, drawing, _, _ = _parts()

    asyncio.run(presenter.present(_dictation(language="en", confidence=0.79)))

    assert drawing.shown[0][1] == "English · 79% sure"


def test_the_box_says_nothing_of_its_own_while_the_dictation_is_running() -> None:
    """The pipeline speaks once for the whole dictation, and this is not it.

    Dikta's presenter used to speak for itself, and that is how one dictation
    came to produce two cards (``tersio/present.py``).
    """
    presenter, _, _, notifier = _parts()

    asyncio.run(presenter.present(_dictation()))

    assert notifier.said == []
    assert notifier.stayed == []


def test_a_newer_dictation_replaces_the_box_on_screen() -> None:
    """One box at a time — ``GLOSSARY.md``'s *Box*, and *Unjudged* beside it."""
    presenter, drawing, _, _ = _parts()

    async def go() -> None:
        await presenter.present(_dictation("first"))
        await presenter.present(_dictation("second"))

    asyncio.run(go())

    assert [text for text, *_rest in drawing.shown] == ["first", "second"]


# ---------------------------------------------------------------------------
# The copy button
# ---------------------------------------------------------------------------

def test_copy_puts_the_text_on_the_clipboard_and_closes_the_box() -> None:
    """The ticket's third criterion, in one press.

    The press arrives from the drawing's own thread, which is why the callable
    the box is handed takes no arguments and returns nothing: everything it
    needs was decided when the box was shown.
    """
    presenter, drawing, delivery, _ = _parts()

    async def go() -> None:
        await presenter.present(_dictation())
        drawing.press_copy()
        # The press is scheduled back onto this loop rather than run on the
        # spot; one turn is what it takes to arrive.
        await _settle()

    asyncio.run(go())

    assert delivery.copied == ["Det här är en mening."]
    assert drawing.hides == 1
    assert delivery.pasted == [], "copying is not pasting"


def test_copy_hands_over_the_text_of_the_dictation_it_belongs_to() -> None:
    """A press on the newest box must not copy the one it replaced."""
    presenter, drawing, delivery, _ = _parts()

    async def go() -> None:
        await presenter.present(_dictation("first"))
        await presenter.present(_dictation("second"))
        drawing.press_copy()
        await _settle()

    asyncio.run(go())

    assert delivery.copied == ["second"]


def test_a_clipboard_that_refuses_leaves_the_box_open_and_says_so() -> None:
    """Closing on a copy that did not happen is how the dictation is lost.

    The box is the only place the text is at that moment.  Taking it down
    because a button was pressed, when the press achieved nothing, throws the
    sentence away — so the close waits for the clipboard to have taken it.
    """
    drawing = FakeBox()
    delivery = FakeDelivery(copy_error=DeliveryError("wl-copy is not installed"))
    notifier = FakeNotifier()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=notifier, box=drawing
    )

    async def go() -> None:
        await presenter.present(_dictation())
        drawing.press_copy()
        await _settle()

    asyncio.run(go())

    assert drawing.hides == 0, "the text is still only in the box"
    assert notifier.said == [box.COPY_FAILED]


def test_a_box_that_will_not_close_never_costs_the_copy(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The text is on the clipboard by then; the window is the lesser thing."""
    drawing = FakeBox(hide_error=RuntimeError("the surface is gone"))
    delivery = FakeDelivery()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=FakeNotifier(), box=drawing
    )

    async def go() -> None:
        await presenter.present(_dictation())
        drawing.press_copy()
        await _settle()

    with caplog.at_level(logging.ERROR):
        asyncio.run(go())

    assert delivery.copied == ["Det här är en mening."]
    assert "the surface is gone" in caplog.text


# ---------------------------------------------------------------------------
# A box that cannot be drawn
# ---------------------------------------------------------------------------

def test_no_box_at_all_degrades_to_the_clipboard_and_says_so() -> None:
    """The ticket's seventh criterion — the row #33 added to the table.

    ``build`` hands back a presenter with no drawing on a machine that cannot
    make one, exactly as :func:`tersio.overlay.wrap` hands back the presenter
    it was given.  Every dictation then reaches the user by clipboard, with
    the one line that says where its text went.
    """
    delivery = FakeDelivery()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=FakeNotifier(), box=None
    )

    delivered = asyncio.run(presenter.present(_dictation()))

    assert delivery.copied == ["Det här är en mening."]
    assert delivered.boxed is False
    assert delivered.pasted is False
    assert delivered.reached is True
    assert delivered.failure == box.BOX_FAILED


def test_a_box_that_falls_over_while_drawing_degrades_the_same_way(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A crash mid-draw is the same news to the user as no box at all."""
    drawing = FakeBox(show_error=RuntimeError("the compositor went away"))
    delivery = FakeDelivery()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=FakeNotifier(), box=drawing
    )

    with caplog.at_level(logging.ERROR):
        delivered = asyncio.run(presenter.present(_dictation()))

    assert delivery.copied == ["Det här är en mening."]
    assert delivered.failure == box.BOX_FAILED
    assert "the compositor went away" in caplog.text


def test_a_draw_that_fails_on_the_drawings_own_thread_degrades_the_same_way(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The failure the real drawing actually produces (GitHub issue #82).

    ``GtkBox.show`` queues and returns; the draw happens later, on the GTK
    thread.  So the raise the test above drives can never happen in
    production — what happens instead is that the confirmation answers False.
    Before the confirmation existed, this case was logged as a delivered
    dictation while the screen showed nothing.
    """
    drawing = FakeBox(appears=False)
    delivery = FakeDelivery()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=FakeNotifier(), box=drawing
    )

    with caplog.at_level(logging.ERROR):
        delivered = asyncio.run(presenter.present(_dictation()))

    assert delivery.copied == ["Det här är en mening."]
    assert delivered.boxed is False
    assert delivered.failure == box.BOX_FAILED
    assert "did not appear" in caplog.text


def test_a_box_that_may_yet_draw_late_is_taken_down_with_the_fallback() -> None:
    """A timed-out confirmation proves the box is not up *yet* — not never.

    A GTK thread that was merely slow puts the box up after the rollback,
    stamped with a number neither button will accept any more, and with no
    keyboard there is no Escape: the unclosable box GitHub issue #86 fixed,
    reopened one level down.  The fallback therefore hides on its way out —
    ``hide`` queues behind the pending draw, so whatever lands is taken down.
    Found by the wave review of ``42e7f45..HEAD``, 2026-08-27.
    """
    drawing = FakeBox(appears=False)
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing
    )

    asyncio.run(presenter.present(_dictation()))

    assert drawing.hides == 1


def test_a_show_that_raised_still_takes_any_queued_draw_down() -> None:
    """The exception road hides too — a raise says nothing about the queue."""
    drawing = FakeBox(show_error=RuntimeError("the compositor went away"))
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing
    )

    asyncio.run(presenter.present(_dictation()))

    assert drawing.hides == 1


def test_a_failed_show_leaves_the_standing_box_closable() -> None:
    """The counter half of GitHub issue #82.

    Counting a box that never appeared used to strand the box still on
    screen with a number its own button could no longer match: its copy
    copied, and then never closed.  A failed show now rolls the count back,
    so the standing box's button still owns it.
    """
    drawing = FakeBox()
    delivery = FakeDelivery()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=FakeNotifier(), box=drawing
    )

    async def go() -> None:
        await presenter.present(_dictation("first"))
        drawing.appears = False
        await presenter.present(_dictation("second"))  # to the clipboard
        drawing.appears = True
        # The standing first box's own copy button, pressed with its text
        # unchanged in the field.
        drawing.shown[0][2].copy("first")
        await _settle()

    asyncio.run(go())

    assert delivery.copied == ["second", "first"]
    assert drawing.hides == 1, (
        "the box the user can see refused its own copy button after an "
        "unrelated show failed"
    )


def test_a_box_that_cannot_be_drawn_and_a_clipboard_that_refuses_lose_it() -> None:
    """Both roads shut is the one case where the dictation is really gone."""
    delivery = FakeDelivery(copy_error=DeliveryError("no clipboard here"))
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=FakeNotifier(), box=None
    )

    delivered = asyncio.run(presenter.present(_dictation()))

    assert delivered.reached is False
    assert delivered.failure is not None


# ---------------------------------------------------------------------------
# The rest of the surface
# ---------------------------------------------------------------------------

def test_the_box_answers_the_whole_presenter_surface() -> None:
    """A presenter missing a state is a dictation that ends in an exception."""
    for name in ("listening", "transcribing", "present", "ended", "recorded"):
        assert callable(getattr(box.BoxPresenter, name)), name


def test_the_states_the_box_shows_nothing_for_never_raise() -> None:
    """The sign is the overlay's job; none of these is the box's."""
    presenter, drawing, _, _ = _parts()

    async def go() -> None:
        await presenter.listening()
        await presenter.transcribing()
        await presenter.ended()
        await presenter.recorded("20260827T101500.000+0200")
        await presenter.recorded(None)

    asyncio.run(go())

    assert drawing.shown == []
    assert drawing.hides == 0


def test_a_dictation_that_produced_nothing_leaves_the_last_box_alone() -> None:
    """An empty dictation must not throw away a box the user has not copied.

    ``ended`` is the state a failed or empty dictation takes
    (``tersio/present.py``).  Taking the box down on it would lose the previous
    sentence to a key pressed by accident.
    """
    presenter, drawing, _, _ = _parts()

    async def go() -> None:
        await presenter.present(_dictation())
        await presenter.ended()

    asyncio.run(go())

    assert drawing.hides == 0


# ---------------------------------------------------------------------------
# Building it
# ---------------------------------------------------------------------------

def test_build_uses_the_drawing_it_is_given() -> None:
    presenter = box.build(
        delivery=FakeDelivery(), notifier=FakeNotifier(), drawing=FakeBox()
    )

    assert isinstance(presenter, box.BoxPresenter)


def test_a_machine_that_cannot_draw_still_gets_a_box_presenter(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Tersio starts, and every dictation reaches the clipboard with a line.

    ``build`` never raises, for the same reason :func:`tersio.overlay.wrap`
    never does: a Tersio that refuses to start because it could not draw is
    worse than a Tersio that hands the text over by clipboard.
    """
    def cannot(): # noqa: ANN202
        raise box.BoxError("no gtk4-layer-shell here")

    monkeypatch.setattr(box, "_import_box", cannot)
    delivery = FakeDelivery()

    with caplog.at_level(logging.ERROR):
        presenter = box.build(delivery=delivery, notifier=FakeNotifier())
        delivered = asyncio.run(presenter.present(_dictation()))

    assert delivery.copied == ["Det här är en mening."]
    assert delivered.failure == box.BOX_FAILED
    assert "no gtk4-layer-shell here" in caplog.text


def test_a_drawing_that_fails_to_build_in_some_other_way_is_also_survived(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """``BoxError`` is what the seam promises; a bug is not."""
    class Exploding:
        def __init__(self) -> None:
            raise RuntimeError("GTK died on the way up")

    monkeypatch.setattr(box, "_import_box", lambda: Exploding)

    with caplog.at_level(logging.ERROR):
        presenter = box.build(delivery=FakeDelivery(), notifier=FakeNotifier())

    assert isinstance(presenter, box.BoxPresenter)
    assert "GTK died on the way up" in caplog.text


def test_the_seam_names_the_command_that_fixes_a_missing_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same shape, same three exceptions, same ``apt install`` line as the sign."""
    import builtins

    real_import = builtins.__import__

    def _fail(name: str, *rest):  # noqa: ANN002, ANN202
        if name == "tersio.desktop.layershell":
            raise ValueError("Namespace Gtk4LayerShell not available")
        return real_import(name, *rest)

    monkeypatch.setattr(builtins, "__import__", _fail)

    with pytest.raises(box.BoxError) as caught:
        box._import_box()

    assert "gir1.2-gtk4layershell-1.0" in str(caught.value)
    assert "sudo apt install" in str(caught.value)


def test_a_box_that_cannot_be_drawn_names_the_script_that_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #141 folded `./setup-venv.sh` into `./install.sh`; the advice must name what is there."""
    import builtins

    real_import = builtins.__import__

    def _fail(name: str, *rest):  # noqa: ANN002, ANN202
        if name == "tersio.desktop.layershell":
            raise ValueError("Namespace Gtk4LayerShell not available")
        return real_import(name, *rest)

    monkeypatch.setattr(builtins, "__import__", _fail)

    with pytest.raises(box.BoxError) as caught:
        box._import_box()

    assert "./install.sh" in str(caught.value)
    assert "setup-venv.sh" not in str(caught.value)


# ---------------------------------------------------------------------------
# The guard that keeps the drawing out of the suite
# ---------------------------------------------------------------------------

#: How a test file says it has replaced the overlay inside the daemon — either
#: by reaching into the module (``daemon.overlay``) or by replacing the module
#: outright (``daemon, "overlay"``).  A file that does one of these is a file
#: that takes :func:`tersio.daemon.run` far enough to build what the user sees.
_REPLACES_THE_OVERLAY = ('daemon.overlay', 'daemon, "overlay"')

#: The same two shapes for the box.  Every file above must do one of these too,
#: or the run builds a real GTK window on this machine — where all three system
#: packages are installed and the build would succeed.
_REPLACES_THE_BOX = ('daemon.box', 'daemon, "box"')


def test_every_test_that_starts_the_daemon_replaces_the_box_too() -> None:
    """The trap installing the GTK packages already sprang once.

    Three tests in ``tests/test_no_cleanup_key.py`` drove ``run()`` past the
    line that builds the overlay.  While the packages were missing the seam
    handed back a plain presenter and nothing noticed; once GTK was really
    there they opened a window for real (``CLAUDE.md`` § Traps).  The box is a
    second window on the same road, so the same rule applies to it — and
    reading the files as text is what lets this check them without importing a
    single one.
    """
    here = Path(__file__).name
    missing: list[str] = []
    for path in sorted(Path(__file__).parent.glob("test_*.py")):
        if path.name == here:
            continue
        source = path.read_text(encoding="utf-8")
        if not any(shape in source for shape in _REPLACES_THE_OVERLAY):
            continue
        if not any(shape in source for shape in _REPLACES_THE_BOX):
            missing.append(path.name)

    assert missing == []


async def _settle() -> None:
    """Let a coroutine scheduled from another thread reach this loop.

    :meth:`tersio.box.BoxPresenter.present` hands the button a plain callable,
    and the callable puts the copy back on the loop with
    ``asyncio.run_coroutine_threadsafe`` — which is how a GTK thread reaches
    Tersio's event loop at all.  A test presses the button from this thread,
    so the work is queued rather than run, and something has to give the loop
    a turn before the assertions look.
    """
    for _ in range(10):
        await asyncio.sleep(0)


def test_no_test_in_this_file_imports_the_drawing() -> None:
    """Stated here as well as in ``tests/test_overlay.py``, because the box is
    the second thing in this repository that draws, and the two files' guards
    run in whichever order pytest collects them."""
    import sys

    assert "tersio.desktop.layershell" not in sys.modules
    # And nothing here even names it outside this assertion.
    source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert "tersio.desktop.layershell" not in imported


def test_a_copy_landing_after_a_newer_box_never_takes_the_newer_one_down() -> None:
    """Narrow, and free to rule out — the ticket's rule applied to a race.

    Between the press and the clipboard answering there is a round trip to
    ``wl-copy``.  A dictation finishing inside it puts a new text in the box,
    and closing then would take a sentence off screen that nobody has copied.
    The copy itself still stands: the press was about that text, and that text
    really is on the clipboard now.
    """
    drawing = FakeBox()
    delivery = FakeDelivery()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=FakeNotifier(), box=drawing
    )

    async def go() -> None:
        await presenter.present(_dictation("first"))
        drawing.press_copy()          # the press, queued back onto this loop
        await presenter.present(_dictation("second"))  # arrives before it runs
        await _settle()

    asyncio.run(go())

    assert delivery.copied == ["first"], "the press was about the first text"
    assert drawing.hides == 0, "the second dictation is still on screen"


def test_the_copy_that_belongs_to_the_box_on_screen_still_closes_it() -> None:
    """The ordinary case, pinned beside the race so neither can eat the other."""
    presenter, drawing, delivery, _ = _parts()

    async def go() -> None:
        await presenter.present(_dictation("first"))
        await presenter.present(_dictation("second"))
        drawing.press_copy()
        await _settle()

    asyncio.run(go())

    assert delivery.copied == ["second"]
    assert drawing.hides == 1


# ---------------------------------------------------------------------------
# The dismiss button — GitHub issue #86
# ---------------------------------------------------------------------------

def test_dismiss_takes_the_box_down_and_copies_nothing() -> None:
    """The second button, in one press.

    It is the deliberate way out the "a failed copy never closes the box" rule
    leaves room for: the user said *throw this away*, which a failed copy never
    said on their behalf.
    """
    presenter, drawing, delivery, notifier = _parts()

    async def go() -> None:
        await presenter.present(_dictation())
        drawing.press_dismiss()

    asyncio.run(go())

    assert drawing.hides == 1
    assert delivery.copied == [], "dismissing is not copying"
    assert delivery.pasted == []
    assert notifier.said == [], "the user asked for this; it is not news"


def test_a_box_whose_copy_can_never_succeed_can_still_be_removed() -> None:
    """The ticket's first criterion, in the state that made it a ticket.

    ``wl-copy`` missing rather than momentarily busy fails *every* press, so
    the box that must not close on a failed copy never closed at all — and
    with ``KeyboardMode.NONE`` there is no Escape key to reach it either.  The
    dictation stays on screen for the rest of the session.
    """
    drawing = FakeBox()
    delivery = FakeDelivery(copy_error=DeliveryError("wl-copy is not installed"))
    notifier = FakeNotifier()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=notifier, box=drawing
    )

    async def go() -> None:
        await presenter.present(_dictation())
        drawing.press_copy()
        await _settle()
        assert drawing.hides == 0, "the failed copy left it up, as it must"
        drawing.press_dismiss()

    asyncio.run(go())

    assert drawing.hides == 1
    assert notifier.said == [box.COPY_FAILED]


def test_the_failed_copy_line_names_the_other_way_out() -> None:
    """A line telling the user to try again is wrong when nothing can work.

    The clipboard being *missing* is the case that produced the ticket, and in
    it every retry fails.  The line has to name the button that does work.
    """
    assert "dismiss" in box.COPY_FAILED.lower()


def test_dismiss_needs_nothing_from_tersios_event_loop() -> None:
    """Why the way out survives the moment the copy button stops working.

    Taking a window down is one call to the drawing, safe from any thread, so
    the press is answered on the spot rather than crossed back onto the loop.
    Driven here with no loop running at all — which is what
    ``asyncio.run_coroutine_threadsafe`` would refuse.
    """
    presenter, drawing, delivery, _ = _parts()

    asyncio.run(presenter.present(_dictation()))
    # The loop that ran ``present`` is gone by now: ``asyncio.run`` closes it.
    drawing.press_dismiss()

    assert drawing.hides == 1
    assert delivery.copied == []


def test_a_dismiss_landing_after_a_newer_box_never_takes_the_newer_one_down() -> None:
    """The same rule the copy button's race runs on, and for the same reason.

    A dictation finishing between the press being dispatched and it being
    answered puts a new text in the box.  The user dismissed the box they were
    looking at; taking the newer one down would throw away a sentence nobody
    asked to lose — and the newer box replaces the old one regardless.
    """
    presenter, drawing, delivery, _ = _parts()

    async def go() -> None:
        await presenter.present(_dictation("first"))
        first = drawing.shown[0][2]
        await presenter.present(_dictation("second"))
        first.dismiss()  # the older box's own button, answered too late

    asyncio.run(go())

    assert drawing.hides == 0, "the second dictation is still on screen"


def test_a_box_that_will_not_close_never_costs_more_than_a_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Dismiss reaches the same close as copy, so it survives the same failure."""
    drawing = FakeBox(hide_error=RuntimeError("the surface is gone"))
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing
    )

    with caplog.at_level(logging.ERROR):
        asyncio.run(presenter.present(_dictation()))
        drawing.press_dismiss()

    assert "the surface is gone" in caplog.text


# ---------------------------------------------------------------------------
# How tall the box gets, and where that leaves the sign — GitHub issues #86, #100
# ---------------------------------------------------------------------------

def test_the_box_has_a_maximum_text_height() -> None:
    """A wrapping label with no maximum is what the ticket found.

    A ten-minute dictation is thousands of characters, and the surface grew up
    past the top of the screen, where an oversized layer surface is at the
    compositor's mercy.
    """
    assert box.MAX_TEXT_HEIGHT_PX > 0


def test_the_sign_is_centred_at_the_bottom_and_the_box_keeps_the_corner(drawing) -> None:
    """Nicklas's decision on GitHub issue #100, 2026-09-17.

    On Hyprland the sign sat a box's height above the bottom-right corner,
    which on a laptop screen reads as the middle of the right edge.  The sign
    now sits at the bottom, centred, and the box stays in the corner.

    Layer shell centres a surface on any axis it is not anchored on, so the
    sign's whole placement is the edges it is *not* anchored to: anchoring it
    left, right or top would move it.  Both surfaces are built through
    ``GtkSign._make()`` and ``GtkBox._make()`` against a stub layer-shell
    library that writes down every ``set_anchor`` call per window (the
    ``drawing`` fixture of ``tests/test_graphite_plate.py``, which loads the
    drawing from source under a private name), so the test reads what each
    window was actually anchored to and which surface asked for which.

    **Two breaks this catches:** the box's right-edge ``set_anchor`` passed
    ``False`` instead of ``True`` (the box leaves the corner), and the right
    anchor and its margin moved from under ``if corner:`` into an ``else:`` (the
    sign goes to the corner and the box is centred).
    """
    sign_window, _plate, _graphic, _label = drawing.GtkSign._make()
    box_window = drawing.GtkBox._make()[0]

    anchors = drawing.layer_stub.anchors
    sign_anchors = [(edge, on) for window, edge, on in anchors if window is sign_window]
    box_anchors = [(edge, on) for window, edge, on in anchors if window is box_window]

    assert sorted(sign_anchors) == [("bottom", True)], (
        "the sign is anchored to the bottom edge only, or it is pulled off centre"
    )
    assert sorted(box_anchors) == [("bottom", True), ("right", True)], (
        "the box is anchored to the bottom and right edges, switched on, or it "
        "leaves the corner"
    )
    assert all(on is True for _window, _edge, on in anchors), (
        "an anchor was asked for with the flag off, which anchors nothing"
    )


# ---------------------------------------------------------------------------
# A copy press during shutdown — GitHub issue #83
# ---------------------------------------------------------------------------

def _boxed_then_stopped() -> tuple[box.BoxPresenter, FakeBox, FakeDelivery, object]:
    """One dictation in the box, on a loop that has **stopped, not closed**.

    ``run_until_complete`` leaves exactly that state, which is the middle of
    the three shutdown windows the ticket measured and the one that was
    invisible: ``run_coroutine_threadsafe`` accepts the work and never runs it.
    """
    presenter, drawing, delivery, notifier = _parts()
    loop = asyncio.new_event_loop()
    loop.run_until_complete(presenter.present(_dictation()))
    assert not loop.is_running() and not loop.is_closed()
    return presenter, drawing, delivery, loop


def test_a_copy_pressed_after_the_loop_stopped_is_said_out_loud(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The window that used to swallow the press whole.

    Measured on this machine, Python 3.13: a stopped-but-not-closed loop
    answers ``accepted, no RuntimeError, done=False``.  The user pressed copy,
    watched the box vanish with the process, and lost the sentence, and nothing
    anywhere said a word.
    """
    _, drawing, delivery, loop = _boxed_then_stopped()
    try:
        with caplog.at_level(logging.ERROR):
            drawing.press_copy()
    finally:
        loop.close()

    assert delivery.copied == [], "the loop is not running; nothing can copy"
    assert "has stopped" in caplog.text
    assert "the copy button was pressed" in caplog.text


def test_a_copy_pressed_after_the_loop_closed_makes_no_coroutine_at_all(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The third window: logged before, but noisily, and by accident.

    The line the user got was ``RuntimeError: Event loop is closed`` relayed
    out of the crossing — the loop refusing, rather than Tersio noticing.  The
    coroutine had already been made for it, so the refusal left one unawaited
    and CPython complained about it later: a ``RuntimeWarning`` naming a
    coroutine, arriving from nowhere, with no way back to the button that
    caused it.

    Asking the loop **before** making the coroutine settles both halves, and
    counting the crossings is how that is checked rather than claimed — a
    warning that arrives whenever the garbage collector gets round to it is not
    something a test can wait for.
    """
    _, drawing, delivery, loop = _boxed_then_stopped()
    loop.close()

    crossings: list[object] = []
    monkeypatch.setattr(
        asyncio,
        "run_coroutine_threadsafe",
        lambda coro, loop: crossings.append(coro),  # noqa: ARG005
    )

    with caplog.at_level(logging.ERROR):
        drawing.press_copy()

    assert delivery.copied == []
    assert crossings == [], (
        "a coroutine was made for a loop that cannot run it — that is the "
        "stray RuntimeWarning coming back"
    )
    assert "Tersio's event loop is closed" in caplog.text


def test_a_loop_that_closes_inside_the_crossing_is_still_caught(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asking the loop narrows the silence; it cannot close it.

    The question and the crossing are two statements, and the loop can stop
    between them.  So the ``RuntimeError`` is still caught — and the coroutine
    that was made for the crossing is closed by hand, or it becomes the stray
    the test above rules out.  A closed coroutine has no frame, which is how
    that is read here without waiting on a garbage collector.
    """
    presenter, drawing, delivery, _ = _parts()
    refused: list = []

    def refuse(coro, loop):  # noqa: ANN001, ANN202
        refused.append(coro)
        raise RuntimeError("Event loop is closed")

    monkeypatch.setattr(asyncio, "run_coroutine_threadsafe", refuse)

    async def go() -> None:
        await presenter.present(_dictation())
        drawing.press_copy()

    with caplog.at_level(logging.ERROR):
        asyncio.run(go())

    assert delivery.copied == []
    assert "event loop is gone" in caplog.text
    assert len(refused) == 1
    assert refused[0].cr_frame is None, (
        "the coroutine made for the crossing was left unawaited"
    )


def test_a_copy_still_in_flight_when_tersio_shuts_down_is_not_silent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The first of the three windows, driven end to end.

    A press during ``_shut_down`` becomes a task, and the shutdown cancels it.
    ``CancelledError`` is not an ``Exception``, so the guard inside ``_copy``
    never saw it and the press ended in nothing at all.
    """
    started = asyncio.Event()

    class NeverAnsweringClipboard:
        """A ``wl-copy`` that has taken the text and not come back."""

        def __init__(self) -> None:
            self.copied: list[str] = []

        async def deliver(self, text: str) -> None:  # pragma: no cover
            raise AssertionError("the box never pastes")

        async def copy(self, text: str) -> None:
            started.set()
            await asyncio.sleep(3600)

    delivery = NeverAnsweringClipboard()
    drawing = FakeBox()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=FakeNotifier(), box=drawing
    )

    async def go() -> None:
        await presenter.present(_dictation())
        drawing.press_copy()
        await started.wait()
        # What Tersio's own shutdown does to whatever is still running.
        for task in asyncio.all_tasks():
            if task is not asyncio.current_task():
                task.cancel()
        await _settle()

    with caplog.at_level(logging.ERROR):
        asyncio.run(go())

    assert drawing.hides == 0
    assert "still being made when Tersio shut down" in caplog.text


def test_a_copy_that_landed_says_nothing_extra(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The ordinary press, pinned beside the three failures.

    Watching the future must not turn every successful copy into a complaint.
    """
    presenter, drawing, delivery, _ = _parts()

    async def go() -> None:
        await presenter.present(_dictation())
        drawing.press_copy()
        await _settle()

    with caplog.at_level(logging.ERROR):
        asyncio.run(go())

    assert delivery.copied == ["Det här är en mening."]
    assert caplog.text == ""


def test_a_copy_that_fell_over_on_the_loop_is_not_silent_either(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The defensive half of the same watch.

    ``_copy`` catches everything the clipboard and the notifier can throw, so
    nothing ordinary reaches here.  It is watched anyway: a future that ends in
    an exception nobody reads is the same silence in a different shape.
    """
    presenter, _, _, _ = _parts()
    fell_over: Future[None] = Future()
    fell_over.set_running_or_notify_cancel()
    fell_over.set_exception(RuntimeError("something nobody predicted"))

    with caplog.at_level(logging.ERROR):
        presenter._copy_landed(fell_over)  # noqa: SLF001

    assert "something nobody predicted" in caplog.text


# ---------------------------------------------------------------------------
# The number-and-time mark — GitHub issue #24
# ---------------------------------------------------------------------------

def test_a_dictation_whose_numbers_changed_is_marked_on_the_box() -> None:
    """The mark is the whole of what the guard does to the user's dictation."""
    presenter, drawing, _, _ = _parts()

    delivered = asyncio.run(
        presenter.present(_dictation(text="Vi ses halv tio.", numbers_changed=True))
    )

    assert drawing.shown[-1][3] == box.NUMBERS_CHANGED
    assert delivered.boxed, "the mark never changes where the text goes"
    assert delivered.reached


def test_a_dictation_whose_numbers_held_carries_no_mark() -> None:
    presenter, drawing, _, _ = _parts()

    asyncio.run(presenter.present(_dictation(numbers_changed=False)))

    assert drawing.shown[-1][3] is None


def test_a_dictation_nobody_compared_carries_no_mark() -> None:
    """Raw mode never compares anything, and *not compared* is not *changed*.

    The same "never guard on a missing fact" asymmetry the focus guard runs on,
    read from the other end: a missing comparison marks nothing.
    """
    presenter, drawing, _, _ = _parts()

    asyncio.run(presenter.present(_dictation(mode="raw")))

    assert drawing.shown[-1][3] is None


def test_the_mark_is_said_beside_the_language_line_rather_than_inside_it() -> None:
    """Two facts, two lines.

    The language line is dim by design — it is background. A caution about the
    words themselves buried in it would be the one thing on the box nobody
    reads.
    """
    presenter, drawing, _, _ = _parts()

    asyncio.run(presenter.present(_dictation(numbers_changed=True)))

    _text, note, _buttons, mark = drawing.shown[-1]
    assert note == "Swedish · 97% sure"
    assert mark == box.NUMBERS_CHANGED


def test_the_mark_does_not_stop_the_copy_button_working() -> None:
    """It marks, it never refuses — Nicklas's decision, 2026-08-23."""
    presenter, drawing, delivery, _ = _parts()

    async def go() -> None:
        await presenter.present(
            _dictation(text="Vi ses halv tio.", numbers_changed=True)
        )
        drawing.press_copy()
        await asyncio.sleep(0)

    asyncio.run(go())

    assert delivery.copied == ["Vi ses halv tio."]


# ---------------------------------------------------------------------------
# The four judgments (GitHub issue #42)
# ---------------------------------------------------------------------------

async def _settle_all() -> None:
    """Let a press finish, judgment and all.

    :func:`_settle` gives the loop enough turns for a press queued from the
    drawing's thread to *start*.  A judgment goes on to a worker thread —
    ``asyncio.to_thread``, because the log write blocks and the loop is what
    serves D-Bus — and yielding is not enough for a thread to come back.  So
    this waits for the press's own task to end, bounded, rather than for a
    fixed number of turns.
    """
    for _ in range(500):
        await asyncio.sleep(0.001)
        others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        if not others:
            return


def _judged(path: Path) -> list[dict]:
    """Every judgment line in a log, in the order they were written."""
    if not path.exists():
        return []
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [line for line in lines if line.get("kind") == "verdict"]


def _judging_parts(tmp_path: Path, **kwargs):  # noqa: ANN003, ANN202
    """A box wired to a real :class:`~tersio.verdict.Marker` over its own log.

    ``path=`` always, and it is the whole reason this helper exists: the real
    file holds the text of things Nicklas said out loud (GitHub issue #32).
    """
    path = tmp_path / "empirics.jsonl"
    drawing = FakeBox(**kwargs)
    delivery = FakeDelivery()
    notifier = FakeNotifier()
    presenter = box.BoxPresenter(
        delivery=delivery,
        notifier=notifier,
        box=drawing,
        marker=Marker(path=path),
    )
    return presenter, drawing, delivery, notifier, path


async def _show(presenter, drawing, text: str, stamp: str) -> None:  # noqa: ANN001
    """One dictation into the box, and the log line it was written as.

    The two arrive separately and in this order for the reason
    ``tersio/present.py`` gives: the line records the outcome, and the outcome
    is not known until the presenter has been given the text.
    """
    await presenter.present(_dictation(text))
    await presenter.recorded(stamp)


def test_copying_unchanged_records_that_one_as_right(tmp_path: Path) -> None:
    """The ticket's second criterion, first half.

    Copying without editing already says the dictation was right, which is why
    there is no thumbs-up beside it.
    """
    presenter, drawing, delivery, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "Det här är en mening.", "stamp-1")
        drawing.press_copy()
        await _settle_all()

    asyncio.run(go())

    assert delivery.copied == ["Det här är en mening."]
    assert [(j["dictation"], j["verdict"]) for j in _judged(path)] == [
        ("stamp-1", "copied")
    ]


def test_copying_after_editing_records_the_sentence_that_was_copied(
    tmp_path: Path,
) -> None:
    """The ticket's second criterion, second half — and its point.

    The user was going to fix the sentence anyway.  Fixing it in the box rather
    than in the document is the only difference between a fix that is kept and
    one that is not.
    """
    presenter, drawing, delivery, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "Klockan halv tio.", "stamp-1")
        drawing.press_copy("Klockan halv tre.")
        await _settle_all()

    asyncio.run(go())

    assert delivery.copied == ["Klockan halv tre."], (
        "the clipboard gets what the user was looking at when they pressed"
    )
    assert [(j["verdict"], j["edited_text"]) for j in _judged(path)] == [
        ("edited", "Klockan halv tre.")
    ]


def test_the_two_copying_judgments_are_different_lines(tmp_path: Path) -> None:
    """Both criteria at once: they must not collapse into one another."""
    presenter, drawing, _, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "först", "stamp-1")
        drawing.press_copy()
        await _settle_all()
        await _show(presenter, drawing, "sedan", "stamp-2")
        drawing.press_copy("sedan, ändrat")
        await _settle_all()

    asyncio.run(go())

    assert [j["verdict"] for j in _judged(path)] == ["copied", "edited"]


def test_a_single_character_changed_is_an_edit(tmp_path: Path) -> None:
    """Exact comparison, because anything looser is a rule nobody can predict."""
    presenter, drawing, _, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "hej", "stamp-1")
        drawing.press_copy("hej.")
        await _settle_all()

    asyncio.run(go())

    assert [j["verdict"] for j in _judged(path)] == ["edited"]


def test_thumbs_down_on_the_button_is_recorded_and_closes_the_box(
    tmp_path: Path,
) -> None:
    """The ticket's third criterion, from the button."""
    presenter, drawing, delivery, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "fel mening", "stamp-1")
        drawing.press_wrong()
        await _settle_all()

    asyncio.run(go())

    assert [(j["dictation"], j["verdict"]) for j in _judged(path)] == [
        ("stamp-1", "wrong")
    ]
    assert drawing.hides == 1, "the user said they do not want this text"
    assert delivery.copied == [], "a thumbs-down copies nothing"


def test_thumbs_down_on_the_key_judges_the_dictation_in_the_box(
    tmp_path: Path,
) -> None:
    """The ticket's third criterion, from ``Ctrl+Alt+B``.

    The key reaches the same :class:`~tersio.verdict.Marker` the box writes
    through, which is what stops the two disagreeing about which dictation is
    under discussion.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    drawing = FakeBox()
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing, marker=marker
    )

    async def go() -> None:
        await _show(presenter, drawing, "fel mening", "stamp-1")
        # What `Dictation._log_dictation` does for every logged dictation,
        # including the endings the box deliberately does not show.
        marker.remember("an accidental empty press")
        assert marker.mark().written is True

    asyncio.run(go())

    assert [(j["dictation"], j["verdict"]) for j in _judged(path)] == [
        ("stamp-1", "wrong")
    ]
    assert drawing.hides == 1, "the key closes the box exactly as the button does"


def test_a_dictation_that_never_reached_the_box_does_not_take_its_stamp(
    tmp_path: Path,
) -> None:
    """The user's copy must be filed against the sentence they actually read.

    ``recorded`` is told every dictation the pipeline logs, including ones that
    never came to the box: one whose box could not be drawn goes to the
    clipboard with :data:`tersio.box.BOX_FAILED`, and its ``recorded`` is still
    forwarded without this class's ``present`` having shown it. (Since #152 a
    stranded dictation reaches the box like any other unless pasting is on, so
    the clipboard-only wrapper is not this road any more.) Guarding on ``_standing``
    alone was not enough — that says *a* box is up, not *this dictation's* box.

    The scenario, found by the review of ``4c5af35..HEAD`` and made routine by
    issue #55: box A is on screen; the screen locks with a hotkey held; Tersio
    ends dictation B itself and puts it on the clipboard; the user unlocks,
    reads **sentence A**, and presses Copy. Before the fix, the clipboard got
    sentence A and the log said dictation **B** was copied and correct — a
    positive signal, in the eval corpus, about a sentence nobody looked at —
    while A got no judgment at all.
    """
    presenter, drawing, _, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "sentence A", "A")
        # Dictation B never reaches this presenter's `present` — its box
        # could not be drawn, so it went to the clipboard — and only its
        # `recorded` arrives.
        await presenter.recorded("B")
        drawing.press_copy()
        await _settle_all()

    asyncio.run(go())

    judged = [(j["dictation"], j["verdict"]) for j in _judged(path)]
    assert ("B", "copied") not in judged, (
        "a dictation that was never on screen was recorded as copied and "
        "correct — it feeds the eval corpus a positive signal about a "
        "sentence nobody read"
    )
    assert judged == [("A", "copied")], (
        "the judgment belongs to the sentence the user was looking at"
    )


def test_the_key_never_judges_the_dictation_a_new_box_replaced(
    tmp_path: Path,
) -> None:
    """The gap between a box appearing and its log line existing.

    The box is drawn the moment the text is ready; the line it will be judged
    against is written afterwards. In between there is a box on screen that
    nothing can name — and until the spec review of ``4c5af35..HEAD``,
    ``Ctrl+Alt+B`` pressed there fell through to the last *logged* dictation,
    which is the one this box replaced. A good dictation into the corpus
    labelled wrong is the one error :mod:`tersio.verdict` says a corpus cannot
    survive, because it teaches the opposite of the truth.

    The button never had this problem — it holds the press and writes it the
    moment the line exists. The key answers *not yet* instead, which is honest
    and costs the fraction of a second a log write takes.

    Driven at exactly that moment: the second dictation is presented, and
    ``recorded`` is deliberately not called before the press.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    drawing = FakeBox()
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing, marker=marker
    )

    async def go() -> None:
        await _show(presenter, drawing, "den första", "stamp-1")
        # The second dictation's box is up. Its line does not exist yet, so
        # nothing has told the marker what it is.
        await presenter.present(_dictation("den andra"))
        # And an accidental empty press is logged while the user is reading
        # that box. `Dictation._log_dictation` tells the marker about every
        # logged dictation, `empty` included, while the box deliberately goes
        # on showing what it is showing — which is the #41 hand-off recorded on
        # #42 and the worst target available: judging it labels a dictation the
        # user never saw, and leaves the one they were looking at unjudged.
        marker.remember("an accidental empty press")
        result = marker.mark()
        assert result.written is False, "a judgment was written for an unnamed box"
        assert result.message == NOTHING_YET

    asyncio.run(go())

    judged = [(j["dictation"], j["verdict"]) for j in _judged(path)]
    assert ("an accidental empty press", "wrong") not in judged, (
        "the key judged a dictation that was never on screen — the exact "
        "divergence issue #42 exists to close"
    )
    assert judged == [("stamp-1", "unjudged")], (
        "the replaced dictation should be unjudged and nothing else"
    )


def test_a_new_dictation_records_the_box_it_replaced_as_unjudged(
    tmp_path: Path,
) -> None:
    """The ticket's fourth criterion.

    One box at a time: stacking them turns the screen into a queue of chores,
    and refusing a dictation while a box is open means Tersio stops working
    because the user did not tidy up.  So the replaced one gets the honest
    absence.
    """
    presenter, drawing, _, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "först", "stamp-1")
        await _show(presenter, drawing, "sedan", "stamp-2")

    asyncio.run(go())

    assert [(j["dictation"], j["verdict"]) for j in _judged(path)] == [
        ("stamp-1", "unjudged")
    ]


def test_a_dictation_that_produced_nothing_judges_nobody(tmp_path: Path) -> None:
    """``ended`` leaves the box alone, so there is nothing to record.

    The box is replaced by the *next dictation's text*, never by the next
    dictation's failure — and a judgment on a box still standing would say the
    user had stopped looking at a sentence they are reading.
    """
    presenter, drawing, _, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "först", "stamp-1")
        await presenter.ended()

    asyncio.run(go())

    assert _judged(path) == []


def test_dismissing_a_box_is_an_absence_rather_than_a_thumbs_down(
    tmp_path: Path,
) -> None:
    """The user said *throw this away*; they did not say it was wrong.

    Recording a bad mark they never made would teach the eval loop something
    untrue, so dismiss takes the fourth judgment rather than the third.
    """
    presenter, drawing, _, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "en mening", "stamp-1")
        drawing.press_dismiss()
        await _settle_all()

    asyncio.run(go())

    assert [j["verdict"] for j in _judged(path)] == ["unjudged"]
    assert drawing.hides == 1


def test_a_copy_that_failed_records_nothing_and_can_be_pressed_again(
    tmp_path: Path,
) -> None:
    """A copy that achieved nothing is not a judgment.

    The box stays open because it is the only place the text is, and the
    judgment stays open with it — otherwise the second press, the one that
    works, would find the dictation already judged.
    """
    path = tmp_path / "empirics.jsonl"
    drawing = FakeBox()
    delivery = FakeDelivery(copy_error=DeliveryError("wl-copy is not installed"))
    presenter = box.BoxPresenter(
        delivery=delivery,
        notifier=FakeNotifier(),
        box=drawing,
        marker=Marker(path=path),
    )

    async def go() -> None:
        await _show(presenter, drawing, "en mening", "stamp-1")
        drawing.press_copy()
        await _settle_all()
        assert _judged(path) == [], "nothing was copied, so nothing is judged"
        delivery._copy_error = None  # noqa: SLF001 — the clipboard comes back
        drawing.press_copy()
        await _settle_all()

    asyncio.run(go())

    assert [j["verdict"] for j in _judged(path)] == ["copied"]


def test_a_copy_crossing_a_new_dictation_is_not_overwritten_by_the_absence(
    tmp_path: Path,
) -> None:
    """The race the claim exists for, driven through the box.

    Between the press and the clipboard answering there is a round trip to
    ``wl-copy``, and a dictation finishing inside it replaces the box.  The
    replacement must not file *unjudged* over a copy the user really made.
    """
    presenter, drawing, delivery, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "först", "stamp-1")
        drawing.press_copy()                       # queued back onto this loop
        await _show(presenter, drawing, "sedan", "stamp-2")   # arrives first
        await _settle_all()

    asyncio.run(go())

    assert delivery.copied == ["först"]
    assert [(j["dictation"], j["verdict"]) for j in _judged(path)] == [
        ("stamp-1", "copied")
    ]


# ---------------------------------------------------------------------------
# Ctrl+C (the amendment, 2026-08-27)
# ---------------------------------------------------------------------------

def test_ctrl_c_with_nothing_selected_is_the_copy_button(tmp_path: Path) -> None:
    """The amendment's first added criterion.

    A second way to press copy, not a second behaviour: same clipboard, same
    close, same judgment.
    """
    presenter, drawing, delivery, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "hela meningen", "stamp-1")
        drawing.press_ctrl_c()
        await _settle_all()

    asyncio.run(go())

    assert delivery.copied == ["hela meningen"]
    assert drawing.hides == 1
    assert [j["verdict"] for j in _judged(path)] == ["copied"]


def test_ctrl_c_with_nothing_selected_obeys_every_failure_rule_copy_does(
    tmp_path: Path,
) -> None:
    """The rest of that criterion: *behaves exactly as the copy button on every
    failure road*.  A clipboard that refuses leaves the box up, because at that
    moment the box is the only place the text is."""
    path = tmp_path / "empirics.jsonl"
    drawing = FakeBox()
    notifier = FakeNotifier()
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(copy_error=DeliveryError("no wl-copy")),
        notifier=notifier,
        box=drawing,
        marker=Marker(path=path),
    )

    async def go() -> None:
        await _show(presenter, drawing, "hela meningen", "stamp-1")
        drawing.press_ctrl_c()
        await _settle_all()

    asyncio.run(go())

    assert drawing.hides == 0
    assert notifier.said == [box.COPY_FAILED]
    assert _judged(path) == []


def test_ctrl_c_with_a_selection_copies_the_piece_and_leaves_the_box_up(
    tmp_path: Path,
) -> None:
    """The amendment's second added criterion.

    Standard behaviour, and the one people's hands already expect: taking a
    piece means the user is not finished.
    """
    presenter, drawing, delivery, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "hela meningen", "stamp-1")
        drawing.press_ctrl_c("meningen")
        await _settle_all()

    asyncio.run(go())

    assert delivery.copied == ["meningen"]
    assert drawing.hides == 0, "the user is not finished with this box"
    assert _judged(path) == [], "taking a piece is not one of the four"


def test_a_piece_taken_is_noted_on_whichever_judgment_follows(
    tmp_path: Path,
) -> None:
    """The amendment's third added criterion.

    Without it a dictation Nicklas used and liked in pieces would be counted
    ``unjudged``, which reads as inattention when it was nothing of the kind —
    and the loop would be miscounting its own denominator.
    """
    presenter, drawing, _, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "hela meningen", "stamp-1")
        drawing.press_ctrl_c("meningen")
        await _settle_all()
        await _show(presenter, drawing, "nästa", "stamp-2")

    asyncio.run(go())

    line = _judged(path)[0]
    assert (line["verdict"], line["took_part"]) == ("unjudged", True)


def test_a_dictation_copied_whole_is_not_marked_as_taken_in_pieces(
    tmp_path: Path,
) -> None:
    """The ordinary case, pinned beside it so neither can eat the other."""
    presenter, drawing, _, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "hela meningen", "stamp-1")
        drawing.press_copy()
        await _settle_all()

    asyncio.run(go())

    assert _judged(path)[0]["took_part"] is False


# ---------------------------------------------------------------------------
# A press before the dictation has a log line
# ---------------------------------------------------------------------------

def test_a_press_before_the_log_line_exists_is_held_until_it_does(
    tmp_path: Path,
) -> None:
    """The gap is human-sized, so a press inside it is a quick user.

    Between the box going up and ``recorded`` there is a notification round
    trip of up to two seconds, then the log write and the recording.  A press
    in there does everything else it would have done, and its judgment waits
    for the line it points at rather than being dropped.
    """
    presenter, drawing, delivery, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await presenter.present(_dictation("en mening"))
        drawing.press_copy()
        await _settle_all()
        assert _judged(path) == [], "there is no line to point at yet"
        await presenter.recorded("stamp-1")

    asyncio.run(go())

    assert delivery.copied == ["en mening"], "the gesture worked regardless"
    assert [(j["dictation"], j["verdict"]) for j in _judged(path)] == [
        ("stamp-1", "copied")
    ]


def test_a_piece_taken_before_the_log_line_exists_is_held_too(
    tmp_path: Path,
) -> None:
    """Same window, and it is a flag rather than a judgment."""
    presenter, drawing, _, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await presenter.present(_dictation("hela meningen"))
        drawing.press_ctrl_c("meningen")
        await _settle_all()
        await presenter.recorded("stamp-1")
        await _show(presenter, drawing, "nästa", "stamp-2")

    asyncio.run(go())

    assert _judged(path)[0]["took_part"] is True


def test_a_dictation_whose_log_line_was_never_written_is_not_judged(
    tmp_path: Path,
) -> None:
    """``write_entry`` answers ``None`` when the write failed.

    A judgment pointing at nothing is worse than no judgment, so the copy still
    happens and nothing is filed against a line that does not exist.
    """
    presenter, drawing, delivery, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await presenter.present(_dictation("en mening"))
        drawing.press_copy()
        await _settle_all()
        await presenter.recorded(None)

    asyncio.run(go())

    assert delivery.copied == ["en mening"]
    assert _judged(path) == []


def test_a_box_that_could_not_be_drawn_judges_nothing(tmp_path: Path) -> None:
    """Every dictation still reaches the user; there is just nothing to judge.

    Telling the marker that a box is showing one of these would put
    ``Ctrl+Alt+B`` onto a dictation with nothing on screen — this ticket's own
    confusion, reopened one road down.

    GitHub issue #530.  The marker is told to remember a *later* stamp than the
    one the presenter recorded.  With one stamp for both, a presenter that
    wrongly told the marker a box is showing (``Marker.showing``) and the
    honest fallback (``Marker.remember``) judged the same line, and nothing
    could tell them apart.

    **The break this catches:** ``if self._box is None:
    self._marker.showing(stamp); return`` as the *first* statement of
    ``BoxPresenter.recorded``, before the not-awaiting guard.  The same line
    placed later in ``recorded`` never runs on this road, because a box-less
    ``present`` never arms the wait for the stamp, so it is not a break this
    test can catch.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    delivery = FakeDelivery()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=FakeNotifier(), box=None, marker=marker
    )

    async def go() -> None:
        await presenter.present(_dictation("en mening"))
        await presenter.recorded("stamp-1")
        marker.remember("stamp-2")
        assert marker.mark().written is True

    asyncio.run(go())

    assert delivery.copied == ["en mening"]
    assert [(j["dictation"], j["verdict"]) for j in _judged(path)] == [
        ("stamp-2", "wrong")
    ], "the mark key falls back to the last logged dictation, not to a box that was never drawn"


# ---------------------------------------------------------------------------
# The keyboard: whose it is, and for how long (GitHub issue #42)
# ---------------------------------------------------------------------------

#: ``tersio/desktop/layershell.py`` read as text.  Nothing here imports it — it loads a
#: real GTK library into the process, and
#: ``tests/test_overlay.py::test_nothing_in_the_test_suite_imports_the_drawing``
#: is what makes that a failure rather than a habit.  Reading it is how the
#: rules below are checked without a compositor; hand-driving is what checks
#: that they *work*.
_DRAWING = Path(__file__).parent.parent / "tersio" / "desktop" / "layershell.py"


def _drawing_class(name: str) -> ast.ClassDef:
    """One class out of the drawing, parsed rather than imported."""
    tree = ast.parse(_DRAWING.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise AssertionError(f"{name} is gone from {_DRAWING.name}")


def _drawing_function(name: str) -> ast.FunctionDef:
    tree = ast.parse(_DRAWING.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} is gone from {_DRAWING.name}")


def _keyboard_modes(node: ast.AST) -> list[str]:
    """Every keyboard mode set anywhere under *node*, in source order."""
    modes: list[str] = []
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        func = child.func
        if not isinstance(func, ast.Attribute) or func.attr != "set_keyboard_mode":
            continue
        for argument in child.args:
            # `ast.walk` rather than the argument alone: since #444 the box's
            # mode is a choice between two (`ON_DEMAND if … else EXCLUSIVE`).
            for leaf in ast.walk(argument):
                if (
                    isinstance(leaf, ast.Attribute)
                    and isinstance(leaf.value, ast.Attribute)
                    and leaf.value.attr == "KeyboardMode"
                ):
                    modes.append(leaf.attr)
    return modes


def test_the_sign_never_asks_for_the_keyboard() -> None:
    """The half of the old rule that survives GitHub issue #42.

    The sign appears during every dictation and has nothing to type into, so a
    sign that took the keyboard would take it from the window the user is
    typing in, dozens of times a day, for no reason at all.
    """
    assert _keyboard_modes(_drawing_class("GtkSign")) == [], (
        "the sign set a keyboard mode of its own"
    )


def test_the_window_both_surfaces_are_built_from_takes_no_keyboard() -> None:
    """``_bottom_window`` is one function serving two surfaces.

    It stays the resting state for both — the box raises its own mode as it
    appears — because a mode chosen per caller is exactly how the sign would
    quietly acquire the keyboard.
    """
    assert _keyboard_modes(_drawing_function("_bottom_window")) == ["NONE"]


def test_the_box_is_the_only_surface_that_ever_holds_the_keyboard() -> None:
    """The amendment's fifth added criterion.

    On Hyprland an exclusive layer surface anywhere on the system blocks focus
    restoration entirely, so there may never be two.
    """
    whole_file = ast.parse(_DRAWING.read_text(encoding="utf-8"))
    assert _keyboard_modes(whole_file).count("EXCLUSIVE") == 1, (
        "something other than the box asked for the keyboard"
    )
    # #444: the box asks for ON_DEMAND where its desktop says so (Hyprland) and
    # EXCLUSIVE otherwise; either way it is the box alone, and it gives the
    # keyboard back as it goes.
    assert sorted(_keyboard_modes(_drawing_class("GtkBox"))) == [
        "EXCLUSIVE", "NONE", "ON_DEMAND",
    ], "the box asks for the keyboard, in the mode its desktop chose, and for NONE (sorted: the order is not checked)"


def test_the_box_gives_the_keyboard_back_before_it_closes() -> None:
    """The order the amendment asks for, and it is one call either way.

    Both roads restore focus on Hyprland — dropping the interactivity and
    destroying the surface — and the first is the more explicit of the two, so
    the box does both and does them in that order.  Since #401 the surface goes
    only after the leave's wait, so the keyboard comes back before the call that
    starts the wait (``_motion.leave``); ``tests/test_fade.py`` calls the code
    and shows the same order.
    """
    hide = next(
        node
        for node in ast.walk(_drawing_class("GtkBox"))
        if isinstance(node, ast.FunctionDef) and node.name == "_hide_now"
    )
    drops = [
        node.lineno
        for node in ast.walk(hide)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "set_keyboard_mode"
    ]
    hides = [
        node.lineno
        for node in ast.walk(hide)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "leave"
    ]
    assert drops and hides
    assert max(drops) < min(hides), "the window went down still holding the keyboard"


# ---------------------------------------------------------------------------
# The substituted-language mark — GitHub issue #101
# ---------------------------------------------------------------------------
#
# The dictation was first heard as a language the user does not allow and was
# heard again as one they do, so the words on screen are a second hearing.  The
# box says so, and says nothing else differently.

def test_a_substituted_dictation_is_marked_on_the_box() -> None:
    presenter, drawing, _, _ = _parts()

    delivered = asyncio.run(
        presenter.present(
            _dictation(text="god morgon", language="sv", confidence=0.15,
                       substituted_from="de")
        )
    )

    assert drawing.shown[-1][3] is not None
    assert delivered.boxed, "the mark never changes where the text goes"
    assert delivered.reached


def test_the_mark_names_the_refused_guess_and_the_language_delivered() -> None:
    """Both in words rather than codes, because the language line beside it is
    in words and two spellings of one fact read as two facts."""
    presenter, drawing, _, _ = _parts()

    asyncio.run(
        presenter.present(
            _dictation(language="sv", confidence=0.15, substituted_from="de")
        )
    )

    mark = drawing.shown[-1][3]
    assert mark == (
        "⚠ Heard as another language (de) first, not one of your languages — "
        "check the words. The score below is for Swedish."
    )


def test_a_refused_language_a_real_allowed_set_can_refuse_reads_as_a_sentence() -> None:
    """Refusing English needs an allowed set without it, such as Swedish alone;
    a set of Swedish and English can never refuse either (issue #109)."""
    presenter, drawing, _, _ = _parts()

    asyncio.run(
        presenter.present(
            _dictation(language="sv", confidence=0.15, substituted_from="fr")
        )
    )

    assert "Heard as another language (fr) first" in drawing.shown[-1][3]


def test_the_number_on_a_substituted_box_is_the_delivered_languages_own() -> None:
    """The thing GitHub issue #101 is most likely to get wrong.

    German scored 0.80 and Swedish 0.15, and Swedish is delivered.  The box
    shows 15%, not the 83% that Swedish's share of the allowed set would be.  A
    rescaled number lies in exactly the direction that hides the dangerous case:
    issue #34's destroyed sentence was a wrong guess at 0.79, higher than a
    harmless mislabel at 0.41.
    """
    presenter, drawing, _, _ = _parts()

    asyncio.run(
        presenter.present(
            _dictation(language="sv", confidence=0.15, substituted_from="de")
        )
    )

    _text, note, _buttons, _mark = drawing.shown[-1]
    assert note == "Swedish · 15% sure"


def test_an_ordinary_dictation_carries_no_substitution_mark() -> None:
    presenter, drawing, _, _ = _parts()

    asyncio.run(presenter.present(_dictation()))

    assert drawing.shown[-1][3] is None


def test_a_dictation_that_earned_both_marks_shows_both() -> None:
    """A German guess replaced by Swedish, cleaned by the Swedish prompt, whose
    numbers then moved.  Neither caution wins over the other."""
    presenter, drawing, _, _ = _parts()

    asyncio.run(
        presenter.present(
            _dictation(text="Vi ses halv tio.", language="sv", confidence=0.15,
                       substituted_from="de", numbers_changed=True)
        )
    )

    mark = drawing.shown[-1][3]
    assert box.NUMBERS_CHANGED in mark
    assert "Heard as another language (de) first" in mark


def test_the_substitution_is_said_first_of_the_two() -> None:
    """It is the more fundamental: it says these may be the wrong words
    altogether, where the number guard says two of the right words may be
    wrong."""
    presenter, drawing, _, _ = _parts()

    asyncio.run(
        presenter.present(
            _dictation(language="sv", confidence=0.15, substituted_from="de",
                       numbers_changed=True)
        )
    )

    lines = drawing.shown[-1][3].splitlines()
    assert "Heard as another language (de) first" in lines[0]
    assert lines[1] == box.NUMBERS_CHANGED


def test_the_substitution_mark_does_not_stop_the_copy_button_working() -> None:
    """It marks, it never refuses — the same shape as the number guard."""
    presenter, drawing, delivery, _ = _parts()

    async def go() -> None:
        await presenter.present(
            _dictation(text="god morgon", language="sv", confidence=0.15,
                       substituted_from="de")
        )
        drawing.press_copy()
        await asyncio.sleep(0)

    asyncio.run(go())

    assert delivery.copied == ["god morgon"]


def test_a_substitution_with_no_delivered_language_says_so_rather_than_guessing() -> None:
    """``None`` means the model said nothing, and the mark must not fill it in.

    Not reachable from ``tersio/route.py`` today — a substitution names the
    language it substituted to — but the box takes what it is given, and
    inventing a language here is the fabrication this tree's rules forbid.
    """
    presenter, drawing, _, _ = _parts()

    asyncio.run(
        presenter.present(
            _dictation(language=None, confidence=None, substituted_from="de")
        )
    )

    assert box.UNKNOWN_LANGUAGE in drawing.shown[-1][3]


def test_marks_answers_none_when_there_is_nothing_to_say() -> None:
    """An empty string would draw an empty row and make an unmarked box taller
    than it was before marks existed."""
    assert box.marks(_dictation()) is None


# ---------------------------------------------------------------------------
# The log line names the cautions the box carries (GitHub issue #348)
# ---------------------------------------------------------------------------

def _showing_line(
    dictation: FinishedDictation, caplog: pytest.LogCaptureFixture
) -> str:
    """The one INFO line a shown box leaves in the log."""
    presenter, _drawing, _delivery, _notifier = _parts()
    with caplog.at_level(logging.INFO, logger="tersio.box"):
        asyncio.run(presenter.present(dictation))
    lines = [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("showing ")
    ]
    assert len(lines) == 1, lines
    return lines[0]


def test_a_lost_microphone_is_logged_as_that_and_not_as_changed_numbers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A raw dictation has no number guard at all; before #348 any caution was
    logged as *the numbers changed in cleanup*."""
    line = _showing_line(
        _dictation(mode="raw", microphone_lost_after_s=4.0), caplog
    )

    assert line.endswith(" — cautions: microphone lost")
    assert "numbers changed" not in line


def test_several_cautions_are_named_in_the_order_the_box_shows_them(
    caplog: pytest.LogCaptureFixture,
) -> None:
    line = _showing_line(
        _dictation(substituted_from="de", numbers_changed=True), caplog
    )

    assert line.endswith(" — cautions: language substituted, numbers changed")


def test_a_recording_too_quiet_to_trust_is_logged_by_name(
    caplog: pytest.LogCaptureFixture,
) -> None:
    line = _showing_line(_dictation(too_quiet=True), caplog)

    assert line.endswith(" — cautions: too quiet")


def test_a_dictation_with_no_caution_logs_no_cautions(
    caplog: pytest.LogCaptureFixture,
) -> None:
    line = _showing_line(_dictation(), caplog)

    assert " — " not in line
    assert "cautions" not in line


# ---------------------------------------------------------------------------
# The other copy keys (GitHub issue #151, finding #174)
# ---------------------------------------------------------------------------
#
# ``GtkBox._key_pressed`` hands the press to ``tersio.desktop.copykeys.routed``
# and does nothing else with the decision, so these tests drive the same
# function the drawing does, with the GTK-free key values and masks.

from tersio.desktop import copykeys  # noqa: E402

_COPY_KEYS = {
    "Ctrl+C": (copykeys.KEY_C_LOWER, copykeys.CONTROL_MASK),
    "Super+C": (copykeys.KEY_C_LOWER, copykeys.SUPER_MASK),
    "Ctrl+Insert": (copykeys.KEY_INSERT, copykeys.CONTROL_MASK),
    "Ctrl+KP_Insert": (copykeys.KEY_KP_INSERT, copykeys.CONTROL_MASK),
    "Copy": (copykeys.KEY_XF86_COPY, 0),
}


def _press_key(
    drawing: FakeBox, name: str, whole: str, selection: str | None = None
) -> None:
    """What ``GtkBox._key_pressed`` does with a press, minus the GTK buffer."""
    keyval, state = _COPY_KEYS[name]
    key = copykeys.copy_key(keyval, state)
    assert key is not None, f"{name} was not recognised as a copy key"
    copykeys.routed(key, selection, lambda: whole)(drawing.shown[-1][2])()


def _outcome_of(tmp_path: Path, name: str, selection: str | None) -> tuple:
    tmp_path.mkdir()
    presenter, drawing, delivery, _, path = _judging_parts(tmp_path)

    async def go() -> None:
        await _show(presenter, drawing, "hela meningen", "stamp-1")
        _press_key(drawing, name, "hela meningen", selection)
        await _settle_all()

    asyncio.run(go())
    return (delivery.copied, drawing.hides, [j["verdict"] for j in _judged(path)])


@pytest.mark.parametrize("name", ["Super+C", "Ctrl+Insert", "Ctrl+KP_Insert", "Copy"])
def test_a_new_copy_key_with_nothing_selected_does_what_ctrl_c_does(
    tmp_path: Path, name: str
) -> None:
    outcome = _outcome_of(tmp_path / "key", name, None)
    assert outcome == _outcome_of(tmp_path / "ref", "Ctrl+C", None)
    assert outcome == (["hela meningen"], 1, ["copied"])


@pytest.mark.parametrize("name", ["Super+C", "Ctrl+Insert", "Ctrl+KP_Insert", "Copy"])
def test_a_new_copy_key_with_a_selection_takes_a_piece_the_way_ctrl_c_does(
    tmp_path: Path, name: str
) -> None:
    outcome = _outcome_of(tmp_path / "key", name, "meningen")
    assert outcome == _outcome_of(tmp_path / "ref", "Ctrl+C", "meningen")
    assert outcome == (["meningen"], 0, [])


def test_a_press_that_is_not_a_copy_key_is_not_routed() -> None:
    assert copykeys.copy_key(0x61, 0) is None
