"""The sign's state machine, driven without a screen.

GitHub issue #33 asks for exactly this: *the state decisions are tested without
a screen, with the drawing behind an import seam in the shape*
``tersio/audio.py``'s ``_import_sounddevice`` *already uses*.  So every test
here hands :class:`tersio.overlay.OverlayPresenter` a :class:`FakeSign` that
writes down what it was asked to draw, and :func:`tersio.overlay._import_sign`
is replaced wherever the seam itself is what is being tested.  Nothing in this
file imports :mod:`tersio.desktop.layershell`, opens a window, or touches GTK.

What is being checked is the one thing the state machine is for: **the sign
tells the truth about the dictation the user is looking at**.  That is harder
than it sounds, because dictations overlap — the microphone is free the moment
the key is released — and the obvious implementation takes the sign down for
the dictation being spoken right now when an older one finishes.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from tersio import overlay
from tersio.present import Delivered, FinishedDictation


class FakeSign:
    """Records what would have been drawn, and draws nothing.

    *show_error* and *hide_error* make the drawing fall over, which is how the
    ticket's last acceptance criterion — *a failure to show the overlay never
    costs a dictation* — is checked rather than claimed.
    """

    def __init__(
        self,
        show_error: Exception | None = None,
        hide_error: Exception | None = None,
    ) -> None:
        self._show_error = show_error
        self._hide_error = hide_error
        #: Every call, in order: the words shown, or ``None`` for a hide.  One
        #: list rather than two, because the order between them is the thing
        #: that matters.
        self.drawn: list[str | None] = []

    def show(self, words: str) -> None:
        self.drawn.append(words)
        if self._show_error is not None:
            raise self._show_error

    def hide(self) -> None:
        self.drawn.append(None)
        if self._hide_error is not None:
            raise self._hide_error


class FakeInner:
    """The presenter the overlay wraps: records, delivers nothing, draws nothing."""

    def __init__(self, error: Exception | None = None) -> None:
        self._error = error
        self.calls: list[str] = []
        self.stamps: list[str | None] = []

    async def listening(self) -> None:
        self.calls.append("listening")

    async def transcribing(self) -> None:
        self.calls.append("transcribing")

    async def cleaning(self) -> None:
        self.calls.append("cleaning")

    async def translating(self) -> None:
        self.calls.append("translating")

    async def present(self, dictation: FinishedDictation) -> Delivered:
        self.calls.append("present")
        if self._error is not None:
            raise self._error
        return Delivered(pasted=True)

    async def ended(self) -> None:
        self.calls.append("ended")

    async def recorded(self, stamp: str | None) -> None:
        self.stamps.append(stamp)


def _dictation(text: str = "hej") -> FinishedDictation:
    return FinishedDictation(text=text, mode="raw")


def _parts(**kwargs) -> tuple[overlay.OverlayPresenter, FakeSign, FakeInner]:  # noqa: ANN003
    sign = FakeSign(**kwargs)
    inner = FakeInner()
    return overlay.OverlayPresenter(inner, sign), sign, inner


# ---------------------------------------------------------------------------
# One dictation, from the key to the text
# ---------------------------------------------------------------------------

def test_one_dictation_says_listening_then_transcribing_then_goes_away() -> None:
    """The whole of the ticket's first two acceptance criteria, in order."""
    presenter, sign, _ = _parts()

    async def go() -> None:
        await presenter.listening()
        await presenter.transcribing()
        await presenter.present(_dictation())

    asyncio.run(go())

    assert sign.drawn == [overlay.LISTENING, overlay.TRANSCRIBING, None]


def test_the_words_are_the_two_the_ticket_names() -> None:
    """Checked by value, because the sign is the only place they appear.

    A rename that reads well in code — ``RECORDING``, ``WORKING`` — would change
    what the user sees without changing a test, and what the user sees is what
    the ticket was written about.
    """
    assert overlay.LISTENING == "Listening"
    assert overlay.TRANSCRIBING == "Transcribing"


def test_everything_the_overlay_hears_reaches_the_presenter_underneath() -> None:
    """The overlay adds a sign; it takes nothing away."""
    presenter, _, inner = _parts()

    async def go() -> None:
        await presenter.listening()
        await presenter.transcribing()
        await presenter.present(_dictation())
        await presenter.recorded("20260824T101500.000+0200")

    asyncio.run(go())

    assert inner.calls == ["listening", "transcribing", "present"]
    assert inner.stamps == ["20260824T101500.000+0200"]


def test_the_delivery_the_presenter_underneath_reports_is_handed_straight_back() -> None:
    """The overlay is not allowed to change what became of the text."""
    sign = FakeSign()
    inner = FakeInner()
    presenter = overlay.OverlayPresenter(inner, sign)

    delivered = asyncio.run(presenter.present(_dictation()))

    assert delivered == Delivered(pasted=True)


