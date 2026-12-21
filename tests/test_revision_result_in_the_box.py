"""The real box has the parts that show what a revision changed (GitHub issue #659).

``GtkBox`` is built by its own constructor and shown through its own ``show``,
over a stand-in toolkit: ``tersio/desktop/layershell.py`` is loaded from source
under a private name, so no test imports the real one and GTK is never loaded.
"""

from __future__ import annotations

import ctypes
import importlib.util
import sys
import types
from pathlib import Path

from test_input_region import Anything
from test_revision_shows_changes import Widget

from tersio import box
from tersio.word_changes import compare

SOURCE = Path(__file__).parent.parent / "tersio" / "desktop" / "layershell.py"

OLD = "see you on Tuesday at ten then"
NEW = "see you on Friday at ten"


class Part(Widget):
    """One stand-in widget; whatever it is not asked to remember, it accepts."""

    def __init__(self, *_args, **kwargs) -> None:  # noqa: ANN002, ANN003
        super().__init__(label=kwargs.get("label", ""))

    def __getattr__(self, name: str):  # noqa: ANN204
        if name.startswith("__"):
            raise AttributeError(name)
        return Anything()

    def get_visible(self) -> bool:
        return self.visible


class Window(Part):
    def __init__(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003
        super().__init__(*args, **kwargs)
        self.visible = False


def _layershell(monkeypatch):  # noqa: ANN001, ANN202
    """``layershell.py`` over the stand-in toolkit, its GTK thread this one."""
    gtk = Anything()
    for name in (
        "Box", "Label", "DrawingArea", "Button", "TextView", "ScrolledWindow",
        "EventControllerKey", "Entry", "GestureClick",
    ):
        setattr(gtk, name, Part)
    gtk.Window = Window
    gtk.PropagationPhase = types.SimpleNamespace(CAPTURE=1, BUBBLE=2)

    repository = types.ModuleType("gi.repository")
    repository.Gtk = gtk
    repository.Gdk = Anything()
    repository.Gtk4LayerShell = Anything()
    repository.GLib = types.SimpleNamespace(
        SOURCE_REMOVE=False,
        SOURCE_CONTINUE=True,
        idle_add=lambda func, *args: func(*args),
        timeout_add=lambda *_: 1,
        source_remove=lambda *_: None,
    )
    gi = types.ModuleType("gi")
    gi.require_version = lambda *_: None
    gi.repository = repository
    cairo = types.ModuleType("cairo")
    cairo.RectangleInt = lambda *numbers: numbers
    cairo.Region = lambda rectangle: rectangle

    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)
    monkeypatch.setitem(sys.modules, "cairo", cairo)
    monkeypatch.setattr(ctypes, "CDLL", lambda *_: None)
    name = "revision_result_box_under_test"
    spec = importlib.util.spec_from_file_location(name, SOURCE)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    module.gtk_thread = lambda: types.SimpleNamespace(build=lambda make: make())
    return module


def test_a_revisions_result_shown_by_the_real_box_shows_what_changed(
    monkeypatch,
) -> None:
    """Breaks if ``GtkBox`` never makes the revision's parts, or lays the box out
    before the text is in it: no underline, no *Show changes*, no instruction."""
    drawing = _layershell(monkeypatch).GtkBox()

    confirm = drawing.show(
        NEW,
        "a note",
        object(),
        layout=box.Layout(
            wrong=False, changes=compare(OLD, NEW), instruction="make it Friday"
        ),
    )

    assert confirm(0.1) is True
    row = drawing._note.get_parent()
    column = row.get_parent()
    button = row.children[1]
    assert drawing._text.buffer.tagged("tersio-changed") == ["Friday"]
    assert (button.text, button.visible) == ("Show changes", True)
    assert column.children[column.children.index(row) - 1].text == "“make it Friday”"

    button.emit("clicked")

    view = column.children[1].get_child()
    assert view.buffer.tagged("tersio-removed") == ["Tuesday", "then"]
