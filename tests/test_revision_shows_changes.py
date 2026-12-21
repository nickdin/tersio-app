"""The box shows what a revision changed (GitHub issue #634).

Two halves.  The daemon's revision key, over the real presenter and a fake
drawing, proves what the drawing is **handed**.  The real ``_lay_out``,
``_take_down`` and key methods of ``GtkBox``, with the real
:class:`~tersio.desktop.revision_result_gtk.RevisionResult`, over fake widgets,
prove what the drawing does with it; GTK is never loaded, so how it looks is a
hand-drive.
"""

from __future__ import annotations

import ast
import asyncio
import textwrap
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from test_cap_ends_dictation import _settle, _until
from test_revision_key import (
    PICKED_UP,
    REVISE,
    SPOKEN,
    Parts,
    _revision_lines,
    _verdicts,
)

from tersio import box, word_changes
from tersio.desktop.copykeys import ARRIVED, CONTROL_MASK, KEY_C_LOWER, copy_key, routed
from tersio.desktop.revision_result_gtk import RevisionResult
from tersio.exception_text import exception_text
from tersio.word_changes import compare

_DRAWING = Path(__file__).parent.parent / "tersio" / "desktop" / "layershell.py"

#: The picked-up text is ``PICKED_UP``; the answer is ``Meeting Tuesday at ten;
#: bring the report.``  By hand: "Meeting" and "ten;" are new or changed;
#: "Tuesday at" and "bring the report." stand as they were.  "The meeting is on"
#: gives way to "Meeting" (3 words without one) and "ten, and everyone should"
#: to "ten;" (3 more).  So 2 new or changed and 6 removed.
NOTE = "2 new or changed · 6 removed"


def test_the_drawing_is_handed_the_changes_the_counts_and_the_instruction() -> None:
    """Breaks if the result's box is shown without what changed, with counts
    that do not match it, without the instruction, or if *Copy* hands over
    anything but the plain text with the user's edits."""
    parts = Parts()
    edited = "Meeting Tuesday at ten sharp; bring the report."

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()
        parts.drawing.press_copy(edited)
        await _until(lambda: parts.delivery.copied)
        await _settle()

    asyncio.run(go())

    text, note, _buttons, _mark = parts.drawing.shown[1]
    layout = parts.drawing.layouts[1]
    assert note == NOTE
    assert [text[a:b] for a, b in layout.changes.spans] == ["Meeting", "ten;"]
    assert layout.changes.old == PICKED_UP
    assert layout.instruction == SPOKEN
    assert parts.delivery.copied == [edited]


def test_the_comparison_runs_off_the_event_loop(monkeypatch) -> None:
    """Breaks if the result's text is compared on the event loop: no key and no
    tray click is answered until it is done."""
    answered = threading.Event()
    heard: list[bool] = []
    real = word_changes._common_words

    def compare_while_a_key_arrives(old, new):  # noqa: ANN001, ANN202
        loop.call_soon_threadsafe(answered.set)
        heard.append(answered.wait(timeout=2.0))
        return real(old, new)

    monkeypatch.setattr(word_changes, "_common_words", compare_while_a_key_arrives)
    parts = Parts()
    loop: asyncio.AbstractEventLoop

    async def go() -> None:
        nonlocal loop
        loop = asyncio.get_running_loop()
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()

    asyncio.run(go())

    assert heard == [True]


def test_dismissed_while_the_comparison_runs_the_result_is_never_shown(
    monkeypatch, tmp_path: Path
) -> None:
    """Breaks if the comparison is waited for after the revision last looked for
    a Dismiss: the box the user has just put away comes back with the result."""
    parts = Parts()
    real = word_changes._common_words

    def dismiss_while_comparing(old, new):  # noqa: ANN001, ANN202
        # From the comparison's own thread, as the drawing's thread would.
        parts.drawing.press_dismiss()
        return real(old, new)

    monkeypatch.setattr(word_changes, "_common_words", dismiss_while_comparing)

    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: _verdicts(tmp_path))
        await _settle()

    asyncio.run(go())

    assert len(parts.drawing.shown) == 1, "the dismissed answer is never shown"
    (line,) = _revision_lines(tmp_path)
    assert _verdicts(tmp_path) == [(line["timestamp"], "never_shown")]


# --- the drawing ---------------------------------------------------------------


class Iter(int):
    def get_offset(self) -> int:
        return int(self)


