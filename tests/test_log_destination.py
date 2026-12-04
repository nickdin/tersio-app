"""Where Tersio's log goes: terminal, journal, or never twice (GitHub issue #114).

Started from the app launcher, both of Tersio's processes have standard error on
``/dev/null``, and the program logs only to standard error, so such a start kept
no record at all.  ``tersio/logdestination.py`` decides, from facts about
standard error alone, whether the log goes to standard error or to the user
journal.  The decision is a pure function of those facts, so these tests drive it
as a table; **nothing here reaches the real journal** — the one test that sends
bytes sends them to a stand-in that only records them.
"""

from __future__ import annotations

import io
import logging
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from tersio import __main__ as entry_point
from tersio import identity, logdestination
from tests import installsandbox
from tests.installsandbox import Sandbox
from tersio.logdestination import Destination, StderrFacts, choose


def facts(**overrides: object) -> StderrFacts:
    base = {"is_terminal": False, "is_nowhere": False, "device_inode": "64:9001"}
    base.update(overrides)
    return StderrFacts(**base)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# The decision, as a table
# ---------------------------------------------------------------------------


def test_standard_error_on_dev_null_with_no_journal_stream_goes_to_the_journal() -> None:
    nowhere = facts(is_nowhere=True, device_inode="1:3")

    assert choose(nowhere, journal_stream=None) is Destination.JOURNAL


def test_standard_error_a_terminal_stays_standard_error() -> None:
    assert choose(facts(is_terminal=True), journal_stream=None) is Destination.STDERR


def test_standard_error_that_already_is_the_journal_is_left_alone() -> None:
    """The login start: systemd made standard error the journal, so logging to it once is enough."""
    assert choose(facts(device_inode="64:9001"), journal_stream="64:9001") is Destination.STDERR


def test_a_journal_stream_for_some_other_file_does_not_count_as_the_journal() -> None:
    """``JOURNAL_STREAM`` is inherited; a child whose standard error was since redirected must not trust it."""
    nowhere = facts(is_nowhere=True, device_inode="1:3")

    assert choose(nowhere, journal_stream="64:9001") is Destination.JOURNAL


def test_a_closed_standard_error_goes_to_the_journal() -> None:
    assert choose(facts(device_inode=None), journal_stream=None) is Destination.JOURNAL


def test_standard_error_in_a_file_the_user_redirected_into_stays_standard_error() -> None:
    """How the #99 hand-drive kept its log: a redirect is a choice, not "nowhere"."""
    assert choose(facts(device_inode="8:77"), journal_stream=None) is Destination.STDERR


# ---------------------------------------------------------------------------
# The facts, read off real descriptors
# ---------------------------------------------------------------------------


def test_the_facts_of_dev_null_say_nowhere() -> None:
    fd = os.open(os.devnull, os.O_WRONLY)
    try:
        read = logdestination.read_stderr_facts(fd)
    finally:
        os.close(fd)

    assert read.is_nowhere
    assert not read.is_terminal


def test_the_facts_of_a_terminal_say_terminal() -> None:
    master, slave = os.openpty()
    try:
        read = logdestination.read_stderr_facts(slave)
    finally:
        os.close(master)
        os.close(slave)

    assert read.is_terminal
    assert not read.is_nowhere


def test_the_facts_of_a_file_are_neither_and_carry_its_device_and_inode(tmp_path: Path) -> None:
    target = tmp_path / "log"
    with target.open("w") as handle:
        read = logdestination.read_stderr_facts(handle.fileno())
        status = os.fstat(handle.fileno())

    assert not read.is_nowhere
    assert not read.is_terminal
    assert read.device_inode == f"{status.st_dev}:{status.st_ino}"


def test_the_facts_of_a_descriptor_that_is_not_open_say_closed_and_nowhere() -> None:
    master, slave = os.openpty()
    os.close(master)
    os.close(slave)

    read = logdestination.read_stderr_facts(slave)

    assert read.device_inode is None
    assert read.is_nowhere


# ---------------------------------------------------------------------------
# Setting the log up
# ---------------------------------------------------------------------------


class _Journal(logging.Handler):
    """Stands in for the journal: keeps what it was handed."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


def _fresh_logger() -> logging.Logger:
    """A logger of its own, so no test touches the root's handlers or the pytest capture on it."""
    logger = logging.Logger("tersio-test")
    return logger


