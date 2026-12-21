"""The sign shows a moving picture beside its word (GitHub issue #402).

Two halves.  The geometry, ``tersio/desktop/signgeometry.py``, is plain
arithmetic and is called here directly.  The drawing, ``GtkSign`` in
``tersio/desktop/layershell.py``, needs GTK and a compositor, and no test may
import it by its own name (``tests/test_overlay.py``), so it is loaded from
source under a private name over stubs that *behave* (a window that is visible
once presented, a drawing area that hands out tick-callback ids), and the
sign's own methods are called.  What the picture looks like on a screen, and
whether the desktop's animation setting is honoured by a real GTK, is the
laptop hand-drive in ``docs/acceptance-queue.md``.
"""

from __future__ import annotations

import ctypes
import importlib.util
import itertools
import re
import sys
import types
from pathlib import Path

import pytest

from tersio.desktop import signgeometry as geometry

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "tersio" / "desktop" / "layershell.py"
STILL_FRAMES = ROOT / "docs" / "design" / "assets" / "sign"

STATES = (geometry.LISTENING, geometry.TRANSCRIBING, geometry.CLEANING)


# ---------------------------------------------------------------------------
# The geometry
# ---------------------------------------------------------------------------


def _numbers(text: str) -> list[float]:
    return [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", text)]


def _still_frame_strokes(state: str) -> set[tuple]:
    """The strokes of ``assets/sign/<state>.svg`` as (x1, y1, x2, y2, width, opacity)."""
    svg = (STILL_FRAMES / f"{state}.svg").read_text()
    root_width = float(re.search(r'<g[^>]*stroke-width="([\d.]+)"', svg).group(1))
    found: set[tuple] = set()
    for element in re.findall(r"<(?:line|path)\b[^>]*>", svg):
        width = float(re.search(r'stroke-width="([\d.]+)"', element).group(1)) if "stroke-width" in element else root_width
        opacity = float(re.search(r'\bopacity="([\d.]+)"', element).group(1)) if re.search(r'\bopacity="', element) else 1.0
        if element.startswith("<line"):
            x1, x2, y1, y2 = (float(re.search(rf'{k}="([\d.]+)"', element).group(1)) for k in ("x1", "x2", "y1", "y2"))
            found.add((x1, y1, x2, y2, width, opacity))
            continue
        d = re.search(r' d="([^"]+)"', element).group(1)
        # "M4 6H28M4 14H20" and "M2 2V18" are the only shapes the files use.
        for move in re.findall(r"M[\d. ]+[HV][\d.]+", d):
            nums = _numbers(move)
            if "H" in move:
                x, y, end = nums
                found.add((x, y, end, y, width, opacity))
            else:
                x, y, end = nums
                found.add((x, y, x, end, width, opacity))
    return found


def _as_strokes(lines, state: str) -> set[tuple]:
    out = set()
    for line in lines:
        # A muted stroke is drawn in the original at rgba(.., .66), written
        # there as a colour, not as the element's opacity; the geometry folds
        # it into the opacity, so undo that to compare with the file.
        opacity = line.opacity / geometry.MUTED_ALPHA if line.muted else line.opacity
        out.add((line.x1, line.y1, line.x2, line.y2, line.width, round(opacity, 6)))
    return out


@pytest.mark.parametrize("state", [geometry.LISTENING, geometry.CLEANING])
def test_the_geometry_at_time_zero_is_the_still_frame(state) -> None:
    """Listening and Cleaning begin their loop at their still frame (the SVGs' own time zero)."""
    assert _as_strokes(geometry.shapes(state, 0.0), state) == _still_frame_strokes(state)


@pytest.mark.parametrize("state", STATES)
def test_the_still_frame_is_the_design_systems_still_file(state) -> None:
    assert _as_strokes(geometry.still(state), state) == _still_frame_strokes(state)


def test_transcribing_at_time_zero_has_the_still_bars_and_nothing_written_yet() -> None:
    """The original starts with both strokes unwritten (dash offset = full length)."""
    at_zero = _as_strokes(geometry.shapes(geometry.TRANSCRIBING, 0.0), geometry.TRANSCRIBING)
    bars = {s for s in _still_frame_strokes(geometry.TRANSCRIBING) if s[0] in (4.0, 11.0)}
    assert at_zero == bars


def test_listening_reaches_the_originals_keyframes() -> None:
    """At 0.2 and 0.4 of the loop the first bar's top is 5 then 4 (keyTimes of the SVG)."""
    tops = [
        geometry.shapes(geometry.LISTENING, 1.4 * phase)[0].y1 for phase in (0.0, 0.2, 0.4, 0.6, 1.0)
    ]
    assert tops == pytest.approx([8, 5, 4, 5, 8])


def test_transcribing_strokes_are_written_out_and_then_fade() -> None:
    def strokes(phase):
        return [s for s in geometry.shapes(geometry.TRANSCRIBING, 1.8 * phase) if s.x1 >= 19]

    assert strokes(0.0) == []
    [first] = strokes(0.28)
    assert (first.x1, first.x2) == (19, 28)
    both = strokes(0.6)
    assert [(s.x1, s.x2) for s in both] == [(19, 28), (34, 40)]
    assert all(s.opacity == 1.0 for s in both)
    assert all(0 < s.opacity < 1 for s in strokes(0.87))
    assert all(s.opacity == 0.0 for s in strokes(0.99))


def test_cleaning_sweep_passes_over_the_lines_and_wipes_the_bits() -> None:
    def sweep(phase):
        return geometry.shapes(geometry.CLEANING, 2.0 * phase)[-1]

    assert sweep(0.0).opacity == 0.0
    assert sweep(0.72).x1 == pytest.approx(42)
    assert sweep(0.3).opacity == pytest.approx(0.9)
    bits = lambda phase: geometry.shapes(geometry.CLEANING, 2.0 * phase)[2:4]
    assert all(b.opacity == pytest.approx(0.66) for b in bits(0.3))
    assert all(b.opacity == 0.0 for b in bits(0.8))


@pytest.mark.parametrize("state", STATES)
def test_a_loop_repeats(state) -> None:
    loop = geometry.LOOP_SECONDS[state]
    early = geometry.shapes(state, 0.37 * loop)
    later = geometry.shapes(state, 3.37 * loop)
    assert len(early) == len(later)
    for one, other in zip(early, later):
        assert (one.x1, one.y1, one.x2, one.y2, one.opacity) == pytest.approx(
            (other.x1, other.y1, other.x2, other.y2, other.opacity)
        )


def test_the_loop_lengths_are_the_originals() -> None:
    assert geometry.LOOP_SECONDS == {
        "listening": 1.4, "transcribing": 1.8, "cleaning": 2.0, "translating": 2.4,
        "revising": 2.2,
    }


def test_the_first_three_words_name_their_states_and_another_word_none() -> None:
    assert [geometry.state_for_words(w) for w in ("Listening", "Transcribing", "Cleaning")] == list(STATES)
    assert geometry.state_for_words("Hello") is None


def test_the_crossfade_fades_out_then_in_and_then_rests() -> None:
    half = geometry.CROSSFADE_SECONDS / 2
    assert geometry.crossfade(0.0) == (1.0, False)
    assert geometry.crossfade(half / 2)[0] == pytest.approx(0.5)
    assert geometry.crossfade(half) == (0.0, True)
    assert geometry.crossfade(half * 1.5)[0] == pytest.approx(0.5)
    assert geometry.crossfade(geometry.CROSSFADE_SECONDS) == (1.0, True)
    assert geometry.crossfade(5.0) == (1.0, True)


# ---------------------------------------------------------------------------
# The drawing, over stubs that behave
# ---------------------------------------------------------------------------


class Anything:
    """Accepts any call and any attribute, for the parts of GTK this file does not care about."""

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return Anything()

    def __call__(self, *args, **kwargs):
        return Anything()


class Widget:
    """A GTK widget that remembers what it was asked and behaves like one."""

    _ids = itertools.count(1)

    def __init__(self, *args, **kwargs) -> None:
        self.classes: list[str] = []
        self.children: list[Widget] = []
        self.child = None
        self.opacity = 1.0
        self.visible = False
        self.can_target = True
        self.focusable = True
        self.draws_asked = 0
        self.ticks: dict[int, object] = {}
        self.ticks_added = 0
        self.ticks_removed: list[int] = []
        self.accessible: list[tuple] = []
        self.text = ""
        self.requested = -1
        self.ellipsize = None
        self.max_chars = -1
        self.draw_func = None

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return Anything()

    def add_css_class(self, name): self.classes.append(name)
    def remove_css_class(self, name):
        if name in self.classes:
            self.classes.remove(name)
    def get_child(self): return self.child
    def append(self, child): self.children.append(child)
    def set_child(self, child): self.child = child
    def set_opacity(self, value): self.opacity = value
    def set_visible(self, value): self.visible = value
    def is_visible(self): return self.visible
    def present(self): self.visible = True
    def set_can_target(self, value): self.can_target = value
    def set_focusable(self, value): self.focusable = value
    def set_text(self, text): self.text = text
    def queue_draw(self): self.draws_asked += 1
    def set_draw_func(self, func): self.draw_func = func
    def update_property(self, properties, values): self.accessible.append((properties, values))

    def set_size_request(self, width, height): self.requested = width
    def set_ellipsize(self, mode): self.ellipsize = mode
    def set_max_width_chars(self, chars): self.max_chars = chars

    def measure(self, orientation, for_size):
        """(minimum, natural, ...) as a real widget answers: a label is 10 px a letter,
        the picture 44, a plate its children plus 36 of padding and edge, and a width
        asked for with ``set_size_request`` is a minimum that never undercuts the
        natural width (#441, #446).  An ellipsizing label with ``max_width_chars``
        set never asks for more than that many letters, as GTK's does."""
        if self.children:
            natural = sum(child.measure(orientation, -1)[1] for child in self.children) + 36
        elif self.text:
            natural = 10 * len(self.text)
            if self.ellipsize is not None and self.max_chars > 0:
                natural = min(natural, 10 * self.max_chars)
        else:
            natural = 44
        natural = max(natural, self.requested)
        return (0, natural, -1, -1)

    def add_tick_callback(self, func):
        number = next(self._ids)
        self.ticks[number] = func
        self.ticks_added += 1
        return number

    def remove_tick_callback(self, number):
        self.ticks.pop(number)
        self.ticks_removed.append(number)


class FakeCairo:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.path: list[tuple] = []

    def set_line_cap(self, cap): self.calls.append(("cap", cap))
    def set_source_rgba(self, r, g, b, a): self.calls.append(("rgba", r, g, b, a))
    def set_line_width(self, w): self.calls.append(("width", w))
    def move_to(self, x, y): self.path = [(x, y)]
    def line_to(self, x, y): self.path.append((x, y))
    def stroke(self): self.calls.append(("stroke", *self.path[0], *self.path[1]))

    def strokes(self) -> list[tuple]:
        return [c[1:] for c in self.calls if c[0] == "stroke"]


@pytest.fixture
def sign_module(monkeypatch):
    """``layershell.py`` loaded from source under a private name, over behaving stubs."""
    settings = types.SimpleNamespace(animations=True)

    class SettingsObject:
        def get_property(self, name):
            assert name == "gtk-enable-animations"
            return settings.animations

    class Settings:
        @staticmethod
        def get_default():
            return SettingsObject()

    repository = types.ModuleType("gi.repository")
    repository.Gdk = Widget()
    timers: dict[int, tuple] = {}
    timer_ids = itertools.count(1)

    def timeout_add(milliseconds, func, *args):
        number = next(timer_ids)
        timers[number] = (milliseconds, func, args)
        return number

    repository.GLib = types.SimpleNamespace(
        SOURCE_REMOVE=False, SOURCE_CONTINUE=True, idle_add=lambda *a: 0,
        timeout_add=timeout_add, source_remove=lambda number: timers.pop(number),
    )
    repository.Gtk = types.SimpleNamespace(
        Window=Widget, Box=Widget, Label=Widget, DrawingArea=Widget, Button=Widget,
        TextView=Widget, ScrolledWindow=Widget, EventControllerKey=Widget,
        Orientation=types.SimpleNamespace(HORIZONTAL="h"),
        AccessibleProperty=types.SimpleNamespace(LABEL="label"),
        Settings=Settings,
    )
    repository.Gtk4LayerShell = Anything()
    gi = types.ModuleType("gi")
    gi.require_version = lambda *_: None
    gi.repository = repository
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)
    monkeypatch.setattr(ctypes, "CDLL", lambda *_: None)
    name = "sign_motion_under_test"
    spec = importlib.util.spec_from_file_location(name, SOURCE)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    assert "tersio.desktop.layershell" not in sys.modules
    module.settings = settings
    module.timers = timers

    def run_the_timers() -> None:
        """Let every waiting ``GLib.timeout_add`` callback run, as GTK would after its wait."""
        for number in list(timers):
            _milliseconds, func, args = timers.pop(number)
            func(*args)

    module.run_the_timers = run_the_timers
    module.clock = types.SimpleNamespace(now=100.0)
    monkeypatch.setattr(module, "_now", lambda: module.clock.now)
    return module


