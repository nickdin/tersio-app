"""
``tersio/cleanup_reply.py``: what judges a provider's reply (ticket #592).

The behaviour of the parser and the guards is tested through
``tersio.cleanup`` where it always was.  These hold what the split itself could
break.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tersio import cleanup

REPO = Path(__file__).resolve().parent.parent
REPLY_SOURCE = REPO / "tersio" / "cleanup_reply.py"


def test_the_two_names_of_the_cleaner_error_are_one_class() -> None:
    """Red if ``CleanerError`` is defined a second time, in either module.

    The pipeline catches ``tersio.cleanup.CleanerError``; a guard raising a
    different class would send a failed cleanup down its "unexpected error"
    branch.
    """
    from tersio import cleanup_reply

    assert cleanup.CleanerError is cleanup_reply.CleanerError
    with pytest.raises(cleanup.CleanerError):
        cleanup_reply._check_output_guards("hej det här är ett test", "")


def _imported_names(tree: ast.AST) -> list[str]:
    """Every module name *tree* imports, at any depth, relative ones resolved."""
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = f"tersio.{base}".rstrip(".")
            names.append(base)
            names += [f"{base}.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.Call) and node.args:
            called = getattr(node.func, "attr", getattr(node.func, "id", ""))
            first = node.args[0]
            if called in ("import_module", "__import__") and isinstance(
                first, ast.Constant
            ):
                names.append(str(first.value))
    return names


def test_the_reply_module_never_imports_the_cleanup_module() -> None:
    """Red if ``cleanup_reply.py`` imports ``tersio.cleanup``, in a function too."""
    names = _imported_names(ast.parse(REPLY_SOURCE.read_text(encoding="utf-8")))

    assert "logging" in names, "the walk found no imports, so it proves nothing"
    assert not [
        name
        for name in names
        if name == "tersio.cleanup" or name.startswith("tersio.cleanup.")
    ]


def test_the_own_server_lines_of_the_reply_module_never_say_local() -> None:
    """Red if an own-server line of ``cleanup_reply.py`` says "local".

    ``test_own_server.py`` asks the same of ``cleanup.py`` and reads no other
    file, so the lines that moved here are out of its sight.
    """
    lines = [
        line
        for line in REPLY_SOURCE.read_text(encoding="utf-8").splitlines()
        if "own server" in line.lower() or "own-server" in line.lower()
    ]

    assert lines
    assert not [line for line in lines if re.search(r"\blocal\b", line, re.I)]
