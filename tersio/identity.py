"""The name the desktop files Tersio's global shortcuts under.

**The problem this exists for.**  A global shortcut is not filed under the
program that asked for it.  It is filed under an *app id*, and for a program
that is not sandboxed the desktop works that app id out from the **systemd user
unit** the process is running in — which is the launching program's unit, not
Tersio's.  Started from Konsole, Tersio's three hotkeys were filed under
``org.kde.konsole``; started from a terminal inside another program they were
filed under that program.  The second registration then asks for keys the first
one already holds, the portal reports a success it did not deliver
(``docs/wayland-input.md`` § The portal reports a success it did not deliver),
and every hotkey is silently dead.  GitHub issue #5.

**Why no launcher trick fixes it.**  Measured 2026-08-23 and recorded on issue
#5: ``setsid konsole -e ./run.sh`` from inside another program still filed all
three shortcuts under that program.  A child process stays in its parent's
systemd unit, and spawning a real terminal does not leave it.  So the identity
follows the whole launch chain, and the only way out is for Tersio to put
itself into a unit of its own.

**The fix.**  Before anything else happens, Tersio re-executes itself inside a
transient systemd user scope named after itself, and from there the desktop
reads Tersio's own app id no matter who started it.  One command does it::

    systemd-run --user --scope --unit=app-io.github.nickdin.Tersio-<pid> -- <tersio>

Measured 2026-08-24 on this machine (systemd 257): the scope is created under
``app.slice`` as a *sibling* of the caller's unit rather than nested inside it,
and the environment, the working directory and the standard streams are all
inherited — which is what lets an ``ANTHROPIC_API_KEY`` set in the calling
shell reach Tersio through it.  (``run.sh`` itself carries no secret since
GitHub issue #95; the environment is still the road, and it is still first in
``tersio/cleanup.py``'s credential lookup.)

When ``systemd-run`` is there and refuses
-----------------------------------------

``systemd-run`` can be on ``PATH`` and still not run the command: no session
bus to reach the user manager with (measured 2026-08-24 — it exits 1 and the
command never runs), a scope name already taken, a permission refusal.  Until
2026-08-25 Tersio answered all of that by not existing.  It had already replaced
itself with ``systemd-run`` through ``os.execvp``, so the only thing left to
report the failure was ``systemd-run``'s own message, which never says the word
Tersio — and once GitHub issue #39 starts Tersio at login there is no terminal
to carry even that.  A Tersio that is simply not there is indistinguishable from
a dead hotkey, which is the exact failure GitHub issue #43 exists to prevent.
GitHub issue #58.

**So Tersio no longer replaces itself.**  It starts the scoped copy as a child
and stays alive behind it, doing nothing but waiting.  The child says it exists
by writing one byte to a pipe it inherits (:data:`HANDSHAKE_ENV`); the parent
reads that byte, waits for the child to end, and exits with the child's status.
From outside — a terminal, a service unit, a ``Ctrl+C`` — Tersio therefore
behaves exactly as it did when it was one process.  No byte means no Tersio ever
started in that scope, and the parent says so in the log *and* on screen and
then carries on as Tersio itself, under the wrong name.

**Why a child rather than a check before the exec.**  A check cannot be
complete.  Asking whether the bus is reachable does not answer whether the unit
name is free, or whether this user may create a scope at all, and nothing asked
beforehand answers whether ``os.execvp`` itself will raise.  The child answers
all of them with one mechanism, because it answers the only question that
matters: did a Tersio actually start in there.

**The wait has a deadline.**  A ``systemd-run`` that hangs instead of failing
would otherwise hang Tersio silently, which is the same failure in another
form.  After :data:`HANDSHAKE_TIMEOUT_S` with no byte the parent kills the child
and carries on itself.  That is deliberate and it is the lesser evil: two
Tersios would fight over the same three hotkeys and the same microphone, and
one Tersio under the wrong name is a smaller wrong than that.

**The on-screen route is best effort, and one failure escapes it.**  The card
goes out over the session bus, so the failure that was actually measured — no
session bus — cannot show one, and the log line is all that is left.  On such a
desktop no part of Tersio works: no portal, no hotkey, no notification.  The
failures that do have a bus, a taken unit name and a refused scope, get the
card.  The durable answer to all of this is issue #43's tray icon.

**What the child costs, plainly.**  A second Python process for the whole run,
idle in ``wait()`` — measured 2026-12-07 at 15 MB resident with what this
process has loaded: the front door, this module and the log destination.  The
daemon is imported only after :func:`ensure_own_identity` has returned, which in
this process it never does, so no config, bus or Whisper model exists here.
Against the hundreds of megabytes the models take, it is noise.  It also costs
one level of process tree: killing the parent does not kill the child, which
lives in a systemd scope of its own.  That half is not new — under ``os.execvp`` the
process left the launcher's cgroup too — but it is now two PIDs where there was
one.

**Started at login there is only one process, and that is not a special case.**
Issue #39's autostart entry is named after :data:`APP_ID`, so the unit it is
generated into already carries Tersio's own app id, :func:`decide` answers
:data:`KEEP`, and no scoped child is made at all.  The desktop therefore tracks
the whole of Tersio.  Two processes is what a start from anywhere else — a
terminal, another program — gets, and the entry file says so where somebody
reading it will be wondering.

How the desktop reads the unit name
-----------------------------------

Two regular expressions, and they are not this file's invention: they were read
out of the installed ``/usr/libexec/xdg-desktop-portal`` binary on 2026-08-24
(Debian package ``xdg-desktop-portal`` 1.20.3+ds-1), next to the
``sd_pid_get_user_unit`` call that fetches the unit name and the function
``_xdp_app_info_host_parse_app_id_from_unit_name`` that applies them.
:data:`_SCOPE_UNIT` and :data:`_SERVICE_UNIT` are those two expressions,
translated only where POSIX ``[[:alnum:]]`` becomes Python's ``[A-Za-z0-9]``.

They were checked against the desktop's own record on the same day.  This
session's shell runs in ``app-org.kde.konsole@aecc….service``; the expressions
turn that into ``org.kde.konsole``; and ``org.kde.konsole`` is exactly the
section ``~/.config/kglobalshortcutsrc`` holds Tersio's three shortcuts under.
That agreement is the evidence that the unit name — not the process tree — is
what decides the identity.

**A copy of somebody else's rule is a copy that can drift**, and this one can:
the portal is free to change how it derives an app id in a later version.  What
it costs if it does is a wrong answer from :func:`app_id_of_unit`, which shows
up as a re-launch that does not take — reported by :func:`ensure_own_identity`
in one line, and then by ``tersio/desktop/kde/hotkeys.py`` naming the component the desktop
actually used.  It cannot fail silently.

Why this app id
---------------

``io.github.nickdin.Tersio`` — reverse-DNS, which is the convention for a
desktop app id, under a domain Nicklas genuinely controls (his GitHub user
page, which is where the repository lives).  ``org.tersio.Tersio`` was the
obvious alternative and was rejected for claiming a domain nobody owns.

**It has no ``-`` in it, and that is load-bearing.**  The scope expression above
begins ``^app-(?:[[:alnum:]]+\\-)?`` — an optional *launcher* segment before the
app id.  An app id starting with a word and a hyphen would have that word eaten
as a launcher name, so ``app-my-app-123.scope`` reads as the app id ``app``.
The dots in a reverse-DNS name cannot be mistaken for that separator.

**This is the identity Tersio keeps.**  GitHub issue #39 starts Tersio at login
from ``autostart/io.github.nickdin.Tersio.desktop``, and that entry must keep
that name — systemd's XDG autostart generator turns ``<name>.desktop`` into the
unit ``app-<name>@autostart.service``, which the service expression above reads
back as the same app id.  ``tests/test_autostart.py`` does that arithmetic
against the shipped file rather than asserting it by hand, so a rename goes red
before anybody logs in.  A second identity introduced later would re-run this whole
problem: the shortcuts would be filed under a new component, the old component
would still hold the keys, and the portal would report success while attaching
nothing.

On Hyprland it does exactly the same, on purpose
------------------------------------------------

Decided for GitHub issue #100, 2026-09-17.  Hyprland does not file a shortcut
under a component the way KWin does, so the stale-component half of the problem
above does not exist there.  **The identity still matters, for two other
reasons**, and so nothing in this module asks which desktop it is on:

* **The portal still reads the app id out of the unit.**  That derivation is
  ``xdg-desktop-portal``'s, not the desktop's, and version 1.22 goes further: it
  accepts a host program's app id only when ``<app id>.desktop`` sits in an
  applications directory, and otherwise refuses the hotkeys with *An app id is
  required* (``install.sh`` says where that was read
  and measured).  A Tersio left in its launcher's unit asks under the
  launcher's name.
* **The user's bind lines name the app id.**  Hyprland files each registered
  shortcut as ``<app id>:<shortcut id>``, and the line pasted into
  ``hyprland.lua``, a file it loads, or ``hyprland.conf`` dispatches to
  exactly that string (``tersio/desktop/hyprland/hotkeys.py``, verified in
  Hyprland 0.56.2's source).  A Tersio registered under another name presses
  nothing, however correct the key.

Omarchy's own launcher, ``uwsm-app --``, is no substitute.  It is what started
the terminal Tersio ran in during the #97 hand-drive on Omarchy, and Tersio
still had to move itself into a scope of its own before the portal saw its
name.  The autostart entry hands Tersio its name on both desktops, for the
reason given above.
"""
from __future__ import annotations