@pytest.fixture
def sign(sign_module):
    """A sign built from its own ``_make`` without starting the GTK thread."""
    built = sign_module.GtkSign.__new__(sign_module.GtkSign)
    built._attach(*sign_module.GtkSign._make())
    built.module = sign_module
    return built


def test_the_sign_is_a_plate_holding_a_picture_and_a_word(sign) -> None:
    assert sign._plate.classes == ["tersio-sign"]
    assert sign._plate.children == [sign._graphic, sign._label]
    assert sign._graphic.classes == ["tersio-sign-graphic"]
    assert sign._label.classes == ["tersio-sign-word"]
    assert sign._window.child is sign._plate


def test_the_sign_takes_neither_the_pointer_nor_the_keyboard_focus(sign) -> None:
    for widget in (sign._plate, sign._graphic, sign._label):
        assert widget.can_target is False
        assert widget.focusable is False


def test_the_word_is_the_accessible_name(sign) -> None:
    sign._show_now("Transcribing")
    assert sign._plate.accessible[-1] == (["label"], ["Transcribing"])
    assert sign._label.text == "Transcribing"


def test_a_redraw_is_scheduled_while_the_sign_is_visible(sign) -> None:
    sign._show_now("Listening")
    assert sign._window.visible
    [tick] = sign._graphic.ticks.values()
    before = sign._graphic.draws_asked
    assert tick(sign._graphic, None) is True
    assert sign._graphic.draws_asked == before + 1


