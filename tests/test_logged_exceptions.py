"""No log line in ``tersio/`` prints a caught exception as a bare ``%s`` (GitHub issue #287).

An exception whose message is empty prints as nothing that way, and the line
reads ``could not … ()``.  Every logging call inside an ``except … as <name>``
handler therefore passes ``exception_text(<name>)``, never ``<name>`` itself —
the whole package, not only the exception types known to arrive empty,
because nothing here can know what type a handler will catch at run time
(Nicklas, 2026-10-24).

**The tree is read, not imported**, for the reason ``tests/surfaces.py``
gives: importing every module would load a real GTK library into the test
process.  ``ast`` rather than a regex, because a call spans lines and an
argument list is not a line.
"""
from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "tersio"

#: The logging methods that write a line.  ``exception`` keeps its traceback
#: either way; only the exception named among its message arguments matters.
LOGGING_METHODS = {"debug", "info", "warning", "error", "exception", "critical"}


def _logging_calls_in_handlers(paths: list[Path]) -> list[tuple[Path, int, bool]]:
    """Every logging call inside an ``except`` handler, and whether it offends.

    One entry per call, as ``(path, line, offends)``.  A call offends when a
    name bound by any handler around it is one of its positional arguments; a
    keyword such as ``exc_info=exc`` is the traceback, not the message, and is
    left alone.  A call inside two handlers is listed once.
    """
    found: dict[tuple[Path, int, int], bool] = {}
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for handler in ast.walk(tree):
            if not isinstance(handler, ast.ExceptHandler):
                continue
            for node in ast.walk(handler):
                if not (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in LOGGING_METHODS
                ):
                    continue
                key = (path, node.lineno, node.col_offset)
                offends = handler.name is not None and any(
                    isinstance(arg, ast.Name) and arg.id == handler.name
                    for arg in node.args
                )
                found[key] = found.get(key, False) or offends
    return [(path, line, offends) for (path, line, _), offends in sorted(found.items())]


def _package_files() -> list[Path]:
    return sorted(
        path for path in PACKAGE.rglob("*.py") if "__pycache__" not in path.parts
    )


def test_no_log_line_hands_a_caught_exception_to_the_logger_bare() -> None:
    """The acceptance criterion as written: an offender is named by file and line."""
    offenders = [
        f"{path.relative_to(PACKAGE.parent)}:{line}"
        for path, line, offends in _logging_calls_in_handlers(_package_files())
        if offends
    ]
    assert offenders == [], (
        "pass the caught exception through tersio.exception_text.exception_text "
        "rather than to %s directly:\n" + "\n".join(offenders)
    )


def test_the_guard_finds_logging_calls_in_the_package_at_all() -> None:
    """A reading that quietly found nothing would leave the guard above green."""
    assert _logging_calls_in_handlers(_package_files()) != []


def _written(tmp_path: Path, source: str) -> list[Path]:
    path = tmp_path / "sample.py"
    path.write_text(source, encoding="utf-8")
    return [path]


def test_a_bare_exception_is_named_with_its_line(tmp_path: Path) -> None:
    files = _written(tmp_path, """\
try:
    pass
except OSError as exc:
    logger.warning(
        "could not (%s)",
        exc,
    )
""")
    assert _logging_calls_in_handlers(files) == [(files[0], 4, True)]


def test_an_exception_through_the_helper_or_as_the_traceback_does_not_offend(
    tmp_path: Path,
) -> None:
    files = _written(tmp_path, """\
try:
    pass
except OSError as exc:
    logger.warning("could not (%s)", exception_text(exc))
    logger.exception("could not: %s", exception_text(exc), exc_info=exc)
""")
    assert _logging_calls_in_handlers(files) == [
        (files[0], 4, False),
        (files[0], 5, False),
    ]


def test_an_outer_handlers_exception_offends_inside_an_inner_handler(
    tmp_path: Path,
) -> None:
    files = _written(tmp_path, """\
try:
    pass
except OSError as exc:
    try:
        pass
    except RuntimeError as notify_exc:
        logger.error("first %s, then %s", exception_text(notify_exc), exc)
""")
    assert _logging_calls_in_handlers(files) == [(files[0], 7, True)]