class Buffer:
    def __init__(self) -> None:
        self.text = ""
        self.tags: dict[str, dict] = {}
        self.applied: list[tuple[str, int, int]] = []
        self.selection: tuple[int, int] | None = None
        self.handlers: list = []
        #: The clipboards a selection here claims, as GTK's text buffer keeps them.
        self.claims: list = []

    def set_text(self, text: str) -> None:
        self.text, self.applied, self.selection = text, [], None

    def create_tag(self, name: str, **properties):  # noqa: ANN201
        self.tags[name] = properties
        return name

    def apply_tag(self, tag: str, start: int, end: int) -> None:
        self.applied.append((tag, int(start), int(end)))

    def remove_tag(self, tag: str, _start: int, _end: int) -> None:
        self.applied = [item for item in self.applied if item[0] != tag]

    def tagged(self, tag: str) -> list[str]:
        return [self.text[a:b] for name, a, b in self.applied if name == tag]

    def get_start_iter(self) -> Iter:
        return Iter(0)

    def get_end_iter(self) -> Iter:
        return Iter(len(self.text))

    def get_iter_at_offset(self, offset: int) -> Iter:
        return Iter(offset)

    def get_text(self, start: int, end: int, _hidden: bool) -> str:
        return self.text[start:end]

    def connect(self, _signal: str, handler) -> None:  # noqa: ANN001
        self.handlers.append(handler)

    def remove_selection_clipboard(self, clipboard) -> None:  # noqa: ANN001
        self.claims.remove(clipboard)

    def get_selection_bounds(self):  # noqa: ANN201
        if self.selection is None:
            return ()
        return Iter(self.selection[0]), Iter(self.selection[1])

    def select_range(self, start: int, end: int) -> None:
        self.selection = (int(start), int(end)) if start != end else None

    def place_cursor(self, _where: int) -> None:
        self.selection = None

    def select(self, words: str) -> None:
        """The user drags over *words*; the view tells its listeners."""
        start = self.text.index(words)
        self.selection = (start, start + len(words))
        for handler in self.handlers:
            handler(self, None, None)


class Widget:
    """Any widget: remembers what it was told, and where it sits."""

    def __init__(self, *, label: str = "") -> None:
        self.text = label
        self.visible = True
        self.editable = True
        self.children: list[Widget] = []
        self.parent: Widget | None = None
        self.buffer = Buffer()
        self.clicked = None
        self.signals: dict = {}
        self.stopped: list[str] = []
        self.controllers: list = []
        self.realized = False

    def __getattr__(self, name: str):  # noqa: ANN204
        if name.startswith(("set_", "add_")):
            return lambda *_args: None
        raise AttributeError(name)

    def append(self, child: "Widget") -> None:
        self.children.append(child)
        child.parent = self

    def insert_child_after(self, child: "Widget", sibling: "Widget") -> None:
        self.children.insert(self.children.index(sibling) + 1, child)
        child.parent = self

    def set_child(self, child: "Widget") -> None:
        self.append(child)

    def get_child(self) -> "Widget":
        return self.children[0]

    def get_parent(self) -> "Widget":
        return self.parent

    def get_buffer(self) -> Buffer:
        return self.buffer

    def set_visible(self, visible: bool) -> None:
        self.visible = visible

    def set_editable(self, editable: bool) -> None:
        self.editable = editable

    def set_text(self, text: str) -> None:
        self.text = text

    def get_text(self) -> str:
        return self.text

    def set_label(self, label: str) -> None:
        self.text = label

    def connect(self, signal: str, handler) -> None:  # noqa: ANN001
        self.signals[signal] = handler
        if signal == "clicked":
            self.clicked = handler

    def emit(self, signal: str, *args) -> None:  # noqa: ANN002
        handler = self.signals.get(signal)
        if handler is not None:
            handler(self, *args)

    def stop_emission_by_name(self, signal: str) -> None:
        self.stopped.append(signal)

    def add_controller(self, controller) -> None:  # noqa: ANN001
        self.controllers.append(controller)

    def get_primary_clipboard(self) -> str:
        return "middle-click"

    def get_realized(self) -> bool:
        return self.realized

    def realize(self) -> None:
        """First put on screen: GTK's own handler runs, then the others."""
        self.realized = True
        self.buffer.claims.append(self.get_primary_clipboard())
        self.emit("realize")


FAKE_GTK = SimpleNamespace(
    TextView=Widget,
    ScrolledWindow=Widget,
    Label=Widget,
    Button=Widget,
    GestureClick=Widget,
    PropagationPhase=SimpleNamespace(CAPTURE=1),
    WrapMode=SimpleNamespace(WORD_CHAR=0),
    PolicyType=SimpleNamespace(NEVER=0, AUTOMATIC=1),
)


