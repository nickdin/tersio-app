"""The name the desktop will file Tersio's shortcuts under, decided without a desktop.

Nothing here starts a process, reads ``/proc``, or asks systemd anything.  The
two halves of :mod:`tersio.identity` are tested apart: reading a unit name into
an app id, which is a pure function over strings, and deciding what to do about
the answer, which is a pure function over three facts.  The acting half —
:func:`tersio.identity.ensure_own_identity` — starts a second Tersio inside a
systemd scope and waits behind it, so every test of it hands in a stand-in for
``systemd-run`` and asserts on the command that *would* have run.  An autouse
fixture replaces the real one with something that raises, so a test that forgets
to hand a stand-in in fails rather than starting a process.

**Real pipes, fake processes.**  The handshake the scoped copy answers with is a
real ``os.pipe``, because a pipe is a pair of file descriptors and starts
nothing; what is faked is the thing on the other end of it.

**What these tests cannot show.**  Whether the desktop actually agrees is a
hand-drive against issue #5's acceptance criteria, read out of
``~/.config/kglobalshortcutsrc``.  What is pinned here is that Tersio asks for
one identity, asks for it once, and says so out loud when it cannot have it.
"""

from __future__ import annotations

import os

import pytest

from tersio import identity


# ---------------------------------------------------------------------------
# Reading a systemd unit name the way the portal reads it
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("unit", "app_id"),
    [
        # Measured 2026-08-24: this is the unit a shell in Nicklas's Konsole
        # runs in, and `org.kde.konsole` is the exact section
        # ~/.config/kglobalshortcutsrc files Tersio's shortcuts under.  The
        # agreement between those two is the evidence for this whole mechanism.
        ("app-org.kde.konsole@aecc7e436f0a43b79dc32e96ae23770f.service", "org.kde.konsole"),
        # The identity issue #5 was reported against.
        ("app-t3code-1234.scope", "t3code"),
        # What Tersio's own transient scope yields.
        ("app-io.github.nickdin.Tersio-2997423.scope", "io.github.nickdin.Tersio"),
        # And what issue #39's autostart entry will yield, through systemd's
        # XDG autostart generator.  The two must agree or Tersio has two names.
        ("app-io.github.nickdin.Tersio@autostart.service", "io.github.nickdin.Tersio"),
        ("app-io.github.nickdin.Tersio.service", "io.github.nickdin.Tersio"),
        # A plain login shell is in no application unit at all.
        ("session-2.scope", ""),
        ("", ""),
    ],
)
def test_the_app_id_is_read_out_of_the_unit_name(unit: str, app_id: str) -> None:
    assert identity.app_id_of_unit(unit) == app_id


def test_an_app_id_with_a_hyphen_would_lose_its_first_word() -> None:
    """Why Tersio's app id has no ``-`` in it, pinned as a fact rather than a comment.

    The portal's expression allows an optional *launcher* segment in front of
    the app id, so the first hyphen-separated word of a name like ``my-app`` is
    eaten as a launcher name and what comes back is the *rest* — ``app``, not
    ``my-app``.  A reverse-DNS name has dots instead and cannot meet this.
    """
    assert identity.app_id_of_unit("app-my-app-123.scope") == "app"
    assert identity.app_id_of_unit(
        f"app-{identity.APP_ID}-123.scope"
    ) == identity.APP_ID


def test_the_app_id_has_no_hyphen_in_it() -> None:
    assert "-" not in identity.APP_ID


def test_the_scope_tersio_asks_for_reads_back_as_tersio() -> None:
    """The round trip that matters: what we name it is what the desktop reads."""
    unit = f"{identity.scope_unit_name(4242)}.scope"
    assert identity.app_id_of_unit(unit) == identity.APP_ID


def test_two_tersios_started_at_once_ask_for_different_scopes() -> None:
    """A shared unit name would make the second start fail rather than the second hotkey."""
    assert identity.scope_unit_name(1) != identity.scope_unit_name(2)


# ---------------------------------------------------------------------------
# Finding the unit in a cgroup file
# ---------------------------------------------------------------------------

def test_the_unit_is_the_innermost_one_in_the_cgroup_path() -> None:
    text = (
        "0::/user.slice/user-1000.slice/user@1000.service/app.slice/"
        "app-org.kde.konsole@aecc.service\n"
    )
    assert identity.unit_of_cgroup(text) == "app-org.kde.konsole@aecc.service"


