"""The box drawing's own handling of a revision's box (GitHub issue #629).

``FakeBox`` in ``tests/test_box.py`` stands in for the drawing everywhere else,
so nothing there proves what the **real** drawing does with a revision's
layout.  These tests run the real ``GtkBox`` methods — ``_key_pressed``,
``_press`` and ``_lay_out``, cut out of ``tersio/desktop/layershell.py`` — over
fake widgets, the way ``tests/test_abandoned_draw_restores.py`` runs
``_show_now``; GTK is never loaded.
"""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tersio import box
from tersio.desktop.copykeys import ARRIVED, CONTROL_MASK, KEY_C_LOWER, copy_key, routed
from tersio.exception_text import exception_text

_DRAWING = Path(__file__).parent.parent / "tersio" / "desktop" / "layershell.py"
#: GDK's ``KEY_Escape``, as the user's key arrives; independent of the
#: drawing's own constant, so a wrong constant there turns these red.
ESCAPE = 0xFF1B


def _key_escape() -> int:
    """The drawing's own ``KEY_ESCAPE``, read from its source without loading GTK."""
    tree = ast.parse(_DRAWING.read_text(encoding="utf-8"))
    for item in tree.body:
        if (
            isinstance(item, ast.Assign)
            and [t.id for t in item.targets if isinstance(t, ast.Name)] == ["KEY_ESCAPE"]
        ):
            return ast.literal_eval(item.value)
    raise AssertionError("layershell.py has no KEY_ESCAPE")


class FakeBuffer:
    def __init__(self, text: str = "") -> None:
        self.text = text

    def get_selection_bounds(self):  # noqa: ANN201
        return ()

    def get_start_iter(self):  # noqa: ANN201
        return 0

    def get_end_iter(self):  # noqa: ANN201
        return len(self.text)

    def get_text(self, *_args):  # noqa: ANN002, ANN201
        return self.text


class FakeTextView:
    def __init__(self) -> None:
        self.buffer = FakeBuffer("the text in the box")
        self.editable = True
        self.cursor_visible = True

    def get_buffer(self) -> FakeBuffer:
        return self.buffer

    def set_editable(self, editable: bool) -> None:
        self.editable = editable

    def set_cursor_visible(self, visible: bool) -> None:
        self.cursor_visible = visible


class FakeWidget:
    def __init__(self) -> None:
        self.visible = True
        self.text = ""

    def set_visible(self, visible: bool) -> None:
        self.visible = visible

    def set_text(self, text: str) -> None:
        self.text = text


def _drawing():  # noqa: ANN202
    """The real ``GtkBox`` key and layout methods, over fake widgets."""
    source = _DRAWING.read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = next(
        item
        for item in tree.body
        if isinstance(item, ast.ClassDef) and item.name == "GtkBox"
    )
    wanted = {"_key_pressed", "_press", "_whole_text", "_lay_out"}
    methods = [
        item for item in cls.body
        if isinstance(item, ast.FunctionDef) and item.name in wanted
    ]
    assert {m.name for m in methods} == wanted
    body = "\n\n".join(
        textwrap.dedent(ast.get_source_segment(source, m)) for m in methods
    )
    namespace = {
        "KEY_ESCAPE": _key_escape(),
        "copy_key": copy_key,
        "routed": routed,
        "ARRIVED": ARRIVED,
        "Layout": box.Layout,
        "logger": MagicMock(),
        "exception_text": exception_text,
    }
    exec(  # noqa: S102
        compile("class Drawing:\n" + textwrap.indent(body, "    "), str(_DRAWING), "exec"),
        namespace,
    )
    drawing = namespace["Drawing"]()
    drawing._text = FakeTextView()
    drawing._wrong = FakeWidget()
    drawing._copy = FakeWidget()
    drawing._field = FakeWidget()
    drawing._field.visible = False
    drawing._laid_out = None
    drawing.dismissed = 0
    drawing.copied = []

    def dismiss() -> None:
        drawing.dismissed += 1

    drawing._buttons = box.Buttons(
        copy=drawing.copied.append,
        take_part=lambda text: None,
        wrong=lambda: None,
        dismiss=dismiss,
    )
    return drawing


@pytest.mark.parametrize(
    "layout", [box.REVISION_OPENING, box.REVISION_RESULT], ids=["opening", "result"]
)
def test_escape_in_a_revisions_box_is_dismiss(layout: box.Layout) -> None:
    """Breaks if the drawing's Escape branch is removed, reads the wrong key
    value, or stops handing the press on as *Dismiss*: the abandon-before-send
    road would then have no key at all (ticket #629)."""
    drawing = _drawing()
    drawing._lay_out(layout)

    answered = drawing._key_pressed(None, ESCAPE, 0, 0)

    assert answered is True, "the press must not also reach GTK"
    assert drawing.dismissed == 1


def test_escape_in_a_dictations_box_does_nothing() -> None:
    """Breaks if Escape starts dismissing a dictation's box: the revision must not
    change dictation (spec #624 § Out of scope)."""
    drawing = _drawing()

    answered = drawing._key_pressed(None, ESCAPE, 0, 0)

    assert answered is False
    assert drawing.dismissed == 0


def test_a_copy_key_in_a_revisions_box_still_copies() -> None:
    """Breaks if the Escape branch swallows every key on a revision's box."""
    drawing = _drawing()
    drawing._lay_out(box.REVISION_RESULT)

    drawing._key_pressed(None, KEY_C_LOWER, 0, CONTROL_MASK)

    assert drawing.copied == ["the text in the box"]
    assert drawing.dismissed == 0


def test_the_opening_box_is_read_only_with_dismiss_and_the_field() -> None:
    """Breaks if the real drawing leaves the picked-up text editable, shows
    *Wrong* or *Copy* on it, or hides the instruction field (spec § The box)."""
    drawing = _drawing()

    drawing._lay_out(box.REVISION_OPENING)

    assert (drawing._text.editable, drawing._text.cursor_visible) == (False, False)
    assert (drawing._wrong.visible, drawing._copy.visible) == (False, False)
    assert drawing._field.visible is True
    assert drawing._field.text == box.REVISION_OPENING.field


def test_the_first_dictation_after_a_revision_is_drawn_as_a_dictations_box() -> None:
    """Breaks if a revision's arrangement outlives it: the next dictation's box
    must be editable, with *Wrong* and *Copy*, and no field."""
    drawing = _drawing()
    drawing._lay_out(box.REVISION_OPENING)

    drawing._lay_out(None)

    assert drawing._text.editable is True
    assert (drawing._wrong.visible, drawing._copy.visible) == (True, True)
    assert drawing._field.visible is False
    assert drawing._laid_out is None
