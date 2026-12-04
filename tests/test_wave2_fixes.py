"""Fixes found by the code review of wave 2: GitHub issues #230, #231, #232, #233.

Each test is named for what the finding said was missing.  Nothing here reaches the
real journal, and the install runs only in the sandbox of ``tests/installsandbox.py``.
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path

import pytest

from tests import installsandbox
from tests.installsandbox import Sandbox
from tersio.logdestination import JournalHandler


class _Sender:
    """A stand-in for the journal's socket: keeps what it is sent, or refuses."""

    def __init__(self, *, refuses: bool = False) -> None:
        self.refuses = refuses
        self.sent: list[bytes] = []

    def send(self, data: bytes, /) -> int:
        if self.refuses:
            raise ConnectionRefusedError(111, "Connection refused")
        self.sent.append(data)
        return len(data)

    def settimeout(self, seconds: float, /) -> None:
        pass

    def close(self) -> None:
        pass


def _record(text: str) -> logging.LogRecord:
    return logging.LogRecord("tersio", logging.INFO, __file__, 1, text, None, None)


# ---------------------------------------------------------------------------
# #233: a journal that restarted must not silence the log for good
# ---------------------------------------------------------------------------


def test_a_send_the_restarted_journal_refuses_reconnects_once_and_resends() -> None:
    stale, fresh = _Sender(refuses=True), _Sender()
    connected: list[str] = []

    def connect(path: str) -> _Sender:
        connected.append(path)
        return fresh

    handler = JournalHandler("/run/test/journal", sender=stale, connect=connect)
    handler.emit(_record("after the journal restarted"))

    assert connected == ["/run/test/journal"]
    assert len(fresh.sent) == 1
    assert b"after the journal restarted" in fresh.sent[0]

    handler.emit(_record("and the next one"))
    assert connected == ["/run/test/journal"]  # one reconnect, not one per line
    assert len(fresh.sent) == 2


def test_a_second_failure_goes_to_handle_error_and_never_loops() -> None:
    connections = 0
    handled: list[logging.LogRecord] = []

    def connect(path: str) -> _Sender:
        nonlocal connections
        connections += 1
        return _Sender(refuses=True)

    handler = JournalHandler("/run/test/journal", sender=_Sender(refuses=True), connect=connect)
    handler.handleError = handled.append  # type: ignore[method-assign]
    record = _record("nobody can take this")
    handler.emit(record)

    assert connections == 1
    assert handled == [record]


def test_a_journal_that_cannot_be_reconnected_to_goes_to_handle_error() -> None:
    handled: list[logging.LogRecord] = []

    def connect(path: str) -> _Sender:
        raise FileNotFoundError(2, "No such file or directory", path)

    handler = JournalHandler("/run/test/journal", sender=_Sender(refuses=True), connect=connect)
    handler.handleError = handled.append  # type: ignore[method-assign]
    record = _record("the socket file is gone")
    handler.emit(record)

    assert handled == [record]


# ---------------------------------------------------------------------------
# #231: the README sections that became pointers really gave their text up
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent

#: One phrase from the README's text at ``2932070``, which now lives on the page and
#: must not still be in the README.  ``docs/desktops.md`` has none: it is new
#: writing, not text that moved, so there is nothing to look for in the README.
MOVED_PHRASES = {
    "record.md": "`--list` numbers every dictation and prints its text",
    "whisper-models.md": "The language written into the log always comes from the model that actually detected it",
    "benches.md": "the point is to see which words each model got wrong",
    "secret-store.md": "A keyring that is locked or absent is fixed on the desktop",
    "tests.md": "A green run prints",
    "requirements.md": "Check with `arecord -L`: a list with no `default` and no `pipewire` entry means it is missing.",
    "settings.md": "Only a model that can detect a language may go",
}


def _flat(path: Path) -> str:
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("page", sorted(MOVED_PHRASES))
def test_the_text_that_moved_to_a_page_is_on_the_page_and_no_longer_in_the_readme(page: str) -> None:
    phrase = MOVED_PHRASES[page]

    assert phrase in _flat(ROOT / "docs" / page)
    assert phrase not in _flat(ROOT / "README.md")


# ---------------------------------------------------------------------------
# #230, #232 and the install script's small fixes: the start log
# ---------------------------------------------------------------------------

START_LOG = Path(".local") / "state" / "tersio-install-start.log"


@pytest.fixture(scope="module")
def tools(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return installsandbox.system_tools(tmp_path_factory.mktemp("system-bin"))


@pytest.fixture
def sandbox(tmp_path: Path, tools: Path) -> Sandbox:
    return Sandbox(tmp_path, tools)


def _wait_for(log: Path, text: str, seconds: float = 15.0) -> str:
    """The log's contents once *text* is in it, or whatever it held at the deadline."""
    deadline = time.monotonic() + seconds
    while True:
        held = log.read_bytes().decode("utf-8", "replace") if log.exists() else ""
        if text in held or time.monotonic() >= deadline:
            return held
        time.sleep(0.1)


def test_a_line_the_running_tersio_writes_after_the_watch_is_in_the_file(sandbox: Sandbox) -> None:
    """Finding #232: the earlier test only proved that the file exists."""
    result = sandbox.run(FAKE_DAEMON_LATER_LINE_AFTER="1.5", TERSIO_INSTALL_START_WATCH="0.3")

    assert "Tersio: started" in result.stdout, result.output
    held = _wait_for(sandbox.home / START_LOG, "fake daemon: later line")
    assert "fake daemon: later line" in held
    assert "fake daemon: first line" in held


def test_an_install_that_finds_tersio_running_leaves_the_running_ones_log_alone(
    sandbox: Sandbox,
) -> None:
    """Finding #230: a second install whose running check goes unanswered started a
    second Tersio, which refused with status 3, after emptying the first one's log."""
    first = sandbox.run(FAKE_DAEMON_LATER_LINE_AFTER="3", TERSIO_INSTALL_START_WATCH="0.3")
    assert "Tersio: started" in first.stdout, first.output

    second = sandbox.run(FAKE_RUNNING="2", FAKE_DAEMON_EXIT="3", TERSIO_INSTALL_START_WATCH="0.3")
    assert "Tersio: found running." in second.stdout, second.output

    held = _wait_for(sandbox.home / START_LOG, "fake daemon: later line")
    assert "\0" not in held
    assert "fake daemon: first line" in held
    assert "fake daemon: later line" in held


def test_the_warning_for_an_unwritable_start_log_names_the_path_that_failed(
    sandbox: Sandbox, tmp_path: Path
) -> None:
    blocked = tmp_path / "a-file-not-a-folder"
    blocked.write_text("")

    result = sandbox.run(FAKE_DAEMON_EXIT="1", XDG_STATE_HOME=str(blocked))

    assert f"could not write {blocked}/tersio-install-start.log" in result.stderr


def test_remove_names_the_start_log_it_leaves_where_the_state_folder_really_is(
    sandbox: Sandbox, tmp_path: Path
) -> None:
    state = tmp_path / "elsewhere"
    sandbox.run(FAKE_DAEMON_EXIT="1", XDG_STATE_HOME=str(state))
    log = state / "tersio-install-start.log"
    assert log.is_file()

    result = sandbox.run("--remove", XDG_STATE_HOME=str(state))

    assert f"Left in place: the log of the Tersio this script started, {log}" in result.stdout
    assert log.is_file()
