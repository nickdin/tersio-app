"""Where Tersio keeps the cleanup API key: the desktop's own secret store.

The key used to arrive as an environment variable that ``run.sh`` fetched from
Proton Pass at start-up.  Nothing can add an environment variable to a running
process, so the key was fixed for the life of that process — and since Tersio
starts at login (GitHub issue #39) with no terminal, and a Proton Pass session
does not survive a boot, that meant no cleaned dictation until Nicklas opened a
terminal and **restarted Tersio by hand**.  ``docs/adr/0002-…`` is the decision
that ended it, and it holds the alternatives that were rejected.

What replaced it: the key lives in ``org.freedesktop.secrets``, the service
every desktop already runs for its own passwords, and Tersio asks for it
whenever a cleaned dictation needs one.  The service answers a running process
at any time, so a key stored **after** Tersio started is used by the next
cleaned dictation with no restart.  That is the whole point of the move.

Two things are kept apart here on purpose
-----------------------------------------
This module is the policy — what an item is called, what gets cached, and what
each kind of failure means.  :mod:`tersio.secretstore_dbus` is the protocol,
and :func:`_import_secret_service` is the seam between them.  The tests replace
that seam, so **nothing in the suite ever touches Nicklas's real keyring** — the
same arrangement as :func:`tersio.overlay._import_sign` and
:func:`tersio.audio._import_sounddevice`.

"No key here" and "nobody could be asked" are different answers
---------------------------------------------------------------
:func:`read` returns ``None`` when the store answered and holds no such item,
and raises :class:`SecretStoreError` when the question could not be put at all
— no service on the bus, a locked keyring, a reply in a shape this code cannot
read.  Both end with cleaned dictation off, but only one of them is worth
naming to the user, so the caller has to be able to tell them apart
(``tersio/cleanup.py``, "Credentials").

The security trade, so nobody undoes it by accident
---------------------------------------------------
On Omarchy the store is passwordless and the key is therefore unencrypted on
disk, by that distribution's own deliberate choice.  That was accepted on
2026-08-27, and the reason is in ADR-0002: Omarchy puts the login user in the
``input`` group so its own dictation tool works, and anything that could read
the key file there could already read every keystroke on the machine.  **Read
that ADR before "hardening" this back.**  The named fallback, if the trade ever
stops being acceptable, is Tersio calling ``pass-cli`` itself on demand — not a
key in a config file, which is what this whole arrangement exists to avoid.
"""
from __future__ import annotations

import logging
from typing import Protocol

from tersio import road

logger = logging.getLogger(__name__)

#: The value of the ``application`` attribute on every item Tersio stores, and
#: the one it searches by.  Deliberately Tersio's desktop identity — the same
#: string the autostart entry and the global shortcuts are filed under
#: (``tersio/identity.py``) — so a person looking through their keyring sees
#: one name for Tersio rather than two.
APPLICATION = "io.github.nickdin.Tersio"

#: The attribute that says *which* key an item holds.  Its value is the
#: environment variable the provider reads, so the two routes to a key are
#: named the same thing and ``cleanup_provider = "openrouter"`` has an obvious
#: place to put its own (``tersio/cleanup.py``'s ``ENV_VAR_BY_PROVIDER``).
VARIABLE_ATTRIBUTE = "variable"

APPLICATION_ATTRIBUTE = "application"

#: Successful reads, kept for the life of the process.  A read that found
#: nothing is **never** kept: caching an absence is exactly how the first
#: cleaned dictation of the day would poison every one after it, which is the
#: failure this whole module was written to remove.
_remembered: dict[str, str] = {}


class SecretStoreError(Exception):
    """The desktop secret store could not be asked, or refused.

    Not the same as "there is no key stored", which is :func:`read` returning
    ``None``.  This one means the store itself is missing, locked, or speaking
    a dialect this code does not know.
    """


class SecretService(Protocol):
    """What :func:`_import_secret_service` hands back — the protocol half."""

    def read(self, attributes: dict[str, str]) -> str | None: ...

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str: ...

    def delete(self, attributes: dict[str, str]) -> bool: ...


