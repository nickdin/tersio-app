"""The Wayland clipboard: writing it, and proving it holds what was written.

Every desktop Tersio supports is a Wayland compositor, and ``wl-copy`` /
``wl-paste`` speak the standard clipboard protocol on all of them — so this is
shared by every implementation of delivery rather than belonging to one.  It
asks the desktop for no permission.  It was the clipboard half of the KDE
delivery until GitHub issue #97 needed it for Hyprland too.

**This is the only module in Tersio that starts ``wl-copy``**, which matters:
``wl-copy`` leaves a helper process behind on purpose, and where that helper
lives decides whether systemd thinks Tersio is still running.
:data:`_SCOPE_LAUNCHER` is that decision and the measurement behind it.

Nothing here logs the text — only how many characters it was.
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import os
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from tersio.desktop import DeliveryError

logger = logging.getLogger(__name__)

#: The clipboard is served by a helper process that ``wl-copy`` leaves running,
#: so the text is readable a moment after the command returns rather than
#: instantly.  Read it back until it matches, and give up loudly if it never
#: does — a paste of the wrong thing is worse than no paste.
_CLIPBOARD_SETTLE_TRIES = 20
_CLIPBOARD_SETTLE_INTERVAL_S = 0.025

#: How long either clipboard helper gets to answer before it is killed. Both
#: talk to the compositor, so both can block; generous, because exceeding it
#: means something is badly wrong rather than merely slow.
_CLIPBOARD_TIMEOUT_S = 5.0

#: How ``wl-copy`` is given a control group of its own, and why it needs one.
#:
#: ``wl-copy`` has to outlive the command that ran it.  On Wayland the
#: clipboard's contents belong to the process offering them, so ``wl-copy``
#: forks a helper that stays alive until the clipboard is next replaced.
#: Killing that helper at shutdown would throw away the sentence the user last
#: copied, which is the worse behaviour — so it is not killed.
#:
#: But a child inherits its parent's control group, and systemd calls a unit
#: ``active`` for as long as one task remains in that unit's group.  So the
#: helper left behind by a dictation kept
#: ``app-io.github.nickdin.Tersio@autostart.service`` running after Quit
#: (measured 2026-08-27 with ``systemd-cgls``, GitHub issue #94).  Two things
#: went wrong with that.  systemd's answer to "is Tersio running?" was simply
#: false, which is the answer GitHub issue #43's tray work will be reading.  And
#: a ``systemctl --user stop`` aimed at a Tersio that had stopped answering
#: would have taken the user's clipboard down with it.
#:
#: ``systemd-run --user --scope`` is the way out, and it is already Tersio's own
#: way out of a launcher's unit (``tersio/identity.py``, GitHub issue #5).
#: Measured there on 2026-08-24: the scope it creates is a *sibling* of the
#: caller's unit rather than a child of it, and the command inherits the
#: environment, the working directory and the standard streams — which is what
#: lets the dictated text still travel down ``wl-copy``'s standard input.  In
#: scope mode ``systemd-run`` runs the command synchronously and returns its
#: status, so nothing else about this module's use of ``wl-copy`` changes.
#:
#: ``--quiet`` because ``systemd-run`` otherwise names the unit it made on every
#: single copy, and ``--collect`` so a scope whose helper died badly is cleared
#: away rather than left holding its name.  Both are copied from
#: ``tersio.identity.relaunch_command`` for the same reasons it gives.
#:
#: **What it costs:** one extra process per copy for as long as the copy takes,
#: and one transient systemd unit per copy that lives until the clipboard is
#: next replaced.  Neither is visible to the user.
_SCOPE_LAUNCHER = ("systemd-run", "--user", "--scope", "--quiet", "--collect")

#: Makes each scope name unique inside one run — see :func:`clipboard_scope_name`.
_scope_serial = itertools.count()

#: What starts a helper process.  A seam, in the manner of
#: ``tersio/audio.py``'s ``_import_sounddevice``: nothing in ``tests/`` may
#: start a real ``wl-copy`` or a real ``systemd-run``, because the first would
#: take the machine's clipboard and the second would leave a unit behind on it.
Spawner = Callable[..., Awaitable["asyncio.subprocess.Process"]]


async def spawn(argv: Sequence[str], **kwargs: Any) -> asyncio.subprocess.Process:
    """Start *argv* as a subprocess.  The one place a helper is really run."""
    return await asyncio.create_subprocess_exec(*argv, **kwargs)


def clipboard_scope_name(pid: int, serial: int) -> str:
    """The name of the transient scope one ``wl-copy`` is given.

    Named rather than left to the ``run-r<hex>.scope`` systemd would invent,
    because the whole subject of GitHub issue #94 is *which control group a
    process sits in*, and the answer has to be readable in ``systemd-cgls``
    without guessing which anonymous scope is Tersio's.

    Unique twice over.  The process id separates two Tersios; the serial
    separates two copies inside one Tersio.  A name already taken is not a
    cosmetic problem — ``systemd-run`` refuses outright — and copies do overlap,
    because the box's copy button and a finishing dictation are independent of
    each other.

    **It must not begin with** ``app-``.  That prefix is how the desktop reads
    an app id out of a unit name (``tersio/identity.py``), and a second app id
    would re-open the whole of GitHub issue #5.  ``wl-copy`` asks the portal for
    nothing, but a unit name is read by whoever looks at it, not only by
    whoever meant it.
    """
    return f"tersio-clipboard-{pid}-{serial}"


def clipboard_writer_command(scope: str) -> list[str]:
    """The command that runs ``wl-copy`` inside the scope named *scope*."""
    return [*_SCOPE_LAUNCHER, f"--unit={scope}", "--", "wl-copy"]


def _warn_no_scope(reason: str) -> None:
    """Say that this ``wl-copy`` is being left in Tersio's own control group."""
    logger.warning(
        "%s, so wl-copy is being run without a control group of its own. The text "
        "still reaches the clipboard — what is lost is systemd's answer to \"is "
        "Tersio running?\": the helper wl-copy leaves behind keeps Tersio's unit "
        "active after Quit, and a systemctl --user stop would then take the "
        "clipboard with it (GitHub issue #94).",
        reason,
    )


