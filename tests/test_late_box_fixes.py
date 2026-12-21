"""Findings #213, #215 and #220 against #103: a late box must not hold the keyboard.

#103 made :class:`tersio.box.ShowTicket` the place where the presenter's
giving-up and the drawing meet.  Three holes were found in it afterwards:

* #220 — a draw already *claimed* when the presenter's wait ran out was waited
  for once more, and if it was still unfinished it later landed with the
  keyboard raised, under a show the presenter had already rolled back.
* #215 — the only test of the real drawing checked that ``_show_now`` *calls*
  ``claim()``, so it passed a ``_show_now`` that ignores the answer.
* #213 — the no-box-standing test checked only the end state, which the code
  before #103 also reached (it drew the box and then hid it).

The GTK drawing cannot be imported here, so its ``_show_now`` is cut out of
``tersio/desktop/layershell.py`` as text and run against a namespace that
records window calls instead of making them.
"""

from __future__ import annotations

import ast
import asyncio
import textwrap
import threading
from pathlib import Path
from unittest.mock import MagicMock

from test_box import FakeDelivery, FakeNotifier, _dictation

from tersio import box

_DRAWING = Path(__file__).parent.parent / "tersio" / "desktop" / "layershell.py"

GIVE_UP_S = 0.05


class RecordingBox:
    """A drawing that obeys the ticket the way ``GtkBox`` does, and keeps a history.

    ``events`` is every window change in order, so a test can tell *never drawn*
    from *drawn, then taken down* — the end state is the same, the flash is not.
    ``stall`` is a draw that has claimed its ticket and is held up mid-draw until
    the test lets it go.
    """

    def __init__(self) -> None:
        self.events: list[str] = []
        self.keyboard = False
        self.text: str | None = None
        self._queue: list = []
        self.buttons = None

    def show(self, text, note, buttons, *, mark=None, layout=None):  # noqa: ANN001, ANN201
        ticket = box.ShowTicket()
        self.buttons = buttons
        self.pending_ticket = ticket

        def draw() -> None:
            if not ticket.claim():
                return
            self.events.append("draw")
            self.text, self.keyboard = text, True
            if ticket.finish(True) is False:
                self._take_down()

        self._queue.append(draw)
        return ticket.confirm

    def hide(self) -> None:
        self._queue.append(self._take_down)

    def _take_down(self) -> None:
        self.events.append("down")
        self.text, self.keyboard = None, False

    def run_queue(self) -> None:
        queue, self._queue = self._queue, []
        for step in queue:
            step()


def _presenter(drawing: RecordingBox) -> box.BoxPresenter:
    return box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing
    )


# ---------------------------------------------------------------------------
# #220 — a claimed draw that outlasts both waits
# ---------------------------------------------------------------------------

def test_a_claimed_draw_that_outlasts_both_waits_is_told_and_takes_itself_down() -> None:
    ticket = box.ShowTicket()
    assert ticket.claim() is True  # the draw began and is stuck mid-draw

    assert ticket.confirm(0.01) is False, "the presenter gave up on this show"
    wanted = ticket.finish(True)  # the GTK thread finally gets through

    assert wanted is False, (
        "a draw the presenter gave up on was told it is still wanted, so it "
        "stays up holding the keyboard under a rolled-back show"
    )


def test_a_draw_finishing_in_time_is_told_it_is_wanted() -> None:
    ticket = box.ShowTicket()
    ticket.claim()
    timer = threading.Timer(0.02, ticket.finish, args=(True,))
    timer.start()

    assert ticket.confirm(1.0) is True
    timer.join()


