"""The box and the sign fade in and out (GitHub issue #401).

``docs/design/handoff.md``, code change 5: the entering class goes on before
the first frame and off on the next; to leave, the class goes on again, there
is a 120 ms wait, and then the window is hidden.  With the desktop's animations
off everything appears and goes at once.  The box gives the keyboard back
*before* the wait, and a show that arrives during a leave cancels the leave.

``layershell.py`` is loaded from source over the behaving stubs of
``tests/test_sign_motion.py`` (no test may import it by its own name, and no
window opens); GTK's real transition on a real screen is the laptop hand-drive
in ``docs/acceptance-queue.md``.
"""

from __future__ import annotations

import types

import pytest

from tests.test_sign_motion import Anything, sign, sign_module  # noqa: F401  (fixtures)
from tersio.box import Buttons

ENTERING = "tersio-entering"


@pytest.fixture
def box(sign_module):  # noqa: F811
    """A box built from its own ``_make`` over the stubs, its calls logged in order."""
    module = sign_module
    log: list[tuple] = []

    class KeyboardMode:
        EXCLUSIVE = "exclusive"
        NONE = "none"

    real_timeout_add = module.GLib.timeout_add

    def timeout_add(milliseconds, func, *args):
        log.append(("wait", milliseconds))
        return real_timeout_add(milliseconds, func, *args)

    module.GLib.timeout_add = timeout_add

    class Gtk(types.SimpleNamespace):
        """The stub toolkit, with anything it does not name answered by a stand-in."""

        def __getattr__(self, name):
            return Anything()

    # Orientation is left to the stand-in too: the box needs VERTICAL, which
    # the sign's stub does not name.
    module.Gtk = Gtk(**{k: v for k, v in vars(module.Gtk).items() if k != "Orientation"})
    built = module.GtkBox.__new__(module.GtkBox)
    (
        built._window, built._text, built._note, built._mark, built._copy,
        built._dismiss, built._wrong, built._keys, built._field,
    ) = module.GtkBox._make()
    # Only now, once the window is built over the stand-in, does the keyboard
    # mode become something that remembers when it was asked.
    module.Gtk4LayerShell = types.SimpleNamespace(
        KeyboardMode=KeyboardMode,
        set_keyboard_mode=lambda _window, mode: log.append(("keyboard", mode)),
    )
    built._buttons = None
    built._motion = module._Motion(built._window, built._window.get_child())
    built.module = module
    built.log = log
    # The plate's classes at the moment the window is presented: the first
    # frame is drawn from exactly that.
    built.at_present = []
    window = built._window
    real_present = window.present

    def present():
        built.at_present.append(ENTERING in window.get_child().classes)
        real_present()

    window.present = present
    return built


def _show(box, text="hello"):
    ticket = box.module.ShowTicket()
    buttons = Buttons(
        copy=lambda _t: None, dismiss=lambda: None, wrong=lambda: None,
        take_part=lambda _t: None, gone=lambda: None,
    )
    box._show_now(text, "sv", None, buttons, ticket)
    return ticket


def _plate(box):
    return box._window.get_child()


def _first_frame(widget) -> None:
    """Run the one tick callback waiting on *widget*, as its next frame would."""
    [tick] = widget.ticks.values()
    assert tick(widget, None) is False, "the entering tick must end itself"


# ---------------------------------------------------------------------------
# The box
# ---------------------------------------------------------------------------


def test_the_box_gives_the_keyboard_back_before_the_leave_wait_begins(box) -> None:
    _show(box)
    box.log.clear()
    box._hide_now()
    order = [event for event in box.log if event[0] in ("keyboard", "wait")]
    assert order == [("keyboard", "none"), ("wait", 120)], order
    assert box._window.visible, "the window went before the wait was over"


