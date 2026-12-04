"""Where Tersio's log goes: standard error, or the user journal (GitHub issue #114).

Tersio logs to standard error and nowhere else.  That is right for a terminal and
for a login start — systemd's autostart makes standard error the journal — and
wrong for a start from the app launcher, where both of Tersio's processes have
standard error on ``/dev/null`` (measured on Omarchy, 2026-09-18): such a start
kept no record at all, including the refused paste or the missing hotkey a
diagnosis would need.

The decision, from facts about standard error alone (:func:`choose`):

* a terminal → standard error;
* ``JOURNAL_STREAM`` names this very descriptor → standard error.  systemd sets
  that variable to ``device:inode`` of the journal stream it handed the process,
  and writing to the journal a second time as well would print every line twice;
* ``/dev/null``, or a descriptor that is not open at all → the journal;
* anything else — a file or a pipe somebody redirected into on purpose, as a
  hand-drive does — → standard error.  That is a choice, not "nowhere".

``JOURNAL_STREAM`` is inherited by children, so it is compared with the
descriptor rather than trusted for being set: a child whose standard error was
sent to ``/dev/null`` after the variable was set still has nowhere to log.

**Both processes of a two-process start decide for themselves.**  The scoped
child (:mod:`tersio.identity`) inherits the parent's standard streams and runs
this same entry point, so each one asks about its own standard error and each
logs.  Nothing here starts a process, a systemd unit or a scope — and so
nothing here can introduce a name beginning with ``app-``, which is where the
desktop reads Tersio's identity from (``CLAUDE.md`` § Traps).

The journal is reached over its native datagram socket, which is plain standard
library: the ``systemd`` Python package is not Tersio's to require and a
``systemd-cat`` child would be one more process to account for.  If the socket
cannot be opened the log stays on standard error and says why on it — where
that goes is as good as it can be — and Tersio starts anyway: the log is for
diagnosis, never a reason to refuse.

Read a launcher start's log with ``journalctl --user -t tersio -b``.
"""
from __future__ import annotations

import enum
import logging
import os
import socket
import stat
import struct
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol, TextIO

#: Where journald listens for a program's own log lines.
JOURNAL_SOCKET = "/run/systemd/journal/socket"

#: The name each journal entry carries; what ``journalctl -t`` selects on.
SYSLOG_IDENTIFIER = "tersio"

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
LOG_DATE_FORMAT = "%H:%M:%S"

#: The journal refuses a datagram much past 200 KB; a log line is a few hundred
#: bytes, so only a runaway traceback gets near.  Cut it rather than lose it.
MAX_MESSAGE_BYTES = 64 * 1024

#: ``logging``'s levels as syslog priorities, which is what the journal sorts on.
_PRIORITY = {
    logging.CRITICAL: 2,
    logging.ERROR: 3,
    logging.WARNING: 4,
    logging.INFO: 6,
    logging.DEBUG: 7,
}


class Destination(enum.Enum):
    STDERR = "stderr"
    JOURNAL = "journal"


@dataclass(frozen=True)
class StderrFacts:
    """What the decision needs to know about standard error, and nothing else."""

    is_terminal: bool
    #: ``/dev/null``, or not open at all.
    is_nowhere: bool
    #: ``device:inode`` in the form ``JOURNAL_STREAM`` uses; ``None`` when the
    #: descriptor is not open.
    device_inode: str | None


def read_stderr_facts(fd: int = 2) -> StderrFacts:
    """The facts about descriptor *fd*, read from the operating system."""
    try:
        status = os.fstat(fd)
    except OSError:
        return StderrFacts(is_terminal=False, is_nowhere=True, device_inode=None)
    nowhere = stat.S_ISCHR(status.st_mode) and _is_dev_null(status)
    return StderrFacts(
        is_terminal=os.isatty(fd),
        is_nowhere=nowhere,
        device_inode=f"{status.st_dev}:{status.st_ino}",
    )


def _is_dev_null(status: os.stat_result) -> bool:
    try:
        return status.st_rdev == os.stat(os.devnull).st_rdev
    except OSError:
        return False


def choose(facts: StderrFacts, journal_stream: str | None) -> Destination:
    """Where the log goes, given the facts about standard error."""
    if facts.is_terminal:
        return Destination.STDERR
    if journal_stream is not None and facts.device_inode == journal_stream:
        return Destination.STDERR
    if facts.is_nowhere or facts.device_inode is None:
        return Destination.JOURNAL
    return Destination.STDERR


