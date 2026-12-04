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

import asyncio
import logging
import sys

from tersio.daemon import EXIT_FAILURE, EXIT_OK, run
from tersio.identity import ensure_own_identity
from tersio.logdestination import configure_logging

logger = logging.getLogger("tersio")


def main(argv: list[str] | None = None) -> int:
    # Standard error for a terminal or a login start, the journal for a start
    # whose standard error goes nowhere (`tersio/logdestination.py`, issue #114).
    configure_logging()
    argv = sys.argv[1:] if argv is None else argv

    if argv and argv[0] == "clean":
        # Imported here rather than at module level so that a missing
        # `anthropic` install cannot stop the hotkey path from running —
        # `cleanup.py` defers that import too, so nothing reaches the SDK until
        # a cleanup is actually attempted.  It buys nothing else: `daemon`
        # above already imports `tersio.cleanup` and `tersio.config` eagerly,
        # because building the Cleaner at startup is the API-key check.  This
        # comment claimed otherwise until the Phase 5 review read it.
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

    try:
        return asyncio.run(run())
    except KeyboardInterrupt:
        logger.info("stopped")
        return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