# ---------------------------------------------------------------------------
# A dictation that ends with nothing
# ---------------------------------------------------------------------------

def test_a_dictation_that_ends_with_nothing_takes_the_sign_down() -> None:
    """The state the independent review of #38 found missing.

    Without it, dictating into a muted microphone leaves *Transcribing* on
    screen for ever: no text is coming and there is nothing to dismiss.
    """
    presenter, sign, inner = _parts()

    async def go() -> None:
        await presenter.listening()
        await presenter.transcribing()
        await presenter.ended()

    asyncio.run(go())

    assert sign.drawn == [overlay.LISTENING, overlay.TRANSCRIBING, None]
    assert inner.calls == ["listening", "transcribing", "ended"]


def test_a_dictation_that_never_reached_transcribing_still_takes_the_sign_down() -> None:
    """The daemon's own ending: a recording the microphone would not close.

    It happens while the sign still says *Listening*, which is a different
    place in the machine from the pipeline's two — and it has to work the same.
    """
    presenter, sign, _ = _parts()

    async def go() -> None:
        await presenter.listening()
        await presenter.ended()

    asyncio.run(go())

    assert sign.drawn == [overlay.LISTENING, None]


# ---------------------------------------------------------------------------
# Two dictations at once — the reason the overlay counts
# ---------------------------------------------------------------------------

def test_an_older_dictation_finishing_does_not_take_down_the_newer_ones_sign() -> None:
    """The failure a single on/off flag would have shipped.

    The user releases the key, starts talking again while the first sentence is
    still in the models, and the first one finishes.  With a flag the sign
    disappears and the dictation being spoken right now becomes invisible —
    which is the exact failure GitHub issue #56 measured at ten minutes long.
    """
    presenter, sign, _ = _parts()

    async def go() -> None:
        await presenter.listening()      # first dictation
        await presenter.transcribing()
        await presenter.listening()      # second dictation, spoken over the first
        await presenter.present(_dictation("the first sentence"))

    asyncio.run(go())

    assert sign.drawn == [overlay.LISTENING, overlay.TRANSCRIBING, overlay.LISTENING]
    assert None not in sign.drawn, "the sign came down while a dictation was live"


def test_the_sign_goes_away_when_the_last_of_two_dictations_ends() -> None:
    """And it does go away — the count is not a way of never taking it down."""
    presenter, sign, _ = _parts()

    async def go() -> None:
        await presenter.listening()
        await presenter.transcribing()
        await presenter.listening()
        await presenter.present(_dictation("the first sentence"))
        await presenter.transcribing()
        await presenter.present(_dictation("the second sentence"))

    asyncio.run(go())

    assert sign.drawn[-1] is None
    assert sign.drawn.count(None) == 1