def test_the_presenter_and_the_window_agree_after_a_claimed_draw_stalls_past_both_waits(
    monkeypatch,  # noqa: ANN001
) -> None:
    monkeypatch.setattr(box, "SHOW_TIMEOUT_S", GIVE_UP_S)
    drawing = RecordingBox()
    presenter = _presenter(drawing)
    gate = threading.Event()

    real_show = drawing.show

    def show_with_a_stalled_draw(text, note, buttons, *, mark=None):  # noqa: ANN001, ANN201
        confirm = real_show(text, note, buttons, mark=mark)
        ticket = drawing.pending_ticket
        queue_draw = drawing._queue.pop()

        def stalled() -> None:
            assert ticket.claim() is True
            gate.wait(5)  # mid-draw, past both of the presenter's waits
            drawing.events.append("draw")
            drawing.text, drawing.keyboard = text, True
            if ticket.finish(True) is False:
                drawing._take_down()

        threading.Thread(target=stalled, daemon=True).start()
        del queue_draw
        return confirm

    drawing.show = show_with_a_stalled_draw  # type: ignore[method-assign]

    delivered = asyncio.run(presenter.present(_dictation("a sentence")))
    gate.set()
    for _ in range(100):
        if "down" in drawing.events:
            break
        threading.Event().wait(0.01)

    assert not delivered.boxed, "the presenter took the clipboard road"
    assert drawing.keyboard is False, "the late box holds the keyboard"
    assert drawing.text is None


def test_the_real_drawing_gives_the_keyboard_back_when_finish_says_not_wanted() -> None:
    show_now, calls = _real_show_now()
    ticket = MagicMock()
    ticket.claim.return_value = True
    ticket.finish.return_value = False
    me = MagicMock()

    show_now(me, "t", "n", None, MagicMock(), ticket)

    me._hide_now.assert_called_once_with()


def test_the_real_drawing_stays_up_when_finish_says_wanted() -> None:
    show_now, calls = _real_show_now()
    ticket = MagicMock()
    ticket.claim.return_value = True
    ticket.finish.return_value = True
    me = MagicMock()

    show_now(me, "t", "n", None, MagicMock(), ticket)

    me._hide_now.assert_not_called()
    assert "set_keyboard_mode" in calls


# ---------------------------------------------------------------------------
# #215 — the real drawing obeys claim()'s answer
# ---------------------------------------------------------------------------

def _real_show_now():  # noqa: ANN202
    """``GtkBox._show_now`` compiled alone, with the GTK names replaced by recorders."""
    source = _DRAWING.read_text(encoding="utf-8")
    tree = ast.parse(source)
    node = next(
        item
        for cls in tree.body
        if isinstance(cls, ast.ClassDef) and cls.name == "GtkBox"
        for item in cls.body
        if isinstance(item, ast.FunctionDef) and item.name == "_show_now"
    )
    text = textwrap.dedent(ast.get_source_segment(source, node))
    calls: list[str] = []
    layer_shell = MagicMock()
    layer_shell.set_keyboard_mode.side_effect = lambda *a, **k: calls.append(
        "set_keyboard_mode"
    )
    namespace = {
        "GLib": MagicMock(SOURCE_REMOVE=False),
        "Gtk4LayerShell": layer_shell,
        "logger": MagicMock(),
        # The fade (#401) is not what these tests are about.
        "_animations_on": lambda: False,
    }
    exec(compile(text, str(_DRAWING), "exec"), namespace)  # noqa: S102
    return namespace["_show_now"], calls


def test_the_real_drawing_draws_nothing_when_claim_says_no() -> None:
    show_now, calls = _real_show_now()
    ticket = box.ShowTicket()
    ticket.confirm(0)  # the presenter gave up before the draw began
    me = MagicMock()

    show_now(me, "late sentence", "note", None, MagicMock(), ticket)

    assert calls == [], "the keyboard was raised for a show that was given up on"
    me._window.present.assert_not_called()
    me._text.get_buffer().set_text.assert_not_called()
    me._note.set_text.assert_not_called()


# ---------------------------------------------------------------------------
# #213 — no box standing: never drawn, not drawn and then taken down
# ---------------------------------------------------------------------------

def test_a_late_draw_with_no_box_standing_never_touches_the_window(
    monkeypatch,  # noqa: ANN001
) -> None:
    """Before #103 the late draw landed and was hidden after: same end state.

    The history is what differs — a drawn-then-hidden box flashes in the corner
    and raises the keyboard for as long as the hide takes to arrive.
    """
    monkeypatch.setattr(box, "SHOW_TIMEOUT_S", GIVE_UP_S)
    drawing = RecordingBox()
    presenter = _presenter(drawing)

    delivered = asyncio.run(presenter.present(_dictation("only sentence")))
    drawing.run_queue()  # the slow draw, then the presenter's own hide

    assert not delivered.boxed
    assert "draw" not in drawing.events, (
        "the late draw reached the window before being taken down"
    )
    assert drawing.keyboard is False
