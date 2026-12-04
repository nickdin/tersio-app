"""#244 and #259: a draw that does not end as a shown box never costs the standing sentence.

#228 put the standing box back when the presenter abandoned a draw.  Two roads
were left:

* #244 — a draw that *raises* partway (the widgets are overwritten, then
  ``present`` or the keyboard call fails) ended neither shown nor abandoned, so
  the window kept the new text wired to buttons the presenter refuses.
* #259 — a standing box that could not be *read* was treated like no box at all,
  so an abandoned draw took the unreadable box down, losing its sentence.  Now a
  box that cannot be read is not drawn over: the show reports not shown and the
  presenter's clipboard road carries the new text.

Built on the fake-drawing seam of ``tests/test_abandoned_draw_restores.py``: the
real ``GtkBox`` methods run over fake widgets that keep their state.
"""

from __future__ import annotations

from test_abandoned_draw_restores import _buttons, _real_drawing

from tersio import box


def _stand(drawing, standing) -> None:  # noqa: ANN001
    """Draw "text A" and let the user edit it, the way the other file does."""
    drawing._show_now("text A", "note A", "mark A", standing, box.ShowTicket())
    drawing._text.get_buffer().set_text("text A, edited by the user")


def _abandoned(ticket: box.ShowTicket) -> None:
    """The presenter gives up on this show while its draw is under way."""
    real_finish = ticket.finish

    def finish_after_both_waits(shown: bool) -> bool:
        ticket.confirm(0)
        ticket.confirm(0)
        return real_finish(shown)

    ticket.finish = finish_after_both_waits  # type: ignore[method-assign]


def _raising(what: str):  # noqa: ANN202
    def raise_it(*_args, **_kwargs) -> None:  # noqa: ANN002, ANN003
        raise RuntimeError(what)

    return raise_it


def _assert_standing_box_is_back(drawing, window, standing) -> None:  # noqa: ANN001
    assert window.visible, "no box on screen: the standing sentence is gone"
    assert drawing._text.get_buffer().text == "text A, edited by the user"
    assert drawing._note.get_text() == "note A"
    assert drawing._mark.get_text() == "mark A"
    assert drawing._mark.get_visible() is True
    assert drawing._buttons is standing, "the buttons act on the wrong dictation"
    assert window.keyboard == "EXCLUSIVE"


# ---------------------------------------------------------------------------
# #244 — a draw that raises
# ---------------------------------------------------------------------------

def test_a_draw_that_raises_in_present_puts_the_standing_box_back() -> None:
    drawing, window = _real_drawing()
    standing = _buttons("A")
    _stand(drawing, standing)

    window.present = _raising("present failed")  # type: ignore[method-assign]
    second = box.ShowTicket()
    drawing._show_now("text B", "note B", None, _buttons("B"), second)

    _assert_standing_box_is_back(drawing, window, standing)
    assert second.confirm(0) is False, "a draw that raised was reported shown"


def test_a_draw_that_raises_before_the_keyboard_call_puts_the_standing_box_back() -> None:
    drawing, window = _real_drawing()
    standing = _buttons("A")
    _stand(drawing, standing)

    real_set_text = drawing._note.set_text
    calls = []

    def fail_once(text: str) -> None:
        calls.append(text)
        if len(calls) == 1:
            raise RuntimeError("note failed")
        real_set_text(text)

    drawing._note.set_text = fail_once  # type: ignore[method-assign]
    drawing._show_now("text B", "note B", None, _buttons("B"), box.ShowTicket())

    # The second draw overwrote the text before the note raised, so the restore
    # has to put the text back as well as the buttons.
    assert drawing._text.get_buffer().text == "text A, edited by the user"
    assert drawing._note.get_text() == "note A"
    assert drawing._buttons is standing
    assert window.visible
    assert window.keyboard == "EXCLUSIVE"


def test_a_draw_that_raises_with_no_box_standing_takes_the_window_down() -> None:
    drawing, window = _real_drawing()
    window.present = _raising("present failed")  # type: ignore[method-assign]

    drawing._show_now("only B", "note", None, _buttons("B"), box.ShowTicket())

    assert not window.visible
    assert window.keyboard == "NONE", "a box nobody can press holds the keyboard"
    assert drawing._buttons is None
    assert drawing._text.get_buffer().text == ""


# ---------------------------------------------------------------------------
# #259 — a standing box that could not be read
# ---------------------------------------------------------------------------

def _unreadable(drawing) -> None:  # noqa: ANN001
    """Reading the standing box fails; the widgets themselves still work."""
    drawing._note.get_text = _raising("getter failed")  # type: ignore[method-assign]


def test_a_standing_box_that_cannot_be_read_is_not_drawn_over() -> None:
    drawing, window = _real_drawing()
    standing = _buttons("A")
    _stand(drawing, standing)
    _unreadable(drawing)

    second = box.ShowTicket()
    drawing._show_now("text B", "note B", None, _buttons("B"), second)

    assert window.visible
    assert drawing._text.get_buffer().text == "text A, edited by the user"
    assert drawing._buttons is standing, "the buttons act on the wrong dictation"
    assert window.keyboard == "EXCLUSIVE"
    assert second.confirm(0) is False, (
        "the presenter was told the new text is on screen; it is not"
    )


def test_a_standing_box_that_cannot_be_read_survives_an_abandoned_draw() -> None:
    drawing, window = _real_drawing()
    standing = _buttons("A")
    _stand(drawing, standing)
    _unreadable(drawing)

    second = box.ShowTicket()
    _abandoned(second)
    drawing._show_now("text B", "note B", None, _buttons("B"), second)

    assert window.visible, "the unreadable box was taken down with its sentence"
    assert drawing._text.get_buffer().text == "text A, edited by the user"
    assert drawing._buttons is standing
    assert window.keyboard == "EXCLUSIVE"


def test_an_abandoned_draw_with_no_box_standing_still_takes_the_window_down() -> None:
    """#220 unchanged: only an unreadable box is exempt from being hidden."""
    drawing, window = _real_drawing()
    ticket = box.ShowTicket()
    _abandoned(ticket)

    drawing._show_now("only B", "note", None, _buttons("B"), ticket)

    assert not window.visible
    assert window.keyboard == "NONE"
    assert drawing._buttons is None
