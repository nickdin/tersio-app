"""The abandoned-draw sequences, checked with the fade on (GitHub issue #427).

Animations on is the default on both desktops, but the older harnesses that
check the abandoned-draw roads (#103, #220, #228, #244, #259, #281) —
``tests/test_abandoned_draw_restores.py`` and ``tests/test_late_box_fixes.py`` —
run with animations off and a leave that finishes at once.  Here the same
sequences run through the real ``_Motion`` with animations answering True and
the leave's 120 ms wait held until the test lets it run.

For every sequence that ends with the box down: the keyboard is back and the
buttons are gone at once; the window is still up, and still holds its text,
while the wait runs; and only after the timers run is the window hidden and the
text cleared.  ``layershell.py`` is loaded from source over the stubs of
``tests/test_sign_motion.py`` and ``tests/test_fade.py``; nothing opens a window.
"""

from __future__ import annotations

import pytest

from tests.test_abandoned_draw_restores import FakeLabel, FakeTextView
from tests.test_fade import _show, box  # noqa: F401  (fixture)
from tests.test_sign_motion import sign_module  # noqa: F401  (fixture)
from tersio.box import Buttons, ShowTicket


@pytest.fixture(autouse=True)
def _a_box_that_remembers_what_it_holds(box) -> None:  # noqa: F811
    """Give the box's text, note and mark a memory, and the window its answer.

    ``tests/test_fade.py``'s box has stand-ins for these; the abandoned-draw
    roads read them back (the standing box) and the leave clears them, so they
    have to keep what they are given.
    """
    box._text = FakeTextView()
    box._note = FakeLabel()
    box._mark = FakeLabel()
    box._mark.visible = False
    window = box._window
    window.get_visible = lambda: window.visible


def _keyboard(box) -> str:  # noqa: F811
    """The keyboard mode last asked for."""
    return [mode for kind, mode in box.log if kind == "keyboard"][-1]


def _buttons(gone=lambda: None) -> Buttons:
    return Buttons(
        copy=lambda _t: None, dismiss=lambda: None, wrong=lambda: None,
        take_part=lambda _t: None, gone=gone,
    )


def _given_up_after_the_draw_began(ticket: ShowTicket) -> None:
    """Make the presenter give up on *ticket* while its draw is under way (#220, #228)."""
    real_finish = ticket.finish

    def finish_after_both_waits(shown: bool) -> bool:
        ticket.confirm(0)
        ticket.confirm(0)
        return real_finish(shown)

    ticket.finish = finish_after_both_waits  # type: ignore[method-assign]


def _text(box) -> str:  # noqa: F811
    return box._text.get_buffer().text


def _assert_down_at_once_and_gone_after_the_wait(box, held: str) -> None:  # noqa: F811
    """The box is on its way out: keyboard back, buttons gone, the window held."""
    assert _keyboard(box) == "none", "the leaving box still holds the keyboard"
    assert box._buttons is None, "the leaving box still answers a press"
    assert box._window.visible, "the window went before the wait was over"
    assert _text(box) == held, "the text was cleared before the wait was over"
    assert len(box.module.timers) == 1, "no leave is waiting"
    box.module.run_the_timers()
    assert not box._window.visible, "the leave ended with the window still up"
    assert _text(box) == "", "the text was kept after the window went"
    assert box.module.timers == {}


# ---------------------------------------------------------------------------
# #220, #228: a claimed draw the presenter gave up on
# ---------------------------------------------------------------------------


def test_an_abandoned_draw_with_no_standing_box_leaves_by_the_wait(box) -> None:  # noqa: F811
    ticket = ShowTicket()
    _given_up_after_the_draw_began(ticket)
    box._show_now("only B", "note", None, _buttons(), ticket)
    _assert_down_at_once_and_gone_after_the_wait(box, "only B")


def test_an_abandoned_draw_over_a_standing_box_puts_it_back_and_leaves_no_wait(box) -> None:  # noqa: F811
    standing = _buttons()
    box._show_now("text A", "note A", "mark A", standing, ShowTicket())
    box._text.get_buffer().set_text("text A, edited by the user")
    box.module.run_the_timers()

    second = ShowTicket()
    _given_up_after_the_draw_began(second)
    box._show_now("text B", "note B", None, _buttons(), second)

    assert box._window.visible
    assert _text(box) == "text A, edited by the user"
    assert box._note.get_text() == "note A"
    assert box._mark.get_text() == "mark A"
    assert box._buttons is standing, "the buttons act on the wrong dictation"
    assert _keyboard(box) == "exclusive"
    assert box.module.timers == {}, "a restored box has a leave waiting to take it down"
    assert box._motion.leaving is False


def test_a_restored_box_is_taken_down_by_the_wait_when_it_is_dismissed_later(box) -> None:  # noqa: F811
    box._show_now("text A", "note A", None, _buttons(), ShowTicket())
    second = ShowTicket()
    _given_up_after_the_draw_began(second)
    box._show_now("text B", "note B", None, _buttons(), second)
    box._hide_now()
    _assert_down_at_once_and_gone_after_the_wait(box, "text A")


