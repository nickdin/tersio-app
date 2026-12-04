"""Putting text into whatever window has focus.

Route: the text goes on the clipboard with ``wl-copy``, then **Ctrl+V** is sent
through the **RemoteDesktop portal** (``docs/wayland-input.md`` § Delivering
text into the focused window).

Sending Ctrl+V rather than typing the sentence out is the design, not a
shortcut.  The portal sends *keys*, not text, so typing a sentence would mean
turning every character into a key — and whether å, ä and ö come out right
would then depend on the keyboard layout.  Ctrl and V exist in every layout,
and the text itself travels by clipboard, which is layout-blind.

**This is the only module in Tersio that ever sends a keystroke.**  Dikta keeps
the same rule for its ``paste.py``: one place to read when delivery goes wrong,
and one place a reviewer has to trust.

The clipboard half is shared with every other desktop and lives in
:mod:`tersio.desktop.clipboard`, the only module that starts ``wl-copy``.

Two things here are handled as credentials rather than settings:

* **The restore token.**  The desktop hands it back after the permission is
  granted, and replaying it on the next run re-grants the keyboard with no
  dialog — as long as Tersio still runs under the desktop identity that earned
  it, because that is what the grant is filed against (``tersio/identity.py``).
  Anything holding that string can silently take control of the keyboard —
  losing it costs one dialog, leaking it costs the machine.  It lives outside
  the repo, mode 600, and is never printed or logged.
* **The delivered text.**  In Phase 1 it is a canned string, but from Phase 5
  it is whatever the user just dictated.  Nothing here logs its content — only
  how many characters it was.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shlex
import stat
from collections.abc import Callable
from pathlib import Path

from dbus_fast import Message, MessageType
from dbus_fast.aio import MessageBus

from tersio.desktop import DeliveryError
from tersio.desktop.clipboard import Clipboard, Spawner, spawn
from tersio.desktop.portal import (
    METHOD_CALL_TIMEOUT_S,
    PORTAL_BUS,
    PORTAL_PATH,
    Portal,
    make_token,
    v,
)
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

INTERFACE = "org.freedesktop.portal.RemoteDesktop"

#: Where the restore token is kept.  Outside the repository on purpose — a
#: credential must not be one ``git add`` away from being published.
TOKEN_PATH = Path.home() / ".config" / "tersio" / "restore-token"

#: How long to wait for the user to answer the permission dialog.  Bounded
#: because two of the three spike attempts were never answered at all: the
#: program must say so and stop, not wait forever.
#:
#: It has a **ceiling, not a floor**: the whole startup has to fail inside 30 s
#: for a dialog nobody answers, so this cannot simply be made generous.  Twenty
#: seconds is short for a human who has to find the dialog, and the cost of
#: guessing wrong is one extra start — the permission is asked for again, not
#: lost.  Named here rather than left implicit because it looks like an
#: oversight that it does not exceed the ordinary
#: :data:`~tersio.desktop.portal.RESPONSE_TIMEOUT_S`.
CONSENT_TIMEOUT_S = 20.0

#: X11 keysym numbers.  The portal takes these rather than scancodes, so they
#: mean the same key whatever the layout.
KEYSYM_CONTROL_L = 0xFFE3
KEYSYM_V = 0x0076

PRESSED, RELEASED = 1, 0

#: ``SelectDevices`` flags: ask for a keyboard only, and ask for the grant to
#: last until it is explicitly revoked (which is what returns a restore token).
DEVICE_KEYBOARD = 1
PERSIST_UNTIL_REVOKED = 2

#: How long to keep V down.  The spike used this and the paste landed.
_KEY_HOLD_S = 0.05

class Delivery:
    """Holds the granted keyboard and pastes text with it.

    :meth:`start` asks for the permission once, at startup — so a dialog that
    is never answered fails immediately and visibly, rather than the first time
    the user actually dictates.  :meth:`deliver` is then quiet and quick.
    """

    def __init__(
        self,
        bus: MessageBus,
        portal: Portal,
        token_path: Path = TOKEN_PATH,
        spawn: Spawner = spawn,
    ) -> None:
        self._bus = bus
        self._portal = portal
        self._token_path = token_path
        self._clipboard = Clipboard(spawn)
        self._session: str | None = None
        # Cards for a grant file or folder others can reach and Tersio could not
        # make private (GitHub issue #248).  Filled by :meth:`_write_token`
        # through the same ``notify`` callback shape ``tersio/emplog.py`` and
        # ``tersio/audiostore.py`` take, and read once by the daemon at start-up
        # through :meth:`exposure_cards`.
        self._exposures: list[str] = []
        # One delivery at a time.  Two overlapping pastes would interleave
        # their key events and produce neither text.
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        """Obtain the keyboard, replaying the saved permission if there is one.

        Raises :class:`~tersio.desktop.portal.PortalTimeout` if a dialog is never
        answered, and :class:`~tersio.desktop.portal.PortalError` if the desktop
        refuses.
        """
        saved = self._read_token()
        if saved:
            # Deliberately does not promise that no dialog appears.  The desktop
            # ties a saved grant to the app id that earned it, and Tersio's app
            # id changed on 2026-08-24 (GitHub issue #5, `tersio/identity.py`),
            # so the grants saved before that belong to whichever program used
            # to launch Tersio and are not replayable under the new name.  A
            # token the desktop does not recognise is asked for again rather
            # than refused — which looks exactly like a hang if the log has just
            # said no dialog was coming, and the dialog is behind other windows.
            logger.info(
                "keyboard permission: replaying the saved grant. A dialog may still "
                "appear — a saved grant belongs to the desktop identity that earned "
                "it, so one saved under an earlier identity is not replayable and "
                "the desktop asks again. If a dialog appears, answer it within %.0f "
                "seconds or Tersio gives up and stops.",
                CONSENT_TIMEOUT_S,
            )
        else:
            logger.info(
                "keyboard permission: asking for the first time, so a dialog will "
                "appear — answer it within %.0f seconds or Tersio gives up and stops.",
                CONSENT_TIMEOUT_S,
            )

        token = make_token("rd")
        _, res = await self._portal.request(
            INTERFACE,
            "CreateSession",
            "a{sv}",
            [{
                "handle_token": v("s", token),
                "session_handle_token": v("s", make_token("rdsess")),
            }],
            handle_token=token,
            what="a session for delivering text into the focused window",
        )
        self._session = res["session_handle"].value

        token = make_token("rd")
        options = {
            "handle_token": v("s", token),
            "types": v("u", DEVICE_KEYBOARD),
            "persist_mode": v("u", PERSIST_UNTIL_REVOKED),
        }
        if saved:
            options["restore_token"] = v("s", saved)
        await self._portal.request(
            INTERFACE,
            "SelectDevices",
            "oa{sv}",
            [self._session, options],
            handle_token=token,
            what="permission to control the keyboard",
        )

        token = make_token("rd")
        _, res = await self._portal.request(
            INTERFACE,
            "Start",
            "osa{sv}",
            [self._session, "", {"handle_token": v("s", token)}],
            handle_token=token,
            what="permission to control the keyboard",
            timeout=CONSENT_TIMEOUT_S,
        )

        returned = res.get("restore_token")
        if returned is None:
            # Announced rather than swallowed: everything still works, but a
            # dialog will appear on every start from now on.
            logger.warning(
                "the desktop granted the keyboard but returned no restore token — "
                "it will ask again on every start"
            )
        else:
            self._write_token(returned.value)

    async def deliver(self, text: str) -> None:
        """Put *text* on the clipboard and paste it into the focused window.

        Raises :class:`DeliveryError` if the clipboard or the keystroke fails.
        The text stays on the clipboard either way once the first step has
        succeeded, so a failure here never loses it — Ctrl+V by hand recovers.
        """
        if self._session is None:
            raise DeliveryError("deliver() called before start() obtained the keyboard")
        if not text:
            # Guard against blanking the clipboard for nothing.
            logger.warning("nothing to deliver — empty text, clipboard left alone")
            return

        async with self._lock:
            await self._clipboard_set(text)
            try:
                await self._paste()
            except DeliveryError as exc:
                # The clipboard step above succeeded, so the text is saved even
                # though the keystroke was not sent.  Marked here rather than at
                # every raise inside `_paste`, because this is the one place
                # that knows the clipboard half already went through.
                exc.text_saved = True
                raise
        logger.info("delivered %d characters", len(text))

    async def copy(self, text: str) -> None:
        """Put *text* on the clipboard and send no keystroke at all.

        The focus guard's path: the window the user dictated into is no longer
        the window Ctrl+V would reach, so the text is left where they can place
        it themselves (``tersio/pipeline.py``).  It takes the same lock as
        :meth:`deliver`, so a clipboard-only delivery and a paste can never
        overwrite each other's text.

        Raises :class:`DeliveryError` with ``text_saved`` false — nothing was
        saved anywhere if this fails.
        """
        if not text:
            logger.warning("nothing to copy — empty text, clipboard left alone")
            return
        async with self._lock:
            await self._clipboard_set(text)
        logger.info("copied %d characters to the clipboard, no keystroke sent", len(text))

    # ------------------------------------------------------------------
    # The clipboard half — no permission needed, shared by every desktop
    # ------------------------------------------------------------------

    async def _clipboard_set(self, text: str) -> None:
        """Write *text* to the clipboard and confirm it (:mod:`tersio.desktop.clipboard`)."""
        await self._clipboard.set(text)

    # ------------------------------------------------------------------
    # The keyboard half — this is the permission the portal grants
    # ------------------------------------------------------------------

    async def _paste(self) -> None:
        """Send Ctrl+V through the granted keyboard."""
        await self._key(KEYSYM_CONTROL_L, PRESSED)
        try:
            await self._key(KEYSYM_V, PRESSED)
            await asyncio.sleep(_KEY_HOLD_S)
            await self._key(KEYSYM_V, RELEASED)
        finally:
            # Ctrl left stuck down would make every subsequent keystroke on the
            # machine a shortcut, so it is released even when V failed.
            await self._key(KEYSYM_CONTROL_L, RELEASED)

    async def _key(self, keysym: int, state: int) -> None:
        """Press or release one key on the granted keyboard."""
        try:
            reply = await asyncio.wait_for(
                self._bus.call(
                    Message(
                        destination=PORTAL_BUS,
                        path=PORTAL_PATH,
                        interface=INTERFACE,
                        member="NotifyKeyboardKeysym",
                        signature="oa{sv}iu",
                        body=[self._session, {}, keysym, state],
                    )
                ),
                timeout=METHOD_CALL_TIMEOUT_S,
            )
        except asyncio.TimeoutError as exc:
            raise DeliveryError(
                f"the desktop did not answer within {METHOD_CALL_TIMEOUT_S:.0f} s "
                f"when sending keysym {keysym:#x}"
            ) from exc
        if reply.message_type is MessageType.ERROR:
            raise DeliveryError(
                f"the desktop refused keysym {keysym:#x}: "
                f"{reply.error_name}: {reply.body}"
            )

    # ------------------------------------------------------------------
    # The restore token, handled as a credential
    # ------------------------------------------------------------------

    def exposure_cards(self) -> list[str]:
        """What to tell the user about a saved grant others can reach.

        One sentence per file or folder that is open to other accounts and could
        not be tightened, each naming it, who can reach it and the command that
        fixes it (GitHub issue #248).  Empty when the grant is private, and also
        when a loose folder *was* tightened — that exposure is over.  A copy, so
        the caller cannot change what the next ask answers.
        """
        return list(self._exposures)

    def _read_token(self) -> str:
        """Return the saved restore token, or an empty string if there is none.

        An unreadable file is a warning rather than a stop: the only cost is
        one permission dialog.

        **A token left over from an earlier desktop identity is replayed, not
        discarded**, decided 2026-08-24 while the app id changed under GitHub
        issue #5.  The file records the token and nothing else, so no reader can
        tell which identity earned it without a second field nobody has agreed
        on yet.  Replaying costs nothing: the desktop asks again for a token it
        does not recognise rather than refusing, and :meth:`start` overwrites
        this file with the working token on that same run.  So the wrong token
        heals itself in one start, and what actually needed fixing was
        :meth:`start`'s message promising a dialog would not appear.
        """
        try:
            return self._token_path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return ""
        except OSError as exc:
            logger.warning(
                "could not read the saved keyboard permission from %s (%s) — "
                "the desktop will ask again",
                self._token_path,
                exception_text(exc),
            )
            return ""

    def _write_token(self, token: str) -> None:
        """Save *token* readable by this user only.

        Created with mode 600 from the first byte rather than written and then
        tightened, so there is no moment where it is world-readable.  The
        directory around it gets the same treatment — :func:`_tighten`.

        **Nothing here may raise**, decided under GitHub issue #72.  Saving the
        token is a convenience: replaying it next time skips one permission
        dialog, and every way of failing here costs exactly that one dialog.
        Until #72 an ``OSError`` from any of these four calls went straight out
        of :meth:`start`, and :func:`tersio.daemon.run` catches
        :class:`~tersio.desktop.portal.PortalTimeout` and
        :class:`~tersio.desktop.portal.PortalError` and nothing else — so a read-only
        ``~/.config``, or a directory left owned by another user after a
        restore, took the whole application down *after* the user had already
        granted the keyboard.  Each step therefore announces its own failure
        and the run goes on, exactly as the "no restore token returned" branch
        in :meth:`start` already did.
        """
        directory = self._token_path.parent
        try:
            # 0o700 at creation rather than a chmod afterwards, so a fresh
            # directory is never briefly walkable by anyone else.
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            self._could_not_save(exc)
            return
        _tighten(directory, self._exposures.append)

        try:
            fd = os.open(self._token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(token)
        except OSError as exc:
            self._could_not_save(exc)
            return

        # O_CREAT's mode applies only when the file is created, so an existing
        # file with a looser mode would keep it.  Set it either way — and set it
        # **absolutely**, not by subtraction the way :func:`_tighten` does.
        # That is the rule, not an inconsistency with it: ADR-0001 covers
        # directories, where sticky and setgid are the owner's business and
        # protect rather than expose.  On a file setuid and setgid are a
        # privilege hole and nothing Tersio writes ever needs either, so
        # clearing them is part of the point.
        try:
            os.chmod(self._token_path, 0o600)
        except OSError as exc:
            # The one failure here that is not "you get a dialog next time".
            # The token is now on disk at whatever mode it had, and this module
            # is the one that says what that costs.
            logger.warning(
                "the keyboard permission is saved in %s but its mode could not be "
                "set to 0600 (%s) — anything that can read that file can take "
                "control of the keyboard silently. Fix it by hand, or delete the "
                "file and let the desktop ask again.",
                self._token_path,
                exception_text(exc),
            )
            # A file already private has nothing to announce: the chmod had
            # nothing left to do (GitHub issue #265).  An unreadable mode is
            # not private.
            mode = _mode_or_none(self._token_path)
            if mode is None or mode & 0o077:
                self._exposures.append(_file_exposure_card(self._token_path, mode))

        # Length only — the token itself is never written to a log.
        logger.info(
            "keyboard permission saved to %s (%d characters), so the next start "
            "under this same desktop identity will not ask",
            self._token_path,
            len(token),
        )

    def _could_not_save(self, exc: OSError) -> None:
        """Say that the token was not saved, and that nothing else is broken."""
        logger.warning(
            "could not save the keyboard permission to %s (%s) — everything else "
            "still works, but the desktop will ask again on every start",
            self._token_path,
            exception_text(exc),
        )


def _tighten(directory: Path, notify: Callable[[str], None] | None = None) -> None:
    """Take group and other off *directory*, and touch nothing else.

    ``mkdir(mode=0o700)`` sets the mode of a directory that call creates and
    leaves an existing one exactly as it found it, so ``~/.config/tersio`` —
    which predates Tersio's token on most machines, and holds ``secrets.env``
    beside it — can sit at 0755 for ever.

    **The mask subtracts rather than selects**, so setuid, setgid and sticky
    survive it.  ``os.chmod(directory, 0o700)`` stood here until GitHub issue
    #72 and took those three bits with it: sticky on a directory *restricts*
    who may delete what is inside it, and setgid decides which group new files
    land in.  Neither lets anyone read anything, and reading is this function's
    whole subject.  That is a repo-wide rule about directories rather than a
    quirk of one function — ``docs/adr/0001-a-tightening-never-clears-setuid-setgid-or-sticky.md``
    has the argument, the alternatives and why files are outside it.

    **Never raises.**  A ``chmod`` that cannot run is announced and the token is
    saved anyway: refusing protects nothing, because whatever is already in that
    directory is readable by whoever the mode says either way.  Announced in the
    log, and — since GitHub issue #248 — through *notify* when the directory is
    left open to other accounts: the callback gets one sentence naming the
    folder, who can reach it and the command that fixes it, and
    :meth:`Delivery.exposure_cards` hands it to the daemon.  A directory that
    was tightened says nothing through *notify*; the exposure is over.

    **A third copy of the eight lines in :func:`tersio.emplog._tighten` and
    :func:`tersio.audiostore._tighten`**, deliberately: all three take a
    ``notify`` callback, but the other two spend it at most once per run and
    name a different file in a different sentence, while this one calls it for
    every folder it leaves open and :class:`Delivery` collects the sentences.  ``test_the_three_tighteners_agree_about_which_bits_go``
    in ``tests/test_deliver_token.py`` drives all three over the same starting
    modes and fails if any two disagree about which bits go.
    """
    try:
        mode = stat.S_IMODE(directory.stat().st_mode)
    except OSError as exc:
        logger.warning(
            "%s could not be tightened — its mode could not even be read (%s). "
            "It may be reachable by other accounts on this machine, and it holds "
            "the grant that controls the keyboard.",
            directory,
            exception_text(exc),
        )
        if notify is not None:
            notify(_folder_exposure_card(directory, None))
        return
    if not mode & 0o077:
        return
    try:
        directory.chmod(mode & ~0o077)
    except OSError as exc:
        logger.warning(
            "%s is mode %o and could not be tightened (%s) — it is reachable by "
            "%s, and it holds the grant that controls the keyboard.",
            directory,
            mode,
            exception_text(exc),
            _who_can_reach(mode),
        )
        if notify is not None:
            notify(_folder_exposure_card(directory, mode))
        return
    logger.warning(
        "%s was mode %o and holds the grant that controls the keyboard; "
        "tightened to %o",
        directory,
        mode,
        mode & ~0o077,
    )


def _who_can_reach(mode: int | None) -> str:
    """Who a mode lets in, in words: *other* wins over *group*.

    An unreadable mode is reported as the wider of the two, because a
    permission this code could not even look at is not one to be reassuring
    about.  Asked only when a group or other bit is known set or the mode is
    unknown, so there is no third answer.
    """
    if mode is None or mode & 0o007:
        return "anyone with an account on this machine"
    return "anyone in its group"


def _mode_or_none(path: Path) -> int | None:
    """*path*'s permission bits, or ``None`` when they cannot be read."""
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return None


def _file_exposure_card(path: Path, mode: int | None) -> str:
    """The card for a saved grant file that could not be made private (issue #248).

    Plain words and one command.  No mode number and no error text: those are
    in the log, where someone who reads logs will look for them.

    **The repair starts with taking ownership**, not with the ``chmod`` that
    just failed (GitHub issue #270): Tersio runs as the user, so a ``chmod`` it
    could not do is one the user cannot do either, and the usual cause is
    another account owning the file.
    """
    quoted = shlex.quote(str(path))
    return (
        f"Tersio could not lock down the file where it saves the keyboard "
        f"permission, {path}, so {_who_can_reach(mode)} can read it, and whoever "
        f"holds it can take control of your keyboard without asking. "
        f"Tersio could not change it because it is probably owned by another "
        f"account, and only the owner can. To fix it, run this in a terminal: "
        f"sudo chown \"$USER\" {quoted} && chmod 600 {quoted}"
    )


def _folder_exposure_card(directory: Path, mode: int | None) -> str:
    """The card for a folder around the saved grant that could not be tightened.

    *mode* is ``None`` when it could not even be read, and the card then says
    it could not be checked rather than claiming it is open.  The repair takes
    ownership first, for the reason :func:`_file_exposure_card` gives.
    """
    quoted = shlex.quote(str(directory))
    if mode is None:
        reach = (
            f"Tersio could not check who can reach it, so {_who_can_reach(None)} "
            f"may be able to reach it"
        )
    else:
        reach = f"{_who_can_reach(mode)} can reach it"
    return (
        f"Tersio could not lock down the folder {directory}, where it saves the "
        f"keyboard permission, so {reach}, and whoever holds that permission can "
        f"take control of your keyboard without asking. Tersio could not change "
        f"it because it is probably owned by another account, and only the "
        f"owner can. To fix it, run this in a terminal: "
        f"sudo chown \"$USER\" {quoted} && chmod go-rwx {quoted}"
    )


__all__ = ["Delivery", "DeliveryError", "TOKEN_PATH"]
