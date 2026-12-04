"""The suite's wall around the real window builder (GitHub issue #497).

``CLAUDE.md`` says every test that runs the daemon far enough replaces
the window's builder, or it may open a real window.  Before #497 that rested
on each test remembering to; nothing failed a test that forgot.  ``conftest.py``
now makes :func:`tersio.profile_window._import_window` — the one road from the
window's logic to its drawing, the profile window's and the history's alike —
raise in every test, so a test that reaches it fails by name.  The opt-out is
``@pytest.mark.real_window_builder``, for the tests whose subject *is* that
road (``tests/test_desktop_layer.py``); they replace the desktop's surface
themselves, so they never draw either.
"""

from __future__ import annotations

import pytest


def test_a_test_that_reaches_the_real_window_builder_fails_by_name() -> None:
    from tersio import profile_window

    with pytest.raises(AssertionError, match="real window builder"):
        profile_window._import_window()


@pytest.mark.real_window_builder
def test_a_marked_test_reaches_the_road_and_the_road_asks_the_surface(monkeypatch: pytest.MonkeyPatch) -> None:
    """The opt-out steps aside: the marked test sees the module's own function."""
    from tersio import desktop, profile_window

    class Drawing:
        pass

    monkeypatch.setattr(desktop, "profile_window_surface", lambda: Drawing)

    assert profile_window._import_window() is Drawing