def test_a_start_with_standard_error_nowhere_logs_to_the_journal_and_only_there() -> None:
    logger = _fresh_logger()
    journal = _Journal()

    chosen = logdestination.configure_logging(
        logger,
        read_facts=lambda: facts(is_nowhere=True, device_inode="1:3"),
        environ={},
        open_journal=lambda: journal,
    )
    logger.info("hello from a launcher start")

    assert chosen is Destination.JOURNAL
    assert logger.handlers == [journal]
    assert [line for line in journal.lines if "hello from a launcher start" in line]


def test_a_terminal_start_logs_to_standard_error_and_never_asks_for_the_journal() -> None:
    logger = _fresh_logger()

    def not_called() -> logging.Handler:
        raise AssertionError("the journal must not be opened for a terminal start")

    chosen = logdestination.configure_logging(
        logger,
        read_facts=lambda: facts(is_terminal=True),
        environ={},
        open_journal=not_called,
    )

    assert chosen is Destination.STDERR
    assert len(logger.handlers) == 1
    assert isinstance(logger.handlers[0], logging.StreamHandler)


def test_a_login_start_whose_standard_error_is_the_journal_logs_once() -> None:
    logger = _fresh_logger()

    def not_called() -> logging.Handler:
        raise AssertionError("a second route into the journal would print every line twice")

    chosen = logdestination.configure_logging(
        logger,
        read_facts=lambda: facts(device_inode="64:9001"),
        environ={"JOURNAL_STREAM": "64:9001"},
        open_journal=not_called,
    )

    assert chosen is Destination.STDERR
    assert len(logger.handlers) == 1


def test_a_journal_that_cannot_be_reached_says_so_and_the_start_carries_on() -> None:
    logger = _fresh_logger()
    stream = io.StringIO()

    def unreachable() -> logging.Handler:
        raise OSError(2, "No such file or directory", "/run/systemd/journal/socket")

    chosen = logdestination.configure_logging(
        logger,
        read_facts=lambda: facts(is_nowhere=True, device_inode="1:3"),
        environ={},
        open_journal=unreachable,
        stream=stream,
    )
    logger.info("a line after the failure")

    assert chosen is Destination.STDERR
    said = stream.getvalue()
    assert "journal" in said
    assert "No such file or directory" in said
    assert "a line after the failure" in said


def test_a_logger_somebody_already_configured_is_left_alone() -> None:
    """The same rule ``logging.basicConfig`` had: a second call adds nothing."""
    logger = _fresh_logger()
    existing = _Journal()
    logger.addHandler(existing)

    logdestination.configure_logging(
        logger,
        read_facts=lambda: facts(is_nowhere=True),
        environ={},
        open_journal=lambda: _Journal(),
    )

    assert logger.handlers == [existing]


# ---------------------------------------------------------------------------
# What goes over the wire to the journal
# ---------------------------------------------------------------------------


class _Sender:
    """Stands where the datagram socket would: keeps what it was sent.

    The suite's own rule (``tests/test_bench_cleanup.py``) is that no test file
    imports ``socket``, so the wire format is read off what the handler *sends*
    rather than off a socket this file binds.
    """

    def __init__(self) -> None:
        self.sent: list[bytes] = []

    def send(self, data: bytes) -> int:
        self.sent.append(data)
        return len(data)

    def settimeout(self, seconds: float) -> None:
        pass

    def close(self) -> None:
        pass


def _send_through_a_handler(level: int, text: str, line_format: str) -> bytes:
    sender = _Sender()
    handler = logdestination.JournalHandler(sender=sender)
    handler.setFormatter(logging.Formatter(line_format))
    record = logging.LogRecord("tersio.daemon", level, __file__, 1, text, None, None)
    handler.handle(record)
    handler.close()
    assert len(sender.sent) == 1
    return sender.sent[0]


def test_a_record_is_sent_with_its_priority_and_the_tersio_identifier() -> None:
    datagram = _send_through_a_handler(logging.WARNING, "ready.", "%(name)s: %(message)s")

    assert b"MESSAGE=tersio.daemon: ready.\n" in datagram
    assert b"PRIORITY=4\n" in datagram
    assert b"SYSLOG_IDENTIFIER=tersio\n" in datagram


