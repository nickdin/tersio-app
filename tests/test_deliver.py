"""Where the clipboard helper lives once Tersio has finished with it.

``wl-copy`` is the one helper Tersio starts that is *meant* to outlive the
command that started it: on Wayland the clipboard belongs to the process
offering it, so the text stays pastable only while that process is alive.  That
is the behaviour, not a leak.

What was a leak is where it lived.  A child inherits its parent's control group,
and systemd calls a unit active while any task remains in that unit's group — so
after Quit the leftover ``wl-copy`` kept
``app-io.github.nickdin.Tersio@autostart.service`` reported as running (measured
2026-08-27 with ``systemd-cgls``, GitHub issue #94).  This file pins the fix:
the writer is launched through ``systemd-run --user --scope``, which puts it in
a control group of its own, and the reader deliberately is not.

**Nothing here starts a real ``wl-copy`` or a real ``systemd-run``.**  The first
would take the machine's clipboard and the second would leave a transient unit
on it.  Everything goes through ``tersio/desktop/kde/deliver.py``'s spawner seam, in the
manner of ``tersio/audio.py``'s ``_import_sounddevice``.  The cgroup fact itself
— that the unit really does go inactive — is a hand-drive, not a test.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence

import pytest

from tersio.desktop import clipboard
from tersio.desktop.kde import deliver
from tersio.desktop.kde.deliver import Delivery
from tersio.desktop import DeliveryError

HELPERS = ("wl-copy", "wl-paste")


def _helper(argv: Sequence[str]) -> str:
    """Which clipboard helper a command line runs, wrapper or no wrapper."""
    found = [name for name in HELPERS if name in argv]
    assert len(found) == 1, f"no single clipboard helper in {list(argv)}"
    return found[0]


class FakeProc:
    """A clipboard helper that answers with whatever the test tells it to."""

    def __init__(self, stdout: bytes = b"", returncode: int = 0, hang: bool = False) -> None:
        self._stdout = stdout
        self.returncode = returncode
        self._hang = hang
        self.killed = False
        self.stdin_received: bytes | None = None

    async def communicate(self, stdin: bytes | None = None):  # noqa: ANN201
        self.stdin_received = stdin
        if self._hang:
            await asyncio.sleep(3600)
        return self._stdout, b""

    def kill(self) -> None:
        self.killed = True

    async def wait(self) -> int:
        return -9


class FakeSpawn:
    """Stands in for the one place ``tersio/desktop/kde/deliver.py`` really starts a process.

    It records every command line, which is the whole point: this file is about
    *how* the helper is launched rather than what it answers.
    """

    def __init__(
        self,
        copy: list[FakeProc | BaseException] | None = None,
        paste: list[FakeProc | BaseException] | None = None,
    ) -> None:
        self.calls: list[list[str]] = []
        self._queues = {"wl-copy": list(copy or []), "wl-paste": list(paste or [])}

    async def __call__(self, argv: Sequence[str], **kwargs: object):  # noqa: ANN204
        command = list(argv)
        self.calls.append(command)
        queue = self._queues[_helper(command)]
        assert queue, f"the test gave no answer for {_helper(command)}"
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def commands(self, helper: str) -> list[list[str]]:
        """Every command line that ran *helper*."""
        return [command for command in self.calls if _helper(command) == helper]


def _delivery(spawn: FakeSpawn) -> Delivery:
    """A Delivery with no bus and no portal — the clipboard half needs neither."""
    return Delivery(bus=None, portal=None, spawn=spawn)


def _settles(text: str, tries: int = 1) -> list[FakeProc]:
    """Read-backs that answer with *text*, so the settle loop is satisfied."""
    return [FakeProc(stdout=text.encode("utf-8")) for _ in range(tries)]


# ---------------------------------------------------------------------------
# The scope itself
# ---------------------------------------------------------------------------


def test_the_writer_is_launched_in_a_control_group_of_its_own() -> None:
    """The fix for GitHub issue #94, at the seam that does it."""
    spawn = FakeSpawn(copy=[FakeProc()], paste=_settles("hej"))
    asyncio.run(_delivery(spawn)._clipboard_set("hej"))

    command = spawn.commands("wl-copy")[0]
    assert command[:5] == ["systemd-run", "--user", "--scope", "--quiet", "--collect"]
    assert command[-2:] == ["--", "wl-copy"]