def test_a_cgroup_the_program_made_below_its_own_unit_is_stepped_over() -> None:
    """Chromium and friends put their processes in sub-cgroups of their own."""
    text = (
        "0::/user.slice/user-1000.slice/user@1000.service/app.slice/"
        "app-io.github.nickdin.Tersio-99.scope/some-child-group\n"
    )
    assert identity.unit_of_cgroup(text) == "app-io.github.nickdin.Tersio-99.scope"


def test_the_session_manager_is_not_an_application() -> None:
    """A process sitting directly in ``user@1000.service`` has no app unit.

    Answering with the manager's name would put a real-looking app id where the
    honest answer is none, and the honest answer is what asks for a re-launch.
    """
    text = "0::/user.slice/user-1000.slice/user@1000.service\n"
    assert identity.unit_of_cgroup(text) == ""


def test_a_cgroup_file_that_says_nothing_useful_yields_no_unit() -> None:
    assert identity.unit_of_cgroup("") == ""
    assert identity.unit_of_cgroup("garbage\n") == ""


def test_an_unreadable_cgroup_file_is_not_a_crash(tmp_path) -> None:  # noqa: ANN001
    """It reads as "not Tersio's identity", which asks for the re-launch anyway."""
    assert identity.current_unit(tmp_path / "does-not-exist") == ""


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------

def test_a_launcher_identity_is_re_launched() -> None:
    assert identity.decide("org.kde.konsole", False, "/usr/bin/systemd-run") == identity.RELAUNCH


def test_no_identity_at_all_is_re_launched() -> None:
    assert identity.decide("", False, "/usr/bin/systemd-run") == identity.RELAUNCH


def test_tersios_own_identity_is_kept() -> None:
    assert identity.decide(identity.APP_ID, False, "/usr/bin/systemd-run") == identity.KEEP


def test_the_re_launched_process_recognises_that_it_worked() -> None:
    """The success case: having the right name beats having re-launched to get it."""
    assert identity.decide(identity.APP_ID, True, "/usr/bin/systemd-run") == identity.KEEP


def test_a_re_launch_is_never_attempted_twice() -> None:
    """The one failure here that would cost more than a dead hotkey is a loop.

    The rule for reading an app id out of a unit name is the portal's, copied;
    a later portal version is free to change it.  If it does, the re-launch
    produces a unit this code does not recognise as Tersio's — and without this
    the process would re-launch itself for ever.
    """
    assert identity.decide("something-else", True, "/usr/bin/systemd-run") == identity.GAVE_UP


def test_without_systemd_run_there_is_nothing_to_re_launch_into() -> None:
    assert identity.decide("org.kde.konsole", False, None) == identity.NO_SYSTEMD


# ---------------------------------------------------------------------------
# Acting on it, without ever starting a process
# ---------------------------------------------------------------------------

class FakeChild:
    """Stands in for the scoped copy of Tersio, which no test may really start."""

    def __init__(self, status: int = 0) -> None:
        self.status = status
        self.killed = False
        self.waited = 0

    def wait(self) -> int:
        self.waited += 1
        return self.status

    def kill(self) -> None:
        self.killed = True


class FakeSpawn:
    """Stands in for ``systemd-run``, which no test may really invoke.

    Parameters
    ----------
    answers:
        Whether the child writes the byte that says a Tersio started in the
        scope.  ``False`` is a ``systemd-run`` that refused.
    hangs:
        Whether the child keeps the handshake pipe open without ever answering.
        This is what a ``systemd-run`` that neither starts Tersio nor exits
        looks like from the parent, and it is the only way to reach the
        deadline: a fake that simply returns lets the pipe close, and a closed
        pipe is an answer.
    status:
        What the child's exit status turns out to be.
    raises:
        An error the spawn itself fails with.  ``OSError`` is the
        ``systemd-run`` that vanished between being found on ``PATH`` and being
        started; anything else stands for the odd failures
        :class:`subprocess.Popen` can also raise, which must not stop Tersio
        either (GitHub issue #67).
    """

    def __init__(
        self,
        *,
        answers: bool = True,
        hangs: bool = False,
        status: int = 0,
        raises: BaseException | None = None,
    ) -> None:
        self.answers = answers
        self.hangs = hangs
        self.status = status
        self.raises = raises
        self.commands: list[list[str]] = []
        self.environments: list[dict[str, str]] = []
        self.child: FakeChild | None = None
        self._held: list[int] = []

    def __call__(self, command, env, handshake_fd: int) -> FakeChild:  # noqa: ANN001
        self.commands.append(list(command))
        self.environments.append(dict(env))
        if self.raises is not None:
            raise self.raises
        if self.answers:
            os.write(handshake_fd, b"\x01")
        elif self.hangs:
            # A copy of the write end that nobody ever writes to and nobody
            # closes, so the pipe never reaches end-of-file.  Closed by the
            # fixture below when the test ends.
            self._held.append(os.dup(handshake_fd))
        self.child = FakeChild(self.status)
        return self.child

    def close(self) -> None:
        for held in self._held:
            os.close(held)
        self._held.clear()


