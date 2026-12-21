"""The Focus surface's fakes: every one answers the whole surface (#716).

A ``Focus`` fake handed straight to the code, not through ``tests/desktops.py``'s
``fake_detect`` (which wraps a part lacking the two bring-forward methods in
``FrontingFocus``), is not covered by that wrapper.  A fake missing a method does
not fail: the revision's paste road catches every exception, so the
``AttributeError`` from a missing ``bring_forward`` is swallowed into the box
road and the test passes for the wrong reason.  This is the guard
``tests/test_present.py`` and ``tests/test_notify.py`` hold for the presenter and
the notifier, in the same shape: the names of the methods are read off the real
protocol, :class:`tersio.desktop.Focus`, and the classes that owe them are found
by :mod:`surfaces` reading the test files.  ``current`` is the marker.
"""

from __future__ import annotations

import inspect

import surfaces

from tersio.desktop import Focus

#: The surface, read off the protocol, so a method added there is covered the
#: day it is written.
FOCUS_SURFACE = {
    name
    for name, member in vars(Focus).items()
    if not name.startswith("_") and inspect.iscoroutinefunction(member)
}


def test_the_surface_includes_the_two_ways_to_bring_a_window_forward() -> None:
    """Breaks if the surface is read so that #710's two methods drop out of it
    (a guard that checks only ``start``, ``current`` and ``close`` passes every
    fake that lacks them)."""
    assert {"bring_forward", "wait_for_focus", "current"} <= FOCUS_SURFACE


def test_every_focus_fake_in_the_suite_answers_the_whole_surface() -> None:
    """Breaks if any fake standing in for ``Focus`` lacks a method of it.

    The failure names each such fake and what it is missing, whether the fake is
    one ``fake_detect`` would wrap or one handed straight to the code.
    """
    assert surfaces.incomplete(surfaces.test_files(), "current", FOCUS_SURFACE) == {}
