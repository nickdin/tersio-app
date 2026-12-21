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

from tersio.desktop import Desktop, front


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
    #: What :attr:`tersio.desktop.Desktop.open_terminal` does; ``None`` gives a
    #: fresh :class:`FakeTerminal` that records its calls (#699).
    open_terminal = None


#: Replaced attribute by attribute with ``monkeypatch.setattr``, which undoes
#: every one of them when the test ends.
PARTS = _Parts()


class FakeTerminal:
    """A test's terminal opener: records every call, opens nothing (#699).

    Set :attr:`error` to an exception and the next call raises it, the way a
    desktop that finds no terminal does.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.error: Exception | None = None

    def __call__(self, command: str, folder: object) -> None:
        self.calls.append((command, folder))
        if self.error is not None:
            raise self.error


class FrontingFocus:
    """A test's focus part, plus the two ways to bring a window forward (#710).

    Every test desktop answers :meth:`bring_forward` and :meth:`wait_for_focus`,
    whatever its own focus part does: a part that has them keeps them, and one
    that has not is wrapped here, everything else passing through to it.  The
    wrapper brings forward by recording the window and answering ``DONE`` (a
    window to bring) or ``NOTHING_TO_DO`` (none), and waits by reading the part's
    own ``current``.  A test that needs a failure sets :attr:`bring_result`.
    """

    def __init__(self, focus: object) -> None:
        self._focus = focus
        self.brought: list[object] = []
        self.bring_result: "front.FrontResult | None" = None

    def __getattr__(self, name: str) -> object:
        return getattr(self._focus, name)

    async def bring_forward(self, window: object) -> "front.FrontResult":
        self.brought.append(window)
        if self.bring_result is not None:
            return self.bring_result
        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(
        self, window: object, timeout: float = front.FOCUS_WAIT_S
    ) -> "front.FrontResult":
        return await front.wait_until_focused(self._focus.current, window, timeout=timeout)  # type: ignore[attr-defined]


async def fake_detect(bus: object) -> Desktop:
    """Stand in for :func:`tersio.desktop.detect`: a desktop built from :data:`PARTS`."""
    signals = PARTS.portal(bus)
    delivery = PARTS.delivery(bus, signals)
    focus = PARTS.focus(bus)
    if not (hasattr(focus, "bring_forward") and hasattr(focus, "wait_for_focus")):
        focus = FrontingFocus(focus)
    open_terminal = PARTS.open_terminal if PARTS.open_terminal is not None else FakeTerminal()
    return Desktop(
        name="a faked desktop",
        open_terminal=open_terminal,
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
