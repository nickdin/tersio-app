"""A quit while the Anthropic library is loading ends the process cleanly.

GitHub issue #604.  The interpreter's own shutdown, run while the background
thread is inside the library's compiled import, can abort the process (134 or
139).  So ``python -m tersio`` ends without that shutdown when, and only when,
the thread is still alive.

Each test runs ``python -m tersio`` for real in a fresh process, the way
``tests/test_subcommands_load_no_daemon.py`` makes one: no bus, no programs, the
identity step stood in for, and the daemon's run replaced by a stand-in that
starts the background step.  ``_import_anthropic`` is replaced too, so nothing
imports the library.  An ``atexit`` handler writes a marker, which is how a test
sees whether the interpreter shut itself down.
"""
from __future__ import annotations

import builtins
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from tersio import cleanup
from tersio.config import Config

REPO = Path(__file__).resolve().parents[1]

#: How long the stand-in import blocks if nobody ends the process.  A child that
#: waited for it writes the ``waited`` marker.
IMPORT_BLOCKS_S = 20

CHILD = """
import atexit, logging, logging.handlers, runpy, sys, threading
from pathlib import Path

markers = Path(sys.argv[1])
road, importing = sys.argv[2], sys.argv[3]
sys.argv = sys.argv[:1]

import tersio.cleanup
import tersio.daemon
import tersio.identity
from tersio.config import Config

tersio.identity.ensure_own_identity = lambda: None
atexit.register(lambda: (markers / "shutdown").touch())

entered = threading.Event()
importer = []

def stand_in_import():
    importer.append(threading.current_thread())
    entered.set()
    if importing == "blocked":
        threading.Event().wait(%(blocks)d)
        (markers / "waited").touch()

tersio.cleanup._import_anthropic = stand_in_import

async def run():
    # Holds every record back until somebody flushes the handlers.
    held = logging.handlers.MemoryHandler(
        1000, flushLevel=logging.CRITICAL + 1,
        target=logging.FileHandler(markers / "log"),
    )
    logging.getLogger("tersio").addHandler(held)
    logging.getLogger("tersio").setLevel(logging.INFO)
    tersio.cleanup.load_anthropic_ahead(Config._defaults())
    assert entered.wait(10)
    if importing == "finished":
        # Joined by the object: a thread leaves ``threading.enumerate()`` a
        # moment before it stops being alive.
        importer[0].join(10)
    # Left in the buffer: standard output is a pipe here.
    print("the last thing printed")
    logging.getLogger("tersio").info("the last log line")
    if road == "ctrl-c":
        raise KeyboardInterrupt
    if road == "exception":
        raise RuntimeError("the daemon fell over")
    if road == "exit":
        raise SystemExit(5)
    return int(road)

tersio.daemon.run = run
runpy.run_module("tersio", run_name="__main__", alter_sys=True)
""" % {"blocks": IMPORT_BLOCKS_S}


def _run(tmp_path: Path, road: str, importing: str) -> subprocess.CompletedProcess:
    env = {
        "HOME": str(tmp_path / "home"),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path={tmp_path / 'no-bus'}",
        "PATH": str(tmp_path / "no-programs"),
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    return subprocess.run(
        [sys.executable, "-c", CHILD, str(tmp_path), road, importing],
        cwd=REPO,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


ROADS = [
    pytest.param("0", 0, id="a return of 0"),
    pytest.param("3", 3, id="a return of 3"),
    pytest.param("ctrl-c", 0, id="a Ctrl+C"),
    pytest.param("exception", 1, id="an exception"),
    pytest.param("exit", 5, id="a SystemExit"),
]


def test_a_test_that_replaces_nothing_never_imports_the_library(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Break this forbids: no wall in ``conftest.py``, so that a test taking the
    daemon to ready imports the real library on a thread that outlives it
    (GitHub issue #605).

    The import statement is watched and refused here, so even a broken wall
    loads nothing.
    """
    reached: list[str] = []
    real_import = builtins.__import__

    def watch(name, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        if name.partition(".")[0] == "anthropic":
            reached.append(name)
            raise ImportError("refused by this test")
        return real_import(name, *args, **kwargs)

    started: list[threading.Thread] = []
    real_start = threading.Thread.start

    def noted_start(thread: threading.Thread) -> None:
        started.append(thread)
        real_start(thread)

    monkeypatch.setattr(builtins, "__import__", watch)
    monkeypatch.setattr(threading.Thread, "start", noted_start)

    cleanup.load_anthropic_ahead(Config._defaults())
    for thread in started:
        thread.join(5)

    assert [thread.is_alive() for thread in started] == [False]
    assert reached == []


@pytest.mark.parametrize(("road", "status"), ROADS)
def test_a_quit_during_the_import_skips_the_interpreters_shutdown(
    tmp_path: Path, road: str, status: int
) -> None:
    """Breaks this forbids: the interpreter shutting down with the thread still
    importing, a status other than the road's own, an unflushed log or output,
    a lost traceback, or an exit that waits for the import."""
    done = _run(tmp_path, road, "blocked")

    assert done.returncode == status, done.stderr
    assert not (tmp_path / "shutdown").exists(), "the interpreter shut down"
    assert not (tmp_path / "waited").exists(), "the exit waited for the import"
    assert "the last log line" in (tmp_path / "log").read_text(encoding="utf-8")
    assert "the last thing printed" in done.stdout
    if road == "exception":
        assert "Traceback" in done.stderr
        assert "RuntimeError: the daemon fell over" in done.stderr


@pytest.mark.parametrize(("road", "status"), ROADS)
def test_with_the_import_finished_the_exit_is_the_ordinary_one(
    tmp_path: Path, road: str, status: int
) -> None:
    """Break this forbids: ending the process without the interpreter's shutdown
    when there is no thread to protect."""
    done = _run(tmp_path, road, "finished")

    assert done.returncode == status, done.stderr
    assert (tmp_path / "shutdown").exists(), "the interpreter did not shut down"
    assert "the last log line" in (tmp_path / "log").read_text(encoding="utf-8")
    assert "the last thing printed" in done.stdout