def test_a_new_box_arriving_during_a_leave_stays_up(box) -> None:
    _show(box, "the first")
    box._hide_now()
    assert box.module.timers, "no leave was waiting"
    _show(box, "the second")
    box.module.run_the_timers()
    assert box._window.visible, "the leave's timer hid the newer box"
    assert box.module.timers == {}, "the leave was left waiting"
    assert box._buttons is not None


def test_the_keyboard_is_raised_again_for_a_box_that_replaced_a_leaving_one(box) -> None:
    _show(box)
    box._hide_now()
    box.log.clear()
    _show(box)
    assert ("keyboard", "exclusive") in box.log


def test_the_box_enters_with_the_class_on_before_the_first_frame_and_off_on_the_next(box) -> None:
    _show(box)
    assert box.at_present == [True],"the first frame was drawn without the entering class"
    _first_frame(_plate(box))
    assert ENTERING not in _plate(box).classes


def test_the_box_leaves_by_the_class_again_a_wait_and_then_the_window_goes(box) -> None:
    _show(box)
    _first_frame(_plate(box))
    box._hide_now()
    assert ENTERING in _plate(box).classes
    assert box._window.visible
    box.module.run_the_timers()
    assert not box._window.visible
    assert box.log.count(("wait", 120)) == 1


def test_a_box_replaced_in_place_does_not_enter_again(box) -> None:
    _show(box, "one")
    _first_frame(_plate(box))
    _show(box, "two")
    assert box.at_present[-1] is False,"a box already up faded in again"


def test_a_leave_before_the_first_frame_keeps_the_class_on(box) -> None:
    _show(box)
    box._hide_now()
    assert _plate(box).ticks == {}, "the pending entry would strip the leaving class"
    assert ENTERING in _plate(box).classes


def test_with_animations_off_the_box_appears_and_goes_at_once(box) -> None:
    box.module.settings.animations = False
    _show(box)
    assert box.at_present == [False],"the entering class was used with animations off"
    assert _plate(box).ticks == {}
    box._hide_now()
    assert not box._window.visible
    assert box.module.timers == {}
    assert ("wait", 120) not in box.log


# ---------------------------------------------------------------------------
# The sign
# ---------------------------------------------------------------------------


def test_the_sign_enters_with_the_class_on_before_the_first_frame_and_off_on_the_next(sign) -> None:
    seen = []
    real_present = sign._window.present

    def present():
        seen.append(list(sign._plate.classes))
        real_present()

    sign._window.present = present
    sign._show_now("Listening")
    assert ENTERING in seen[0], "the first frame was drawn without the entering class"
    _first_frame(sign._plate)
    assert ENTERING not in sign._plate.classes


def test_the_sign_leaves_by_the_class_again_a_wait_and_then_the_window_goes(sign) -> None:
    sign._show_now("Listening")
    _first_frame(sign._plate)
    sign._hide_now()
    assert ENTERING in sign._plate.classes
    assert sign._window.visible
    [(milliseconds, _func, _args)] = sign.module.timers.values()
    assert milliseconds == 120
    sign.module.run_the_timers()
    assert not sign._window.visible


def test_a_show_during_the_signs_leave_is_not_hidden_by_it(sign) -> None:
    sign._show_now("Listening")
    sign._hide_now()
    sign._show_now("Transcribing")
    sign.module.run_the_timers()
    assert sign._window.visible
    assert sign.module.timers == {}
    assert sign._label.text == "Transcribing", "a sign on its way out cross-faded instead of entering anew"


def test_with_animations_off_the_sign_appears_and_goes_at_once(sign) -> None:
    sign.module.settings.animations = False
    sign._show_now("Listening")
    assert ENTERING not in sign._plate.classes
    assert sign._plate.ticks == {}
    sign._hide_now()
    assert not sign._window.visible
    assert sign.module.timers == {}


def test_the_sign_stops_its_frame_clock_when_it_starts_to_leave(sign) -> None:
    sign._show_now("Listening")
    sign._hide_now()
    assert sign._graphic.ticks == {}, "the picture kept redrawing through its leave"