def test_an_ending_with_no_beginning_is_said_out_loud(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The promise every caller owes, checked from the one place that can.

    A count that goes negative means some dictation was ended twice or ended
    without starting.  Nothing else in Tersio would ever notice; the sign is
    where it shows up, so this is where it is reported.  It is not fatal — the
    dictation on screen matters more than the bookkeeping — so the count is
    reset and the sign taken down.
    """
    presenter, sign, _ = _parts()

    with caplog.at_level(logging.ERROR, logger="tersio.overlay"):
        asyncio.run(presenter.ended())

    assert "a dictation ended that never started" in caplog.text
    assert sign.drawn == [None]

    # And it recovers: the next dictation is counted from zero, not from -1.
    async def go() -> None:
        await presenter.listening()
        await presenter.present(_dictation())

    asyncio.run(go())
    assert sign.drawn == [None, overlay.LISTENING, None]


# ---------------------------------------------------------------------------
# A failure to show the overlay never costs a dictation
# ---------------------------------------------------------------------------

def test_a_sign_that_cannot_be_drawn_never_costs_the_dictation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The ticket's last acceptance criterion, at the drawing end.

    The sign raises on every call.  The dictation goes all the way through, the
    presenter underneath is told everything it would have been told, and the
    breakage is in the log rather than swallowed (the tree's fail-loud rule).
    """
    sign = FakeSign(
        show_error=RuntimeError("the compositor went away"),
        hide_error=RuntimeError("the compositor went away"),
    )
    inner = FakeInner()
    presenter = overlay.OverlayPresenter(inner, sign)

    async def go() -> Delivered:
        await presenter.listening()
        await presenter.transcribing()
        return await presenter.present(_dictation())

    with caplog.at_level(logging.ERROR, logger="tersio.overlay"):
        delivered = asyncio.run(go())

    assert delivered == Delivered(pasted=True)
    assert inner.calls == ["listening", "transcribing", "present"]
    assert "the compositor went away" in caplog.text


def test_a_sign_that_cannot_be_taken_down_still_delivers_the_text() -> None:
    """Because :meth:`present` releases the sign before it delivers anything.

    If the release were allowed to raise, a broken sign would reach
    :mod:`tersio.pipeline`'s presenter-failed path and turn a paste the user
    asked for into a clipboard-only delivery.
    """
    sign = FakeSign(hide_error=RuntimeError("nope"))
    inner = FakeInner()
    presenter = overlay.OverlayPresenter(inner, sign)

    delivered = asyncio.run(presenter.present(_dictation()))

    assert delivered == Delivered(pasted=True)
    assert inner.calls == ["present"]


def test_the_sign_is_released_even_when_the_delivery_underneath_fails() -> None:
    """A paste that fell over must not leave the sign up for ever.

    The pipeline catches the failure and puts the text on the clipboard; the
    sign is already down by then, which is why :meth:`present` releases first.
    """
    sign = FakeSign()
    inner = FakeInner(error=RuntimeError("the keystroke failed"))
    presenter = overlay.OverlayPresenter(inner, sign)

    async def go() -> None:
        await presenter.listening()
        await presenter.present(_dictation())

    with pytest.raises(RuntimeError):
        asyncio.run(go())

    assert sign.drawn == [overlay.LISTENING, None]


# ---------------------------------------------------------------------------
# The seam, and what happens when there is nothing behind it
# ---------------------------------------------------------------------------

def test_wrap_puts_the_overlay_in_front_of_the_presenter_it_is_given() -> None:
    sign = FakeSign()
    inner = FakeInner()

    wrapped = overlay.wrap(inner, sign=sign)

    assert isinstance(wrapped, overlay.OverlayPresenter)
    asyncio.run(wrapped.listening())
    assert sign.drawn == [overlay.LISTENING]


def test_a_machine_that_cannot_draw_gets_tersio_without_the_sign(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The system package is missing, so Tersio starts anyway and says so.

    Refusing to start over a sign would be worse than either alternative: the
    hotkeys, the transcription and the delivery all work without one.
    """
    def _no_sign() -> type:
        raise overlay.OverlayError("no gir1.2-gtk4layershell-1.0 here")

    monkeypatch.setattr(overlay, "_import_sign", _no_sign)
    inner = FakeInner()

    with caplog.at_level(logging.ERROR, logger="tersio.overlay"):
        wrapped = overlay.wrap(inner)

    assert wrapped is inner
    assert "no gir1.2-gtk4layershell-1.0 here" in caplog.text
    assert "without the overlay" in caplog.text


def test_a_sign_that_fails_to_build_in_some_other_way_is_also_survived(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Not every failure behind the seam is one this module named.

    ``OverlayError`` covers the ones with a fix in them.  Anything else — GTK
    falling over on a display that exists but will not talk — must cost the
    same thing, which is a sign and not a Tersio.
    """
    class _Exploding:
        def __init__(self) -> None:
            raise RuntimeError("GTK died on the way up")

    monkeypatch.setattr(overlay, "_import_sign", lambda: _Exploding)
    inner = FakeInner()

    with caplog.at_level(logging.ERROR, logger="tersio.overlay"):
        wrapped = overlay.wrap(inner)

    assert wrapped is inner
    assert "GTK died on the way up" in caplog.text


def test_the_seam_names_the_command_that_fixes_a_missing_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In the shape ``tersio/audio.py``'s PortAudio failure already uses.

    The import is forced to fail the way a missing typelib does.  What matters
    is that what comes out carries the ``apt install`` line: this is the failure
    a user meets on a machine missing one system package, and a traceback does
    not tell them which.
    """
    import builtins

    real_import = builtins.__import__

    def _fail(name: str, *rest):  # noqa: ANN002, ANN202
        if name == "tersio.desktop.layershell":
            raise ValueError("Namespace Gtk4LayerShell not available")
        return real_import(name, *rest)

    monkeypatch.setattr(builtins, "__import__", _fail)

    with pytest.raises(overlay.OverlayError) as caught:
        overlay._import_sign()

    assert "gir1.2-gtk4layershell-1.0" in str(caught.value)
    assert "sudo apt install" in str(caught.value)


def test_nothing_in_the_test_suite_imports_the_drawing() -> None:
    """The seam is only a seam if the tests stay on this side of it.

    :mod:`tersio.desktop.layershell` imports ``gi`` and calls ``gi.require_version`` at
    module level, so importing it on a machine without the system packages is
    an error and importing it on a machine with them starts a GTK thread.  A
    test that reached for it would do one or the other, and neither belongs in
    a suite that finishes in a second.
    """
    import sys

    assert "tersio.desktop.layershell" not in sys.modules
