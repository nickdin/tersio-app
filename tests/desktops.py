"""A faked desktop layer for tests that take :func:`tersio.daemon.run` far enough.

:func:`tersio.desktop.detect` asks the bus which desktop this is and builds
that desktop's collaborators.  A test replaces it with :func:`fake_detect`,
which builds the same :class:`tersio.desktop.Desktop` from whatever
constructors the test has put on :data:`PARTS` — one attribute per
collaborator, so a test that wants one of them to refuse replaces that one
attribute the way it used to replace the daemon's own name for it.

The constructors are called with the arguments the KDE implementation gives
the real ones, in the same order (``tersio/desktop/kde/__init__.py``): the
portal from the bus, the delivery from the bus and the portal, the focus guard
from the bus, and the listener from the bus, the portal, the gesture callback
and the shortcuts.  Nothing here reaches a real bus or a real desktop.
"""
from __future__ import annotations

import functools

from tersio.desktop import Desktop


class _Parts:
    """The constructors :func:`fake_detect` builds from.  Set by each test."""

    portal = None
    delivery = None
    focus = None
    listener = None
    #: What :attr:`tersio.desktop.Desktop.missing_hotkeys` answers; ``None``
    #: leaves the default, which is a desktop with nothing missing.
    missing_hotkeys = None
    #: What :attr:`tersio.desktop.Desktop.recheck_missing_hotkeys` answers;
    #: ``None`` leaves the default, which asks nothing new.
    recheck_missing_hotkeys = None


#: Replaced attribute by attribute with ``monkeypatch.setattr``, which undoes
#: every one of them when the test ends.
PARTS = _Parts()


async def fake_detect(bus: object) -> Desktop:
    """Stand in for :func:`tersio.desktop.detect`: a desktop built from :data:`PARTS`."""
    signals = PARTS.portal(bus)
    delivery = PARTS.delivery(bus, signals)
    focus = PARTS.focus(bus)
    return Desktop(
        name="a faked desktop",
        hotkeys=functools.partial(PARTS.listener, bus, signals),
        focus=focus,
        delivery=delivery,
        signals=signals,
        screen_lock_interfaces=(),
        **({} if PARTS.missing_hotkeys is None else {"missing_hotkeys": PARTS.missing_hotkeys}),
        **(
            {}
            if PARTS.recheck_missing_hotkeys is None
            else {"recheck_missing_hotkeys": PARTS.recheck_missing_hotkeys}
        ),
    )


class NoProfileWindow:
    """Stands in for :class:`tersio.profile_window.ProfileWindow`: no window.

    Every test that takes :func:`tersio.daemon.run` far enough puts this where
    ``daemon.profile_window.build`` goes.  It counts the openings, for the test
    that clicks the tray's entry.
    """

    def __init__(self) -> None:
        self.opened = 0

    def open(self) -> None:
        self.opened += 1

    def ask_to_quit(self, quit_now) -> bool:  # noqa: ANN001
        """No window, so nothing is unsaved and *Quit* quits at once (#379)."""
        return False