import logging
import os
import re
import select
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from pathlib import Path
from typing import Protocol

from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: The name the desktop files Tersio's shortcuts under.  See the module
#: docstring for why it is spelled this way and why it must not change.
APP_ID = "io.github.nickdin.Tersio"

#: Set in the environment of the re-executed process, so a re-launch that does
#: not produce the wanted identity is reported once rather than attempted for
#: ever.  An infinite re-exec loop is the one failure mode here that would cost
#: more than a dead hotkey.
RELAUNCHED_ENV = "TERSIO_OWN_IDENTITY"

#: Names the file descriptor the scoped copy answers its parent on, in the
#: environment the parent hands it.  One byte down it means "the scoped copy's
#: Python has started in here"; it says nothing about whether the daemon's
#: imports succeed.  An exit status cannot carry that: ``systemd-run``'s own
#: refusal and a Tersio that started and crashed both come back as 1, and
#: mistaking the second for the first would start a second Tersio on top of a
#: dying one.  GitHub issue #58.
HANDSHAKE_ENV = "TERSIO_IDENTITY_HANDSHAKE"

#: How long the parent waits for that byte before deciding the scope will never
#: carry a Tersio.  Generously long, because the child answers from
#: :func:`ensure_own_identity`, before it imports the daemon, ``asyncio`` or
#: numpy — so a healthy start cannot reach this, and a start slow enough to
#: reach it is not healthy.  It exists so that a
#: ``systemd-run`` which hangs rather than fails cannot hang Tersio with it.
HANDSHAKE_TIMEOUT_S = 30.0

