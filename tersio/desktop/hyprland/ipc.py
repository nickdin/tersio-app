"""One request to Hyprland's own socket, bounded, and the connection always closed.

Hyprland serves ``$XDG_RUNTIME_DIR/hypr/<signature>/.socket.sock`` — the socket
``hyprctl`` talks to.  A request is one write of ``<flags>/<command>``
(``j/activewindow`` for JSON); Hyprland answers and closes, so the answer is
everything read until the end of the stream (Hyprland v0.56.2,
``hyprctl/src/main.cpp`` ``request`` and ``src/debug/HyprCtl.cpp``
``getReply``, read 2026-09-17).

**Why the closing is the point of this module.**  Hyprland evaluates the socket
synchronously, and a connection left open freezes the compositor until its own
five-second timeout (Hyprland wiki, ADR-0003).  A leaked connection here does
not degrade Tersio — it freezes the user's whole desktop.  So every request has
its own timeout covering the connect as well as the read, and the connection is
closed in a ``finally`` that every road passes through: the answer, a timeout, a
failed read, and a cancellation from above.

Spoken directly rather than through a ``hyprctl`` process, because a process
per dictation costs a fork for what is one write and one read, and because the
closing is then this module's to guarantee rather than a killed child's.
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: How long one request gets, connect and answer together.  An answer takes
#: milliseconds — Hyprland builds it inline — so this is generous for a
#: healthy compositor and a fifth of the five seconds a stuck one would freeze.
IPC_TIMEOUT_S = 1.0

#: Opens a connection to the socket at a path and hands back its reader and
#: writer.  A seam: nothing in ``tests/`` may reach a real compositor.
Connect = Callable[[str], Awaitable[tuple[Any, Any]]]

#: :func:`request` with its seams bound: a command in, Hyprland's answer out.
Request = Callable[[str], Awaitable[str]]


class HyprlandUnanswered(Exception):
    """Hyprland could not be asked, or did not answer in time.  Says which."""


def socket_path(environ: "os._Environ[str] | dict[str, str]" = os.environ) -> Path | None:
    """Where this session's Hyprland listens, or ``None`` if nothing says."""
    signature = environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    runtime = environ.get("XDG_RUNTIME_DIR")
    if not signature or not runtime:
        return None
    return Path(runtime) / "hypr" / signature / ".socket.sock"


async def _open(path: str) -> tuple[Any, Any]:
    return await asyncio.open_unix_connection(path)


async def request(
    command: str,
    *,
    path: Path | None = None,
    connect: Connect = _open,
    timeout: float = IPC_TIMEOUT_S,
) -> str:
    """Send *command* to Hyprland and return its whole answer as text.

    Raises :class:`HyprlandUnanswered` when there is no Hyprland socket named,
    the connection fails, or the answer does not arrive within *timeout*.
    """
    where = path if path is not None else socket_path()
    if where is None:
        raise HyprlandUnanswered(
            "no Hyprland to ask: HYPRLAND_INSTANCE_SIGNATURE or XDG_RUNTIME_DIR is not set"
        )
    writer: Any = None

    async def ask() -> bytes:
        nonlocal writer
        reader, writer = await connect(str(where))
        writer.write(command.encode("utf-8"))
        await writer.drain()
        return await reader.read()

    try:
        answer = await asyncio.wait_for(ask(), timeout=timeout)
    except asyncio.TimeoutError as exc:
        raise HyprlandUnanswered(
            f"Hyprland did not answer {command!r} within {timeout:.1f} s"
        ) from exc
    except OSError as exc:
        raise HyprlandUnanswered(f"could not ask Hyprland {command!r}: {exc}") from exc
    finally:
        if writer is not None:
            await _close(writer)
    return answer.decode("utf-8", "replace")


async def _close(writer: Any) -> None:
    """Close the connection.  A close that itself fails is said, not raised.

    Raising from here would replace the error that brought the request to its
    ``finally`` with a less useful one; the connection is released by
    ``close()`` whether or not the wait for it succeeds.
    """
    writer.close()
    try:
        await asyncio.wait_for(writer.wait_closed(), timeout=IPC_TIMEOUT_S)
    except (OSError, asyncio.TimeoutError) as exc:
        logger.warning(
            "closing the Hyprland connection reported: %s", exception_text(exc)
        )


__all__ = [
    "IPC_TIMEOUT_S",
    "Connect",
    "HyprlandUnanswered",
    "Request",
    "request",
    "socket_path",
]
