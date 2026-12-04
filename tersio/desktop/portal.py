"""Talking to the freedesktop desktop portals over D-Bus.

A *portal* is how an ordinary program asks the desktop to do something it is
not allowed to do itself — claim a key combination system-wide, or send a
keystroke to a window it does not own.  The program asks, the desktop asks the
user, and the desktop acts on the program's behalf.  Tersio never touches the
keyboard hardware.

Portals answer in two steps, which is the whole reason this module exists.  The
method call returns immediately with a *request* object path; the real answer
arrives later as a ``Response`` signal on that path.  :meth:`Portal.request`
wraps that handshake so a caller can simply await the answer.

**Every wait here is bounded.**  Two of the three spike attempts at the consent
step never answered at all (``docs/wayland-input.md`` § One unexplained
failure), so an unbounded wait is a program that hangs forever with no
explanation.  A timeout raises :class:`PortalTimeout`, which carries a
plain-words name for the permission that was pending — that name is what the
user sees when a dialog goes unanswered.

Shared by any desktop implementation that speaks portals — which is why it sits
beside :mod:`tersio.desktop.kde` rather than inside it.
"""
from __future__ import annotations

import asyncio
import logging
import os

from dbus_fast import Message, MessageType, Variant
from dbus_fast.aio import MessageBus

from tersio.desktop import DesktopError, DesktopTimeout

logger = logging.getLogger(__name__)

PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"

#: How long to wait for the portal service to acknowledge a method call.  This
#: is the D-Bus round trip only, not the user's answer, so it is short: if the
#: portal process is not there, waiting longer will not conjure it.
METHOD_CALL_TIMEOUT_S = 10.0

#: How long to wait for the ``Response`` signal that carries the real answer.
#: Steps that do not involve a human should never come close to this; the one
#: step that does — asking the user to approve the keyboard — passes its own
#: value, which is deliberately *not* longer (see
#: :data:`tersio.desktop.kde.deliver.CONSENT_TIMEOUT_S` for why it has a ceiling).
RESPONSE_TIMEOUT_S = 20.0

_counter = 0


class PortalError(DesktopError):
    """A portal call failed, was refused, or was cancelled by the user."""


class PortalTimeout(PortalError, DesktopTimeout):
    """A portal call was never answered inside its timeout.

    Its message names, in plain words, which permission was left pending — the
    one thing a user needs in order to know what to go and approve.
    """


def make_token(prefix: str) -> str:
    """Return a token unique within this process and legal in a D-Bus path.

    The portal builds the request object path out of this, so it must contain
    only characters a path allows: letters, digits and underscores.
    """
    global _counter
    _counter += 1
    return f"{prefix}_{os.getpid()}_{_counter}"


def v(sig: str, value: object) -> Variant:
    """Wrap *value* as a D-Bus variant of signature *sig*.

    Portal option dictionaries are ``a{sv}`` — string keys, variant values —
    so every option has to say its own type.
    """
    return Variant(sig, value)


