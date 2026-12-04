"""The sign and the box take clicks on their plate only (GitHub issue #413).

#400 gave each plate 16 px of transparent CSS margin inside its layer-shell
window.  A layer-shell surface takes pointer input over its whole area unless an
input region says otherwise, so that band would swallow clicks meant for the
window beneath.  ``tersio/desktop/layershell.py`` needs GTK and a compositor and
no test may import it by its own name, so it is loaded from source under a
private name over stubs that behave: a window with a surface that writes down
the input region it is given, a plate whose allocation the test moves, and a
``cairo`` that makes a region out of rectangles.  What this proves is what the
code *asks the surface for*; whether the compositor then lets a click through is
#413's laptop drive in ``docs/acceptance-queue.md`` (under "Board run of 2026-12-02").
"""

from __future__ import annotations

import ctypes
import importlib.util
import logging
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "tersio" / "desktop" / "layershell.py"

#: The plate's place inside its window while it is 200 by 60: the 16 px of CSS margin.
PLATE = (16, 16, 200, 60)
#: The window around it: the plate plus 16 px each side.
WINDOW = (0, 0, 232, 92)


class Anything:
    """Accepts any call and any attribute, for the parts of GTK this file does not care about."""

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return Anything()

    def __call__(self, *args, **kwargs):
        return Anything()


class Rect:
    """What ``Gtk.Widget.compute_bounds`` hands back: a Graphene rectangle."""

    def __init__(self, x, y, width, height) -> None:
        self._values = (x, y, width, height)

    def get_x(self): return self._values[0]
    def get_y(self): return self._values[1]
    def get_width(self): return self._values[2]
    def get_height(self): return self._values[3]


class Surface:
    """The window's surface; writes down every input region it is given."""

    def __init__(self, failure: Exception | None = None) -> None:
        self.regions: list[tuple] = []
        self.failure = failure

    def set_input_region(self, region) -> None:
        if self.failure is not None:
            raise self.failure
        self.regions.append(region)


class Widget:
    """A GTK widget that remembers what it was asked and lets the test fire its signals."""

    def __init__(self, *args, **kwargs) -> None:
        self.handlers: dict[str, list] = {}
        self.ticks: list = []
        self.surface: Surface | None = None
        self.bounds: tuple | None = None
        self.bounds_asked_against: list = []
        self.child = None

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return Anything()

    def connect(self, signal, handler, *args):
        self.handlers.setdefault(signal, []).append(handler)
        return len(self.handlers[signal])

    def add_tick_callback(self, func):
        self.ticks.append(func)
        return len(self.ticks)

    def remove_tick_callback(self, _number) -> None:
        pass

    def set_child(self, child): self.child = child
    def get_child(self): return self.child
    def get_surface(self): return self.surface

    def compute_bounds(self, target):
        self.bounds_asked_against.append(target)
        if self.bounds is None:
            return (False, None)
        return (True, Rect(*self.bounds))

    def fire(self, signal) -> None:
        for handler in list(self.handlers.get(signal, [])):
            handler(self)

    def frame(self) -> None:
        """One frame of the frame clock: every tick callback on this widget runs.

        The region's callback is on the window: the plates' own tick callbacks
        are the entrance's and the fade's, counted there by ``tests/test_fade.py``.
        """
        for func in list(self.ticks):
            func(self, Anything())


@pytest.fixture
def module(monkeypatch):
    """``layershell.py`` loaded from source under a private name, over behaving stubs."""
    repository = types.ModuleType("gi.repository")
    repository.Gdk = Anything()
    repository.GLib = types.SimpleNamespace(
        SOURCE_REMOVE=False, SOURCE_CONTINUE=True, idle_add=lambda *a: 0,
    )
    gtk = Anything()
    for name in (
        "Window", "Box", "Label", "DrawingArea", "Button", "TextView",
        "ScrolledWindow", "EventControllerKey",
    ):
        setattr(gtk, name, Widget)
    repository.Gtk = gtk
    repository.Gtk4LayerShell = Anything()
    gi = types.ModuleType("gi")
    gi.require_version = lambda *_: None
    gi.repository = repository

    cairo = types.ModuleType("cairo")
    cairo.RectangleInt = lambda x, y, width, height: ("rect", x, y, width, height)
    cairo.Region = lambda rectangle: ("region", rectangle)

    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)
    monkeypatch.setitem(sys.modules, "cairo", cairo)
    monkeypatch.setattr(ctypes, "CDLL", lambda *_: None)
    name = "input_region_under_test"
    spec = importlib.util.spec_from_file_location(name, SOURCE)
    loaded = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, loaded)
    spec.loader.exec_module(loaded)
    assert "tersio.desktop.layershell" not in sys.modules
    return loaded


