"""A changed input region is committed with a frame (GitHub issue #456).

Wayland applies a surface's input region at its next commit.  ``_InputRegion``
sets it from a frame-clock callback, and if that frame was the last repaint (the
sign's pill finishing its narrowing) the compositor could keep the old, wider
region until something redraws.  So a frame that changed the region asks the
window for a redraw, once, after setting it; a frame that changed nothing asks
for none; a region that cannot be set asks for none and logs as before.

What this proves is what the code asks the window for.  Whether a compositor
shows the lag was not reached on the laptop (#413's drive, 2026-12-02): the fix
stands on Wayland's commit rule.  The stubs are the ones of
``tests/test_input_region.py``.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from tests.test_input_region import (  # noqa: F401  (module is a fixture)
    PLATE,
    WINDOW,
    Surface,
    _the_box,
    _the_sign,
    module,
)

GOLDEN = Path(__file__).parent / "goldens" / "456-region-failure-log.txt"


@pytest.fixture(params=["sign", "box"])
def shown(request, module):
    """Window and plate of each surface, with the window's redraw requests and the surface's regions in one list."""
    window, plate = (_the_sign if request.param == "sign" else _the_box)(module)
    events: list = []

    class RecordingSurface(Surface):
        def set_input_region(self, region) -> None:
            super().set_input_region(region)
            events.append(("region", region))

    window.surface = RecordingSurface()
    window.bounds = WINDOW
    plate.bounds = PLATE
    # An attribute on the instance wins over the stub's catch-all.
    window.queue_draw = lambda: events.append(("redraw",))
    return window, plate, events


def test_a_frame_that_changes_the_region_asks_for_one_redraw_after_setting_it(shown) -> None:
    window, plate, events = shown
    window.fire("map")
    plate.bounds = (16, 16, 120, 60)
    window.frame()
    kinds = [event[0] for event in events]
    assert kinds == ["region", "redraw", "region", "redraw"]


def test_a_frame_that_changes_nothing_asks_for_no_redraw(shown) -> None:
    window, _plate, events = shown
    window.fire("map")
    before = list(events)
    for _ in range(5):
        window.frame()
    assert events == before
    assert [event[0] for event in events] == ["region", "redraw"]


def test_a_plate_not_yet_laid_out_asks_for_no_redraw(shown) -> None:
    window, plate, events = shown
    plate.bounds = (16, 16, 0, 0)
    window.fire("map")
    window.frame()
    assert events == []


def test_a_region_that_cannot_be_set_asks_for_no_redraw_and_logs_as_before(
    shown, caplog
) -> None:
    window, _plate, events = shown
    window.surface = Surface(failure=RuntimeError("no region for you"))
    with caplog.at_level(logging.DEBUG):
        window.fire("map")
        for _ in range(5):
            window.frame()
    assert events == []
    log = "".join(f"{r.levelname}: {r.getMessage()}\n" for r in caplog.records)
    golden = GOLDEN.read_text()
    # The golden was taken from the sign; the box names itself instead.
    assert log.replace("the box", "the sign") == golden
