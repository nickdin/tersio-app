"""#228: a claimed draw that is abandoned puts the standing box back.

#220 made a claimed draw that outlasts both of the presenter's waits take the
box down.  By then the draw had overwritten the standing box's text, so the
sentence the user had not copied yet was gone from the screen.  The drawing now
remembers what the standing box held and puts it back.

The GTK drawing cannot be imported here, so ``GtkBox``'s methods are cut out of
``tersio/desktop/layershell.py`` as text and run against small fake widgets that
keep their state, which is what lets a test read back what is on "screen".
"""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from tersio import box
from tersio.exception_text import exception_text

_DRAWING = Path(__file__).parent.parent / "tersio" / "desktop" / "layershell.py"


class FakeBuffer:
    def __init__(self) -> None:
        self.text = ""

    def set_text(self, text: str) -> None:
        self.text = text

    def get_start_iter(self):  # noqa: ANN201
        return None

    def get_end_iter(self):  # noqa: ANN201
        return None

    def get_text(self, *_args):  # noqa: ANN002, ANN201
        return self.text


class FakeTextView:
    def __init__(self) -> None:
        self.buffer = FakeBuffer()

    def get_buffer(self) -> FakeBuffer:
        return self.buffer


class FakeLabel:
    def __init__(self) -> None:
        self.text = ""
        self.visible = True

    def set_text(self, text: str) -> None:
        self.text = text

    def get_text(self) -> str:
        return self.text

    def set_visible(self, visible: bool) -> None:
        self.visible = visible

    def get_visible(self) -> bool:
        return self.visible


class FakeInputRegion:
    """What the window's input region is asked: only to watch the plate (#455)."""

    def watch(self) -> None:
        pass


class FakeWindow:
    def __init__(self) -> None:
        self.visible = False
        self.keyboard = "NONE"
        # The real window carries its input region (``_InputRegion``), which
        # the box's show and restore ask to watch the plate.
        self.input_region = FakeInputRegion()

    def present(self) -> None:
        self.visible = True

    def set_visible(self, visible: bool) -> None:
        self.visible = visible

    def get_visible(self) -> bool:
        return self.visible

    def set_focus(self, widget) -> None:  # noqa: ANN001
        # Which widget inside the window gets the keys (#444): the box's
        # show puts it on the text field every time.
        self.focus = widget


def _real_drawing():  # noqa: ANN202
    """The real ``GtkBox`` methods, over fake widgets that remember."""
    source = _DRAWING.read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = next(
        item
        for item in tree.body
        if isinstance(item, ast.ClassDef) and item.name == "GtkBox"
    )
    methods = [
        item
        for item in cls.body
        if isinstance(item, ast.FunctionDef)
        and item.name in {"_show_now", "_hide_now", "_take_down"} | {
            n.name for n in cls.body
            if isinstance(n, ast.FunctionDef) and n.name.startswith("_standing")
        }
    ]
    body = "\n\n".join(
        textwrap.dedent(ast.get_source_segment(source, m)) for m in methods
    )
    window = FakeWindow()
    layer_shell = MagicMock()
    layer_shell.KeyboardMode.EXCLUSIVE = "EXCLUSIVE"
    layer_shell.KeyboardMode.NONE = "NONE"
    layer_shell.set_keyboard_mode.side_effect = lambda win, mode: setattr(
        win, "keyboard", mode
    )
    namespace = {
        "GLib": MagicMock(SOURCE_REMOVE=False),
        "Gtk4LayerShell": layer_shell,
        "logger": MagicMock(),
        # The drawing's own module global, which its log lines call (#287).
        "exception_text": exception_text,
        # The fade (#401) is not what these tests are about: animations are
        # off here, so the window goes at once, as it did before the fade.
        "_animations_on": lambda: False,
    }
    exec(  # noqa: S102
        compile(
            "class Drawing:\n" + textwrap.indent(body, "    "), str(_DRAWING), "exec"
        ),
        namespace,
    )
    drawing = namespace["Drawing"]()
    drawing._window = window
    drawing._text = FakeTextView()
    drawing._note = FakeLabel()
    drawing._mark = FakeLabel()
    drawing._mark.visible = False
    drawing._buttons = None
    # Entering and leaving (#401), with nothing to wait for: a leave runs its
    # finish at once, which is the box's behaviour with animations off.  No
    # other surface is ever leaving here, so the on-demand box's call to end
    # their leaves (#444) has nothing to do; `tests/test_sign_gone_before_box.py`
    # drives it over the real `_Motion`.
    drawing._motion = SimpleNamespace(
        arriving=lambda animate: None,
        leave=lambda animate, finish: finish(),
        end_the_other_leaves=lambda: None,
    )
    return drawing, window


def _buttons(name: str) -> box.Buttons:
    return box.Buttons(
        copy=lambda text: None,
        take_part=lambda text: None,
        wrong=lambda: None,
        dismiss=lambda: None,
    )


def test_an_abandoned_claimed_draw_puts_the_standing_box_back() -> None:
    drawing, window = _real_drawing()
    standing = _buttons("A")
    first = box.ShowTicket()
    drawing._show_now("text A", "note A", "mark A", standing, first)
    drawing._text.get_buffer().set_text("text A, edited by the user")

    second = box.ShowTicket()
    # The presenter gives up on the second show while its draw is under way:
    # the draw claims first, and the abandonment lands before it finishes.
    real_finish = second.finish

    def finish_after_both_waits(shown: bool) -> bool:
        second.confirm(0)
        second.confirm(0)
        return real_finish(shown)

    second.finish = finish_after_both_waits  # type: ignore[method-assign]
    drawing._show_now("text B", "note B", None, _buttons("B"), second)

    assert window.visible, "no box on screen: the standing sentence is gone"
    assert drawing._text.get_buffer().text == "text A, edited by the user"
    assert drawing._note.get_text() == "note A"
    assert drawing._mark.get_text() == "mark A"
    assert drawing._mark.get_visible() is True
    assert drawing._buttons is standing, "the buttons act on the wrong dictation"
    assert window.keyboard == "EXCLUSIVE"


def test_an_abandoned_claimed_draw_with_no_standing_box_still_ends_with_none() -> None:
    drawing, window = _real_drawing()
    ticket = box.ShowTicket()
    real_finish = ticket.finish

    def finish_after_both_waits(shown: bool) -> bool:
        ticket.confirm(0)
        ticket.confirm(0)
        return real_finish(shown)

    ticket.finish = finish_after_both_waits  # type: ignore[method-assign]
    drawing._show_now("only B", "note", None, _buttons("B"), ticket)

    assert not window.visible
    assert window.keyboard == "NONE"
    assert drawing._buttons is None
    assert drawing._text.get_buffer().text == ""