def _the_sign(module):
    window, plate, _graphic, _label = module.GtkSign._make()
    return window, plate


def _the_box(module):
    window = module.GtkBox._make()[0]
    return window, window.get_child()


@pytest.fixture(params=["sign", "box"])
def surface_and_plate(request, module):
    """The window and plate of each of the two surfaces, allocated at ``WINDOW`` and ``PLATE``.

    The window has a place of its own, distinct from the plate's: code that read
    the window's allocation would then set ``WINDOW`` and show up in the test.
    """
    window, plate = (_the_sign if request.param == "sign" else _the_box)(module)
    window.surface = Surface()
    window.bounds = WINDOW
    plate.bounds = PLATE
    return window, plate


def _region(x, y, width, height) -> tuple:
    return ("region", ("rect", x, y, width, height))


def test_a_shown_surface_takes_input_on_its_plate_not_on_its_window(surface_and_plate) -> None:
    window, plate = surface_and_plate
    window.fire("map")
    assert window.surface.regions == [_region(*PLATE)]
    assert window.surface.regions != [_region(*WINDOW)]
    # The plate's place is read in the window's own coordinates, which a layer
    # surface shares: a reading against anything else would shift the region.
    assert plate.bounds_asked_against == [window]


def test_the_region_follows_the_plate_when_it_grows_and_shrinks(surface_and_plate) -> None:
    window, plate = surface_and_plate
    window.fire("map")
    plate.bounds = (16, 16, 200, 140)
    window.frame()
    plate.bounds = (16, 16, 120, 140)
    window.frame()
    assert window.surface.regions == [
        _region(16, 16, 200, 60), _region(16, 16, 200, 140), _region(16, 16, 120, 140),
    ]


def test_a_plate_that_has_not_moved_does_not_set_the_region_again(surface_and_plate) -> None:
    window, plate = surface_and_plate
    window.fire("map")
    for _ in range(5):
        window.frame()
    assert window.surface.regions == [_region(*PLATE)]


def test_a_region_wanted_before_the_surface_exists_is_set_when_it_does(surface_and_plate) -> None:
    window, plate = surface_and_plate
    surface, window.surface = window.surface, None
    window.fire("map")
    window.frame()
    assert surface.regions == []
    window.surface = surface
    window.frame()
    assert surface.regions == [_region(*PLATE)]


def test_a_plate_not_yet_laid_out_leaves_the_window_as_it_is(surface_and_plate) -> None:
    """Nothing allocated reads as an empty region, which would make the whole window click-through."""
    window, plate = surface_and_plate
    plate.bounds = (16, 16, 0, 0)
    window.fire("map")
    window.frame()
    assert window.surface.regions == []
    plate.bounds = PLATE
    window.frame()
    assert window.surface.regions == [_region(*PLATE)]


def test_a_surface_shown_again_gets_its_region_again(surface_and_plate) -> None:
    """Hiding destroys the surface; the next show makes a new one with no region."""
    window, plate = surface_and_plate
    window.fire("map")
    window.fire("unmap")
    second = window.surface = Surface()
    window.fire("map")
    assert second.regions == [_region(*PLATE)]


def test_a_region_that_cannot_be_set_is_logged_once_and_the_plate_still_shows(
    surface_and_plate, caplog
) -> None:
    window, plate = surface_and_plate
    window.surface = Surface(failure=RuntimeError("no region for you"))
    with caplog.at_level(logging.ERROR):
        window.fire("map")
        for _ in range(5):
            window.frame()
    complaints = [r for r in caplog.records if "no region for you" in r.getMessage()]
    assert len(complaints) == 1
    # Showing is the caller's `present()`, which none of this touches: the
    # failure is swallowed into the log, not raised into the frame clock.
    assert window.ticks and all(func(window, Anything()) is True for func in window.ticks)