def test_no_redraw_is_scheduled_while_the_sign_is_hidden(sign) -> None:
    sign._show_now("Listening")
    sign._hide_now()
    # The sign now waits out its leave (#401) before the window goes.
    sign.module.run_the_timers()
    assert not sign._window.visible
    assert sign._graphic.ticks == {}, "the frame clock is still being followed"
    sign._show_now("Listening")
    [tick] = sign._graphic.ticks.values()
    sign._graphic.draws_asked = 0
    sign._window.visible = False  # hidden from outside, with the tick still queued
    assert tick(sign._graphic, None) is False
    assert sign._graphic.draws_asked == 0


def test_hiding_stops_the_frame_clock_and_showing_again_starts_one(sign) -> None:
    sign._show_now("Listening")
    sign._show_now("Listening")
    assert sign._graphic.ticks_added == 1, "two frame clocks for one sign"
    sign._hide_now()
    assert len(sign._graphic.ticks_removed) == 1
    sign._show_now("Cleaning")
    assert sign._graphic.ticks_added == 2
    assert len(sign._graphic.ticks) == 1


def test_the_picture_is_drawn_from_the_geometry_at_the_moment(sign) -> None:
    sign._show_now("Listening")
    sign.module.clock.now = 100.0 + 0.28
    cr = FakeCairo()
    sign._draw(sign._graphic, cr, 44, 20)
    expected = [
        (l.x1, l.y1, l.x2, l.y2)
        for l in geometry.shapes(geometry.LISTENING, 0.28)
    ]
    # Flattened: pytest 9.2 refuses approx over a list of tuples.
    assert len(cr.strokes()) == len(expected)
    assert [v for stroke in cr.strokes() for v in stroke] == pytest.approx(
        [v for stroke in expected for v in stroke]
    )
    assert ("cap", 1) in cr.calls


