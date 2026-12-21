"""Ticket #691: the GTK thread is stopped before the interpreter finalizes.

A quit from the tray once ended in a segmentation fault: the one GTK thread was
still running its main loop, with Python handlers connected to GTK signals,
while the interpreter finalized.  So ``python -m tersio`` now stops that thread,
bounded, after the daemon's run is over, and only then ends the ordinary way.  A
thread that does not end in time does not hold the quit up: one log line, then
the exit road #604 built (flush, then ``os._exit``), with the status the program
would otherwise have given.

Every test runs ``python -m tersio`` for real in a fresh process, as
``tests/test_exit_during_the_anthropic_import.py`` does: the daemon's run and
the identity step are stood in for, nothing else.  The tests with a real GTK run
under ``xvfb-run`` (a display of its own that shows on nobody's screen) with the
system's Python, as ``tests/test_history_play_failure_width.py`` does, and are
skipped where the machine lacks what that needs.  An ``atexit`` handler is what
sees whether the GTK thread was alive when finalization began, and writes a
marker that the interpreter shut down at all.
"""
from __future__ import annotations

import json
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

from tests.test_history_play_failure_width import SYSTEM_PYTHON, _what_is_missing

ROOT = Path(__file__).resolve().parent.parent

#: The bound the hung-thread child gives the stop, standing in for the real one.
BOUND_S = 1.0
#: How far past the bound the exit may land: a thread join, a log flush, a process end.
MARGIN_S = 2.5

#: The part of every child that is the same: the identity step and the daemon's
#: run stood in for, an ``atexit`` handler that writes down which thread names
#: were alive when finalization began, and the logging held back until somebody
#: flushes it.  ``run`` is defined by the part that follows.
_COMMON = r'''
import atexit, json, logging, logging.handlers, os, runpy, signal, sys, threading, time
from pathlib import Path

signal.alarm(50)  # ends this process, and xvfb-run with it, if anything hangs
root, purelib, markers, mode = sys.argv[1:5]
sys.path[:0] = [root, purelib]
sys.argv = sys.argv[:1]
markers = Path(markers)

import tersio.daemon
import tersio.identity

tersio.identity.ensure_own_identity = lambda: None


def at_finalization():
    alive = [t.name for t in threading.enumerate() if t.is_alive()]
    loaded = "tersio.desktop.layershell" in sys.modules
    (markers / "finalizing").write_text(json.dumps([alive, loaded]))


atexit.register(at_finalization)

real_exit = os._exit


def noted_exit(status):
    (markers / "left_at").write_text(repr(time.monotonic()))
    real_exit(status)


os._exit = noted_exit


def hold_the_log():
    held = logging.handlers.MemoryHandler(
        1000, flushLevel=logging.CRITICAL + 1,
        target=logging.FileHandler(markers / "log"),
    )
    logging.getLogger("tersio").addHandler(held)
    logging.getLogger("tersio").setLevel(logging.INFO)
'''

_RUN_IT = r'''
tersio.daemon.run = run
runpy.run_module("tersio", run_name="__main__", alter_sys=True)
'''

#: A real GTK thread, with a widget built on it that has a Python handler on a
#: signal, and a daemon run that ends the ordinary way.
_GTK_CHILD = _COMMON + r'''
async def run():
    hold_the_log()
    from tersio.desktop import layershell
    from gi.repository import GLib, Gtk

    started_with = layershell._thread
    real_quit = layershell._GtkThread._quit_the_loop

    def noted_quit(loop):
        (markers / "quit_on").write_text(threading.current_thread().name)
        return real_quit(loop)

    layershell._GtkThread._quit_the_loop = staticmethod(noted_quit)
    gtk = layershell.gtk_thread()
    made = []

    def build():
        button = Gtk.Button(label="a button with a handler")
        button.connect("clicked", lambda *_: made.append("clicked"))
        return button

    gtk.build(build)
    (markers / "was_none_before").write_text(json.dumps(started_with is None))
    if mode == "hung":
        # A callback that never returns takes the loop with it: the loop can no
        # longer hear that it is told to quit.  Stands in for a thread that
        # does not end.
        layershell.STOP_TIMEOUT_S = %(bound)s
        inside = threading.Event()

        def never_returns():
            inside.set()
            threading.Event().wait()
            return GLib.SOURCE_REMOVE

        GLib.idle_add(never_returns)
        assert inside.wait(10)
    logging.getLogger("tersio").info("the last log line")
    (markers / "returned_at").write_text(repr(time.monotonic()))
    return 0
''' % {"bound": BOUND_S} + _RUN_IT

