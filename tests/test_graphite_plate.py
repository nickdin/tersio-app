"""The box and the sign wear the graphite plate (GitHub issue #400).

``tersio/desktop/layershell.py`` needs GTK and a compositor, and no test may
import it by its own name (``tests/test_overlay.py`` fails any that does).  So
this file loads the module's source under a private name, with ``gi`` and the
layer-shell library replaced by stubs that write down what they were asked to
do.  What it proves is what the code *asks GTK for*: the classes, the
margins and the stylesheet text.  Whether the stylesheet looks right, or loads
without a warning, is the hand-drive on the laptop (the queue entry for #400).
"""

from __future__ import annotations

import ctypes
import importlib.util
import re
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "tersio" / "desktop" / "layershell.py"
DESIGN_CSS = ROOT / "docs" / "design" / "stylesheets" / "tersio-overlay.gtk.css"

#: The visible distance from the screen's edge the design asks for, in pixels.
VISIBLE_GAP_PX = 24


class Stub:
    """Stands in for any GTK object: remembers classes, margins and children."""

    def __init__(self, *args, **kwargs) -> None:
        self.args = args
        self.kwargs = kwargs
        self.classes: list[str] = []
        self.children: list[Stub] = []
        self.child: Stub | None = None

    def add_css_class(self, name: str) -> None:
        self.classes.append(name)

    def append(self, child: "Stub") -> None:
        self.children.append(child)

    def set_child(self, child: "Stub") -> None:
        self.child = child

    def __getattr__(self, name: str):
        # Any other GTK call, and any enum, is accepted and answers a stub.
        if name.startswith("__"):
            raise AttributeError(name)
        return Stub()

    def __call__(self, *args, **kwargs):
        return Stub()


class LayerShellStub(Stub):
    """Writes down every margin and every anchor it is given, per window."""

    def __init__(self) -> None:
        super().__init__()
        self.margins: list[tuple[Stub, object, int]] = []
        self.anchors: list[tuple[Stub, object, bool]] = []

    def set_anchor(self, window, edge, on) -> None:
        self.anchors.append((window, edge, on))

    def set_margin(self, window, edge, pixels) -> None:
        self.margins.append((window, edge, pixels))


@pytest.fixture
def drawing(monkeypatch):
    """The layer-shell module, loaded from source over stubs, never by its name."""
    layer = LayerShellStub()
    layer.Edge = types.SimpleNamespace(BOTTOM="bottom", RIGHT="right")
    repository = types.ModuleType("gi.repository")
    repository.Gdk = Stub()
    repository.GLib = Stub()
    repository.Gtk = Stub()
    repository.Gtk4LayerShell = layer
    # Each Gtk widget class must be a class that builds a Stub, so that the
    # code's ``Gtk.Window()`` and ``Gtk.Button(label=...)`` answer a recorder.
    for widget in (
        "Window", "Box", "Label", "Button", "TextView", "ScrolledWindow",
        "EventControllerKey",
    ):
        setattr(repository.Gtk, widget, Stub)
    gi = types.ModuleType("gi")
    gi.require_version = lambda *_: None
    gi.repository = repository
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)
    monkeypatch.setattr(ctypes, "CDLL", lambda *_: None)
    name = "graphite_plate_under_test"
    spec = importlib.util.spec_from_file_location(name, SOURCE)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    assert "tersio.desktop.layershell" not in sys.modules
    module.layer_stub = layer
    return module


def _css_margin_px(style: str, selector: str) -> int:
    """The ``margin`` the stylesheet gives *selector*'s own rule, in pixels."""
    rule = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", style)
    assert rule, f"no rule for {selector}"
    margin = re.search(r"margin:\s*(\d+)px\s*;", rule.group(1))
    assert margin, f"{selector} has no margin"
    return int(margin.group(1))


def test_the_stylesheet_is_the_one_in_the_design_system(drawing) -> None:
    """``docs/design/handoff.md`` prints this same stylesheet; the file is its source."""
    assert drawing.STYLE.strip() == DESIGN_CSS.read_text().strip()


@pytest.mark.parametrize("corner", [True, False])
def test_both_layer_shell_windows_carry_the_surface_class(drawing, corner) -> None:
    window = drawing._bottom_window("namespace", corner=corner)
    assert "tersio-surface" in window.classes


def test_the_sign_window_and_the_box_window_are_both_built_by_it(drawing) -> None:
    sign_window, _plate, _graphic, _label = drawing.GtkSign._make()
    box_window = drawing.GtkBox._make()[0]
    assert "tersio-surface" in sign_window.classes
    assert "tersio-surface" in box_window.classes


def test_the_sign_keeps_its_class_on_the_new_pill(drawing) -> None:
    _window, plate, _graphic, _label = drawing.GtkSign._make()
    assert "tersio-sign" in plate.classes


def test_the_box_keeps_its_class_on_the_plate(drawing) -> None:
    window = drawing.GtkBox._make()[0]
    assert "tersio-box" in window.child.classes


def test_the_visible_gap_to_the_edges_is_still_24_px(drawing) -> None:
    """The window's margin plus the plate's CSS margin is what the eye sees.

    Checked on both plates and against the margins actually handed to the
    layer-shell library for both windows, so that neither half can move alone.
    """
    drawing._bottom_window("box", corner=True)
    drawing._bottom_window("sign", corner=False)
    handed = {pixels for _w, _edge, pixels in drawing.layer_stub.margins}
    assert handed == {drawing.MARGIN_PX}
    edges = {edge for _w, edge, _p in drawing.layer_stub.margins}
    assert edges == {"bottom", "right"}
    for selector in (".tersio-box", ".tersio-sign"):
        assert drawing.MARGIN_PX + _css_margin_px(drawing.STYLE, selector) == VISIBLE_GAP_PX


def test_the_three_buttons_are_quiet_buttons_and_copy_is_last_and_bright(
    drawing,
) -> None:
    window, _text, _note, _mark, copy, dismiss, wrong, _keys, _field = drawing.GtkBox._make()
    row = window.child.children[-1]
    buttons = row.children[1:]
    assert buttons == [wrong, dismiss, copy]
    for button in buttons:
        assert "tersio-box-button" in button.classes
    assert "tersio-box-copy" in copy.classes
    assert "tersio-box-copy" not in wrong.classes
    assert "tersio-box-copy" not in dismiss.classes


def _css_declares(style: str, selector: str, prop: str) -> bool:
    """Whether the stylesheet's own rule for *selector* sets *prop*."""
    rule = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", style)
    return bool(rule) and re.search(rf"(^|[;\s]){prop}\s*:", rule.group(1)) is not None


def test_the_sign_word_keeps_its_size_and_weight(drawing) -> None:
    """The word label wears a class the stylesheet gives a size and a weight (#406).

    Since #402 the word is its own label beside the picture, and the pill's
    class is on the plate holding both.
    """
    _window, _plate, _graphic, label = drawing.GtkSign._make()
    typed = [
        name
        for name in label.classes
        if _css_declares(drawing.STYLE, "." + name, "font-size")
        and _css_declares(drawing.STYLE, "." + name, "font-weight")
    ]
    assert typed, f"no class of {label.classes} gives the word a size and a weight"