#: How long the failure card may take to reach the screen.  Short: this is a
#: message about a start that has already gone wrong, and a desktop that cannot
#: answer in five seconds is not going to say anything useful.
CARD_TIMEOUT_S = 5.0

#: Where the kernel says which cgroup — and therefore which systemd unit — this
#: process is in.  Read rather than asked of ``libsystemd``, because reading a
#: file needs no new dependency and this is the only thing Tersio wants from it.
CGROUP_FILE = Path("/proc/self/cgroup")

#: The two expressions ``xdg-desktop-portal`` derives an app id with.  Read out
#: of the installed binary on 2026-08-24; see the module docstring.
_SCOPE_UNIT = re.compile(r"^app-(?:[A-Za-z0-9]+\-)?(.+?)(?:\-[A-Za-z0-9]*)(?:\.scope|\.slice)$")
_SERVICE_UNIT = re.compile(r"^app-(?:[A-Za-z0-9]+\-)?(.+?)(?:@[A-Za-z0-9]*|\-autostart)?\.service$")

#: What :func:`decide` can answer.
#:
#: Only :data:`RELAUNCH` does anything; the other three are all "carry on", and
#: they are kept apart because they need different things said about them.  Two
#: of them mean the hotkeys are about to be filed under somebody else's name,
#: which is a thing to say out loud rather than a state to be in quietly.
KEEP = "keep"                  #: Already running under Tersio's own identity.
RELAUNCH = "relaunch"          #: Start a copy inside a scope of Tersio's own.
NO_SYSTEMD = "no-systemd"      #: ``systemd-run`` is not there to do it with.
GAVE_UP = "gave-up"            #: Re-launched once already and it did not take.

#: The fourth way of carrying on under the wrong name, and the only one
#: :func:`decide` cannot answer, because it is not a decision — it is what
#: happened when the decision was acted on.  :data:`RELAUNCH` was right, and
#: ``systemd-run`` was there, and no Tersio came out of it.  Only
#: :func:`ensure_own_identity` returns this.  GitHub issue #58.
SCOPE_FAILED = "scope-failed"