def test_a_message_with_a_newline_is_sent_in_the_journals_length_prefixed_form() -> None:
    """A traceback is many lines; the plain ``KEY=value`` form would split it at the first one."""
    body = "first line\nsecond line"

    datagram = _send_through_a_handler(logging.ERROR, body, "%(message)s")

    assert b"MESSAGE\n" + struct.pack("<Q", len(body)) + body.encode() + b"\n" in datagram


def test_a_missing_journal_socket_raises_at_construction_so_the_start_can_say_so(
    tmp_path: Path,
) -> None:
    with pytest.raises(OSError):
        logdestination.JournalHandler(str(tmp_path / "no-such-socket"))


# ---------------------------------------------------------------------------
# The entry point uses it
# ---------------------------------------------------------------------------


def test_main_sets_the_log_up_through_the_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    """``main`` must not go back to a bare ``basicConfig``: that is the bug."""
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(root, "level", logging.WARNING)
    journal = _Journal()
    monkeypatch.setattr(
        logdestination, "read_stderr_facts", lambda fd=2: facts(is_nowhere=True, device_inode="1:3")
    )
    monkeypatch.setattr(logdestination, "open_journal", lambda: journal)
    monkeypatch.delenv("JOURNAL_STREAM", raising=False)

    status = entry_point.main(["--no-such-argument"])

    assert status != 0
    assert root.handlers == [journal]
    assert any("unknown argument" in line for line in journal.lines)


# ---------------------------------------------------------------------------
# Precedence, and the two processes of a start
# ---------------------------------------------------------------------------


def test_systemd_saying_the_stream_is_the_journal_wins_over_looking_like_nowhere() -> None:
    """The documented order, pinned with a constructed case: the stream's own word comes first."""
    both = facts(is_nowhere=True, device_inode="64:9001")

    assert choose(both, journal_stream="64:9001") is Destination.STDERR


def test_a_terminal_wins_over_looking_like_nowhere() -> None:
    both = facts(is_terminal=True, is_nowhere=True)

    assert choose(both, journal_stream=None) is Destination.STDERR


_SCRIPT = """
import logging, sys
from tersio import logdestination as ld
standin = logging.FileHandler(sys.argv[1])
chosen = ld.configure_logging(open_journal=lambda: standin)
logging.getLogger("tersio.drive").info("line from a real child process")
print(chosen.value)
"""


def _child(tmp_path: Path, stderr: int) -> tuple[str, str]:
    """Run the log setup in a real process; return where it said it logged and what the journal stand-in got.

    The journal is a file this test owns, handed in through the seam, so nothing
    reaches the real one.  The child is given no ``JOURNAL_STREAM``, so only the
    descriptor decides.
    """
    standin = tmp_path / "journal-standin.log"
    env = {k: v for k, v in os.environ.items() if k != "JOURNAL_STREAM"}
    repo = Path(__file__).resolve().parent.parent
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", _SCRIPT, str(standin)],
        cwd=repo,
        env=env,
        stdout=subprocess.PIPE,
        stderr=stderr,
        check=True,
    )
    got = standin.read_text() if standin.exists() else ""
    return done.stdout.decode().strip(), got


def test_a_real_process_with_standard_error_on_dev_null_logs_to_the_journal(
    tmp_path: Path,
) -> None:
    """The descriptor is a real ``/dev/null``, which is what a launcher start has."""
    chosen, journal = _child(tmp_path, subprocess.DEVNULL)

    assert chosen == "journal"
    assert "line from a real child process" in journal


def test_a_real_process_with_standard_error_in_a_pipe_never_asks_for_the_journal(
    tmp_path: Path,
) -> None:
    chosen, journal = _child(tmp_path, subprocess.PIPE)

    assert chosen == "stderr"
    assert "line from a real child process" not in journal


