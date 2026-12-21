"""What ``python -m tersio`` does: the daemon, or one named subcommand.

Run it with ``./run.sh``, which is this with the virtual environment checked
and the working directory set.  The cleanup API key is not its business any
more: Tersio reads that from the desktop secret store whenever a cleaned
dictation needs it (``tersio/cleanup.py``, "Credentials"; GitHub issue #95).

With no arguments this runs the real thing: two global hotkeys, a microphone,
Whisper, the cleanup, and the finished text delivered into whatever field the
cursor is in.  :mod:`tersio.daemon` is where that lives and what to
read; this module is only the front door.

Three subcommands, and each is one line here:

``clean`` (:mod:`tersio.cleanup_cli`) — text in, cleaned text out, through the
live API and no microphone at all.

``prompt`` (:mod:`tersio.prompt_cli`) — print the cleanup prompt exactly as it
is sent for a profile and a language, addition included; nothing is called.

``setup`` (:mod:`tersio.setup_cli`) — ask which engine cleans, and store its
key or its address and password: the engine and model in ``config.json``, the
secret in the desktop secret store, without echoing it; then ask which
languages the user speaks and write them to ``allowed_languages`` (#257).  The retired
``set-key`` refuses by name and points here.

They live behind subcommands rather than as their own module invocations so
that ``run.sh`` — which is what the autostart entry names and what a person
types — can reach them without knowing which module runs.

**Phase 1's canned-text demo loop is gone**, replaced by the daemon it was a
stand-in for.  What it proved is now proved by use: a key claimed system-wide,
a permission that survives a restart without asking again, and a paste into
someone else's window that fails visibly instead of hanging.
"""
from __future__ import annotations

import logging
import os
import sys
import traceback
from typing import NoReturn

from tersio.identity import ensure_own_identity
from tersio.logdestination import configure_logging

logger = logging.getLogger("tersio")

# The daemon's two of the same names, written out again here: importing them
# would load the daemon for every subcommand and into the waiting parent of a
# terminal start (GitHub issue #586).
EXIT_OK = 0
EXIT_FAILURE = 1


def main(argv: list[str] | None = None) -> int:
    # Standard error for a terminal or a login start, the journal for a start
    # whose standard error goes nowhere (`tersio/logdestination.py`, issue #114).
    configure_logging()
    argv = sys.argv[1:] if argv is None else argv

    if argv and argv[0] == "clean":
        # Imported here rather than at module level, as every subcommand is
        # and the daemon too: each road loads only what it runs.  A missing
        # `anthropic` install stops no hotkey — `cleanup.py` imports it late:
        # at the first cleanup, or in the running program on a background
        # thread once it is ready (`load_anthropic_ahead`, GitHub issue #599),
        # where a failure is one line in the log.
        from tersio.cleanup_cli import main as clean_main  # noqa: PLC0415

        return clean_main(argv[1:])

    if argv and argv[0] == "prompt":
        from tersio.prompt_cli import main as prompt_main  # noqa: PLC0415

        return prompt_main(argv[1:])

    if argv and argv[0] == "setup":
        # Imported here for the same reason `clean` is: this one reaches the
        # session bus, and nothing about starting the daemon should depend on
        # a module that does.
        from tersio.setup_cli import main as setup_main  # noqa: PLC0415

        return setup_main(argv[1:])

    if argv and argv[0] == "set-key":
        # The one place the retired name is still spelled.  It refuses instead
        # of running `setup`, because `setup` asks questions and a script that
        # piped a key into `set-key` would answer them wrongly.
        # In the running road's own words (GitHub issue #467): a package
        # install is told `tersio setup`, a source folder `./run.sh setup`.
        from tersio.setup_cli import retired_set_key  # noqa: PLC0415

        print(retired_set_key(), file=sys.stderr)
        return EXIT_FAILURE

    if argv:
        logger.error(
            "unknown argument %r — 'clean', 'prompt' and 'setup' are the subcommands; "
            "no arguments starts dictating",
            argv[0],
        )
        return EXIT_FAILURE

    # Before anything is built, because a re-launch throws all of it away — and
    # before any portal call, because the identity is decided the moment the
    # desktop is asked for a shortcut.  Started from anywhere but its own
    # systemd scope, Tersio starts a copy of itself inside one and waits behind
    # it, then exits with that copy's own status — so this call does not return
    # (`tersio/identity.py`, GitHub issues #5 and #58).  It used to *replace*
    # itself here, which was one process; the parent now stays alive because
    # a `systemd-run` that is present and refuses would otherwise leave nothing
    # behind to say so.
    ensure_own_identity()

    # Only now: the waiting parent never gets here, so it holds neither of
    # these for as long as Tersio runs.
    import asyncio  # noqa: PLC0415

    from tersio.daemon import run  # noqa: PLC0415

    try:
        return asyncio.run(run())
    except KeyboardInterrupt:
        logger.info("stopped")
        return EXIT_OK