def attributes_for(variable: str) -> dict[str, str]:
    """The attribute dictionary that finds — or creates — one key's item."""
    return {APPLICATION_ATTRIBUTE: APPLICATION, VARIABLE_ATTRIBUTE: variable}


def label_for(variable: str) -> str:
    """What the item is called in the desktop's own list of passwords.

    A person scrolling through their keyring should be able to tell what this
    is and delete it if they want to, without knowing what Tersio is.
    """
    return f"Tersio cleanup API key ({variable})"


def _import_secret_service() -> SecretService:
    """Import and return the module that actually talks to the store.

    A module-level function on purpose, and in the same shape as
    :func:`tersio.overlay._import_sign` and
    :func:`tersio.box._import_box`: the tests replace it, so everything above
    is driven without a session bus and without reading anybody's keyring.
    """
    try:
        from tersio import secretstore_dbus  # noqa: PLC0415
    except (ImportError, OSError) as exc:
        raise SecretStoreError(
            f"the D-Bus client Tersio reads secrets with is not available "
            f"({exc}). {road.missing_library_remedy()}"
        ) from exc
    return secretstore_dbus


def read(variable: str, *, service: SecretService | None = None) -> str | None:
    """Return the key stored for *variable*, or ``None`` if none is stored.

    Parameters
    ----------
    variable:
        The provider's environment-variable name, e.g. ``ANTHROPIC_API_KEY``.
    service:
        The protocol half, for the tests.  Left out, the seam supplies it.

    Raises
    ------
    SecretStoreError
        The store could not be asked.  Never confuse this with ``None``.
    """
    service = service if service is not None else _import_secret_service()
    return service.read(attributes_for(variable))


def cached_read(variable: str, *, service: SecretService | None = None) -> str | None:
    """:func:`read`, but a value once found is not looked for again.

    The cache holds successes only.  A read that found nothing, and a read that
    could not happen, both leave the cache untouched — so the next cleaned
    dictation asks again, which is what makes ``setup`` on a running Tersio
    work at all.
    """
    remembered = _remembered.get(variable)
    if remembered is not None:
        return remembered

    value = read(variable, service=service)
    if value:
        _remembered[variable] = value
    return value


def forget_cached_secrets() -> None:
    """Empty the process cache.

    For the tests, and for anything that has just written a new key into the
    store from inside the same process.
    """
    _remembered.clear()


def store(
    variable: str,
    secret: str,
    *,
    label: str | None = None,
    service: SecretService | None = None,
) -> str:
    """Write *secret* as the key for *variable*, and return where it went.

    The return value is the desktop's own name for the collection the item
    landed in, so the command that stored it can tell the user where to look.
    Any failure raises :class:`SecretStoreError`: this is a deliberate act by a
    person at a terminal, and a write that half happened must never read as a
    write that happened.

    *label* is what the item is called in the desktop's list of passwords; left
    out it is :func:`label_for`, which says "API key" and is wrong for a
    password.
    """
    service = service if service is not None else _import_secret_service()
    where = service.store(
        attributes_for(variable), secret, label if label is not None else label_for(variable)
    )
    # The value that was just written is the value this process should now use,
    # and a stale cached one would outrank it for the rest of the run.
    _remembered[variable] = secret
    return where


def delete(variable: str, *, service: SecretService | None = None) -> bool:
    """Remove the key stored for *variable*; return whether there was one.

    The way out that ``./install.sh --remove`` takes (GitHub issue #141).  A
    store that holds no such item is ``False``, not an error: removing what is
    not there has already succeeded.  A store that could not be asked raises
    :class:`SecretStoreError`, so "removed" and "could not look" never read the
    same.  This process's cache forgets the value either way, so a later
    read in the same process finds nothing.  It reaches no other process: a
    Tersio that is already running keeps the key it read until it is quit.
    """
    service = service if service is not None else _import_secret_service()
    _remembered.pop(variable, None)
    return service.delete(attributes_for(variable))


__all__ = [
    "APPLICATION",
    "SecretService",
    "SecretStoreError",
    "attributes_for",
    "cached_read",
    "delete",
    "forget_cached_secrets",
    "label_for",
    "read",
    "store",
]
