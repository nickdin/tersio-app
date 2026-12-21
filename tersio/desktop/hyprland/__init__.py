"""The desktop layer on Hyprland (Omarchy): the portal for keys, the config for bindings.

* hotkeys — the GlobalShortcuts portal, plus the lines the user pastes,
  :mod:`tersio.desktop.hyprland.hotkeys` (GitHub issue #97);
* focus and delivery — ``activewindow`` and ``send_shortcut`` over Hyprland's
  own socket, :mod:`tersio.desktop.hyprland.focus` and
  :mod:`tersio.desktop.hyprland.deliver` (GitHub issue #99), both through
  :mod:`tersio.desktop.hyprland.ipc`;
* the marked text — the shared primary-selection read, with Hyprland's
  ``misc:middle_click_paste`` asked over the same socket,
  :mod:`tersio.desktop.hyprland.marked`.

The corner is drawn by the shared :mod:`tersio.desktop.layershell`.

**Chosen when Hyprland's own instance is there to talk to**: Hyprland sets
``HYPRLAND_INSTANCE_SIGNATURE`` for everything it starts and serves its socket
at ``$XDG_RUNTIME_DIR/hypr/<signature>/.socket.sock``.  Both are required — the
variable alone survives in a shell that outlived the compositor, and a stale
signature names a socket that is gone.  **Measured on Nicklas's laptop,
2026-09-17**: the variable is set there (Hyprland 0.56.2); the socket path is
Hyprland's documented one and is confirmed by the first start.
"""
from __future__ import annotations

import functools
from typing import TYPE_CHECKING

from tersio.desktop import Desktop
from tersio.desktop.hyprland import hotkeys, marked, terminal
from tersio.desktop.hyprland.deliver import Delivery
from tersio.desktop.hyprland.focus import FocusGuard
from tersio.desktop.hyprland.ipc import socket_path
from tersio.desktop.portal import Portal

if TYPE_CHECKING:
    from dbus_fast.aio import MessageBus

#: What :class:`tersio.desktop.NoDesktop` says was looked for.
LOOKS_FOR = (
    "Hyprland (HYPRLAND_INSTANCE_SIGNATURE set, and its socket under "
    "$XDG_RUNTIME_DIR/hypr/)"
)

#: Hyprland's lock screen announces nothing on the session bus that Tersio
#: knows of, so a dictation stranded by a lock ends by the timeout
#: (:data:`tersio.lostrelease.LOST_RELEASE_TIMEOUT_S`).  Measured on Omarchy
#: with Hyprland 0.56.2 on 2026-10-02: ``dbus-monitor --session`` across two
#: locks by ``omarchy-system-lock`` saw no signal about the lock, and the held
#: key's release never arrived, not even after the unlock.
SCREEN_LOCK_INTERFACES: tuple[str, ...] = ()


async def offered(bus: "MessageBus") -> bool:  # noqa: ARG001 - the bus says nothing here
    """Whether a live Hyprland is this session's compositor."""
    path = socket_path()
    return path is not None and path.is_socket()


def build(bus: "MessageBus") -> Desktop:
    """The Hyprland implementation, the hotkeys on one portal connection."""
    portal = Portal(bus)
    delivery = Delivery()
    focus = FocusGuard()
    missing = hotkeys.MissingState()
    return Desktop(
        name="Hyprland",
        hotkeys=functools.partial(hotkeys.hotkeys, bus, portal, state=missing),
        focus=focus,
        delivery=delivery,
        signals=portal,
        screen_lock_interfaces=SCREEN_LOCK_INTERFACES,
        missing_hotkeys=missing.get,
        recheck_missing_hotkeys=missing.recheck,
        # An exclusive layer surface here refuses every window the keyboard and
        # forces the pointer onto itself (#444), so the box asks on demand.
        box_keyboard_on_demand=True,
        read_marked_text=marked.reader(),
        open_terminal=terminal.open_terminal,
    )


__all__ = ["LOOKS_FOR", "SCREEN_LOCK_INTERFACES", "build", "offered", "socket_path"]
