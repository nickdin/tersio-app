"""Send one line of text through the cleanup and print what came back.

Run it through the wrapper that finds the virtual environment::

    ./run.sh clean "öh jag tänkte att vi liksom kanske skulle ta ett möte"
    ./run.sh clean --language en "um so i was thinking we could take a meeting"
    echo "…" | ./run.sh clean

This is the phase's whole user interface, and it is deliberately the smallest
thing that exercises the real path end to end: the config, the credential —
from the environment, or from the desktop secret store ``./run.sh setup``
wrote it to — the prompt for the language it is told, a live API call, and the
output guards.

``--language`` exists because the cleanup selects its prompt from the language
and there is no microphone here to detect one (GitHub issue #40).  It defaults
to Swedish, which is what this command was written for and what every earlier
invocation meant.  It is also the only way to see what the English prompt does
to a piece of text without dictating — the prompt itself has been driven by
nobody, so that is worth something.

There is no microphone here and no delivery into another window — those are
:mod:`tersio.audio` and :mod:`tersio.desktop`'s delivery, and Phase 5 is where all of it
meets in one gesture.

**This one does reach the network**, unlike everything else built so far, and
it sends the text it is given to whichever provider the config names.  Nothing
else about a dictation leaves the machine: the audio never does, and raw mode
will not call this at all.

Only the cleaned text goes to stdout, so the command can be piped.  Everything
else — the model, the profile, how long it took, any failure — goes to stderr.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

from tersio.cleanup import (
    ENGLISH,
    SWEDISH,
    CleanerError,
    CredentialError,
    build_cleaner,
)
from tersio.config import Config

logger = logging.getLogger("tersio")

EXIT_OK = 0
EXIT_FAILURE = 1
#: The key channel is down — no key, or one that is not shaped like a key.
#: Kept distinct from a plain failure so the difference is visible from a
#: shell: this one is fixed with './run.sh setup', never in Tersio.
EXIT_NO_CREDENTIAL = 3


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="tersio clean",
        description="Clean one piece of dictated text and print the result.",
    )
    parser.add_argument(
        "text",
        nargs="*",
        help="the text to clean; read from standard input when not given",
    )
    parser.add_argument(
        "--profile",
        default="",
        help="cleanup profile to use for this call (default: the active one)",
    )
    parser.add_argument(
        "--language",
        default=SWEDISH,
        choices=[SWEDISH, ENGLISH],
        help="which language the text is in, and so which prompt cleans it "
             f"(default: {SWEDISH})",
    )
    return parser.parse_args(argv)


def _read_text(words: list[str]) -> str:
    """The text to clean, from the command line or from standard input.

    A terminal on the other end of stdin means there is nothing to read: the
    user ran ``clean`` with no text, and ``sys.stdin.read()`` would sit there
    until they found Ctrl-D, printing nothing in the meantime.  That is the
    indefinite silent wait this repo forbids (``CLAUDE.md`` § Traps), so it
    returns empty instead and the caller says what is missing.  A pipe or a
    file is read as before.
    """
    if words:
        return " ".join(words)
    if sys.stdin is None or sys.stdin.isatty():
        return ""
    return sys.stdin.read()


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    text = _read_text(args.text).strip()
    if not text:
        print("nothing to clean — pass the text as an argument or on stdin", file=sys.stderr)
        return EXIT_FAILURE

    cfg = Config.load()

    profile = cfg.get_active_profile()
    if args.profile:
        named = next((p for p in cfg.profiles if p.name == args.profile), None)
        if named is None:
            available = ", ".join(p.name for p in cfg.profiles) or "none"
            print(
                f"no profile named {args.profile!r} in the config; available: {available}",
                file=sys.stderr,
            )
            return EXIT_FAILURE
        profile = named

    try:
        cleaner = build_cleaner(cfg)
    except CredentialError as exc:
        print(f"{exc}", file=sys.stderr)
        return EXIT_NO_CREDENTIAL

    print(
        f"cleaning {len(text)} characters of {args.language} through "
        f"{cfg.cleanup_provider} {cfg.cleanup_model}, profile {profile.name!r}…",
        file=sys.stderr,
    )

    started = time.monotonic()
    try:
        cleaned = cleaner.clean(text, profile, language=args.language)
    except CleanerError as exc:
        # Loud, and the raw text is what a real dictation would deliver here.
        print(f"cleanup failed: {exc}", file=sys.stderr)
        return EXIT_FAILURE
    elapsed = time.monotonic() - started

    print(f"cleaned in {elapsed:.2f} s", file=sys.stderr)
    print(cleaned)
    return EXIT_OK


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    raise SystemExit(main())
