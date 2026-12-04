"""The Secret Service protocol, spoken over D-Bus.

The half of :mod:`tersio.secretstore` that actually touches the desktop.  It is
a separate module for the reason :mod:`tersio.desktop.layershell` is separate from
:mod:`tersio.overlay`: everything above it is driven in the tests without a
desktop, because :func:`tersio.secretstore._import_secret_service` is the seam
that reaches this file and the tests replace it.  **No test imports this
module** — reaching a real ``org.freedesktop.secrets`` would read and write
Nicklas's own keyring (``CLAUDE.md`` § Tests).

What the Secret Service is
--------------------------
The desktop's own place for passwords — GNOME Keyring, KWallet's Secret
Service front end, or whatever the distribution ships.  It answers on the
session bus under ``org.freedesktop.secrets``, and it stores *items*: a secret
value plus a small dictionary of string attributes used to find it again.
Tersio's attributes are :func:`tersio.secretstore.attributes_for`.

Why ``dbus_fast`` rather than ``secretstorage`` or ``keyring``
--------------------------------------------------------------
Tersio already speaks D-Bus with ``dbus_fast`` — the hotkey portal, the
notification service, the tray and the single-instance lock all go through it
— so the Secret Service is one more service on a bus that is already a
dependency.  A second library would be a second way of doing the same thing
and one more thing to install before ``setup`` works.

Every call is bounded and every call is on its own thread
---------------------------------------------------------
``dbus_fast`` is asynchronous, and the callers here are not: the credential is
resolved from :func:`tersio.cleanup.build_cleaner`, which runs inside the
daemon's own event loop at start-up and inside a worker thread during a
dictation.  Starting a loop inside a running loop is an error, so every call
made here runs on a **private thread with a private event loop and a private
bus connection**, and the caller blocks on that thread.  One connection per
read is the cost; a successful read is cached for the life of the process
(:func:`tersio.secretstore.cached_read`), so the ordinary run pays it once.

**Nothing here waits without a ceiling.**  ``CLAUDE.md`` § Traps: a consent
step that never answers is the failure this repo has already measured, and a
locked keyring is exactly that shape — the service answers the call and then
hands back a *prompt* it expects someone to complete on screen.  This module
never completes a prompt.  It says the keyring is locked and stops, which the
caller turns into "no key here" plus a line naming why.
"""
from __future__ import annotations

import asyncio
import threading

from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus

from tersio.secretstore import SecretStoreError

SECRETS_BUS = "org.freedesktop.secrets"
SECRETS_PATH = "/org/freedesktop/secrets"
SERVICE_INTERFACE = "org.freedesktop.Secret.Service"
COLLECTION_INTERFACE = "org.freedesktop.Secret.Collection"
ITEM_INTERFACE = "org.freedesktop.Secret.Item"
PROPERTIES_INTERFACE = "org.freedesktop.DBus.Properties"

#: The collection a desktop opens at login.  An alias rather than a real path,
#: so it points at whichever collection this desktop made its default.
DEFAULT_COLLECTION = "/org/freedesktop/secrets/aliases/default"

#: What a D-Bus path means when a call has no prompt for us: the object path
#: "/" is the protocol's own way of saying "nothing here".
NO_OBJECT = "/"

#: The session algorithm.  "plain" sends the secret over the session bus
#: unencrypted; the alternative negotiates a shared key with the service.  The
#: bus is a socket in the user's own runtime directory that only this user can
#: open, so the encryption would protect the value from nobody — and every
#: other client on this desktop makes the same choice.
PLAIN_SESSION = "plain"

#: How long any single D-Bus round trip may take.  Short: if the service is
#: not there, waiting longer will not conjure it.
CALL_TIMEOUT_S = 5.0

#: How much longer than the work itself the calling thread waits before it
#: gives up on the worker thread entirely.  It only matters if the worker is
#: stuck somewhere ``asyncio.wait_for`` cannot cancel.
JOIN_GRACE_S = 2.0

_THREAD_NAME = "tersio-secretstore"


def read(attributes: dict[str, str], *, timeout: float = CALL_TIMEOUT_S) -> str | None:
    """Return the secret stored under *attributes*, or ``None`` if there is none.

    ``None`` means the store answered and holds no such item.  Anything that
    stopped the question being asked at all — no service on the bus, a locked
    keyring, a malformed reply — is a :class:`SecretStoreError`, so a caller
    can tell "there is no key here" from "nobody could be asked".
    """
    return _on_its_own_thread(_read, attributes, timeout=timeout)