class Clipboard:
    """Writes the clipboard and reads it back until it holds the text.

    *spawn* is the seam that starts helpers (:data:`Spawner`): nothing in
    ``tests/`` may start a real ``wl-copy``.
    """

    def __init__(self, spawn: Spawner = spawn) -> None:
        self._spawn = spawn

    async def set(self, text: str) -> None:
        """Write *text* to the clipboard and confirm it can be read back.

        Raises :class:`~tersio.desktop.DeliveryError` if it cannot be written
        or never reads back as *text*.
        """
        await self._write(text.encode("utf-8"))

        for _ in range(_CLIPBOARD_SETTLE_TRIES):
            if await self._clipboard_holds(text):
                return
            await asyncio.sleep(_CLIPBOARD_SETTLE_INTERVAL_S)
        raise DeliveryError(
            "the clipboard never came back holding the text that was just written — "
            "not pasting, because pasting would deliver whatever is there instead"
        )

    async def _write(self, encoded: bytes) -> None:
        """Run ``wl-copy`` on *encoded*, in a control group of its own.

        Why it needs one at all, and why this command: :data:`_SCOPE_LAUNCHER`.

        **A scoped launch that does not work writes the clipboard anyway**, and
        says in one warning what was given up.  Tersio's own order of harms
        decides that: a dictation that reaches nobody is worse than a unit
        systemd keeps calling active, and every other failure in this module is
        written the same way round (:class:`DeliveryError`'s *text_saved*).  The
        second attempt is cheap and cannot make anything worse — the read-back
        in :meth:`set` is what actually decides whether the text is
        there, and it is unchanged.

        **A wedged helper is the one failure that is not retried.**  It has
        already cost :data:`_CLIPBOARD_TIMEOUT_S` inside the delivery lock, and
        a second attempt would cost the same again before anything was said.
        """
        scope = clipboard_scope_name(os.getpid(), next(_scope_serial))
        try:
            proc = await self._spawn(
                clipboard_writer_command(scope), stdin=asyncio.subprocess.PIPE
            )
        except FileNotFoundError:
            _warn_no_scope("systemd-run is not installed")
        else:
            await self._communicate("wl-copy", proc, encoded)
            if proc.returncode == 0:
                return
            _warn_no_scope(
                f"wl-copy in the scope {scope} exited {proc.returncode} — either "
                f"systemd refused the scope or wl-copy itself failed"
            )

        try:
            proc = await self._spawn(["wl-copy"], stdin=asyncio.subprocess.PIPE)
        except FileNotFoundError as exc:
            raise DeliveryError(
                "wl-copy is not installed — Tersio needs the wl-clipboard package"
            ) from exc
        await self._communicate("wl-copy", proc, encoded)
        if proc.returncode != 0:
            raise DeliveryError(f"wl-copy failed (exit {proc.returncode})")

    @staticmethod
    async def _communicate(
        name: str,
        proc: asyncio.subprocess.Process,
        stdin: bytes | None = None,
    ) -> bytes:
        """Talk to a clipboard helper, and never wait on it forever.

        Both helpers talk to the compositor, so both can in principle block —
        and a block here is worse than it looks: this runs inside the delivery
        lock, so one wedged helper would take every later dictation down with it
        and say nothing while doing so.
        """
        try:
            out, _ = await asyncio.wait_for(
                proc.communicate(stdin), timeout=_CLIPBOARD_TIMEOUT_S
            )
        except asyncio.TimeoutError as exc:
            proc.kill()
            # Reap it, so a killed helper does not linger as a zombie.
            await proc.wait()
            raise DeliveryError(
                f"{name} did not answer within {_CLIPBOARD_TIMEOUT_S:.0f} s and was "
                f"killed — the clipboard is not responding"
            ) from exc
        return out

    async def _clipboard_holds(self, text: str) -> bool:
        """Whether the clipboard currently reads back as exactly *text*."""
        try:
            # Deliberately *not* given a scope of its own.  ``wl-paste`` reads
            # the clipboard once and exits, so it leaves nothing behind to keep
            # a control group occupied — and a scope per read-back would be up
            # to :data:`_CLIPBOARD_SETTLE_TRIES` transient units per dictation
            # to solve a problem it does not have.
            proc = await self._spawn(
                ["wl-paste", "--no-newline"],
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except FileNotFoundError as exc:
            raise DeliveryError(
                "wl-paste is not installed — Tersio needs the wl-clipboard package"
            ) from exc
        out = await self._communicate("wl-paste", proc)
        return proc.returncode == 0 and out.decode("utf-8", "replace") == text


__all__ = ["Clipboard", "Spawner", "clipboard_scope_name", "clipboard_writer_command", "spawn"]
