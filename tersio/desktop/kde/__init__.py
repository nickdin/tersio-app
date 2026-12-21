"""The desktop layer on KDE Plasma (Wayland): portals for keys, KWin for focus.

The first three capabilities are the code that ran Tersio on KDE before the
layer existed, moved behind the surface unchanged in behaviour (GitHub issue
#98); the fourth came later (GitHub issue #626):

* hotkeys — the GlobalShortcuts portal, :mod:`tersio.desktop.kde.hotkeys`;
* focus — a script loaded into KWin, :mod:`tersio.desktop.kde.focus`;
* delivery — ``wl-copy`` plus ``Ctrl+V`` through the RemoteDesktop portal,
  :mod:`tersio.desktop.kde.deliver`;
* the marked text — the shared primary-selection read, with Plasma's
  middle-click switch, :mod:`tersio.desktop.kde.marked`.

The corner is drawn by the shared :mod:`tersio.desktop.layershell`.

**Chosen when KWin owns its name on the session bus.**  KWin is the compositor
on KDE Plasma's Wayland session, so it is running before any application
starts, and the focus reading cannot work without it.  Two of the three
capabilities need the portal too, but the portal alone does not say which
desktop is behind it — every desktop that serves portals would answer.
**Inferred, not measured:** no KDE machine was at hand when this check was
written (2026-09-17, Nicklas's laptop having moved to Omarchy).  The hand-drive
on GitHub issue #98 is what confirms it.
"""
from __future__ import annotations

import asyncio
import functools
from typing import TYPE_CHECKING

from dbus_fast import Message, MessageType

from tersio.desktop import Desktop, DesktopError
from tersio.desktop.kde.deliver import Delivery
from tersio.desktop.kde.focus import KWIN_BUS, FocusGuard
from tersio.desktop.kde import hotkeys, marked, terminal
from tersio.desktop.portal import Portal

if TYPE_CHECKING:
    from dbus_fast.aio import MessageBus

#: Session-bus interfaces that announce the screen locking and unlocking.
#:
#: Both are served by KDE's screen locker on the bus Tersio is already
#: connected to, and both carry the same member and the same one-boolean body,
#: so they are read as one signal and the second copy of a lock is ignored.
#: Two names rather than one because the freedesktop name is the one most
#: desktops use and the other is KDE's own; subscribing to both costs one extra
#: match rule and one ignored message per lock.  **Whether a given desktop's
#: locker says either is not a given** — a desktop that says neither gets the
#: timeout.
#:
#: **Not measured.**  The names are taken from the interfaces KDE's screen
#: locker publishes, not from a reading of Nicklas's own bus, so the honest
#: status is *inferred*.  Nothing breaks if they are wrong: no signal arrives,
#: and :data:`tersio.lostrelease.LOST_RELEASE_TIMEOUT_S` finishes the dictation
#: instead — slower, never broken.  Confirming it is one line at a terminal:
#: ``gdbus monitor --session --dest org.freedesktop.ScreenSaver``, then lock
#: the screen.
SCREEN_LOCK_INTERFACES = ("org.freedesktop.ScreenSaver", "org.kde.screensaver")


#: What :class:`tersio.desktop.NoDesktop` says was looked for.
LOOKS_FOR = f"KDE Plasma (KWin, {KWIN_BUS}, on the session bus)"

#: How long the bus gets to answer whether KWin is there.  One round trip to the
#: bus daemon itself, which answers in microseconds when it answers at all.
_ASK_TIMEOUT_S = 1.0


async def offered(bus: "MessageBus") -> bool:
    """Whether KWin owns its name on this session bus.  Raises on no answer."""
    reply = await asyncio.wait_for(
        bus.call(
            Message(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member="NameHasOwner",
                signature="s",
                body=[KWIN_BUS],
            )
        ),
        timeout=_ASK_TIMEOUT_S,
    )
    if reply.message_type is MessageType.ERROR:
        raise DesktopError(f"the bus refused NameHasOwner({KWIN_BUS}): {reply.error_name}")
    return bool(reply.body[0])


def build(bus: "MessageBus") -> Desktop:
    """The KDE implementation: hotkeys, focus and delivery share one portal connection."""
    portal = Portal(bus)
    # Built in the order the daemon built them before the layer existed.
    delivery = Delivery(bus, portal)
    focus = FocusGuard(bus)
    return Desktop(
        name="KDE Plasma",
        hotkeys=functools.partial(hotkeys.listener, bus, portal),
        focus=focus,
        delivery=delivery,
        signals=portal,
        screen_lock_interfaces=SCREEN_LOCK_INTERFACES,
        grant_exposures=delivery.exposure_cards,
        read_marked_text=marked.reader(),
        open_terminal=terminal.open_terminal,
    )


__all__ = ["LOOKS_FOR", "SCREEN_LOCK_INTERFACES", "build", "offered"]
