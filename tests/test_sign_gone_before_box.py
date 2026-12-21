"""#444: on Hyprland the sign is gone before the box appears, or the box loses the keyboard.

An on-demand layer surface is given the keyboard when it maps, and keeps it only
until Hyprland next works out what is under the pointer.  With focus following
the mouse (Hyprland's ``input:follow_mouse = 1``, Omarchy's setting), that
re-check hands the keyboard to the window under the pointer.  Every layer
surface that unmaps runs that re-check, and Tersio's sign is still fading out
(:data:`LEAVE_MS`, #401) when the box maps: the sign went 120 ms later and took
the box's keyboard with it.  Measured on the laptop on 2026-12-04, Hyprland
0.56.2, with two probe surfaces: sign unmapped after the box mapped, the keys
went to the window behind; sign unmapped first, or in the same step, the keys
went to the box.

So an on-demand box, as it is shown, ends every *other* surface's waiting leave
at once.  KDE's exclusive box leaves the sign's fade alone: KWin was never
measured, and the ticket keeps KDE as it was.

``layershell.py`` is loaded from source over the behaving stubs of
``tests/test_sign_motion.py`` and ``tests/test_fade.py``, with the real
``_Motion``, ``GtkSign`` and ``GtkBox``.  A real compositor is the laptop
hand-drive in ``docs/acceptance-queue.md``.
"""

from __future__ import annotations

import pytest

from tests.test_fade import _show, box  # noqa: F401  (fixture)
from tests.test_sign_motion import sign, sign_module  # noqa: F401  (fixtures)
from tersio.box import Buttons


def _on_demand(box) -> None:  # noqa: ANN001, F811
    box.module.Gtk4LayerShell.KeyboardMode.ON_DEMAND = "on_demand"
    box._keyboard_on_demand = True


def _logged(sign, box) -> list:  # noqa: ANN001, F811
    """The sign's window going and the box's window arriving, in order."""
    order: list[str] = []
    real_set_visible = sign._window.set_visible
    real_present = box._window.present

    def set_visible(value: bool) -> None:
        if not value:
            order.append("sign gone")
        real_set_visible(value)

    def present() -> None:
        order.append("box presented")
        real_present()

    sign._window.set_visible = set_visible
    box._window.present = present
    return order


def _a_leaving_sign(sign) -> None:  # noqa: ANN001, F811
    sign._show_now("Cleaning")
    sign._hide_now()
    assert sign._window.visible and sign.module.timers, "the sign is not leaving"


def test_on_hyprland_a_sign_still_leaving_is_gone_before_the_box_appears(sign, box) -> None:  # noqa: F811
    """The break: the sign's leave left to its own timer, as before this fix.

    The sign is then still mapped when the box is presented, and goes 120 ms
    later; this test turns red on ``order`` and on the sign still visible.
    """
    _on_demand(box)
    _a_leaving_sign(sign)
    order = _logged(sign, box)

    _show(box)

    assert order == ["sign gone", "box presented"], order
    assert not sign._window.visible
    assert ("keyboard", "on_demand") in box.log
    box.module.run_the_timers()
    assert box._window.visible, "a timer left behind took the box down"


def test_on_kde_the_signs_leave_keeps_its_wait(sign, box) -> None:  # noqa: F811
    """Guard: the exclusive box does not cut the sign's fade short.

    The break it catches: ending every leave whatever the desktop, which would
    change KDE, never measured with this.
    """
    _a_leaving_sign(sign)
    order = _logged(sign, box)

    _show(box)

    assert order == ["box presented"], order
    assert sign._window.visible, "the sign's fade was cut short on KDE"
    sign.module.run_the_timers()
    assert not sign._window.visible


def test_a_sign_that_is_up_and_not_leaving_is_left_alone(sign, box) -> None:  # noqa: F811
    """Guard: only a waiting leave is ended.  A sign still up for a newer
    dictation (the overlay's count, ``tersio/overlay.py``) stays up.

    The break it catches: taking down every surface rather than ending leaves.
    """
    _on_demand(box)
    sign._show_now("Listening")

    _show(box)

    assert sign._window.visible, "a sign another dictation still holds was taken down"


def test_the_boxs_own_leave_is_not_ended_by_its_own_show(box) -> None:  # noqa: F811
    """A box shown while it is fading out keeps its new text.

    The break: ending the box's *own* leave too.  Its finish (``_take_down``)
    clears the note and hides the mark the show has just set, so this turns
    red on the note.
    """
    _on_demand(box)
    _show(box, "the first")
    box._hide_now()
    assert box.module.timers, "the box is not leaving"
    buttons = Buttons(
        copy=lambda _t: None, dismiss=lambda: None, wrong=lambda: None,
        take_part=lambda _t: None, gone=lambda: None,
    )

    box._show_now("the second", "en", "a caution", buttons, box.module.ShowTicket())

    assert box._note.text == "en"
    assert box._mark.visible is True
    assert box._window.visible