def test_with_animations_off_each_state_holds_its_still_frame(sign) -> None:
    sign.module.settings.animations = False
    for words, state in (("Listening", "listening"), ("Transcribing", "transcribing"), ("Cleaning", "cleaning")):
        sign._show_now(words)
        sign.module.clock.now += 0.9
        cr = FakeCairo()
        sign._draw(sign._graphic, cr, 44, 20)
        assert cr.strokes() == [(l.x1, l.y1, l.x2, l.y2) for l in geometry.still(state)]
        assert sign._graphic.ticks == {}, "a frame clock ran with animations off"
        assert sign._label.text == words


def test_the_animation_setting_is_read_each_time_the_sign_appears(sign) -> None:
    sign.module.settings.animations = False
    sign._show_now("Listening")
    sign._hide_now()
    sign.module.settings.animations = True
    sign._show_now("Listening")
    assert len(sign._graphic.ticks) == 1


def test_a_change_of_state_cross_fades_the_picture_and_the_word(sign) -> None:
    sign._show_now("Listening")
    [tick] = sign._graphic.ticks.values()
    sign._show_now("Transcribing")
    assert sign._label.text == "Listening", "the word switched before it faded out"
    clock = sign.module.clock
    clock.now += 0.03
    tick(sign._graphic, None)
    assert 0 < sign._label.opacity < 1 and sign._label.text == "Listening"
    assert sign._graphic.opacity == sign._label.opacity
    clock.now += 0.05
    tick(sign._graphic, None)
    assert sign._label.text == "Transcribing" and sign._state == "transcribing"
    assert sign._label.opacity < 1
    clock.now += 0.2
    tick(sign._graphic, None)
    assert sign._label.opacity == 1.0 and sign._graphic.opacity == 1.0
    assert sign._fade is None