class FakeScreen:
    """Collects the cards that would have been put in front of the user."""

    def __init__(self) -> None:
        self.messages: list[str] = []

    def __call__(self, message: str) -> None:
        self.messages.append(message)


@pytest.fixture(autouse=True)
def _no_real_systemd_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that forgets to hand in a stand-in fails rather than starts one.

    ``tersio/identity.py`` is the one module in Tersio whose job is to start a
    process, and the repository's rule is that nothing in ``tests/`` touches
    the desktop or the machine.  Both defaults are replaced here so that
    forgetting the ``spawn=`` or ``announce=`` argument is a loud failure
    instead of a real ``systemd-run`` and a real notification.
    """

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError(
            "a test reached the real systemd-run or the real notification "
            "service; hand in a stand-in instead"
        )

    monkeypatch.setattr(identity, "_spawn", refuse)
    monkeypatch.setattr(identity, "announce_on_screen", refuse)


def _ensure(
    unit: str,
    environ: dict[str, str],
    *,
    systemd_run: str | None = "/usr/bin/systemd-run",
    spawn: FakeSpawn | None = None,
    args=(),  # noqa: ANN001
) -> tuple[str, FakeSpawn, FakeScreen]:
    spawn = FakeSpawn() if spawn is None else spawn
    screen = FakeScreen()
    try:
        outcome = identity.ensure_own_identity(
            args,
            unit=unit,
            environ=environ,
            which=lambda _name: systemd_run,
            spawn=spawn,
            announce=screen,
            executable="/venv/bin/python",
        )
    finally:
        spawn.close()
    return outcome, spawn, screen


# --- the scope that works ---------------------------------------------------

def test_a_start_from_konsole_starts_a_scoped_copy_of_itself() -> None:
    environ: dict[str, str] = {}
    spawn = FakeSpawn()
    with pytest.raises(SystemExit):
        _ensure("app-org.kde.konsole@aecc.service", environ, spawn=spawn)
    assert len(spawn.commands) == 1
    command = spawn.commands[0]
    assert command[:5] == ["systemd-run", "--user", "--scope", "--quiet", "--collect"]
    assert command[5].startswith(f"--unit=app-{identity.APP_ID}-")
    assert command[-3:] == ["/venv/bin/python", "-m", "tersio"]


def test_the_parent_waits_and_then_ends_with_the_scoped_tersios_own_status() -> None:
    """It is a shadow of the real Tersio and must look like it from outside."""
    spawn = FakeSpawn(status=3)
    with pytest.raises(SystemExit) as ended:
        _ensure("app-org.kde.konsole@aecc.service", {}, spawn=spawn)
    assert ended.value.code == 3
    assert spawn.child is not None
    assert spawn.child.waited == 1


def test_a_scoped_tersio_killed_by_a_signal_reports_the_shells_number_for_it() -> None:
    """SIGTERM is 143 to every other program on the machine, so it is here too."""
    with pytest.raises(SystemExit) as ended:
        _ensure("app-org.kde.konsole@aecc.service", {}, spawn=FakeSpawn(status=-15))
    assert ended.value.code == 143


def test_the_scoped_copy_is_told_it_is_the_second_attempt() -> None:
    """Handed down in the environment, which is also how run.sh hands the key down."""
    environ: dict[str, str] = {}
    spawn = FakeSpawn()
    with pytest.raises(SystemExit):
        _ensure("app-org.kde.konsole@aecc.service", environ, spawn=spawn)
    assert spawn.environments[0][identity.RELAUNCHED_ENV] == "1"


def test_the_scoped_copy_is_told_where_to_answer() -> None:
    spawn = FakeSpawn()
    with pytest.raises(SystemExit):
        _ensure("app-org.kde.konsole@aecc.service", {}, spawn=spawn)
    assert spawn.environments[0][identity.HANDSHAKE_ENV].isdigit()


def test_the_arguments_tersio_was_started_with_survive_the_re_launch() -> None:
    spawn = FakeSpawn()
    with pytest.raises(SystemExit):
        _ensure("app-org.kde.konsole@aecc.service", {}, spawn=spawn, args=("--something",))
    assert spawn.commands[0][-4:] == ["/venv/bin/python", "-m", "tersio", "--something"]


def test_a_start_already_under_tersios_own_name_starts_nothing() -> None:
    environ: dict[str, str] = {}
    outcome, spawn, screen = _ensure(f"app-{identity.APP_ID}-99.scope", environ)
    assert outcome == identity.KEEP
    assert spawn.commands == []
    assert screen.messages == []
    assert identity.RELAUNCHED_ENV not in environ


# --- the scope that does not, which is GitHub issue #58 ---------------------

def test_a_systemd_run_that_refuses_leaves_a_tersio_running_to_say_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The whole of issue #58: there used to be nothing left here to report it.

    ``os.execvp`` had already replaced Tersio with ``systemd-run``, so a
    ``systemd-run`` that exited without starting anything left the user with
    ``systemd-run``'s own message — which never says the word Tersio — and no
    Tersio.  Started at login there is not even a terminal to carry that.
    """
    caplog.set_level("ERROR")
    outcome, spawn, screen = _ensure(
        "app-org.kde.konsole@aecc.service", {}, spawn=FakeSpawn(answers=False, status=1)
    )
    assert outcome == identity.SCOPE_FAILED
    assert "TERSIO IS RUNNING UNDER SOMEBODY ELSE'S NAME" in caplog.text
    assert "systemd-run exited 1 without ever starting Tersio" in caplog.text
    assert len(screen.messages) == 1
    assert "Tersio" in screen.messages[0]