def app_id_of_unit(unit: str) -> str:
    """Return the app id the desktop derives from the systemd unit *unit*.

    The empty string when the unit is not an application unit at all — a login
    shell's ``session-2.scope``, say — which is the desktop's answer too, and
    which means the shortcuts would be filed under no name in particular.
    """
    match = _SCOPE_UNIT.match(unit) or _SERVICE_UNIT.match(unit)
    return match.group(1) if match else ""


def unit_of_cgroup(text: str) -> str:
    """Return the systemd unit named by the contents of ``/proc/self/cgroup``.

    The file's last line is ``0::<path>`` under cgroup v2, and the unit is the
    innermost component of that path that is one — a process can sit in a
    cgroup its own program made below its unit, and Chromium and friends do.

    ``user@1000.service`` is skipped deliberately.  It is the user's session
    manager rather than an application, so a process sitting directly in it has
    no application unit at all, and answering with the manager's name would put
    a real-looking app id where the honest answer is none.
    """
    path = ""
    for line in text.splitlines():
        fields = line.split(":", 2)
        if len(fields) == 3:
            path = fields[2]
    for part in reversed(path.split("/")):
        if part.startswith("user@"):
            break
        if part.endswith((".scope", ".service")):
            return part
    return ""


def current_unit(path: Path = CGROUP_FILE) -> str:
    """The systemd unit this process is running in, or ``""`` if unreadable.

    Unreadable is not a crash and not a guess: it flows into :func:`decide` as
    "not Tersio's identity", which asks for the re-launch that would have been
    asked for anyway.
    """
    try:
        return unit_of_cgroup(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ""


def scope_unit_name(pid: int) -> str:
    """The name of the transient scope Tersio asks systemd for.

    The trailing number is what the portal's expression expects after the app
    id, and it makes the name unique — two Tersios started at once would
    otherwise collide on the unit name, and the second would fail to start
    rather than fail to have a hotkey.
    """
    return f"app-{APP_ID}-{pid}"


def relaunch_command(argv: Sequence[str], pid: int) -> list[str]:
    """The command that runs *argv* inside a scope of Tersio's own.

    ``--quiet`` because systemd-run otherwise prints the unit it made, which is
    noise on every single start.  ``--collect`` so a scope whose process died
    badly is cleared away rather than left behind holding the name.
    """
    return [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        f"--unit={scope_unit_name(pid)}",
        "--",
        *argv,
    ]


def decide(app_id: str, already_relaunched: bool, systemd_run: str | None) -> str:
    """What to do, given the identity we have and the tools to change it.

    Kept apart from :func:`ensure_own_identity` so the decision can be tested
    without executing anything — the acting half replaces this process, which
    no test can be allowed near.

    The order of the three questions is the whole of it:

    * having the right identity wins over everything, including having got it
      by re-launching, which is the success case and must not be read as a
      failure to re-launch;
    * a second re-launch is never attempted, because a rule about somebody
      else's app id that has gone stale would otherwise loop for ever;
    * and no ``systemd-run`` means carrying on under the wrong name, which is
      a bad state to be in and a worse one to refuse to start over.
    """
    if app_id == APP_ID:
        return KEEP
    if already_relaunched:
        return GAVE_UP
    if systemd_run is None:
        return NO_SYSTEMD
    return RELAUNCH


class Child(Protocol):
    """The little of a child process this module uses.

    Written down as a protocol so that a test's stand-in has something to be a
    stand-in *for*.  Nothing in ``tests/`` may start a real ``systemd-run``, so
    every test of the waiting half hands one of these in.
    """

    def wait(self) -> int:  # pragma: no cover - a description, not code
        """Block until the child ends; its exit status, negative for a signal."""
        ...

    def kill(self) -> None:  # pragma: no cover - a description, not code
        """End the child now."""
        ...


def signal_arrival(environ: MutableMapping[str, str] | None = None) -> None:
    """Tell a waiting parent that a Tersio really did start in its scope.

    One byte down the pipe named by :data:`HANDSHAKE_ENV`, and then the name is
    taken out of the environment — a grandchild inheriting a closed descriptor
    number would answer a handshake nobody is listening to.

    Does nothing when there is no parent waiting, which is every ordinary
    start.  **Never raises**: a handshake that cannot be sent costs one wrong
    message from a process that is about to stop mattering, and losing the
    dictation instead would be the worse trade.
    """
    environ = os.environ if environ is None else environ
    raw = environ.pop(HANDSHAKE_ENV, None)
    if raw is None:
        return
    try:
        handshake_fd = int(raw)
    except ValueError:
        logger.debug("ignoring an unreadable %s of %r", HANDSHAKE_ENV, raw)
        return
    try:
        os.write(handshake_fd, b"\x01")
        os.close(handshake_fd)
    except OSError as exc:
        logger.debug("could not answer the identity handshake: %s", exception_text(exc))


def _spawn(command: Sequence[str], env: Mapping[str, str], handshake_fd: int) -> Child:
    """Start *command* as a child that keeps *handshake_fd* open.

    ``pass_fds`` keeps the descriptor at the same number on the other side,
    which is what lets its number be passed through the environment.
    """
    return subprocess.Popen(  # noqa: S603
        list(command), env=dict(env), pass_fds=(handshake_fd,), close_fds=True
    )


def _wait_out(child: Child) -> int:
    """The child's exit status, however long that takes.

    ``Ctrl+C`` in a terminal reaches both processes.  The child is the real
    Tersio and decides what to do about it; this process's only job is to
    outlive it and report what happened, so it goes back to waiting.
    """
    while True:
        try:
            return child.wait()
        except KeyboardInterrupt:
            continue


def _await_handshake(read_fd: int, timeout: float) -> bool | None:
    """Did a Tersio start in the scope?  ``None`` when the deadline ran out.

    ``False`` means the far end of the pipe closed with nothing written, which
    is what a ``systemd-run`` that refused leaves behind.
    """
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        try:
            readable, _, _ = select.select([read_fd], [], [], remaining)
        except InterruptedError:
            continue
        if not readable:
            return None
        try:
            return os.read(read_fd, 1) != b""
        except InterruptedError:
            continue
        except OSError as exc:
            logger.debug(
                "the identity handshake pipe went away: %s", exception_text(exc)
            )
            return False


def start_in_own_scope(
    command: Sequence[str],
    environ: MutableMapping[str, str],
    *,
    spawn: Callable[[Sequence[str], Mapping[str, str], int], Child] | None = None,
    timeout: float = HANDSHAKE_TIMEOUT_S,
) -> int | None:
    """Run *command* as a child and wait behind it.  Its exit status, or ``None``.

    ``None`` is the answer this function exists for: *no Tersio ever started in
    there*, so the caller is still the only Tersio and had better carry on being
    one.  Any number means a Tersio ran in the scope and has now ended, and the
    caller is its shadow and must end too.

    Three ways of getting ``None``, and each is logged with the detail that
    tells them apart — the caller says the same consequence about all three, so
    the mechanical difference has to be recorded here or nowhere.
    """
    # Resolved here rather than as a default argument, so that a test which
    # replaces the module attribute really does replace it — a default is bound
    # once, when this function is defined, and would keep the real one.
    spawn = _spawn if spawn is None else spawn
    read_fd, write_fd = os.pipe()
    environ[HANDSHAKE_ENV] = str(write_fd)
    try:
        try:
            child = spawn(command, environ, write_fd)
        except Exception as exc:  # noqa: BLE001
            # Deliberately broad, deliberately not re-raised, and the reason is
            # the promise made at the top of this module: *nothing* about the
            # identity may stop Tersio dictating.  Only ``OSError`` was caught
            # here until GitHub issue #67 — that is what a ``systemd-run`` which
            # has gone missing or is not executable raises — and anything else
            # :class:`subprocess.Popen` can raise, a ``ValueError`` for a bad
            # argument or a ``TypeError`` from a malformed command, travelled
            # out of :func:`ensure_own_identity`, out of ``main()``, and left no
            # Tersio running at all.  That is the issue #59 trap rebuilt out of
            # a different part: an application that silently is not there, which
            # nobody can tell from a dead hotkey.  So every failure of the spawn
            # ends the way this module documents for all the others — loud log
            # line, card with no expiry, Tersio running under the wrong name.
            #
            # ``KeyboardInterrupt`` and ``SystemExit`` are **not** caught, being
            # no part of ``Exception``: a ``Ctrl+C`` while Tersio is starting is
            # a person asking it to stop, and it is obeyed.
            logger.error(
                "systemd-run could not be started at all: %s",
                exception_text(exc),
            )
            return None
        finally:
            # The parent's own copy, closed as soon as the child has inherited
            # it: while it is open the pipe can never reach end-of-file, and a
            # child that dies without answering would look like one still
            # thinking about it.
            os.close(write_fd)
            environ.pop(HANDSHAKE_ENV, None)

        arrived = _await_handshake(read_fd, timeout)

        if arrived is None:
            logger.error(
                "systemd-run has not started Tersio after %.0f s and has not "
                "failed either — ending it rather than waiting for ever",
                timeout,
            )
            child.kill()
            _wait_out(child)
            return None

        if not arrived:
            logger.error(
                "systemd-run exited %d without ever starting Tersio",
                _wait_out(child),
            )
            return None

        return _wait_out(child)
    finally:
        os.close(read_fd)


def wrong_name_card(app_id: str) -> str:
    """The one sentence the screen gets when Tersio could not claim its name.

    Written for someone who is not reading a log and did not ask for any of
    this: what is wrong, what they will notice, and that Tersio is still there.
    It deliberately does not say ``systemd`` — the log line beside it carries
    the mechanism for whoever goes looking.
    """
    return (
        f"Tersio is running, but the desktop knows it as "
        f"{app_id or 'no application at all'} rather than as Tersio. Its hotkeys "
        f"may be filed under that name and may not fire. Restarting Tersio from a "
        f"terminal is what usually fixes it."
    )


def announce_on_screen(message: str) -> None:
    """Put *message* on the screen as a card that does not expire.  Never raises.

    The one route out of this module that does not need a terminal, and the
    reason it is needed at all: after GitHub issue #39 there is no terminal at
    startup, and a log line nobody will read is the same as silence.  A card
    with no expiry rather than a six-second one, for the same reason
    :meth:`tersio.notify.Notifier.stay` exists — the condition lasts the whole
    run, so the news has to outlast a glance away from the screen.

    Everything it needs is imported here rather than at the top of the module.
    :mod:`tersio.notify` pulls in ``dbus_fast``, and this module runs before
    anything else in Tersio and is thrown away wholesale by a re-launch, so an
    ordinary start must not pay for an import only a failure uses.
    """
    try:
        import asyncio  # noqa: PLC0415

        from tersio.notify import Notifier  # noqa: PLC0415
        from tersio.bus import session_bus  # noqa: PLC0415

        async def show() -> None:
            bus = await session_bus()
            try:
                await Notifier(bus).stay(message)
            finally:
                bus.disconnect()

        asyncio.run(asyncio.wait_for(show(), timeout=CARD_TIMEOUT_S))
    except Exception as exc:  # noqa: BLE001
        # Deliberately broad and deliberately not re-raised.  A start that
        # cannot be announced is still a start, and the log line above this one
        # is what is left.  The measured no-session-bus failure lands here.
        logger.warning(
            "could not put %r on the screen: %s", message, exception_text(exc)
        )


def ensure_own_identity(
    args: Sequence[str] = (),
    *,
    unit: str | None = None,
    environ: MutableMapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    spawn: Callable[[Sequence[str], Mapping[str, str], int], Child] | None = None,
    announce: Callable[[str], None] | None = None,
    executable: str = sys.executable,
) -> str:
    """Put this process under Tersio's own desktop identity, and say so.

    Returns what happened, for the caller's tests.  On :data:`RELAUNCH` it does
    not return at all: it waits for the scoped Tersio to end and then raises
    :class:`SystemExit` with that Tersio's own status, because returning would
    hand a second Tersio to a caller that has already had one.

    **Called before anything is built** — before the portal, before the models,
    before a config is read.  Everything after it is thrown away by the
    re-launch, so the earlier it happens the less work is done twice.

    **A wrong identity is announced, never fatal.**  Tersio without its own name
    still starts, still records, and still says every other true thing about
    itself — and ``tersio/desktop/kde/hotkeys.py`` will name the component the desktop
    actually used and warn if a key came back attached to nothing.  Refusing to
    start would trade a hotkey that might work for an application that
    certainly is not there, which is the trade GitHub issue #43 exists to stop
    Tersio making.

    **That answer was re-argued on 2026-08-25 for issue #58 and came out the
    same.**  The question there was a ``systemd-run`` that is present and
    refuses, and whether that one should be fatal.  It should not, and the
    strongest reason is issue #59: Tersio used to refuse to start with no
    cleanup API key, for the sake of never failing quietly, and that refusal had
    to be reversed the moment issue #39 removed the terminal — because an
    application that silently is not there every morning *is* the quiet failure
    it was meant to prevent.  A refusal here would rebuild that trap out of a
    different part.  The raw hotkey needs no scope, no key and no network, and
    it is the half of Tersio that has to keep working when the rest cannot.
    All four ways of losing the identity therefore end the same way: loudly, on
    screen as well as in the log, and still dictating.
    """
    environ = os.environ if environ is None else environ
    # Both resolved here rather than as default arguments, for the reason given
    # in :func:`start_in_own_scope`: a default is bound when the function is
    # defined, so a test replacing the module attribute would not be obeyed.
    announce = announce_on_screen if announce is None else announce
    unit = current_unit() if unit is None else unit
    app_id = app_id_of_unit(unit)
    systemd_run = which("systemd-run")

    decision = decide(app_id, RELAUNCHED_ENV in environ, systemd_run)

    if decision != RELAUNCH:
        # A parent may be waiting behind this process to learn whether a Tersio
        # ever started in the scope it made.  One has: this one.  Said before
        # anything else, and for every outcome that is not a re-launch, because
        # what the parent needs to know is that Tersio is running here — not
        # that it is running here under the right name.
        signal_arrival(environ)

    if decision == KEEP:
        logger.info(
            "the desktop will file Tersio's shortcuts under %r (systemd unit %s)",
            APP_ID,
            unit or "none",
        )
        return decision

    if decision == GAVE_UP:
        logger.error(
            "TERSIO IS RUNNING UNDER SOMEBODY ELSE'S NAME. It re-launched itself "
            "into its own systemd scope and the desktop still reads its identity "
            "as %r (systemd unit %s) rather than %r, so the hotkeys will be filed "
            "under that name and may collide with Tersio's own. Tersio keeps "
            "running. Check which component ~/.config/kglobalshortcutsrc files "
            "the tersio-* shortcuts under.",
            app_id or "no application at all",
            unit or "none",
            APP_ID,
        )
        announce(wrong_name_card(app_id))
        return decision

    if decision == NO_SYSTEMD:
        logger.error(
            "TERSIO CANNOT CLAIM ITS OWN NAME: systemd-run is not on PATH, so the "
            "desktop will file the hotkeys under %r (systemd unit %s) instead of "
            "%r. That is what makes a hotkey register successfully and then never "
            "fire. Tersio keeps running; start it from Nicklas's own Konsole until "
            "systemd-run is available.",
            app_id or "no application at all",
            unit or "none",
            APP_ID,
        )
        announce(wrong_name_card(app_id))
        return decision

    command = relaunch_command([executable, "-m", "tersio", *args], os.getpid())
    logger.info(
        "starting Tersio again inside its own systemd scope %s, so the desktop files "
        "the hotkeys under %r rather than under %r",
        scope_unit_name(os.getpid()),
        APP_ID,
        app_id or "no application at all",
    )
    # Set before the child is started, not passed as an argument: the whole
    # environment goes down to it, which is also how an `ANTHROPIC_API_KEY`
    # set in the calling shell reaches Tersio.
    environ[RELAUNCHED_ENV] = "1"

    status = start_in_own_scope(command, environ, spawn=spawn)

    if status is not None:
        # A Tersio ran in the scope and has ended.  This process is only its
        # shadow: it ends too, with the same status, and never returns to a
        # caller that would take a return as permission to start dictating.
        # The shell's own convention for a death by signal, so that a Tersio
        # killed with SIGTERM looks from outside exactly as it did when it was
        # one process: 143 rather than -15.
        raise SystemExit(status if status >= 0 else 128 - status)

    logger.error(
        "TERSIO IS RUNNING UNDER SOMEBODY ELSE'S NAME: systemd-run did not start it "
        "inside its own scope, so the desktop will file the hotkeys under %r (systemd "
        "unit %s) rather than %r. That is what makes a hotkey register successfully "
        "and then never fire. Tersio keeps running. The line above says what "
        "systemd-run did; if the hotkeys are dead, that is why.",
        app_id or "no application at all",
        unit or "none",
        APP_ID,
    )
    announce(wrong_name_card(app_id))
    return SCOPE_FAILED