def test_with_animations_off_a_change_of_state_is_at_once(sign) -> None:
    sign.module.settings.animations = False
    sign._show_now("Listening")
    sign._show_now("Cleaning")
    assert sign._label.text == "Cleaning"
    assert sign._label.opacity == 1.0


def test_a_word_that_is_none_of_the_three_is_said_loudly_and_shown_without_a_picture(sign, caplog) -> None:
    with caplog.at_level("ERROR"):
        sign._show_now("Dancing")
    assert "Dancing" in caplog.text
    assert sign._label.text == "Dancing"
    assert sign._graphic.visible is False
    cr = FakeCairo()
    sign._draw(sign._graphic, cr, 44, 20)
    assert cr.strokes() == []


def test_the_new_picture_moves_during_the_second_half_of_the_cross_fade(sign) -> None:
    """#415: the new state is applied once, then its picture runs on its own clock."""
    sign._show_now("Listening")
    [tick] = sign._graphic.ticks.values()
    sign._show_now("Transcribing")
    clock = sign.module.clock
    start = clock.now
    sign._plate.accessible.clear()
    clock.now = start + 0.08  # past the half, inside the whole
    tick(sign._graphic, None)
    started_at = sign._started
    assert started_at == start + 0.08
    clock.now = start + 0.10
    tick(sign._graphic, None)
    assert sign._started == started_at, "the new picture was restarted on a later frame"
    cr = FakeCairo()
    sign._draw(sign._graphic, cr, 44, 20)
    expected = geometry.shapes(geometry.TRANSCRIBING, 0.02)
    assert [v for s in cr.strokes() for v in s] == pytest.approx(
        [v for l in expected for v in (l.x1, l.y1, l.x2, l.y2)]
    )


