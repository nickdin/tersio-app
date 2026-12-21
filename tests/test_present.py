"""The presenter's surface: the shape both callers are written against.

:class:`tersio.present.PastingPresenter`'s pasting and its focus guard are
driven where they matter, through a whole dictation, in
``tests/test_pipeline.py``.  What is checked here is the **surface** — that the
protocol has the states the daemon and the pipeline actually say, and that the
presenter Tersio ships answers all of them.

That is worth its own file because of how the gap this closes was found.
:meth:`~tersio.present.Presenter.ended` was missing from #38's surface and
nothing failed: with no overlay drawn, a dictation that ended with nothing cost
nothing.  It became the worst failure in the program the moment a sign went on
screen (GitHub issue #33).  A protocol nothing checks is a protocol that grows
holes like that one.
"""

from __future__ import annotations

import asyncio
import inspect

import surfaces

from tersio.present import (
    Delivered,
    FinishedDictation,
    PastingPresenter,
    Presenter,
    to_clipboard,
)

#: The surface, read off the protocol rather than typed out a second time.
#: ``test_the_surface_is_the_five_things_the_user_sees`` is what pins it to the
#: five names; everything below asks this set what they are.
SURFACE = {
    name
    for name in dir(Presenter)
    if not name.startswith("_") and inspect.isfunction(getattr(Presenter, name))
}


class FakeDelivery:
    """The clipboard and the keystroke, kept apart so a paste can be spotted."""

    def __init__(self) -> None:
        self.pasted: list[str] = []
        self.copied: list[str] = []

    async def deliver(self, text: str) -> None:
        self.pasted.append(text)

    async def copy(self, text: str) -> None:
        self.copied.append(text)


def test_the_surface_is_the_seven_things_the_user_sees() -> None:
    """Named one by one, so removing one has to be a decision.

    The list is the module docstring's, and it is what
    :mod:`tersio.daemon` and :mod:`tersio.pipeline` are written against.
    ``cleaning`` was the sixth, decided by GitHub issue #293 (2026-10-30);
    ``translating`` the seventh, by GitHub issue #560 (2026-12-04).
    """
    surface = {
        name
        for name in dir(Presenter)
        if not name.startswith("_") and inspect.isfunction(getattr(Presenter, name))
    }

    assert surface == {
        "listening", "transcribing", "cleaning", "translating", "present", "ended",
        "recorded",
    }


def test_the_presenter_tersio_ships_answers_the_whole_surface() -> None:
    """A presenter missing a state is a dictation that ends in an exception."""
    for name in ("listening", "transcribing", "present", "ended", "recorded"):
        assert callable(getattr(PastingPresenter, name)), name


def test_a_dictation_that_ended_with_nothing_costs_the_paster_nothing() -> None:
    """It has nothing on screen to take down, and it must not invent anything.

    In particular it must not reach the clipboard or the keyboard: a dictation
    that produced no text has no text to put anywhere, and a presenter that
    pasted an empty string here would wipe a selection the user still had.
    """
    delivery = FakeDelivery()
    presenter = PastingPresenter(delivery=delivery, focus=None)

    asyncio.run(presenter.ended())

    assert delivery.pasted == []
    assert delivery.copied == []


def test_the_states_the_paster_shows_nothing_for_never_raise() -> None:
    """All three are allowed to fail and none of them may.

    The callers catch a state that raises, because a sign is worth less than a
    sentence — but that tolerance is for a presenter that draws.  This one
    draws nothing, so there is nothing here that can go wrong, and a failure
    would mean something else did.
    """
    presenter = PastingPresenter(delivery=FakeDelivery(), focus=None)

    async def go() -> None:
        await presenter.listening()
        await presenter.transcribing()
        await presenter.ended()
        await presenter.recorded("20260824T101500.000+0200")
        await presenter.recorded(None)

    asyncio.run(go())


# ---------------------------------------------------------------------------
# The three roads a text can take
# ---------------------------------------------------------------------------

def test_a_delivery_that_says_nothing_about_the_box_is_not_a_box() -> None:
    """``boxed`` was added by GitHub issue #41 and defaults to False.

    Every ``Delivered`` written before that ticket says nothing about it, and
    all of them mean what they always meant: the text was pasted, or it was
    left on the clipboard.  A default of True would silently relabel the whole
    of the paster's history as boxed.
    """
    assert Delivered(pasted=True).boxed is False
    assert Delivered(pasted=False).boxed is False


def test_the_paster_never_reports_a_box() -> None:
    """It has none to report — it is the presenter the box replaced."""
    delivery = FakeDelivery()
    presenter = PastingPresenter(delivery=delivery, focus=None)

    delivered = asyncio.run(presenter.present(FinishedDictation("hej", "raw")))

    assert delivered.pasted is True
    assert delivered.boxed is False


def test_the_clipboard_road_never_reports_a_box_either() -> None:
    """``to_clipboard`` is the fallback every failure in the program takes."""
    delivered = asyncio.run(to_clipboard("hej", FakeDelivery()))

    assert delivered.pasted is False
    assert delivered.boxed is False


def test_every_presenter_tersio_ships_answers_the_whole_surface() -> None:
    """The real ones, found by reading ``tersio/`` rather than listed by hand.

    Three of the four are wrappers, and both callers catch whatever a presenter
    throws — so a wrapper that lost a state costs one swallowed
    ``AttributeError`` and a sign or a link that silently never happens, in
    shipped code.  Today that is :class:`~tersio.present.PastingPresenter`, the
    :class:`~tersio.present.Presenter` protocol itself,
    :class:`tersio.overlay.OverlayPresenter`, :class:`tersio.box.BoxPresenter`
    and :class:`tersio.daemon._ClipboardOnlyPresenter`.

    **They were listed by hand until GitHub issue #76** and are discovered now,
    so the next presenter is covered the day it is written rather than the day
    somebody remembers this list.  The argument for the hand list was that
    discovery misses a wrapper that overrides one state and inherits four; what
    answers it is :func:`surfaces.answering`, which folds a base class defined
    in the same file into the class that names it and checks — rather than
    skips — a class whose base it cannot see.
    """
    assert surfaces.incomplete(surfaces.package_files(), "present", SURFACE) == {}


def test_every_fake_presenter_in_the_suite_answers_the_whole_surface() -> None:
    """A fake missing a state is a test that passes while checking nothing.

    Both callers catch whatever the presenter throws, so a fake that has lost a
    method does not fail — it logs one swallowed ``AttributeError`` and reports
    success.  ``tests/test_no_cleanup_key.py`` stood that way for a day
    (GitHub issue #61), and the reason it could is that the presenter grew
    :meth:`~tersio.present.Presenter.ended` on 2026-08-24 while the fakes were
    completed one file at a time.  This is what makes the next such gap a
    failure instead of a log line.

    The files are read rather than imported, so nothing here starts a fake's
    module or its threads.  :mod:`surfaces` is where that reading lives, and its
    docstring says what folding a base class in does and does not guarantee.
    """
    assert surfaces.incomplete(surfaces.test_files(), "present", SURFACE) == {}