def _drawing():  # noqa: ANN202
    """The real ``GtkBox`` layout, take-down and key methods over fake widgets."""
    source = _DRAWING.read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = next(
        item for item in tree.body
        if isinstance(item, ast.ClassDef) and item.name == "GtkBox"
    )
    wanted = {"_key_pressed", "_press", "_whole_text", "_lay_out", "_take_down"}
    body = "\n\n".join(
        textwrap.dedent(ast.get_source_segment(source, item))
        for item in cls.body
        if isinstance(item, ast.FunctionDef) and item.name in wanted
    )
    namespace = {
        "KEY_ESCAPE": 0xFF1B,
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

    window, column, scroller, row = Widget(), Widget(), Widget(), Widget()
    drawing._text, drawing._mark, drawing._field = Widget(), Widget(), Widget()
    drawing._note, drawing._wrong = Widget(), Widget()
    drawing._dismiss, drawing._copy = Widget(), Widget()
    window.set_child(column)
    scroller.set_child(drawing._text)
    for part in (scroller, drawing._field, drawing._mark, row):
        column.append(part)
    for part in (drawing._note, drawing._wrong, drawing._dismiss, drawing._copy):
        row.append(part)
    window.input_region = SimpleNamespace(watch=lambda: None)
    drawing._window, drawing.column, drawing.row = window, column, row
    drawing.scroller = scroller
    drawing._laid_out = None
    drawing._revision_result = RevisionResult(FAKE_GTK, drawing)
    drawing.copied, drawing.taken = [], []
    drawing._buttons = box.Buttons(
        copy=drawing.copied.append,
        take_part=drawing.taken.append,
        wrong=lambda: None,
        dismiss=lambda: None,
    )
    return drawing


OLD = "see you on Tuesday at ten then"
NEW = "see you on Friday at ten"


def _show_result(drawing, old: str = OLD, new: str = NEW) -> None:  # noqa: ANN001
    """What a draw does with a result: the text, then its layout."""
    drawing._text.buffer.set_text(new)
    drawing._lay_out(
        box.Layout(
            wrong=False, changes=compare(old, new), instruction="make it Friday"
        )
    )


def _parts(drawing):  # noqa: ANN001, ANN202
    """The instruction line, the *Show changes* button and the marked view."""
    button = drawing.row.children[1]
    instruction = drawing.column.children[drawing.column.children.index(drawing._mark) + 1]
    marked_scroller = drawing.column.children[1]
    return instruction, button, marked_scroller


def test_a_result_is_underlined_quoted_and_still_editable() -> None:
    """Breaks if the changed word is not underlined (or an unchanged one is),
    if the text cannot be typed in, if the instruction is not quoted between
    the text and the row, or if *Show changes* is not between note and *Dismiss*."""
    drawing = _drawing()

    _show_result(drawing)

    instruction, button, marked = _parts(drawing)
    assert drawing._text.buffer.tagged("tersio-changed") == ["Friday"]
    assert drawing._text.buffer.tags["tersio-changed"] == {"underline": 1}
    assert drawing._text.editable is True
    assert instruction.text == "“make it Friday”"
    assert drawing.column.children[-1] is drawing.row
    assert drawing.column.children[-2] is instruction
    assert [button.text, button.visible] == ["Show changes", True]
    assert drawing.row.children == [
        drawing._note, button, drawing._wrong, drawing._dismiss, drawing._copy
    ]
    assert drawing._wrong.visible is False
    assert marked.visible is False


def test_show_changes_marks_both_and_hide_changes_brings_the_edits_back() -> None:
    """Breaks if the removed words are not struck through, if the view can be
    typed in, if the user's typing is lost or not underlined once redrawn, or if
    the counts do not follow the text."""
    drawing = _drawing()
    _show_result(drawing)
    drawing._text.buffer.set_text("see you on Friday at ten sharp")
    _instruction, button, scroller = _parts(drawing)

    button.clicked(button)

    view = scroller.get_child()
    assert view.editable is False
    assert (scroller.visible, drawing.scroller.visible) == (True, False)
    assert view.buffer.text == "see you on Tuesday Friday at ten then sharp"
    assert view.buffer.tagged("tersio-removed") == ["Tuesday", "then"]
    assert view.buffer.tagged("tersio-new") == ["Friday", "sharp"]
    assert view.buffer.tags["tersio-removed"]["strikethrough"] is True
    assert button.text == "Hide changes"

    button.clicked(button)

    assert (scroller.visible, drawing.scroller.visible) == (False, True)
    assert button.text == "Show changes"
    assert drawing._text.buffer.text == "see you on Friday at ten sharp"
    assert drawing._text.buffer.tagged("tersio-changed") == ["Friday", "sharp"]
    assert drawing._note.text == "2 new or changed · 0 removed"


def test_copy_while_the_changes_show_hands_over_the_plain_text() -> None:
    """Breaks if a copy takes the marked view's struck-out words."""
    drawing = _drawing()
    _show_result(drawing)
    _instruction, button, _scroller = _parts(drawing)
    button.clicked(button)

    drawing._key_pressed(None, KEY_C_LOWER, 0, CONTROL_MASK)

    assert drawing.copied == [NEW]


def test_a_selection_in_the_changes_view_copies_the_plain_words() -> None:
    """Breaks if a selection made over the marked view is ignored (the copy key
    then takes everything and closes the box) or takes the struck-out words."""
    drawing = _drawing()
    _show_result(drawing)
    _instruction, button, scroller = _parts(drawing)
    button.clicked(button)

    scroller.get_child().buffer.select("Tuesday Friday at")
    drawing._key_pressed(None, KEY_C_LOWER, 0, CONTROL_MASK)

    assert drawing.taken == ["Friday at"]
    assert drawing.copied == []


def test_a_selection_stays_where_the_two_views_share_one_clipboard() -> None:
    """Breaks if the view's selection is carried over to the hidden edit field:
    GTK's middle-click clipboard has one owner, so selecting there clears the
    view's selection, and the copy key then takes everything and closes the box."""
    drawing = _drawing()
    _show_result(drawing)
    _instruction, button, scroller = _parts(drawing)
    button.clicked(button)
    view, edit = scroller.get_child().buffer, drawing._text.buffer
    select_in_the_field = edit.select_range

    def select_and_take_the_clipboard(start, end) -> None:  # noqa: ANN001
        select_in_the_field(start, end)
        view.selection = None
        for handler in view.handlers:
            handler(view, None, None)

    edit.select_range = select_and_take_the_clipboard

    view.select("Tuesday Friday at")
    drawing._key_pressed(None, KEY_C_LOWER, 0, CONTROL_MASK)

    assert view.selection is not None
    assert drawing.taken == ["Friday at"]
    assert drawing.copied == []


def _view_showing(drawing) -> Widget:  # noqa: ANN001
    """The *Show changes* view, pressed up on a result."""
    _show_result(drawing)
    _instruction, button, scroller = _parts(drawing)
    button.clicked(button)
    return scroller.get_child()


def test_the_views_own_copy_hands_over_the_plain_words() -> None:
    """Breaks if the mouse menu's *Copy* is left to the text view, which puts the
    struck-through words on the clipboard with the rest."""
    drawing = _drawing()
    view = _view_showing(drawing)
    view.buffer.select("Tuesday Friday at")

    view.emit("copy-clipboard")

    assert view.stopped == ["copy-clipboard"]
    assert drawing.taken == ["Friday at"]
    assert drawing.copied == []


def test_the_views_copy_of_only_struck_words_hands_over_nothing() -> None:
    """Breaks if a struck word is handed over, or if copying one takes the whole
    text and closes the box."""
    drawing = _drawing()
    view = _view_showing(drawing)
    view.buffer.select("Tuesday")

    view.emit("copy-clipboard")

    assert view.stopped == ["copy-clipboard"]
    assert (drawing.taken, drawing.copied) == ([], [])


@pytest.mark.parametrize("on_screen_already", [False, True])
def test_the_views_selection_stays_off_the_middle_click_clipboard(
    on_screen_already,
) -> None:
    """Breaks if a middle-click can paste the view's selection, struck words and
    all, whether the view is first put on screen as it is built or later."""
    drawing = _drawing()
    if on_screen_already:
        insert = drawing.column.insert_child_after

        def insert_on_screen(child, sibling) -> None:  # noqa: ANN001
            insert(child, sibling)
            for part in (child, *child.children):
                part.realize()

        drawing.column.insert_child_after = insert_on_screen
    view = _view_showing(drawing)
    if not on_screen_already:
        view.realize()

    assert view.buffer.claims == []


def test_a_press_in_the_view_leaves_no_selection_to_drag() -> None:
    """Breaks if the struck words can be dragged out: the text view starts a
    drag from a press on its selection."""
    drawing = _drawing()
    view = _view_showing(drawing)
    view.buffer.select("Tuesday Friday at")

    [press] = view.controllers
    press.emit("pressed", 1, 0.0, 0.0)

    assert view.buffer.get_selection_bounds() == ()


def test_the_next_dictations_box_has_none_of_the_results_parts() -> None:
    """Breaks if the button, the instruction or the marked view outlive the
    result: the next dictation's box must be drawn as before."""
    drawing = _drawing()
    _show_result(drawing)
    instruction, button, marked = _parts(drawing)
    button.clicked(button)

    drawing._lay_out(None)

    assert (instruction.visible, button.visible, marked.visible) == (False, False, False)
    assert drawing.scroller.visible is True
    assert marked.get_child().buffer.text == ""


def test_a_box_taken_down_keeps_neither_the_words_nor_the_instruction() -> None:
    """Breaks if a hidden window goes on holding the picked-up words."""
    drawing = _drawing()
    _show_result(drawing)
    instruction, button, marked = _parts(drawing)
    button.clicked(button)

    drawing._take_down()

    assert marked.get_child().buffer.text == ""
    assert instruction.text == ""
