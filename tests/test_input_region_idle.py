"""The input region's per-frame check runs only while the plate can be changing (GitHub issue #455).

#413 made ``_InputRegion`` add a tick callback to the window that answered
"continue" for ever.  A GTK 4 widget with a tick callback keeps its frame clock
running while it is mapped, so a box left up woke GTK about sixty times a second
for nothing.  The check now installs itself on map, on a show, when a
standing box is restored, when the box's text changes (it is editable), and
while the sign's width eases, and removes itself after a few frames in which the plate's
allocation did not change.

The stubs are those of ``tests/test_input_region.py``, with one change: a
window, plate-holder and picture that really install and remove tick callbacks
(``Ticking``), so "no callback stays installed" is something the test can read.
It also lays the sign's plate out the way GTK does, **after** the tick callbacks
of a frame: a size asked for in one frame shows in the next frame's allocation.
What this proves is what the code installs and what it asks the surface for;
the CPU it saves is the laptop measurement the ticket leaves out.
"""

from __future__ import annotations

import logging

import pytest

from tests.test_input_region import (  # noqa: F401  (fixtures are used by name)
    PLATE,
    WINDOW,
    Surface,
    Widget,
    _Shown,
    _region,
    _the_box,
    _the_sign,
    module,
    on_the_spot,
)

#: "A few frames": the check must be gone within this many frames of the plate settling.
FEW = 12


class Ticking(Widget):
    """A widget whose tick callbacks really install, run and remove.

    ``installed`` is how many are on it now and ``runs`` how many times one ran.
    Removing an id that is not installed raises, as GTK complains of it.
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.callbacks: dict[int, object] = {}
        self.runs = 0
        self._next = 1

    @property
    def installed(self) -> int:
        return len(self.callbacks)

    def add_tick_callback(self, func) -> int:  # noqa: ANN001
        number = self._next
        self._next += 1
        self.callbacks[number] = func
        return number

    def remove_tick_callback(self, number) -> None:  # noqa: ANN001
        del self.callbacks[number]

    def frame(self) -> None:
        for number, func in list(self.callbacks.items()):
            if number not in self.callbacks:
                continue
            self.runs += 1
            if not func(self, object()):
                self.callbacks.pop(number, None)


@pytest.fixture
def ticking(module):  # noqa: F811
    """``module`` with windows and pictures that keep their tick callbacks honestly."""
    module.Gtk.Window = Ticking
    module.Gtk.DrawingArea = Ticking
    return module


@pytest.fixture(params=["sign", "box"])
def shown(request, ticking):
    """Window and plate of each surface, allocated at ``WINDOW`` and ``PLATE``."""
    window, plate = (_the_sign if request.param == "sign" else _the_box)(ticking)
    window.surface = Surface()
    window.bounds = WINDOW
    plate.bounds = PLATE
    return window, plate


def _frames_until_idle(window, limit: int = 200) -> int:
    """Run frames until the window has no tick callback left; say how many it took."""
    for count in range(limit + 1):
        if window.installed == 0:
            return count
        window.frame()
    raise AssertionError(f"a callback was still installed after {limit} frames")


def test_a_shown_plate_that_does_not_change_drops_its_tick_after_a_few_frames(shown) -> None:
    window, _plate = shown
    window.fire("map")
    assert window.installed == 1
    assert _frames_until_idle(window) <= FEW
    assert window.surface.regions == [_region(*PLATE)]


def test_a_settled_plate_costs_no_frame_callbacks(shown) -> None:
    window, _plate = shown
    window.fire("map")
    _frames_until_idle(window)
    runs = window.runs
    for _ in range(100):
        window.frame()
    assert window.runs == runs
    assert window.installed == 0


def test_a_surface_that_does_not_exist_yet_is_waited_for_not_given_up_on(shown) -> None:
    """Guard: the tick must not settle while it has not yet set anything."""
    window, _plate = shown
    surface, window.surface = window.surface, None
    window.fire("map")
    for _ in range(50):
        window.frame()
    assert window.installed == 1
    window.surface = surface
    window.frame()
    assert surface.regions == [_region(*PLATE)]


def test_a_plate_not_yet_laid_out_is_waited_for_not_given_up_on(shown) -> None:
    """Guard: an empty plate sets nothing, and the check goes on until it has a size."""
    window, plate = shown
    plate.bounds = (16, 16, 0, 0)
    window.fire("map")
    for _ in range(50):
        window.frame()
    assert window.installed == 1
    plate.bounds = PLATE
    window.frame()
    assert window.surface.regions == [_region(*PLATE)]


def test_unmapping_takes_the_tick_away_and_mapping_installs_it_again(shown) -> None:
    window, _plate = shown
    window.fire("map")
    window.fire("unmap")
    assert window.installed == 0
    second = window.surface = Surface()
    window.fire("map")
    assert window.installed == 1
    _frames_until_idle(window)
    assert second.regions == [_region(*PLATE)]


# ---------------------------------------------------------------------------
# A standing box given new text
# ---------------------------------------------------------------------------


def _a_standing_box(on_the_spot):  # noqa: ANN001, ANN202
    on_the_spot.Gtk.Window = Ticking
    box = on_the_spot.GtkBox()
    window = box._window
    window.surface = Surface()
    window.bounds = WINDOW
    plate = window.get_child()
    plate.bounds = PLATE
    _MappedOnce(window)
    box.show("Some text", "sv 0.99", object())
    return box, window, plate


def test_new_text_in_a_standing_box_installs_the_tick_again_and_the_region_follows(
    on_the_spot,  # noqa: F811
) -> None:
    box, window, plate = _a_standing_box(on_the_spot)
    _frames_until_idle(window)
    assert window.surface.regions == [_region(*PLATE)]

    plate.bounds = (16, 16, 200, 140)
    box.show("Some much longer text", "sv 0.99", object())
    assert window.installed == 1
    window.frame()
    assert window.surface.regions[-1] == _region(16, 16, 200, 140)
    assert _frames_until_idle(window) <= FEW
    assert window.surface.regions == [_region(*PLATE), _region(16, 16, 200, 140)]


def test_shows_in_a_row_leave_one_tick_callback_on_the_window(
    on_the_spot,  # noqa: F811
) -> None:
    box, window, _plate = _a_standing_box(on_the_spot)
    box.show("Second", "sv 0.99", object())
    box.show("Third", "sv 0.99", object())
    assert window.installed == 1
    _frames_until_idle(window)
    box.show("Fourth", "sv 0.99", object())
    box.show("Fifth", "sv 0.99", object())
    assert window.installed == 1


class _Buffer:
    """A text buffer that keeps the handlers connected to it and can emit a signal."""

    def __init__(self) -> None:
        self.handlers: dict[str, list] = {}

    def connect(self, signal, handler, *args):  # noqa: ANN001, ANN201
        self.handlers.setdefault(signal, []).append(handler)
        return len(self.handlers[signal])

    def emit(self, signal) -> None:  # noqa: ANN001
        for handler in list(self.handlers.get(signal, [])):
            handler(self)


class _TextView(Widget):
    """A text view over one buffer, so a handler connected to it is kept."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.buffer = _Buffer()

    def get_buffer(self) -> _Buffer:
        return self.buffer