def test_the_accessible_name_is_set_once_per_change_of_state(sign) -> None:
    """#415: not again on every frame of the second half."""
    sign._show_now("Listening")
    [tick] = sign._graphic.ticks.values()
    sign._show_now("Transcribing")
    clock = sign.module.clock
    sign._plate.accessible.clear()
    for step in (0.075, 0.09, 0.105, 0.12, 0.2):
        clock.now = 100.0 + step
        tick(sign._graphic, None)
    assert len(sign._plate.accessible) == 1


def test_a_second_change_mid_fade_carries_on_from_the_opacity_it_has(sign) -> None:
    """#423: a third state shown a quarter-way in does not jump back to full."""
    sign._show_now("Listening")
    [tick] = sign._graphic.ticks.values()
    sign._show_now("Transcribing")
    clock = sign.module.clock
    clock.now = 100.0 + 0.035  # a quarter of the fade
    tick(sign._graphic, None)
    before = sign._label.opacity
    assert 0 < before < 1
    sign._show_now("Cleaning")
    tick(sign._graphic, None)
    assert sign._label.opacity <= before


def test_a_second_change_in_the_rising_half_fades_out_from_where_it_is(sign) -> None:
    """#423: opacity never rises above what it was when the next change arrived."""
    sign._show_now("Listening")
    [tick] = sign._graphic.ticks.values()
    sign._show_now("Transcribing")
    clock = sign.module.clock
    clock.now = 100.0 + 0.105  # three quarters: rising
    tick(sign._graphic, None)
    before = sign._label.opacity
    assert 0 < before < 1
    sign._show_now("Cleaning")
    tick(sign._graphic, None)
    assert sign._label.opacity <= before + 1e-9
    clock.now += 0.2
    tick(sign._graphic, None)
    clock.now += 0.2
    tick(sign._graphic, None)
    assert sign._state == "cleaning" and sign._label.opacity == 1.0


def test_showing_the_state_already_drawn_mid_fade_does_not_cut_to_full(sign) -> None:
    """#423: the else branch used to set opacity 1.0 at once."""
    sign._show_now("Listening")
    [tick] = sign._graphic.ticks.values()
    sign._show_now("Transcribing")
    clock = sign.module.clock
    clock.now = 100.0 + 0.105
    tick(sign._graphic, None)
    before = sign._label.opacity
    assert 0 < before < 1
    sign._show_now("Transcribing")
    assert sign._label.opacity == before


def test_a_drawing_that_fails_is_said_once_and_draws_nothing(sign, caplog) -> None:
    """#420: the draw function is a GLib callback; its error must land in the log, once."""

    class Refusing(FakeCairo):
        def set_line_cap(self, cap):
            raise TypeError("Couldn't find foreign struct converter for 'cairo.Context'")

    sign._show_now("Listening")
    cr = Refusing()
    with caplog.at_level("ERROR"):
        sign._draw(sign._graphic, cr, 44, 20)
        sign._draw(sign._graphic, cr, 44, 20)
        sign._draw(sign._graphic, cr, 44, 20)
    assert cr.strokes() == []
    messages = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert len(messages) == 1
    assert "foreign struct converter" in messages[0]


def test_each_stroke_is_painted_at_its_own_width_and_opacity(sign) -> None:
    """#416: Cleaning part-way through its loop has muted lines and fading bits."""
    sign._show_now("Cleaning")
    sign.module.clock.now = 100.0 + 0.9
    expected = geometry.shapes(geometry.CLEANING, 0.9)
    assert len({(l.width, l.opacity) for l in expected}) > 1, "this moment cannot tell"
    cr = FakeCairo()
    sign._draw(sign._graphic, cr, 44, 20)
    painted = []
    width = alpha = None
    for call in cr.calls:
        if call[0] == "width":
            width = call[1]
        elif call[0] == "rgba":
            alpha = call[4]
        elif call[0] == "stroke":
            painted.append((width, alpha))
    assert len(painted) == len(expected)
    assert [v for p in painted for v in p] == pytest.approx(
        [v for l in expected for v in (l.width, l.opacity)]
    )