#: The same, and nothing ever starts GTK.
_NO_GTK_CHILD = _COMMON + r'''
async def run():
    hold_the_log()
    logging.getLogger("tersio").info("the last log line")
    return 0
''' + _RUN_IT


def _run_in_the_venv(child: str, tmp_path: Path, mode: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", child, str(ROOT), sysconfig.get_path("purelib"),
         str(tmp_path), mode],
        cwd=ROOT,
        env={
            "HOME": str(tmp_path / "home"),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={tmp_path / 'no-bus'}",
            "PATH": str(tmp_path / "no-programs"),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True, encoding="utf-8", timeout=60, check=False,
    )


def _run_under_a_real_gtk(tmp_path: Path, mode: str) -> subprocess.CompletedProcess:
    missing = _what_is_missing()
    if missing is not None:
        pytest.skip(missing)
    return subprocess.run(
        ["xvfb-run", "-a", SYSTEM_PYTHON, "-I", "-c", _GTK_CHILD,
         str(ROOT), sysconfig.get_path("purelib"), str(tmp_path), mode],
        # Written from nothing: no WAYLAND_DISPLAY, no session bus, no theme.
        env={
            "PATH": "/usr/bin:/bin", "HOME": str(tmp_path / "home"), "LANG": "C.UTF-8",
            "GDK_BACKEND": "x11", "GSK_RENDERER": "cairo", "GTK_A11Y": "none",
            "GSETTINGS_BACKEND": "memory", "PYTHONDONTWRITEBYTECODE": "1",
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={tmp_path / 'no-bus'}",
        },
        capture_output=True, encoding="utf-8", timeout=90, check=False,
    )


def _at_finalization(tmp_path: Path) -> list[str]:
    """The names of the threads alive when finalization began."""
    return json.loads((tmp_path / "finalizing").read_text(encoding="utf-8"))[0]


def _drawing_module_was_loaded(tmp_path: Path) -> bool:
    return json.loads((tmp_path / "finalizing").read_text(encoding="utf-8"))[1]


def test_a_quit_stops_the_gtk_thread_before_the_interpreter_finalizes(
    tmp_path: Path,
) -> None:
    """Break this forbids: no stop at the end of the shutdown, so that the GTK
    thread is still running its main loop, with a Python handler connected to a
    signal, when the interpreter finalizes (the crash of #691).

    Also red when the stop is a thread join with nothing to make the loop end,
    and when the status is not the one the daemon's run returned.
    """
    done = _run_under_a_real_gtk(tmp_path, "ordinary")

    assert done.returncode == 0, done.stderr[-3000:]
    assert (tmp_path / "finalizing").exists(), "the interpreter did not finalize"
    assert "tersio-gtk" not in _at_finalization(tmp_path)
    assert "the last log line" in (tmp_path / "log").read_text(encoding="utf-8")


def test_the_main_loop_is_quit_from_its_own_thread(tmp_path: Path) -> None:
    """Break this forbids: telling the main loop to quit from the thread that
    asks for the stop (the asyncio loop's), instead of from a callback queued
    onto the GTK thread, which would end the loop while it is inside another
    callback of its own.
    """
    done = _run_under_a_real_gtk(tmp_path, "ordinary")

    assert done.returncode == 0, done.stderr[-3000:]
    assert (tmp_path / "quit_on").read_text(encoding="utf-8") == "tersio-gtk"


def test_a_gtk_thread_that_does_not_end_does_not_hold_up_the_quit(
    tmp_path: Path,
) -> None:
    """Breaks this forbids: an unbounded wait for the thread, a quit that goes on
    to the interpreter's shutdown with the thread alive, a missing or repeated
    log line, an unflushed log, and a status other than the one the program
    would have given.

    The thread's loop is held inside a callback that never returns, with the
    bound set to one second.
    """
    done = _run_under_a_real_gtk(tmp_path, "hung")

    assert done.returncode == 0, done.stderr[-3000:]
    assert not (tmp_path / "finalizing").exists(), "the interpreter shut down"
    returned = float((tmp_path / "returned_at").read_text(encoding="utf-8"))
    left = float((tmp_path / "left_at").read_text(encoding="utf-8"))
    assert BOUND_S - 0.2 <= left - returned <= BOUND_S + MARGIN_S, left - returned
    log = (tmp_path / "log").read_text(encoding="utf-8")
    assert "the last log line" in log
    said = [line for line in log.splitlines() if "did not end within" in line]
    assert len(said) == 1, log