def store(
    attributes: dict[str, str],
    secret: str,
    label: str,
    *,
    timeout: float = CALL_TIMEOUT_S,
) -> str:
    """Write *secret* under *attributes*, replacing any item already there.

    Returns the collection's own label — what the desktop calls the place the
    key now lives, so the command that did the writing can say where it went.
    Raises :class:`SecretStoreError` if anything at all went wrong: this one is
    a deliberate act by a person at a terminal, and a write that half happened
    must never read as a write that happened.
    """
    return _on_its_own_thread(_store, attributes, secret, label, timeout=timeout)


def delete(attributes: dict[str, str], *, timeout: float = CALL_TIMEOUT_S) -> bool:
    """Delete every item stored under *attributes*; return whether any existed.

    ``False`` means the store answered and held nothing of the kind.  Anything
    that stopped the question being asked, or an item that would not go, is a
    :class:`SecretStoreError`.
    """
    return _on_its_own_thread(_delete, attributes, timeout=timeout)


# ---------------------------------------------------------------------------
# The thread and the loop
# ---------------------------------------------------------------------------


def _on_its_own_thread(work, *args, timeout: float):
    """Run *work* — an async function — on a thread of its own and wait for it.

    See the module docstring: the callers are synchronous and at least one of
    them is already inside a running event loop, so there is no loop here that
    can be borrowed.
    """
    outcome: dict[str, object] = {}

    async def main():
        return await asyncio.wait_for(work(*args), timeout)

    def worker() -> None:
        try:
            outcome["value"] = asyncio.run(main())
        except BaseException as exc:  # noqa: BLE001 - carried to the caller
            outcome["error"] = exc

    thread = threading.Thread(target=worker, name=_THREAD_NAME, daemon=True)
    thread.start()
    thread.join(timeout + JOIN_GRACE_S)

    if thread.is_alive():
        raise SecretStoreError(
            f"the desktop secret store did not answer within "
            f"{timeout + JOIN_GRACE_S:.0f} s"
        )
    error = outcome.get("error")
    if isinstance(error, asyncio.TimeoutError):
        raise SecretStoreError(
            f"the desktop secret store did not answer within {timeout:.0f} s"
        )
    if isinstance(error, SecretStoreError):
        raise error
    if isinstance(error, BaseException):
        raise SecretStoreError(
            f"the desktop secret store could not be reached ({error})"
        ) from error
    return outcome.get("value")


async def _connected_bus() -> MessageBus:
    try:
        return await MessageBus(bus_type=BusType.SESSION).connect()
    except Exception as exc:  # noqa: BLE001
        raise SecretStoreError(f"no session bus to ask ({exc})") from exc


async def _call(
    bus: MessageBus,
    *,
    path: str,
    interface: str,
    member: str,
    signature: str = "",
    body: list | None = None,
) -> list:
    """Make one method call and return its body, or raise with what went wrong."""
    reply = await bus.call(
        Message(
            destination=SECRETS_BUS,
            path=path,
            interface=interface,
            member=member,
            signature=signature,
            body=body if body is not None else [],
        )
    )
    if reply is None:
        raise SecretStoreError(f"{interface}.{member} was not answered")
    if reply.message_type is MessageType.ERROR:
        raise SecretStoreError(
            f"{interface}.{member} was refused ({reply.error_name})"
        )
    return list(reply.body)


async def _open_session(bus: MessageBus) -> str:
    body = await _call(
        bus,
        path=SECRETS_PATH,
        interface=SERVICE_INTERFACE,
        member="OpenSession",
        signature="sv",
        body=[PLAIN_SESSION, Variant("s", "")],
    )
    # (output: v, result: o) — only the session path matters to us.
    return str(body[1])


async def _unlock(bus: MessageBus, paths: list[str], *, what: str) -> list[str]:
    """Unlock *paths*, or say plainly that a human has to.

    A keyring that needs a password answers with a *prompt* object rather than
    with the unlocked paths.  Completing a prompt puts a dialog on screen and
    waits for a person, which is the unbounded wait this repo refuses
    (``CLAUDE.md`` § Traps) and is not something a dictation may do behind the
    user's back.  So this stops and names the condition.
    """
    unlocked, prompt = await _call(
        bus,
        path=SECRETS_PATH,
        interface=SERVICE_INTERFACE,
        member="Unlock",
        signature="ao",
        body=[paths],
    )
    if str(prompt) != NO_OBJECT:
        raise SecretStoreError(
            f"the desktop keyring is locked, so {what} cannot be reached. "
            f"Unlock it from your desktop and try again."
        )
    return [str(p) for p in unlocked]