def test_a_line_typed_into_a_standing_box_installs_the_tick_again_and_the_region_follows(
    on_the_spot,  # noqa: F811
) -> None:
    """The text is editable: a taller box with no show and no map still gets its region."""
    on_the_spot.Gtk.TextView = _TextView
    box, window, plate = _a_standing_box(on_the_spot)
    _frames_until_idle(window)
    assert window.installed == 0

    plate.bounds = (16, 16, 200, 80)  # the scroller grew by a line
    box._text.get_buffer().emit("changed")
    assert window.installed == 1
    window.frame()
    assert window.surface.regions[-1] == _region(16, 16, 200, 80)
    assert _frames_until_idle(window) <= FEW


def test_a_check_that_cannot_be_installed_is_logged_once_and_the_box_still_shows(
    on_the_spot, caplog  # noqa: F811
) -> None:
    box, window, plate = _a_standing_box(on_the_spot)
    _frames_until_idle(window)

    def refuse(_func):  # noqa: ANN001, ANN202
        raise RuntimeError("no tick for you")

    window.add_tick_callback = refuse
    with caplog.at_level(logging.ERROR):
        confirm = box.show("Some much longer text", "sv 0.99", object())
        box.show("And another", "sv 0.99", object())
    assert confirm(0.1) is True
    assert len([r for r in caplog.records if "no tick for you" in r.getMessage()]) == 1
    assert not [r for r in caplog.records if "could not be shown" in r.getMessage()]


# ---------------------------------------------------------------------------
# The sign: a changed word, with and without the ease
# ---------------------------------------------------------------------------

class _MappedOnce(_Shown):
    """A window that maps when it first appears and not again while it stands.

    ``_Shown`` fires ``map`` on every ``present()``; GTK does so only for a window
    that is not mapped, and a standing box or sign given new contents is not
    mapped again.  Firing it each time would re-arm the region's check by the
    back door and hide whether the show itself does.
    """

    def _present(self) -> None:
        if self.visible:
            self.calls.append("present")
            return
        super()._present()