def test_a_run_that_never_started_gtk_starts_none_at_shutdown(tmp_path: Path) -> None:
    """Break this forbids: a stop that builds the GTK thread (or imports the
    drawing module, which loads GTK) in order to stop it, so that a run with no
    display, a subcommand or an early return starts GTK at its end.

    This child's Python cannot import GTK at all, so such a stop would also
    fail loudly; the check is that nothing of it is in memory and the exit is
    the ordinary one.
    """
    done = _run_in_the_venv(_NO_GTK_CHILD, tmp_path, "none")

    assert done.returncode == 0, done.stderr
    assert (tmp_path / "finalizing").exists(), "the interpreter did not finalize"
    assert "the last log line" in (tmp_path / "log").read_text(encoding="utf-8")
    assert "tersio-gtk" not in _at_finalization(tmp_path)
    assert not _drawing_module_was_loaded(tmp_path)


def test_stopping_with_no_gtk_thread_starts_none(tmp_path: Path) -> None:
    """Break this forbids: the stop starting the thread it is asked to stop.
    Asked before any surface was ever built, it answers that nothing was left
    running and leaves ``layershell._thread`` as it was: ``None``.
    """
    child = _COMMON + r'''
async def run():
    from tersio import desktop
    from tersio.desktop import layershell

    ended = desktop.stop_drawing_thread()
    (markers / "answer").write_text(json.dumps(
        {"ended": ended, "thread": layershell._thread is None,
         "named": [t.name for t in threading.enumerate()]}))
    return 0
''' + _RUN_IT
    missing = _what_is_missing()
    if missing is not None:
        pytest.skip(missing)
    done = subprocess.run(
        ["xvfb-run", "-a", SYSTEM_PYTHON, "-I", "-c", child,
         str(ROOT), sysconfig.get_path("purelib"), str(tmp_path), "none"],
        env={
            "PATH": "/usr/bin:/bin", "HOME": str(tmp_path / "home"), "LANG": "C.UTF-8",
            "GDK_BACKEND": "x11", "GSK_RENDERER": "cairo", "GTK_A11Y": "none",
            "GSETTINGS_BACKEND": "memory", "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True, encoding="utf-8", timeout=90, check=False,
    )

    assert done.returncode == 0, done.stderr[-3000:]
    answer = json.loads((tmp_path / "answer").read_text(encoding="utf-8"))
    assert answer["ended"] is True
    assert answer["thread"] is True
    assert "tersio-gtk" not in answer["named"]


#: A daemon run that ends in each of these roads, and the status the program gives.
ROADS = [
    pytest.param("0", 0, id="a return of 0"),
    pytest.param("3", 3, id="a return of 3"),
    pytest.param("exception", 1, id="an exception"),
    pytest.param("exit", 5, id="a SystemExit"),
]

_STOP_NEVER_ENDS_CHILD = _COMMON + r'''
from tersio import desktop

desktop.stop_drawing_thread = lambda *args, **kwargs: False


async def run():
    hold_the_log()
    logging.getLogger("tersio").info("the last log line")
    if mode == "exception":
        raise RuntimeError("the daemon fell over")
    if mode == "exit":
        raise SystemExit(5)
    return int(mode)
''' + _RUN_IT


@pytest.mark.parametrize(("road", "status"), ROADS)
def test_a_stop_that_reports_failure_ends_the_process_with_the_roads_own_status(
    tmp_path: Path, road: str, status: int
) -> None:
    """Breaks this forbids: the interpreter shutting down after the stop said the
    thread had not ended, a status other than the road's own (a ``SystemExit``'s
    code, ``1`` after an exception), an unflushed log, and a lost traceback.
    """
    done = _run_in_the_venv(_STOP_NEVER_ENDS_CHILD, tmp_path, road)

    assert done.returncode == status, done.stderr
    assert not (tmp_path / "finalizing").exists(), "the interpreter shut down"
    log = (tmp_path / "log").read_text(encoding="utf-8")
    assert "the last log line" in log
    assert len([line for line in log.splitlines() if "did not end within" in line]) == 1
    if road == "exception":
        assert "RuntimeError: the daemon fell over" in done.stderr
