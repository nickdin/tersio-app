"""Minimal helper for the freedesktop desktop portals over D-Bus.

The portals answer asynchronously: a method call returns a *request* object
path, and the real answer arrives later as a Response signal on that path.
This wraps that handshake so a caller can just await the answer.
"""
from __future__ import annotations

import asyncio
import os

from dbus_fast import Message, MessageType, Variant
from dbus_fast.aio import MessageBus

PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"

_counter = 0


def make_token(prefix: str) -> str:
    """A token unique within this process, legal in a D-Bus object path."""
    global _counter
    _counter += 1
    return f"{prefix}_{os.getpid()}_{_counter}"


class Portal:
    def __init__(self, bus: MessageBus) -> None:
        self.bus = bus
        # The request path the portal will use contains our bus name with the
        # leading colon dropped and dots turned into underscores.
        self.sender = bus.unique_name[1:].replace(".", "_")
        self._pending: dict[str, asyncio.Future] = {}
        bus.add_message_handler(self._on_message)

    def _on_message(self, msg: Message):
        if (
            msg.message_type is MessageType.SIGNAL
            and msg.interface == "org.freedesktop.portal.Request"
            and msg.member == "Response"
        ):
            fut = self._pending.pop(msg.path, None)
            if fut is not None and not fut.done():
                fut.set_result(msg.body)
        return None

    async def _add_match(self, rule: str) -> None:
        await self.bus.call(
            Message(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member="AddMatch",
                signature="s",
                body=[rule],
            )
        )

    async def request(self, interface: str, member: str, signature: str, body: list,
                      handle_token: str, timeout: float = 120.0):
        """Call a portal method that answers with a Response signal.

        Returns ``(response_code, results)``.  ``0`` means success, ``1`` means
        the user cancelled, ``2`` means it ended some other way.
        """
        path = f"{PORTAL_PATH}/request/{self.sender}/{handle_token}"
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[path] = fut
        await self._add_match(
            f"type='signal',interface='org.freedesktop.portal.Request',path='{path}'"
        )
        reply = await self.bus.call(
            Message(destination=PORTAL_BUS, path=PORTAL_PATH, interface=interface,
                    member=member, signature=signature, body=body)
        )
        if reply.message_type is MessageType.ERROR:
            raise RuntimeError(f"{member}: {reply.error_name}: {reply.body}")
        code, results = await asyncio.wait_for(fut, timeout=timeout)
        return code, results


async def session_bus() -> MessageBus:
    return await MessageBus().connect()


def v(sig: str, value):
    return Variant(sig, value)
