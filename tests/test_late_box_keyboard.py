"""A box drawn after its show was given up on must not hold the keyboard.

GitHub issue #103.  :meth:`tersio.box.BoxPresenter.present` waits a bounded
time for the drawing to confirm a box, and on a timeout it rolls its box
number back and puts the text on the clipboard.  A GTK thread that was merely
slow then used to draw the box anyway — over the box standing on screen, with
a number neither button accepts, and (since issue #42) with exclusive keyboard
interactivity, so the user could not type into any other window.

The fix is one decision, made where the drawing and the giving-up meet:
:class:`tersio.box.ShowTicket`.  Giving up on a show *abandons* its ticket,
and the drawing, which must ``claim`` the ticket before it touches the window,
is refused.  Nothing is drawn, nothing takes the keyboard, and the standing
box — whose sentence nobody has copied — is left exactly as it was.

The drawing itself (``tersio/desktop/layershell.py``) cannot be imported here,
so what is driven is the ticket, and a :class:`TicketedBox` that obeys the
same contract the real drawing does; the real drawing's half is checked by
reading it as text, the way ``tests/test_box.py`` checks its keyboard rules.
"""

from __future__ import annotations

import ast
import asyncio
import threading
from pathlib import Path

from test_box import FakeDelivery, FakeNotifier, _dictation

# The stubbed toolkit's fixtures, used by name as tests/test_input_region_idle.py does.
from tests.test_input_region import module, on_the_spot  # noqa: F401
from tersio import box

_DRAWING = Path(__file__).parent.parent / "tersio" / "desktop" / "layershell.py"

#: Short enough that a test waiting for a show to be given up on is quick.
GIVE_UP_S = 0.05


class TicketedBox:
    """A drawing that works the way ``GtkBox`` does, with a queue by hand.

    ``show`` queues a draw and returns the ticket's confirmation; the draw runs
    when the test calls :meth:`run_queue`, which is the GTK thread getting
    round to it.  ``autorun`` makes the queue run at once — a drawing with
    nothing slow about it.  What the window holds is written down in
    :attr:`text` and :attr:`keyboard`.
    """

    def __init__(self, *, autorun: bool = True) -> None:
        self.autorun = autorun
        self.text: str | None = None
        self.keyboard = False
        self._queue: list = []

    def show(self, text, note, buttons, *, mark=None, layout=None):  # noqa: ANN001, ANN201
        ticket = box.ShowTicket()

        def draw() -> None:
            if not ticket.claim():
                return
            self.text = text
            self.keyboard = True
            ticket.finish(True)

        self._queue.append(draw)
        if self.autorun:
            self.run_queue()
        self.buttons = buttons
        return ticket.confirm

    def hide(self) -> None:
        def take_down() -> None:
            self.keyboard = False
            self.text = None

        self._queue.append(take_down)

    def run_queue(self) -> None:
        queue, self._queue = self._queue, []
        for step in queue:
            step()


def _presenter(drawing: TicketedBox) -> box.BoxPresenter:
    return box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing
    )


# ---------------------------------------------------------------------------
# The ticket
# ---------------------------------------------------------------------------

def test_a_draw_that_starts_after_the_show_was_given_up_on_is_refused() -> None:
    ticket = box.ShowTicket()

    assert ticket.confirm(0.01) is False

    assert ticket.claim() is False, "a late draw was allowed to take the window"


def test_a_draw_that_lands_in_time_is_confirmed() -> None:
    ticket = box.ShowTicket()

    assert ticket.claim() is True
    ticket.finish(True)

    assert ticket.confirm(1.0) is True


def test_a_draw_that_failed_is_not_confirmed() -> None:
    ticket = box.ShowTicket()
    assert ticket.claim() is True
    ticket.finish(False)

    assert ticket.confirm(1.0) is False


def test_a_draw_already_under_way_at_the_timeout_is_waited_for_not_abandoned() -> None:
    """The window between the timeout and the give-up is the whole race.

    A draw that claimed the ticket just before the wait ran out is on screen
    within a few GTK calls; abandoning it then would be the original bug again,
    with the keyboard already taken.
    """
    ticket = box.ShowTicket()
    assert ticket.claim() is True  # the draw has begun, and is not finished
    finishing = threading.Timer(0.15, ticket.finish, args=(True,))
    finishing.start()

    answer = ticket.confirm(0.1)  # runs out while the draw is still under way
    finishing.join()

    assert answer is True


# ---------------------------------------------------------------------------
# The presenter over a drawing that obeys the ticket
# ---------------------------------------------------------------------------

def test_a_late_draw_over_a_standing_box_does_not_replace_it_or_take_the_keyboard(
    monkeypatch,  # noqa: ANN001
) -> None:
    """Criterion 1 of #103: the box nobody can press must not hold the keyboard."""
    monkeypatch.setattr(box, "SHOW_TIMEOUT_S", GIVE_UP_S)
    drawing = TicketedBox()
    presenter = _presenter(drawing)

    async def go() -> None:
        first = await presenter.present(_dictation("first sentence"))
        assert first.boxed
        drawing.autorun = False
        second = await presenter.present(_dictation("second sentence"))
        assert not second.boxed, "the slow show was given up on: clipboard road"

    asyncio.run(go())
    drawing.run_queue()  # the GTK thread finally gets to the second draw

    assert drawing.text == "first sentence", "the late draw replaced the standing box"
    assert drawing.keyboard is True, "the standing box lost the keyboard it is owed"