def test_the_scoped_child_is_started_with_the_standard_streams_it_inherited(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The real ``_spawn`` gives the child this process's own three streams (both processes of a start).

    Break it guards: ``_spawn`` giving the child a different standard stream than
    its own — a ``stdout=``, ``stderr=`` or ``stdin=`` argument, or a
    ``preexec_fn`` that redirects one.  Either way the child asks about another
    descriptor than the parent's, and its log goes nowhere.  The child is a plain
    Python process; no scope is started.  Under pytest standard input is already
    ``/dev/null``, which a ``stdin=DEVNULL`` would reproduce, so this process's
    standard input is pointed at a file of its own for the call and put back.
    """
    code = (
        "import os, sys\n"
        "print('to-stdout', flush=True)\n"
        "print('to-stderr', file=sys.stderr, flush=True)\n"
        "st = os.fstat(0)\n"
        "print(f'stdin {st.st_dev} {st.st_ino}', flush=True)\n"
    )
    read_fd, write_fd = os.pipe()
    stdin_file = os.open(tmp_path / "stdin", os.O_CREAT | os.O_RDONLY, 0o600)
    saved_stdin = os.dup(0)
    try:
        os.dup2(stdin_file, 0)
        own_stdin = os.fstat(0)
        child = identity._spawn([sys.executable, "-c", code], os.environ, write_fd)
        assert child.wait() == 0
    finally:
        os.dup2(saved_stdin, 0)
        for fd in (saved_stdin, stdin_file, read_fd, write_fd):
            os.close(fd)

    seen = capfd.readouterr()
    assert "to-stdout" in seen.out
    assert "to-stderr" in seen.err
    assert f"stdin {own_stdin.st_dev} {own_stdin.st_ino}" in seen.out


# ---------------------------------------------------------------------------
# The Tersio ``./install.sh`` starts (finding #219)
# ---------------------------------------------------------------------------
#
# That start used to write its output to a ``mktemp`` file the script deleted
# three seconds later, so every later line of its log — a hotkey consent that
# timed out, say — went into a file with no name.  It now writes to a named file
# that stays.  What these cannot show is a real Tersio: the fake daemon in
# ``tests/installsandbox.py`` exits or sleeps; the lines a real one logs after
# the watch are the hand-drive.

# Beside the record folder, not in it: the install must not create ``tersio/``
# itself, because ``--remove`` promises to leave that folder alone and
# ``tests/test_install.py`` builds it after an install.
INSTALL_START_LOG = Path(".local") / "state" / "tersio-install-start.log"


@pytest.fixture(scope="module")
def tools(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return installsandbox.system_tools(tmp_path_factory.mktemp("system-bin"))


@pytest.fixture
def sandbox(tmp_path: Path, tools: Path) -> Sandbox:
    return Sandbox(tmp_path, tools)


def test_the_tersio_install_starts_leaves_its_log_in_a_named_file_and_says_where(
    sandbox: Sandbox,
) -> None:
    result = sandbox.run(FAKE_DAEMON_EXIT="1", TERSIO_INSTALL_START_WATCH="3")

    kept = sandbox.home / INSTALL_START_LOG
    assert kept.is_file()
    assert "the daemon said something before it stopped" in kept.read_text()
    assert str(kept) in result.output


def test_a_start_that_stopped_at_once_still_prints_what_it_said(sandbox: Sandbox) -> None:
    result = sandbox.run(FAKE_DAEMON_EXIT="1", TERSIO_INSTALL_START_WATCH="3")

    assert "stopped straight after it started (status 1)" in result.stderr
    assert "the daemon said something before it stopped" in result.stderr


def test_a_start_that_keeps_running_leaves_the_file_for_its_later_lines(sandbox: Sandbox) -> None:
    """The old script deleted the file here, with Tersio still holding it open."""
    result = sandbox.run()

    assert "Tersio: started" in result.stdout
    assert (sandbox.home / INSTALL_START_LOG).is_file()


def test_the_next_install_overwrites_the_file_instead_of_growing_it(sandbox: Sandbox) -> None:
    kept = sandbox.home / INSTALL_START_LOG
    kept.parent.mkdir(parents=True)
    kept.write_text("an earlier install's line\n")

    sandbox.run(FAKE_DAEMON_EXIT="1", TERSIO_INSTALL_START_WATCH="3")

    assert "an earlier install's line" not in kept.read_text()


def test_the_state_folder_follows_xdg_state_home(sandbox: Sandbox, tmp_path: Path) -> None:
    state = tmp_path / "elsewhere"

    sandbox.run(
        FAKE_DAEMON_EXIT="1", TERSIO_INSTALL_START_WATCH="3", XDG_STATE_HOME=str(state)
    )

    assert (state / "tersio-install-start.log").is_file()
    assert not (sandbox.home / INSTALL_START_LOG).exists()