async def _read(attributes: dict[str, str]) -> str | None:
    bus = await _connected_bus()
    try:
        session = await _open_session(bus)

        unlocked, locked = await _call(
            bus,
            path=SECRETS_PATH,
            interface=SERVICE_INTERFACE,
            member="SearchItems",
            signature="a{ss}",
            body=[attributes],
        )
        items = [str(p) for p in unlocked]
        if not items and locked:
            items = await _unlock(bus, [str(p) for p in locked], what="the stored key")
        if not items:
            return None

        body = await _call(
            bus,
            path=items[0],
            interface=ITEM_INTERFACE,
            member="GetSecret",
            signature="o",
            body=[session],
        )
        # The reply is one struct: (session, parameters, value, content_type).
        secret = body[0]
        if not isinstance(secret, (list, tuple)) or len(secret) < 3:
            raise SecretStoreError("the secret store answered in a shape Tersio cannot read")
        value = secret[2]
        if isinstance(value, (bytes, bytearray)):
            return bytes(value).decode("utf-8", errors="replace")
        if isinstance(value, list):
            return bytes(bytearray(value)).decode("utf-8", errors="replace")
        raise SecretStoreError("the secret store answered with a value that is not bytes")
    finally:
        bus.disconnect()


async def _delete(attributes: dict[str, str]) -> bool:
    bus = await _connected_bus()
    try:
        unlocked, locked = await _call(
            bus,
            path=SECRETS_PATH,
            interface=SERVICE_INTERFACE,
            member="SearchItems",
            signature="a{ss}",
            body=[attributes],
        )
        items = [str(p) for p in unlocked]
        if locked:
            items += await _unlock(bus, [str(p) for p in locked], what="the stored key")
        for item in items:
            prompt = (
                await _call(
                    bus,
                    path=item,
                    interface=ITEM_INTERFACE,
                    member="Delete",
                    signature="",
                    body=[],
                )
            )[0]
            if str(prompt) != NO_OBJECT:
                raise SecretStoreError(
                    "the desktop wants to ask you something before it will "
                    "delete this. Unlock your keyring and try again."
                )
        return bool(items)
    finally:
        bus.disconnect()


async def _collection_label(bus: MessageBus) -> str:
    """What the desktop calls the default collection, for the message only."""
    try:
        body = await _call(
            bus,
            path=DEFAULT_COLLECTION,
            interface=PROPERTIES_INTERFACE,
            member="Get",
            signature="ss",
            body=[COLLECTION_INTERFACE, "Label"],
        )
    except SecretStoreError:
        return "the default keyring"
    label = body[0]
    text = label.value if isinstance(label, Variant) else label
    return str(text) if text else "the default keyring"


async def _store(attributes: dict[str, str], secret: str, label: str) -> str:
    bus = await _connected_bus()
    try:
        session = await _open_session(bus)
        await _unlock(bus, [DEFAULT_COLLECTION], what="the default keyring")

        properties = {
            f"{ITEM_INTERFACE}.Label": Variant("s", label),
            f"{ITEM_INTERFACE}.Attributes": Variant("a{ss}", attributes),
        }
        # (session, parameters, value, content_type). "plain" was negotiated
        # above, so the parameters are empty and the value is the raw bytes.
        payload = [session, b"", secret.encode("utf-8"), "text/plain"]

        item, prompt = await _call(
            bus,
            path=DEFAULT_COLLECTION,
            interface=COLLECTION_INTERFACE,
            member="CreateItem",
            signature="a{sv}(oayays)b",
            # replace=True: one item per variable, so storing again corrects
            # the key rather than leaving two items and a coin toss.
            body=[properties, payload, True],
        )
        if str(item) == NO_OBJECT and str(prompt) != NO_OBJECT:
            raise SecretStoreError(
                "the desktop wants to ask you something before it will store "
                "this. Unlock your keyring and try again."
            )
        if str(item) == NO_OBJECT:
            raise SecretStoreError("the secret store accepted nothing and said nothing")
        return await _collection_label(bus)
    finally:
        bus.disconnect()


__all__ = ["delete", "read", "store"]