def test_the_standing_box_still_answers_its_buttons_after_the_late_draw_is_refused(
    monkeypatch,  # noqa: ANN001
) -> None:
    """The sentence nobody has copied is never lost to fix this."""
    monkeypatch.setattr(box, "SHOW_TIMEOUT_S", GIVE_UP_S)
    drawing = TicketedBox()
    presenter = _presenter(drawing)

    async def go() -> None:
        await presenter.present(_dictation("first sentence"))
        standing_buttons = drawing.buttons
        drawing.autorun = False
        await presenter.present(_dictation("second sentence"))
        drawing.run_queue()
        standing_buttons.dismiss()

    asyncio.run(go())
    drawing.run_queue()

    assert drawing.text is None and drawing.keyboard is False, (
        "dismissing the standing box did not take it down"
    )


def test_a_late_draw_with_no_box_standing_draws_nothing_and_holds_no_keyboard(
    monkeypatch,  # noqa: ANN001
) -> None:
    monkeypatch.setattr(box, "SHOW_TIMEOUT_S", GIVE_UP_S)
    drawing = TicketedBox(autorun=False)
    presenter = _presenter(drawing)

    delivered = asyncio.run(presenter.present(_dictation("only sentence")))
    drawing.run_queue()

    assert not delivered.boxed
    assert drawing.text is None
    assert drawing.keyboard is False


def test_a_draw_in_time_still_takes_the_keyboard() -> None:
    """The ordinary box is untouched: exclusive keyboard while it is up."""
    drawing = TicketedBox()
    presenter = _presenter(drawing)

    delivered = asyncio.run(presenter.present(_dictation("a sentence")))

    assert delivered.boxed
    assert drawing.text == "a sentence" and drawing.keyboard is True


def test_a_press_on_a_box_a_newer_dictation_replaced_leaves_the_newer_one_up() -> None:
    """Criterion 2 of #103, the rule ``_dismiss``'s ``which`` check exists for."""
    drawing = TicketedBox()
    presenter = _presenter(drawing)

    async def go() -> None:
        await presenter.present(_dictation("old sentence"))
        old_buttons = drawing.buttons
        await presenter.present(_dictation("new sentence"))
        old_buttons.dismiss()

    asyncio.run(go())
    drawing.run_queue()

    assert drawing.text == "new sentence"
    assert drawing.keyboard is True


# ---------------------------------------------------------------------------
# The real drawing's half, read as text
# ---------------------------------------------------------------------------

def _gtk_box_method(name: str) -> ast.FunctionDef:
    tree = ast.parse(_DRAWING.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "GtkBox":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == name:
                    return item
    raise AssertionError(f"GtkBox.{name} is gone from {_DRAWING.name}")


def _call_lines(node: ast.AST, attr: str) -> list[int]:
    return [
        child.lineno
        for child in ast.walk(node)
        if isinstance(child, ast.Call)
        and (
            (isinstance(child.func, ast.Attribute) and child.func.attr == attr)
            or (isinstance(child.func, ast.Name) and child.func.id == attr)
        )
    ]


def test_the_real_drawing_claims_the_ticket_before_it_touches_the_window() -> None:
    show_now = _gtk_box_method("_show_now")

    claims = _call_lines(show_now, "claim")
    touches = _call_lines(show_now, "set_text") + _call_lines(
        show_now, "set_keyboard_mode"
    ) + _call_lines(show_now, "present")

    assert claims, "_show_now never asks whether its show was given up on"
    assert touches and max(claims) < min(touches), (
        "the drawing changed the window before checking its show was still wanted"
    )
    assert _call_lines(show_now, "finish"), "the ticket is never told the draw ended"


def test_the_real_drawing_hands_the_ticket_confirmation_to_the_presenter(
    on_the_spot,  # noqa: F811
) -> None:
    """``GtkBox.show`` returns the ticket's own confirmation, not one that says yes.

    GitHub issue #519.  This test used to read ``show`` as text and find a
    ``ShowTicket`` built somewhere in it; the tests that call ``show`` draw
    successfully and assert ``confirm(0.1) is True``, which a constant ``True``
    satisfies too.  Now ``show`` is called on the stubbed toolkit with an idle
    queue that drops the callback, which is what a GTK loop that has stopped
    looks like: the draw never runs, the box never comes up, and the
    confirmation must say so.

    **The break this catches:** ``GtkBox.show`` returning
    ``lambda _timeout: True`` in place of ``ticket.confirm``.  The presenter
    would then believe a box that never drew was drawn, and #103's give-up road
    (the clipboard and the rollback) would never run.
    """
    show = _gtk_box_method("show")

    assert _call_lines(show, "ShowTicket"), "GtkBox.show makes no ticket"

    queued: list[tuple] = []
    on_the_spot.GLib.idle_add = lambda func, *args: queued.append((func, args)) or 0

    confirm = on_the_spot.GtkBox().show("Some text", "sv 0.99", object())

    assert queued, "show queued no drawing on the GTK thread, so there was nothing to drop"
    assert confirm(0.1) is False, (
        "the confirmation said the box was drawn although the draw never ran"
    )
