"""Which version of Tersio is running, as the tray menu says it.

Versions are git tags, ``v0.1.0`` onwards.  The running version is read **once**,
at start-up, and the answer is a line of words the tray shows greyed out so that
a bug report can name it.  Nothing here touches the network and nothing looks for
a newer version.

The road decides where it is read from.  On the package road the package writes
its version into the ``PACKAGE`` marker beside its program, and that is the
version (``0.1.0`` becomes ``v0.1.0``).  An empty or unreadable marker gives
*unversioned*.  On a clone it is the git description of the source folder.

The git description is read through an injected *reader* so a test decides what
git said.  The reader answers the text ``git describe --tags`` printed, or
``None`` when it could not say (no tag exists, git is missing, the folder is not
a checkout).  Three answers, three lines, never a blank:

* a bare tag (``v0.1.0``)                → ``v0.1.0``
* a description past a tag (``v0.1.0-3-gabc1234``) → ``v0.1.0 (changed since)``
* nothing                                 → ``unversioned``
"""

from __future__ import annotations

import logging
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

from tersio import road
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

UNVERSIONED = "unversioned"

#: What follows the tag when the running source is past it.  ``git describe``
#: writes ``<tag>-<commits since>-g<sha>`` there.
CHANGED_MARKER = "(changed since)"

_PAST_A_TAG = re.compile(r"^(?P<tag>.+)-\d+-g[0-9a-f]+$")

#: How long git may take.  Start-up waits for it, so it is bounded.
GIT_TIMEOUT_S = 5.0

Reader = Callable[[], "str | None"]


def git_description(folder: Path | None = None) -> str | None:
    """What ``git describe --tags`` says about the source folder, or ``None``.

    ``None`` covers every way of not knowing — no tag yet, no git, not a
    checkout, a timeout — and is logged at INFO so *unversioned* has a reason
    on record.  It never raises.
    """
    where = folder if folder is not None else Path(__file__).resolve().parent.parent
    try:
        done = subprocess.run(
            ["git", "-C", str(where), "describe", "--tags"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001 — nothing here may stop Tersio starting
        # OSError (no git), SubprocessError (too slow), UnicodeDecodeError
        # (output that is not text) and anything else: all mean "cannot say".
        logger.info("version: git could not be asked (%s)", exception_text(exc))
        return None
    text = done.stdout.strip()
    if done.returncode != 0 or not text:
        logger.info("version: git describe gave no tag (exit %s)", done.returncode)
        return None
    return text


def version_line(described: str | None) -> str:
    """The words for one git description.  Pure: the decision is here."""
    if not described or not described.strip():
        return UNVERSIONED
    text = described.strip()
    past = _PAST_A_TAG.match(text)
    if past:
        return f"{past.group('tag')} {CHANGED_MARKER}"
    return text


def installed_description(source: Path | None = None) -> str | None:
    """The package's version as a tag (``v0.1.0``), or git's description on a clone.

    On the package road the folder is not a checkout, so the version is the
    one the package wrote beside its program.  An empty or unreadable marker
    answers ``None`` (*unversioned*) and is logged.
    """
    packaged = road.package_version(source)
    if packaged is None:
        return git_description()
    if not packaged:
        logger.info(
            "version: the package marker holds no version "
            "(empty, or unreadable and logged by tersio.road)"
        )
        return None
    return f"v{packaged}"


def running_version(reader: Reader | None = None, source: Path | None = None) -> str:
    """Ask *reader* exactly once and return the menu's version words.

    With no *reader*, the road decides (:func:`installed_description`; *source*
    is a file inside the package, for tests) and :func:`git_description` is
    looked up **now**, not when this function was defined, so a test can replace it.  A reader that raises
    gives *unversioned* and a log line: the version is a greyed-out line in a
    menu, and nothing about reading it may stop Tersio.
    """
    ask = reader if reader is not None else (lambda: installed_description(source))
    try:
        described = ask()
    except Exception as exc:  # noqa: BLE001 — see above
        logger.info("version: the reader failed (%s)", exception_text(exc))
        return UNVERSIONED
    return version_line(described)