def _anthropic_still_loading() -> bool:
    # Asked only of a module this run has already loaded: one that never was
    # started no thread, and asking must not load it into a waiting parent.
    cleanup = sys.modules.get("tersio.cleanup")
    return cleanup is not None and cleanup.anthropic_still_loading()


def _stop_the_drawing_thread() -> bool:
    """Stop the thread that draws the surfaces; whether nothing is left running.

    Asked only of a surface this run has already loaded, as
    :func:`_anthropic_still_loading` is: a run that built no surface (a
    subcommand, the waiting parent of a terminal start, a start with no display)
    starts no GTK just to stop it.  Called after the daemon's run is over, so
    after the daemon's whole teardown (``tersio.daemon._shut_down``): whatever that
    closes on this thread is closed before the thread is.  A thread
    that did not end in time, or a stop that raised, is said in one line and
    answers ``False`` (GitHub issue #691).
    """
    desktop = sys.modules.get("tersio.desktop")
    if desktop is None:
        return True
    try:
        ended = desktop.stop_drawing_thread()
    except Exception:  # noqa: BLE001 - said, and the quit still goes on
        logger.exception("stopping the drawing thread failed")
        return False
    if not ended:
        logger.error(
            "the drawing thread did not end within its bound — ending without "
            "the interpreter's shutdown, which could crash with it still running "
            "(GitHub issue #691)"
        )
    return ended


def _end_without_shutting_down(status: int) -> NoReturn:
    """End the process with *status*, skipping the interpreter's own shutdown.

    For two moments, when that shutdown can abort the process: while the
    background import is still running (GitHub issue #604), and when the
    drawing thread did not end within its bound (#691).  Tersio's teardown is
    over by now.  Flushing the log and the two streams is done here because
    nothing after this line will; what else is skipped is the closing of the
    sound library, which the operating system does with the process.
    """
    try:
        logging.shutdown()
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.flush()
    except Exception:  # noqa: BLE001 - said, and the exit still happens
        traceback.print_exc()
    finally:
        os._exit(status)


def run_program() -> NoReturn:
    """:func:`main`, then the drawing thread's stop, then the process's end.

    Only ``python -m tersio`` calls it.  Kept apart from :func:`main`, which
    returns to whoever called it.

    The process ends without the interpreter's shutdown (the road #604 built)
    when the background import is still running or the drawing thread did not
    end in time (#691), with the status it would otherwise have given; in every
    other case it ends the ordinary way.  The thread is stopped on every road
    out of :func:`main`, a return, ``SystemExit`` and an exception alike.
    """
    pending: BaseException | None = None
    try:
        status = main()
    except SystemExit as stop:
        pending = stop
        if stop.code is None or isinstance(stop.code, int):
            status = stop.code or EXIT_OK
        else:
            status = EXIT_FAILURE
    except BaseException as error:  # noqa: BLE001 - raised again below
        pending = error
        status = EXIT_FAILURE
    drawing_stopped = _stop_the_drawing_thread()
    if _anthropic_still_loading() or not drawing_stopped:
        if isinstance(pending, SystemExit):
            if not (pending.code is None or isinstance(pending.code, int)):
                print(pending.code, file=sys.stderr)
        elif pending is not None:
            sys.excepthook(type(pending), pending, pending.__traceback__)
        _end_without_shutting_down(status)
    if pending is not None:
        raise pending
    raise SystemExit(status)


if __name__ == "__main__":
    run_program()