# ---------------------------------------------------------------------------
# #244: a draw that raises partway
# ---------------------------------------------------------------------------


def test_a_draw_that_raises_with_no_standing_box_is_down_at_once(box) -> None:  # noqa: F811
    def refuse(_text: str) -> None:
        raise RuntimeError("the mark could not be set")

    box._mark.set_text = refuse
    ticket = ShowTicket()
    box._show_now("half drawn", "note", "mark", _buttons(), ticket)
    # The draw failed before the window was ever presented, so there is nothing
    # on screen to fade: the box is down at once, with no wait left behind.
    assert box._buttons is None
    assert _keyboard(box) == "none"
    assert not box._window.visible
    assert _text(box) == ""
    assert box.module.timers == {}


def test_a_draw_that_raises_over_a_standing_box_puts_it_back(box) -> None:  # noqa: F811
    standing = _buttons()
    box._show_now("text A", "note A", "mark A", standing, ShowTicket())
    real_set_text = box._note.set_text
    failures = iter([True])

    def refuse_once(text: str) -> None:
        if next(failures, False):
            raise RuntimeError("the note could not be set")
        real_set_text(text)

    box._note.set_text = refuse_once
    box._show_now("text B", "note B", None, _buttons(), ShowTicket())

    assert box._window.visible
    assert _text(box) == "text A"
    assert box._buttons is standing
    assert _keyboard(box) == "exclusive"
    assert box.module.timers == {}


# ---------------------------------------------------------------------------
# #259: a standing box that cannot be read
# ---------------------------------------------------------------------------


def test_a_standing_box_that_cannot_be_read_is_left_standing(box) -> None:  # noqa: F811
    standing = _buttons()
    box._show_now("text A", "note A", None, standing, ShowTicket())

    def unreadable() -> str:
        raise RuntimeError("the note cannot be read")

    box._note.get_text = unreadable
    ticket = ShowTicket()
    box._show_now("text B", "note B", None, _buttons(), ticket)

    assert box._window.visible
    assert _text(box) == "text A", "the unreadable box was drawn over"
    assert box._buttons is standing
    assert _keyboard(box) == "exclusive"
    assert box.module.timers == {}, "an unreadable box was sent on its way out"


# ---------------------------------------------------------------------------
# #281: a standing box that cannot be put back
# ---------------------------------------------------------------------------


def test_a_box_that_cannot_be_put_back_leaves_by_the_wait_and_says_it_is_gone(box) -> None:  # noqa: F811
    told: list[str] = []
    box._show_now("text A", "note A", None, _buttons(lambda: told.append("gone")), ShowTicket())
    real_set_text = box._note.set_text
    calls = {"count": 0}

    def refuse_the_restore(text: str) -> None:
        # The draw's own call (1) and the abandonment's restore (2): the second fails.
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("the note could not be put back")
        real_set_text(text)

    box._note.set_text = refuse_the_restore
    second = ShowTicket()
    _given_up_after_the_draw_began(second)
    box._show_now("text B", "note B", None, _buttons(), second)

    assert told == ["gone"], "the presenter was not told the box went down"
    assert box._buttons is None
    assert _keyboard(box) == "none"
    assert box._window.visible, "the window went before the wait was over"
    assert len(box.module.timers) == 1
    box.module.run_the_timers()
    assert not box._window.visible


# ---------------------------------------------------------------------------
# #103: a given-up show arriving during a leave
# ---------------------------------------------------------------------------


def test_a_show_given_up_before_it_drew_does_not_stop_a_leave_in_progress(box) -> None:  # noqa: F811
    _show(box, "the first")
    box._hide_now()
    assert box._motion.leaving
    late = ShowTicket()
    late.confirm(0)  # the presenter gave up before the draw began
    box._show_now("too late", "note", None, _buttons(), late)

    assert box._motion.leaving, "a draw that never happened cancelled the leave"
    assert _keyboard(box) == "none"
    assert box._buttons is None
    box.module.run_the_timers()
    assert not box._window.visible, "the leave did not end with the window down"
    assert _text(box) == ""


def test_a_claimed_draw_given_up_during_a_leave_still_ends_with_the_window_down(box) -> None:  # noqa: F811
    _show(box, "the first")
    box._hide_now()
    ticket = ShowTicket()
    _given_up_after_the_draw_began(ticket)
    box._show_now("the second", "note", None, _buttons(), ticket)

    # The draw cancelled the old leave and the abandonment began a new one.
    assert _keyboard(box) == "none"
    assert box._buttons is None
    assert box._window.visible
    assert len(box.module.timers) == 1, "the abandoned draw left no leave, or two"
    box.module.run_the_timers()
    assert not box._window.visible, "the abandoned draw left the box on screen"
    assert _text(box) == ""
    assert box.module.timers == {}