class Portal:
    """Issues portal requests on a connected bus and awaits their answers.

    One instance per bus.  It installs a message handler that matches incoming
    ``Response`` signals to the requests still waiting for them.
    """

    def __init__(self, bus: MessageBus) -> None:
        self.bus = bus
        # The portal derives the request object path from our bus name: the
        # leading colon is dropped and every dot becomes an underscore.  We
        # have to predict that path in order to listen on it before the answer
        # can arrive.
        self.sender = bus.unique_name[1:].replace(".", "_")
        self._pending: dict[str, asyncio.Future] = {}
        bus.add_message_handler(self._on_message)

    def _on_message(self, msg: Message) -> None:
        """Hand a ``Response`` signal to whichever request is waiting for it."""
        if (
            msg.message_type is MessageType.SIGNAL
            and msg.interface == "org.freedesktop.portal.Request"
            and msg.member == "Response"
        ):
            fut = self._pending.pop(msg.path, None)
            if fut is not None and not fut.done():
                fut.set_result(msg.body)
        return None

    async def add_match(self, rule: str) -> None:
        """Ask the bus daemon to start forwarding signals matching *rule*.

        Without a rule the daemon does not forward the signal to us at all, so
        the rule has to be in place before the signal can arrive.
        """
        await self._match("AddMatch", rule)

    async def remove_match(self, rule: str) -> None:
        """Ask the bus daemon to stop forwarding signals matching *rule*."""
        await self._match("RemoveMatch", rule)

    async def _match(self, member: str, rule: str) -> None:
        """Shared body of :meth:`add_match` and :meth:`remove_match`."""
        await asyncio.wait_for(
            self.bus.call(
                Message(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member=member,
                    signature="s",
                    body=[rule],
                )
            ),
            timeout=METHOD_CALL_TIMEOUT_S,
        )

    async def request(
        self,
        interface: str,
        member: str,
        signature: str,
        body: list,
        handle_token: str,
        what: str,
        timeout: float = RESPONSE_TIMEOUT_S,
    ) -> tuple[int, dict]:
        """Call a portal method that answers with a ``Response`` signal.

        Parameters
        ----------
        interface, member, signature, body:
            The D-Bus call itself.
        handle_token:
            Must be the same token that appears in *body*'s options dictionary
            — the request path is built from it, and listening on the wrong
            path means never hearing the answer.
        what:
            Plain-words name for what is being asked, used in every error
            message this call can raise.  It is what the user reads when
            something goes wrong, so write it for them: "permission to control
            the keyboard", not "RemoteDesktop.Start".
        timeout:
            Seconds to wait for the answer.  Pass a larger value only for a
            step that puts a dialog on screen and therefore waits for a human.

        Returns
        -------
        ``(code, results)`` where *code* is ``0`` for success.  A non-zero code
        raises rather than returning, so callers only ever see success.

        Raises
        ------
        PortalTimeout
            The answer never arrived.
        PortalError
            The call errored out, or the portal refused (the user cancelled, or
            the desktop said no).
        """
        path = f"{PORTAL_PATH}/request/{self.sender}/{handle_token}"
        rule = f"type='signal',interface='org.freedesktop.portal.Request',path='{path}'"
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[path] = fut

        try:
            await self.add_match(rule)

            try:
                reply = await asyncio.wait_for(
                    self.bus.call(
                        Message(
                            destination=PORTAL_BUS,
                            path=PORTAL_PATH,
                            interface=interface,
                            member=member,
                            signature=signature,
                            body=body,
                        )
                    ),
                    timeout=METHOD_CALL_TIMEOUT_S,
                )
            except asyncio.TimeoutError as exc:
                raise PortalTimeout(
                    f"{what}: the desktop portal did not even acknowledge the request "
                    f"within {METHOD_CALL_TIMEOUT_S:.0f} s "
                    f"(call {interface}.{member}). Is xdg-desktop-portal-kde running?"
                ) from exc

            if reply.message_type is MessageType.ERROR:
                raise PortalError(
                    f"{what}: the desktop portal refused the request "
                    f"({interface}.{member}: {reply.error_name}: {reply.body})"
                )

            # The reply carries the request path the portal actually chose. We
            # predicted it in order to listen before the answer could arrive, and
            # the prediction has held on every call measured here — but if it
            # ever stopped holding, the answer would land on a path nobody is
            # listening to and the wait below would blame an unanswered dialog
            # for what is really a mechanical mismatch. Say which it is.
            actual = reply.body[0] if reply.body else None
            if actual is not None and actual != path:
                raise PortalError(
                    f"{what}: the desktop portal answers on {actual!r}, not on the "
                    f"expected {path!r}, so its reply cannot be heard. This is a "
                    f"portal-version mismatch, not a permission problem "
                    f"({interface}.{member})."
                )

            try:
                code, results = await asyncio.wait_for(fut, timeout=timeout)
            except asyncio.TimeoutError as exc:
                raise PortalTimeout(
                    f"{what}: no answer after {timeout:.0f} s. If a permission dialog "
                    f"appeared, it was never answered; if none appeared, the desktop "
                    f"never asked (call {interface}.{member})."
                ) from exc
        finally:
            self._pending.pop(path, None)
            try:
                await self.remove_match(rule)
            except Exception:  # noqa: BLE001 - never mask the real failure
                logger.debug("could not remove match rule for %s", path, exc_info=True)

        if code != 0:
            # 1 is the user cancelling; 2 is the portal ending it some other way.
            reason = "you cancelled it" if code == 1 else "the desktop ended it"
            raise PortalError(
                f"{what}: not granted — {reason} (response code {code}, "
                f"call {interface}.{member})"
            )
        return code, results