def test_the_signs_region_follows_its_width_as_it_eases(module) -> None:
    """Where #441 and #413 meet: each step of the eased width reaches the region.

    #441 changes the sign's width in one place, ``GtkSign._hold_the_plate_to``,
    by a size request on the plate; #413 reads the plate's allocation on every
    frame.  This plate's allocation is whatever width it was last asked for, as
    GTK lays it out, so the test runs the real ``_hold_the_plate_to`` through a
    width that eases from 120 to 200 px and reads the region after each frame.
    It fails if the width stops reaching the plate, or the region stops following it.
    """
    window, plate = _the_sign(module)
    window.surface = Surface()
    asked: list[int] = []

    def set_size_request(width, _height) -> None:
        if width >= 0:
            asked.append(width)
            plate.bounds = (16, 16, width, 60)

    plate.set_size_request = set_size_request
    plate.measure = lambda *_: (0, 0, -1, -1)  # the word fits: no letters held back
    plate.bounds = (16, 16, 120, 60)
    sign = types.SimpleNamespace(_word="Listening", _label=Anything(), _plate=plate)
    window.fire("map")
    for width in (120.0, 141.5, 172.25, 200.0):
        module.GtkSign._hold_the_plate_to(sign, width)
        window.frame()
    assert asked == [120, 142, 173, 200]
    assert window.surface.regions == [
        _region(16, 16, 120, 60), _region(16, 16, 142, 60),
        _region(16, 16, 173, 60), _region(16, 16, 200, 60),
    ]


class _Shown:
    """Writes down what a window is asked to do, and maps when it is presented.

    GTK maps a window on ``present()``; the compositor's answer is the ``map``
    signal, which is what hands the window's input region to
    :class:`_InputRegion`.  ``calls`` is the order of what the surface did to
    its window; ``hide`` stands for every way of taking a window down.
    """

    def __init__(self, window) -> None:
        self.window = window
        self.calls: list[str] = []
        self.visible = False
        window.present = self._present
        window.hide = lambda: self._down("hide")
        window.close = lambda: self._down("close")
        window.set_visible = self._set_visible
        window.is_visible = window.get_visible = lambda: self.visible

    def _present(self) -> None:
        self.calls.append("present")
        self.visible = True
        self.window.fire("map")

    def _down(self, how: str) -> None:
        self.calls.append(how)
        self.visible = False
        self.window.fire("unmap")

    def _set_visible(self, visible: bool) -> None:
        if visible:
            self._present()
        else:
            self._down("set_visible(False)")


@pytest.fixture
def on_the_spot(module):
    """The GTK thread's idle queue answered at once, and a thread that builds on the caller's."""
    module.GLib.idle_add = lambda func, *args: func(*args)
    module.GLib.timeout_add = lambda *_: 1
    module.GLib.source_remove = lambda *_: None
    module.gtk_thread = lambda: types.SimpleNamespace(build=lambda make: make())
    return module


def test_a_sign_whose_region_cannot_be_set_is_still_presented_and_stays_shown(
    on_the_spot, caplog
) -> None:
    sign = on_the_spot.GtkSign()
    sign._window.surface = Surface(failure=RuntimeError("no region for you"))
    sign._plate.bounds = PLATE
    shown = _Shown(sign._window)
    with caplog.at_level(logging.ERROR):
        sign.show("Listening")
        sign._window.frame()
    assert [r for r in caplog.records if "no region for you" in r.getMessage()]
    assert shown.calls == ["present"]
    assert shown.visible is True


def test_a_box_whose_region_cannot_be_set_is_still_presented_and_confirmed_shown(
    on_the_spot, caplog
) -> None:
    box = on_the_spot.GtkBox()
    box._window.surface = Surface(failure=RuntimeError("no region for you"))
    box._window.get_child().bounds = PLATE
    shown = _Shown(box._window)
    with caplog.at_level(logging.ERROR):
        confirm = box.show("Some text", "sv 0.99", object())
        box._window.frame()
    assert confirm(0.1) is True
    assert [r for r in caplog.records if "no region for you" in r.getMessage()]
    assert shown.calls == ["present"]
    assert shown.visible is True
