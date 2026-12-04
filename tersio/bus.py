"""The one session-bus connection a running Tersio holds."""
from __future__ import annotations

from dbus_fast.aio import MessageBus

#: How long connecting to the bus may take before start-up gives up.  A round
#: trip to a local daemon: if it is not there, waiting longer will not conjure
#: it.
CONNECT_TIMEOUT_S = 10.0


async def session_bus() -> MessageBus:
    """Connect to the user's session bus, the one the portals listen on."""
    return await MessageBus().connect()


__all__ = ["CONNECT_TIMEOUT_S", "session_bus"]