#: The widths the stub layout gives the plate for each word.
NATURAL = {"": 50, "Listening": 100, "Transcribing": 140, "Cleaning": 90}


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0


def _a_sign(on_the_spot, *, animated: bool):  # noqa: ANN001, ANN202
    """A sign over stubs whose plate is laid out after each frame, as GTK does."""
    module = on_the_spot
    module.Gtk.Window = Ticking
    module.Gtk.DrawingArea = Ticking
    clock = _Clock()
    module._now = lambda: clock.now
    module._animations_on = lambda: animated
    sign = module.GtkSign()
    window, plate, label = sign._window, sign._plate, sign._label
    label.text = ""
    label.set_text = lambda text: setattr(label, "text", text)
    wanted: list = [None]  # the plate's size request, None when it asks for none

    def request(width, _height) -> None:
        wanted[0] = width if width >= 0 else None

    plate.set_size_request = request
    # GTK's answer is (minimum, natural, minimum baseline, natural baseline).
    plate.measure = lambda *_: (0, NATURAL[label.text], -1, -1)

    def lay_out() -> None:
        width = wanted[0] if wanted[0] is not None else NATURAL[label.text]
        plate.bounds = (16, 16, width, 60)

    lay_out()
    window.surface = Surface()
    window.bounds = WINDOW
    _MappedOnce(window)

    def step(seconds: float) -> None:
        """One frame: the tick callbacks run, then GTK lays the plate out."""
        clock.now += seconds
        sign._graphic.frame()
        window.frame()
        lay_out()

    return sign, window, plate, step, lay_out


def test_a_sign_given_another_word_without_animation_installs_the_tick_again(
    on_the_spot,  # noqa: F811
) -> None:
    sign, window, plate, step, lay_out = _a_sign(on_the_spot, animated=False)
    sign.show("Listening")
    lay_out()
    for _ in range(FEW + 2):
        step(1 / 60)
    assert window.installed == 0
    assert window.surface.regions[-1] == _region(16, 16, NATURAL["Listening"], 60)

    sign.show("Transcribing")  # no ease: the plate is another size at once
    assert window.installed == 1
    lay_out()
    step(1 / 60)
    assert window.surface.regions[-1] == _region(16, 16, NATURAL["Transcribing"], 60)
    assert _frames_until_idle_with(step, window) <= FEW


def _frames_until_idle_with(step, window, limit: int = 400) -> int:  # noqa: ANN001
    for count in range(limit + 1):
        if window.installed == 0:
            return count
        step(1 / 240)
    raise AssertionError(f"a callback was still installed after {limit} frames")


def test_the_region_ends_on_the_plates_final_size_after_the_width_ease(
    on_the_spot,  # noqa: F811
) -> None:
    """Grow, then shrink: the last frame's size reaches the region.

    The frame clock here runs at a thousand frames a second, so the ease is 140
    frames and its tail leaves the held width unchanged for far longer than the
    check waits: a check that gave up after quiet frames, and was not kept
    running by the ease itself, would be gone before the release gives the plate
    its natural width back.
    """
    sign, window, plate, step, lay_out = _a_sign(on_the_spot, animated=True)
    sign.show("Listening")
    lay_out()
    _frames_until_idle_with(step, window)

    widths_seen: list = []
    for word in ("Transcribing", "Cleaning"):  # grows 100 -> 140, then shrinks 140 -> 90
        sign.show(word)
        assert window.installed == 1
        for _ in range(400):
            step(1 / 1000)
            widths_seen.append(plate.bounds[2])
        assert plate.bounds[2] == NATURAL[word]
        assert window.surface.regions[-1] == _region(16, 16, NATURAL[word], 60)
        assert window.installed == 0
    assert max(widths_seen) > NATURAL["Transcribing"] - 1  # it did grow
    assert widths_seen[-1] == NATURAL["Cleaning"]  # and it did shrink


def test_a_width_ease_keeps_the_tick_installed_to_its_last_frame(
    on_the_spot,  # noqa: F811
) -> None:
    """The ease is not over until the plate is back at rest, and the check outlives it."""
    sign, window, plate, step, lay_out = _a_sign(on_the_spot, animated=True)
    sign.show("Transcribing")
    lay_out()
    _frames_until_idle_with(step, window)
    sign.show("Cleaning")
    while sign._width is not None:
        assert window.installed == 1
        step(1 / 1000)
    # The ease has just ended: the plate is asked for its natural width now and
    # the layout shows it on the next frame, which the check must still run.
    assert window.installed == 1
    step(1 / 1000)
    assert window.surface.regions[-1] == _region(16, 16, NATURAL["Cleaning"], 60)