def test_the_writer_still_receives_the_text_through_the_wrapper() -> None:
    """A scope that got the wrapping right and the text wrong delivers nothing.

    ``systemd-run --scope`` runs the command as its own child and hands the
    standard streams straight down, which is the property this whole choice of
    mechanism rests on — so it is asserted rather than assumed.
    """
    text = "Vi tar mötet på torsdag."
    writer = FakeProc()
    spawn = FakeSpawn(copy=[writer], paste=_settles(text))
    asyncio.run(_delivery(spawn)._clipboard_set(text))

    assert writer.stdin_received == text.encode("utf-8")


def test_the_reader_is_deliberately_not_given_a_scope() -> None:
    """``wl-paste`` reads once and exits, so it leaves nothing behind.

    Scoping it would make up to ``_CLIPBOARD_SETTLE_TRIES`` transient systemd
    units per dictation to solve a problem the reader does not have.
    """
    spawn = FakeSpawn(copy=[FakeProc()], paste=_settles("hej"))
    asyncio.run(_delivery(spawn)._clipboard_set("hej"))

    assert spawn.commands("wl-paste") == [["wl-paste", "--no-newline"]]


def test_two_copies_in_one_run_never_ask_for_the_same_scope_name() -> None:
    """A name already taken is a refusal, not a cosmetic problem.

    The box's copy button and a finishing dictation are independent, so two
    copies close together is ordinary rather than exotic.
    """
    spawn = FakeSpawn(copy=[FakeProc(), FakeProc()], paste=_settles("hej", tries=2))
    delivery = _delivery(spawn)
    asyncio.run(delivery._clipboard_set("hej"))
    asyncio.run(delivery._clipboard_set("hej"))

    units = [
        part
        for command in spawn.commands("wl-copy")
        for part in command
        if part.startswith("--unit=")
    ]
    assert len(units) == 2
    assert units[0] != units[1]


def test_the_scope_name_is_never_read_as_a_second_app_id() -> None:
    """``app-`` is how the desktop reads an app id out of a unit name.

    A second app id would re-open the whole of GitHub issue #5 — the shortcuts
    filed under a new component, the old component still holding the keys, and
    the portal reporting a success it did not deliver.  ``tersio/identity.py``
    has the measurement.
    """
    name = clipboard.clipboard_scope_name(pid=4321, serial=7)
    assert not name.startswith("app-")
    assert name == "tersio-clipboard-4321-7"


def test_the_scope_is_asked_for_by_name_in_the_command() -> None:
    assert clipboard.clipboard_writer_command("tersio-clipboard-1-0") == [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        "--unit=tersio-clipboard-1-0",
        "--",
        "wl-copy",
    ]


# ---------------------------------------------------------------------------
# When the scope cannot be had
# ---------------------------------------------------------------------------
# The order of harms, stated once: a dictation that reaches nobody is worse than
# a unit systemd keeps calling active.  So a scope that cannot be made costs a
# warning, not the text.


def test_a_machine_without_systemd_run_still_gets_its_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    spawn = FakeSpawn(
        copy=[FileNotFoundError("systemd-run"), FakeProc()], paste=_settles("hej")
    )
    with caplog.at_level(logging.WARNING, logger="tersio.deliver"):
        asyncio.run(_delivery(spawn)._clipboard_set("hej"))

    assert spawn.commands("wl-copy")[-1] == ["wl-copy"]
    assert "systemd-run is not installed" in caplog.text
    assert "still reaches the clipboard" in caplog.text


def test_a_scope_that_cannot_be_created_still_gets_its_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """``systemd-run`` on PATH is not the same as a scope it may create.

    No session bus to reach the user manager with is the measured case
    (``tersio/identity.py``, 2026-08-24): it exits 1 and the command never runs.
    """
    spawn = FakeSpawn(copy=[FakeProc(returncode=1), FakeProc()], paste=_settles("hej"))
    with caplog.at_level(logging.WARNING, logger="tersio.deliver"):
        asyncio.run(_delivery(spawn)._clipboard_set("hej"))

    assert spawn.commands("wl-copy")[-1] == ["wl-copy"]
    assert "exited 1" in caplog.text


def test_the_warning_says_what_the_unscoped_helper_costs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A fallback is only allowed if it announces itself, and this is the announcement.

    The reader is not a programmer, so the line has to say the consequence
    rather than the mechanism: systemd will keep calling Tersio's unit active.
    """
    spawn = FakeSpawn(
        copy=[FileNotFoundError("systemd-run"), FakeProc()], paste=_settles("hej")
    )
    with caplog.at_level(logging.WARNING, logger="tersio.deliver"):
        asyncio.run(_delivery(spawn)._clipboard_set("hej"))

    assert "active after Quit" in caplog.text
    assert "#94" in caplog.text


def test_a_missing_wl_copy_is_still_the_missing_package(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Both launches fail to start, and the one the user can fix is named."""
    spawn = FakeSpawn(
        copy=[FileNotFoundError("systemd-run"), FileNotFoundError("wl-copy")]
    )
    with caplog.at_level(logging.WARNING, logger="tersio.deliver"):
        with pytest.raises(DeliveryError, match="wl-clipboard"):
            asyncio.run(_delivery(spawn)._clipboard_set("hej"))