def test_a_systemd_run_that_cannot_be_started_at_all_leaves_tersio_running(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Found on PATH and gone by the time it was wanted, or not executable."""
    caplog.set_level("ERROR")
    outcome, _spawn, screen = _ensure(
        "app-org.kde.konsole@aecc.service",
        {},
        spawn=FakeSpawn(raises=OSError("no such file")),
    )
    assert outcome == identity.SCOPE_FAILED
    assert "systemd-run could not be started at all" in caplog.text
    assert len(screen.messages) == 1


def test_a_spawn_that_fails_in_an_unexpected_way_still_leaves_tersio_running(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The guard is on the spawn failing, not on one class of failure.

    ``ValueError`` is what :class:`subprocess.Popen` raises for a bad argument
    rather than for a missing program, and it is caught here for the reason the
    module gives beside the ``except``: an identity that cannot be claimed must
    never be the reason no Tersio is running.  GitHub issue #67.
    """
    caplog.set_level("ERROR")
    outcome, _spawn, screen = _ensure(
        "app-org.kde.konsole@aecc.service",
        {},
        spawn=FakeSpawn(raises=ValueError("close_fds is not supported here")),
    )
    assert outcome == identity.SCOPE_FAILED
    assert "systemd-run could not be started at all" in caplog.text
    # The class is in the line, because a ValueError from the spawn and a
    # missing systemd-run are looked into in completely different places.
    assert "ValueError" in caplog.text
    assert len(screen.messages) == 1


def test_a_ctrl_c_while_the_scope_is_being_made_is_not_swallowed() -> None:
    """The broad guard stops short of a person asking Tersio to stop.

    ``KeyboardInterrupt`` is no part of ``Exception``, and this is the test that
    says so on purpose rather than by accident.
    """
    spawn = FakeSpawn(raises=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        _ensure("app-org.kde.konsole@aecc.service", {}, spawn=spawn)


def test_a_systemd_run_that_hangs_is_ended_rather_than_waited_on_for_ever(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Two Tersios would fight over the same hotkeys, so the silent one goes.

    Driven against :func:`identity.start_in_own_scope` rather than through
    :func:`identity.ensure_own_identity`, because the deadline is the thing
    under test and a test must not sit through the real one.
    """
    caplog.set_level("ERROR")
    spawn = FakeSpawn(answers=False, hangs=True, status=-9)
    try:
        status = identity.start_in_own_scope(
            ["systemd-run", "--", "tersio"], {}, spawn=spawn, timeout=0.05
        )
    finally:
        spawn.close()
    assert status is None
    assert spawn.child is not None
    assert spawn.child.killed
    assert "has not started Tersio after" in caplog.text


def test_a_scope_that_carried_a_tersio_is_not_reported_as_a_failure() -> None:
    """The status is the child's, and the caller must end rather than carry on."""
    spawn = FakeSpawn(status=7)
    try:
        assert identity.start_in_own_scope(
            ["systemd-run", "--", "tersio"], {}, spawn=spawn
        ) == 7
    finally:
        spawn.close()


def test_the_handshake_name_does_not_outlive_the_pipe() -> None:
    """A grandchild inheriting the number would answer a handshake nobody hears."""
    environ: dict[str, str] = {}
    spawn = FakeSpawn()
    try:
        identity.start_in_own_scope(["systemd-run"], environ, spawn=spawn)
    finally:
        spawn.close()
    assert identity.HANDSHAKE_ENV not in environ


# --- the answer from inside the scope ---------------------------------------

def test_the_scoped_tersio_says_it_exists() -> None:
    read_fd, write_fd = os.pipe()
    environ = {identity.HANDSHAKE_ENV: str(write_fd)}
    try:
        identity.signal_arrival(environ)
        assert os.read(read_fd, 1) == b"\x01"
        assert identity.HANDSHAKE_ENV not in environ
    finally:
        os.close(read_fd)


def test_a_tersio_with_nobody_waiting_behind_it_answers_nothing() -> None:
    environ: dict[str, str] = {}
    identity.signal_arrival(environ)
    assert environ == {}


def test_an_unanswerable_handshake_is_not_a_crash(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Losing the dictation over a lost handshake would be the worse trade."""
    caplog.set_level("DEBUG")
    identity.signal_arrival({identity.HANDSHAKE_ENV: "not-a-number"})
    read_fd, write_fd = os.pipe()
    os.close(write_fd)
    identity.signal_arrival({identity.HANDSHAKE_ENV: str(write_fd)})
    os.close(read_fd)


def test_the_identity_that_took_answers_the_parent() -> None:
    """KEEP is the ordinary success, and the parent is waiting to hear it."""
    read_fd, write_fd = os.pipe()
    environ = {
        identity.RELAUNCHED_ENV: "1",
        identity.HANDSHAKE_ENV: str(write_fd),
    }
    try:
        outcome, _spawn, _screen = _ensure(f"app-{identity.APP_ID}-99.scope", environ)
        assert outcome == identity.KEEP
        assert os.read(read_fd, 1) == b"\x01"
    finally:
        os.close(read_fd)


def test_a_scoped_tersio_under_the_wrong_name_still_answers_the_parent() -> None:
    """What the parent has to know is that Tersio is here — not that it is right.

    A parent that took :data:`identity.GAVE_UP` for "no Tersio started" would
    start a second one on top of the first, and the two would take turns wiping
    each other's hotkeys out.
    """
    read_fd, write_fd = os.pipe()
    environ = {
        identity.RELAUNCHED_ENV: "1",
        identity.HANDSHAKE_ENV: str(write_fd),
    }
    try:
        outcome, _spawn, _screen = _ensure("app-org.kde.konsole@aecc.service", environ)
        assert outcome == identity.GAVE_UP
        assert os.read(read_fd, 1) == b"\x01"
    finally:
        os.close(read_fd)


# --- the three ways of carrying on under the wrong name ---------------------

def test_a_re_launch_that_did_not_take_says_so_and_keeps_running(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Loud and not fatal.

    Tersio without its own name still records, still transcribes, and still has
    ``tersio/desktop/kde/hotkeys.py`` naming the component the desktop really used.  Refusing
    to start would trade a hotkey that might work for an application that
    certainly is not there — the trade GitHub issue #59 had to reverse once.
    """
    caplog.set_level("ERROR")
    environ = {identity.RELAUNCHED_ENV: "1"}
    outcome, spawn, screen = _ensure("app-org.kde.konsole@aecc.service", environ)
    assert outcome == identity.GAVE_UP
    assert spawn.commands == []
    assert "TERSIO IS RUNNING UNDER SOMEBODY ELSE'S NAME" in caplog.text
    assert len(screen.messages) == 1


def test_a_missing_systemd_run_says_so_and_keeps_running(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("ERROR")
    outcome, spawn, screen = _ensure(
        "app-org.kde.konsole@aecc.service", {}, systemd_run=None
    )
    assert outcome == identity.NO_SYSTEMD
    assert spawn.commands == []
    assert "TERSIO CANNOT CLAIM ITS OWN NAME" in caplog.text
    assert len(screen.messages) == 1


def test_every_way_of_losing_the_name_puts_the_same_card_on_screen() -> None:
    """Four routes to one state, and the user is told one thing about it."""
    card = identity.wrong_name_card("org.kde.konsole")
    assert "Tersio" in card
    assert "org.kde.konsole" in card
    assert "no application at all" in identity.wrong_name_card("")
