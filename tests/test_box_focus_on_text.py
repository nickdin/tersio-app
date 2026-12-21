"""#444: every box puts the keys on its text field, whatever was clicked before.

The box is one window, shown again for every dictation.  A click on one of its
buttons (Dismiss, Copy, thumbs-down) moves the window's focus onto that button,
as GTK does for any button clicked, and the focus stays there while the window
is hidden.  Before this fix the next box came up with the keys on that button:
typed letters reached neither the box's text nor the window behind it, and it
stayed so until Tersio restarted.  Measured on the laptop on 2026-12-04 with
Tersio's real ``GtkBoxOnDemand``, a real click on Dismiss through ``wlrctl``,
and keys through ``wtype``: the focus widget went from ``TextView`` to
``Button`` and stayed ``Button`` on the next box, whose text was unchanged.

The real ``GtkBox._show_now``, cut out of the drawing and run over the fake
widgets of ``tests/test_abandoned_draw_restores.py``.
"""

from __future__ import annotations

from test_abandoned_draw_restores import _buttons, _real_drawing

from tersio import box


def _show(drawing, text: str) -> None:  # noqa: ANN001
    drawing._show_now(text, "note", None, _buttons(text), box.ShowTicket())


def test_a_box_shown_after_a_button_was_clicked_puts_the_keys_on_its_text() -> None:
    """The break: a show that leaves the window's focus where it was, as before
    this fix.  The focus is then still the clicked button, and this turns red."""
    drawing, window = _real_drawing()
    _show(drawing, "the first")
    window.focus = "the Dismiss button, clicked"
    drawing._hide_now()

    _show(drawing, "the second")

    assert window.visible
    assert window.focus is drawing._text


def test_a_box_replacing_a_standing_one_puts_the_keys_on_its_text() -> None:
    """The same break, on the road where the box is still up when the next
    dictation's text arrives (no hide in between)."""
    drawing, window = _real_drawing()
    _show(drawing, "the first")
    window.focus = "the Copy button, clicked"

    _show(drawing, "the second")

    assert window.focus is drawing._text


def test_the_keys_are_on_the_text_before_the_window_is_presented() -> None:
    """The focus is set before the window maps, so the first key typed into a
    new box already goes to the text.  The break: setting it after
    ``present``, which this turns red on."""
    drawing, window = _real_drawing()
    window.focus = "a button"
    seen: list = []
    real_present = window.present

    def present() -> None:
        seen.append(getattr(window, "focus", None))
        real_present()

    window.present = present

    _show(drawing, "text")

    assert seen == [drawing._text]
