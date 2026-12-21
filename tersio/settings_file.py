"""The settings file as a file: its atomic write, its one parse and its refusals.

The lowest layer of :mod:`tersio.config`, which imports every name here.  Nothing
here knows what a setting means: no ``Config`` and no ``Profile``.  So this
module never imports :mod:`tersio.config`, which would be a cycle.

The atomic save was copied from Dikta's ``dikta/config.py`` on 2026-08-19 as part
of :mod:`tersio.config`, and moved out of that module with the rest of this one.

A test that replaces ``_write_atomically`` replaces it on :mod:`tersio.config`,
where every function that calls it lives.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from tersio.exception_text import exception_message, exception_text

# The settings file's log lines come from one logger, whichever module holds the
# code that writes them.
logger = logging.getLogger("tersio.config")


def _write_atomically(path: Path, payload: str) -> None:
    """Replace *path* with *payload* through a temp file in the same directory.

    A crash mid-write cannot corrupt the file.  The directory is created if it
    does not exist, with mode 700 — it sits beside the portal restore token,
    which is a credential (``docs/wayland-input.md``), so the directory is not a
    place for default permissions.  A failure is logged and raised.

    A *path* that is a symbolic link is written through: the temporary file (and
    the 700 directory, if one is made) is in the link's target's directory, not
    beside the link, and replaces the target, so the link stays and the file it
    points to holds the new text (ticket #380).  A link in a loop is logged and
    refused with ``OSError``, the link left as it is (ticket #424).
    """
    try:
        # A path that exists or is a link (a dangling one included) is resolved
        # strictly where it can be: ``Path.resolve()`` no longer raises on a link
        # loop (Python 3.13), so a loop is caught here by ``os.stat`` and refused
        # rather than replaced by a plain file.  A dangling link and a first write
        # with nothing there are resolved non-strictly and created where asked.
        if path.is_symlink() or path.exists():
            try:
                path = path.resolve(strict=True)
            except FileNotFoundError:
                path = path.resolve()  # a dangling link: its target gets created
        else:
            path = path.resolve()
    except (OSError, RuntimeError) as exc:  # a link loop, or an unreadable link
        logger.error("failed to save the config to %s: %s", path, exception_text(exc))
        raise OSError(f"{path} cannot be resolved: {exc}") from exc
    directory = path.parent
    try:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".config_tmp_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_path, path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
    except OSError as exc:
        logger.error("failed to save the config to %s: %s", path, exception_text(exc))
        raise


class ConfigNotUpdatable(Exception):
    """The settings file exists and cannot be changed without guessing.

    Its message is read by a person, in the profile window and on the setup
    command's line, so it is in words and holds a Python class name only where
    the exception that caused it had no words of its own, when
    :func:`tersio.exception_text.exception_message` falls back to the class
    (GitHub issue #434).  What the message leaves out goes to the log instead:
    ``log_detail`` is the parser's class and message, or the Python type of
    what the file held, and :func:`tersio.config.refusal_in_log` is the one
    spelling of both (GitHub issue #458).
    """

    def __init__(self, message: str, *, log_detail: str | None = None) -> None:
        super().__init__(message)
        self.log_detail = log_detail


def what_the_file_holds(data: Any) -> str:
    """What a person would call *data*, a value that is not a JSON object.

    Never the name of the Python type it was parsed into.
    """
    # bool before the numbers: ``True`` is an ``int`` in Python.
    if isinstance(data, bool):
        held = "a true-or-false value"
    elif isinstance(data, (int, float)):
        held = "a number"
    elif isinstance(data, str):
        held = "a piece of text"
    elif isinstance(data, list):
        held = "a series of values in square brackets"
    elif data is None:
        held = "nothing (null)"
    else:
        held = "something that is not an object"
    return held


def not_an_object_message(path: Path, data: Any) -> str:
    """Say in words that the file at *path* holds *data*, not an object.

    The settings file has to be one JSON object.  *data* is what it held
    instead (:func:`what_the_file_holds`).  The Python type goes to the log
    through ``log_detail``.
    """
    return (
        f"{path} is not valid settings: it must hold one object, "
        f"named entries between curly braces, and holds "
        f"{what_the_file_holds(data)} instead"
    )


def _not_an_object(path: Path, data: Any) -> ConfigNotUpdatable:
    """The refusal for a file that parsed to *data*, not an object."""
    return ConfigNotUpdatable(
        not_an_object_message(path, data),
        log_detail=f"the file holds a Python {type(data).__name__}",
    )


#: How many levels of ``[`` and ``{`` a settings file may nest (GitHub issue
#: #556).  Python's own parser gives up at a depth that depends on the Python
#: and the machine (9,999 on 3.13, past 65,000 on 3.14), so a file one machine
#: refuses another would read.  Tersio sets one limit for every machine: far
#: above any real settings file, below where the oldest supported Python gives
#: up.
SETTINGS_NESTING_LIMIT = 1_000


class SettingsNestedTooDeeply(RecursionError):
    """A settings file nested past :data:`SETTINGS_NESTING_LIMIT`.

    A ``RecursionError`` on purpose: every road already refuses a file the
    parser could not follow with "nested too deeply", and this is the same
    refusal reached by Tersio's own count.
    """


def loads_settings(text: str) -> Any:
    """*text* parsed as JSON, refused when nested past the limit.

    **The one parse of the settings file**: every reading of it goes through this,
    most of them in :mod:`tersio.config`, one in this module and one in
    :mod:`tersio.profile_window`, so every road refuses a deep file the same way.
    A ``RecursionError`` from the parser itself, on a machine whose stack runs
    out first, passes through unchanged.  The depth is counted without
    recursion, so counting cannot run out of stack either.
    """
    data = json.loads(text)
    pending: list[tuple[Any, int]] = [(data, 1)]
    while pending:
        node, depth = pending.pop()
        if isinstance(node, dict):
            children: Any = node.values()
        elif isinstance(node, list):
            children = node
        else:
            continue
        if depth > SETTINGS_NESTING_LIMIT:
            raise SettingsNestedTooDeeply(
                f"nested too deeply (more than {SETTINGS_NESTING_LIMIT:,} levels)"
            )
        pending.extend((child, depth + 1) for child in children)
    return data


def _parse_settings_file(path: Path) -> dict[str, Any]:
    """The file at *path* as a JSON object, or :class:`ConfigNotUpdatable`.

    One reading for :func:`tersio.config.read_settings_for_update` and the
    profile reading, so the two say the same thing of the same file (GitHub
    issue #459).
    """
    try:
        data: Any = loads_settings(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        # The window's own reading says the same of a file nested too deeply.
        why = (
            "it is nested too deeply to be followed"
            if isinstance(exc, RecursionError)
            else exception_message(exc)
        )
        raise ConfigNotUpdatable(f"{path} could not be read as settings ({why})") from exc
    if not isinstance(data, dict):
        raise _not_an_object(path, data)
    return data
