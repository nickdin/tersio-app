"""Hearing a bus name gain or lose an owner.

Added for GitHub issue #212.  At login on Omarchy, Tersio starts before the
desktop shell has claimed the notification service's name and the tray
watcher's — measured on the laptop 2026-10-01: the
shell was started a second before Tersio and had claimed neither name three
seconds later.  Asked once, both were absent, and nothing asked again, so a
Tersio started at login had no tray icon all day and every card it raised
during start-up reached nobody.

The bus daemon announces every change of owner with the ``NameOwnerChanged``
signal, but forwards it only to a connection that asked for it with a match
rule.  This module is the one place that rule is written and the signal is
read, so the tray (:mod:`tersio.tray_sni`, which follows the watcher for the
whole run) and the notifier (:mod:`tersio.notify`, which waits for the service
once, for a bounded time) cannot read it two different ways.

**Subscribe first, then ask.**  :func:`wait_for_owner` adds the match rule
before it asks ``NameHasOwner``.  Asked the other way round, a name claimed
between the answer *no* and the subscription is a signal nobody was listening
for, and the wait runs out on a service that has been there all along.
"""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from dbus_fast import Message, MessageType

from tersio.exception_text import exception_text

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)

DBUS_BUS = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"

#: The error names a call answers with when nobody owns the name it was sent
#: to.  ``ServiceUnknown`` is what the bus daemon says for a name that is
#: neither owned nor activatable — the reply both of issue #212's calls got.
#: ``NameHasNoOwner`` is its sibling for the same condition.  Any other error
#: comes from a service that is *there* and refused, which waiting cannot fix.
NO_OWNER_ERRORS = frozenset(
    {
        "org.freedesktop.DBus.Error.ServiceUnknown",
        "org.freedesktop.DBus.Error.NameHasNoOwner",
    }
)

#: How long one question to the bus daemon may take.  It answers in
#: microseconds; the deadline is for a connection that has stopped answering,
#: which must never park start-up (CLAUDE.md § Traps, the portal rule).
CALL_TIMEOUT_S = 2.0


class BusNameError(RuntimeError):
    """The bus daemon refused a question about a name."""


def owner_change_rule(name: str) -> str:
    """The match rule that forwards *name*'s owner changes and nothing else."""
    return (
        f"type='signal',sender='{DBUS_BUS}',interface='{DBUS_BUS}',"
        f"member='NameOwnerChanged',arg0='{name}'"
    )


def new_owner(msg: Message, name: str) -> str | None:
    """*name*'s new owner if *msg* announces one, ``''`` if it went away.

    ``None`` for every other message, which is most of them: a handler on the
    connection sees every message Tersio receives, not only this one.
    """
    if (
        msg.message_type is not MessageType.SIGNAL
        or msg.interface != DBUS_BUS
        or msg.member != "NameOwnerChanged"
        or not msg.body
        or msg.body[0] != name
    ):
        return None
    return msg.body[2]


async def _ask(
    bus: object,
    member: str,
    signature: str,
    body: list,
    *,
    timeout: float | None = None,
) -> list:
    """One question to the bus daemon; its answer's body, or a raise.

    *timeout* defaults to :data:`CALL_TIMEOUT_S`, read at call time.
    """
    reply = await asyncio.wait_for(
        bus.call(  # type: ignore[attr-defined]
            Message(
                destination=DBUS_BUS,
                path=DBUS_PATH,
                interface=DBUS_BUS,
                member=member,
                signature=signature,
                body=body,
            )
        ),
        timeout=CALL_TIMEOUT_S if timeout is None else timeout,
    )
    if reply is not None and reply.message_type is MessageType.ERROR:
        raise BusNameError(f"the bus refused {member}: {reply.error_name}")
    return reply.body if reply is not None else []


async def has_owner(bus: object, name: str) -> bool:
    """Whether anyone owns *name* right now.  Raises if the bus will not say."""
    body = await _ask(bus, "NameHasOwner", "s", [name])
    return bool(body and body[0])


class NameWatch:
    """Calls *on_change* with *name*'s new owner each time it changes.

    The owner is a unique connection name such as ``:1.42``, or ``''`` when
    the name has just lost its owner.  *on_change* is called on the event
    loop, from inside ``dbus_fast``'s message dispatch, so it must not block;
    anything that needs a call of its own is scheduled from it.
    """

    def __init__(
        self, bus: object, name: str, on_change: "Callable[[str], None]"
    ) -> None:
        self._bus = bus
        self._name = name
        self._on_change = on_change
        self._started = False

    async def start(self, *, timeout: float | None = None) -> None:
        """Subscribe.  **Raises** if the bus will not, leaving nothing behind.

        *timeout* lets a caller hold the subscription to its own deadline.
        """
        self._bus.add_message_handler(self._on_message)  # type: ignore[attr-defined]
        try:
            await _ask(
                self._bus,
                "AddMatch",
                "s",
                [owner_change_rule(self._name)],
                timeout=timeout,
            )
        except BaseException:
            self._bus.remove_message_handler(self._on_message)  # type: ignore[attr-defined]
            raise
        self._started = True

    async def stop(self) -> None:
        """Unsubscribe.  Never raises: it runs while things are being let go."""
        if not self._started:
            return
        self._started = False
        self._bus.remove_message_handler(self._on_message)  # type: ignore[attr-defined]
        try:
            await _ask(self._bus, "RemoveMatch", "s", [owner_change_rule(self._name)])
        except Exception as exc:  # noqa: BLE001 — a rule left behind is harmless
            logger.debug(
                "could not remove the match rule for %s: %s",
                self._name,
                exception_text(exc),
            )

    def _on_message(self, msg: Message) -> None:
        owner = new_owner(msg, self._name)
        if owner is not None:
            self._on_change(owner)
        return None


async def wait_for_owner(bus: object, name: str, *, timeout: float) -> bool:
    """Wait at most *timeout* seconds for *name* to have an owner.

    ``True`` as soon as it has one — at once if it already does — and
    ``False`` if the time runs out first.  **Raises** if the bus will not
    subscribe or answer; the caller decides what that costs.
    """
    appeared = asyncio.Event()
    watch = NameWatch(bus, name, lambda owner: appeared.set() if owner else None)
    try:
        # One deadline over all of it — subscribing and asking included — so
        # a slow bus cannot stretch the wait past what the caller allowed.
        async with asyncio.timeout(timeout) as deadline:
            await watch.start()
            if await has_owner(bus, name):
                return True
            await appeared.wait()
            return True
    except TimeoutError:
        # A bus call that ran out of its own time is a bus that would not
        # answer, which raises; only the caller's deadline means "never came".
        if deadline.expired():
            return False
        raise
    finally:
        await watch.stop()


__all__ = [
    "NO_OWNER_ERRORS",
    "BusNameError",
    "NameWatch",
    "has_owner",
    "new_owner",
    "owner_change_rule",
    "wait_for_owner",
]