class JournalHandler(logging.Handler):
    """Sends each record to the journal's native datagram socket.

    Raises :class:`OSError` from the constructor when the socket is not there,
    so the caller finds out at start-up and not by every line vanishing.
    """

    def __init__(
        self,
        path: str = JOURNAL_SOCKET,
        *,
        sender: _Sender | None = None,
        connect: Callable[[str], _Sender] | None = None,
    ) -> None:
        """*sender* stands in for the connected socket and *connect* for the way a
        new one is made; only tests pass either."""
        super().__init__()
        self._path = path
        self._connect = connect or _connect
        if sender is None:
            sender = self._connect(path)
        self._socket = sender
        # A full journal buffer must not stall the event loop that logs.
        self._socket.settimeout(0.2)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = self.format(record).encode("utf-8", "replace")[:MAX_MESSAGE_BYTES]
            priority = _PRIORITY.get(record.levelno, 6 if record.levelno < logging.WARNING else 4)
            datagram = (
                _field(b"MESSAGE", message)
                + _field(b"PRIORITY", str(priority).encode())
                + _field(b"SYSLOG_IDENTIFIER", SYSLOG_IDENTIFIER.encode())
            )
            try:
                self._socket.send(datagram)
            except OSError:
                # The journal service restarted and recreated its socket file, so
                # the old connection refuses everything.  Reconnect once and resend
                # this record; a second failure is handled below, never retried.
                self._reconnect()
                self._socket.send(datagram)
        except Exception:  # noqa: BLE001 - logging's own rule: a log call never raises
            self.handleError(record)

    def _reconnect(self) -> None:
        fresh = self._connect(self._path)
        fresh.settimeout(0.2)
        try:
            self._socket.close()
        except OSError:
            pass
        self._socket = fresh

    def close(self) -> None:
        try:
            self._socket.close()
        finally:
            super().close()


class _Sender(Protocol):
    """The part of a connected datagram socket the handler uses."""

    def send(self, data: bytes, /) -> int: ...

    def settimeout(self, seconds: float, /) -> None: ...

    def close(self) -> None: ...


def _connect(path: str) -> socket.socket:
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        connection.connect(path)
    except OSError:
        connection.close()
        raise
    return connection


def _field(name: bytes, value: bytes) -> bytes:
    """One field of the native protocol.

    ``NAME=value\\n`` when the value has no newline, otherwise ``NAME\\n``, the
    length as a 64-bit little-endian number, the value, ``\\n``: the plain form
    would end a traceback at its first line.
    """
    if b"\n" not in value:
        return name + b"=" + value + b"\n"
    return name + b"\n" + struct.pack("<Q", len(value)) + value + b"\n"


def open_journal() -> logging.Handler:
    """The journal handler for the real journal.  The seam tests replace."""
    return JournalHandler()


def configure_logging(
    logger: logging.Logger | None = None,
    *,
    read_facts: Callable[[], StderrFacts] | None = None,
    environ: Mapping[str, str] | None = None,
    open_journal: Callable[[], logging.Handler] | None = None,
    stream: TextIO | None = None,
) -> Destination:
    """Point *logger* (the root logger by default) at the right place; say where.

    A logger that already has a handler is left alone, which is the rule
    ``logging.basicConfig`` had here before this module: a second call adds
    nothing, and a test run under pytest keeps pytest's capture.

    The journal is tried only when :func:`choose` says so.  When it cannot be
    opened the log goes to standard error after all, and the first line there
    says why.  It returns where the log went.
    """
    logger = logging.getLogger() if logger is None else logger
    environ = os.environ if environ is None else environ
    read_facts = _default_read_facts if read_facts is None else read_facts
    open_journal = _default_open_journal if open_journal is None else open_journal
    if logger.handlers:
        return Destination.STDERR

    formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
    logger.setLevel(logging.INFO)
    wanted = choose(read_facts(), environ.get("JOURNAL_STREAM"))
    failure: OSError | None = None
    if wanted is Destination.JOURNAL:
        try:
            handler = open_journal()
        except OSError as exc:
            failure = exc
        else:
            handler.setFormatter(formatter)
            logger.addHandler(handler)
            return Destination.JOURNAL

    handler = logging.StreamHandler(sys.stderr if stream is None else stream)
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    if failure is not None:
        logger.warning(
            "standard error goes nowhere and the journal could not be reached either (%s); "
            "this start has no log",
            failure,
        )
    return Destination.STDERR


# Both defaults look the real thing up on the module at call time, so a test that
# replaces ``read_stderr_facts`` or ``open_journal`` there reaches the call
# ``main`` makes; a default bound in the signature would keep the original.
def _default_read_facts() -> StderrFacts:
    return read_stderr_facts()


def _default_open_journal() -> logging.Handler:
    return open_journal()