def test_a_wl_copy_that_fails_both_times_is_reported_as_wl_copy_failing() -> None:
    """The scope is not blamed for a clipboard that is genuinely broken."""
    spawn = FakeSpawn(copy=[FakeProc(returncode=1), FakeProc(returncode=3)])
    with pytest.raises(DeliveryError, match=r"wl-copy failed \(exit 3\)"):
        asyncio.run(_delivery(spawn)._clipboard_set("hej"))


def test_a_wedged_writer_is_not_tried_a_second_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one failure that is not retried.

    This runs inside the delivery lock and has already cost
    ``_CLIPBOARD_TIMEOUT_S``; a second attempt would cost the same again before
    anything at all was said to the user.
    """
    hung = FakeProc(hang=True)
    spawn = FakeSpawn(copy=[hung, FakeProc()])
    monkeypatch.setattr(clipboard, "_CLIPBOARD_TIMEOUT_S", 0.05)

    with pytest.raises(DeliveryError, match="did not answer"):
        asyncio.run(_delivery(spawn)._clipboard_set("hej"))

    assert len(spawn.commands("wl-copy")) == 1
    assert hung.killed is True


def test_the_read_back_still_decides_whether_the_text_is_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing about the scope weakens the guard that made this module safe.

    A second ``wl-copy`` attempt could paper over a clipboard that never took
    the text, so the check that the clipboard reads back as exactly the
    dictation is asserted to survive the change.
    """
    spawn = FakeSpawn(
        copy=[FileNotFoundError("systemd-run"), FakeProc()],
        paste=[FakeProc(stdout=b"something else")],
    )
    monkeypatch.setattr(clipboard, "_CLIPBOARD_SETTLE_TRIES", 2)
    monkeypatch.setattr(clipboard, "_CLIPBOARD_SETTLE_INTERVAL_S", 0.0)

    with pytest.raises(DeliveryError, match="never came back holding the text"):
        asyncio.run(_delivery(spawn)._clipboard_set("hej"))


#: How a file says a ``Delivery`` it builds cannot start a real process: either
#: the construction passes the seam itself, or the file replaces the call the
#: seam ends in.  ``tests/test_deliver_clipboard.py`` is the second shape and
#: predates the seam; both are honest, and a third file doing neither is not.
_FAKES_THE_SPAWNER = ("spawn=", "create_subprocess_exec")


def test_no_test_anywhere_builds_a_delivery_that_can_reach_a_real_process() -> None:
    """The seam is the only road out, and this is what says so — for all of ``tests/``.

    ``Delivery`` takes its spawner as an argument with a real default, so a
    test that forgets to pass one gets the real
    ``asyncio.create_subprocess_exec`` — and a real ``wl-copy`` would take the
    machine's clipboard while the suite ran.

    **This read every file but this one until the wave review of
    ``929cbd9..HEAD``**, which is the two-guards-one-root hole issue #76 closed
    for presenters and notifiers: a guard reading only its own file cannot see
    the next file, and the next file is where the mistake will be.  Read as text
    rather than by importing, the way ``tests/surfaces.py`` reads Tersio's
    classes: an import proves nothing about what a test does at run time.
    """
    import re
    from pathlib import Path

    # The real class only, never ``FakeDelivery(`` or a subclass of one, and
    # never the string in a ``monkeypatch.setattr(daemon, "Delivery", ...)``
    # — that replaces the daemon's name for it and builds nothing.
    builds_one = re.compile(r"(?<![A-Za-z_])Delivery\(")

    offenders: list[str] = []
    for path in sorted(Path(__file__).parent.glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        file_fakes_it = "create_subprocess_exec" in source
        for line in source.splitlines():
            stripped = line.strip()
            if not builds_one.search(line) or stripped.startswith(("def ", "class ")):
                continue
            if file_fakes_it or "spawn=" in line:
                continue
            offenders.append(f"{path.name}: {stripped}")

    assert offenders == [], (
        "these build a Delivery that would start a real wl-copy and take the "
        f"machine's clipboard: {offenders}"
    )
