"""The microphone-fallback card has a module of its own (GitHub issue #591)."""

from __future__ import annotations

import ast
from pathlib import Path

from tersio import daemon, microphone_fallback_card


def test_the_daemon_hands_out_the_card_modules_own_function():
    """Goes red when a copy of the function is left behind in the daemon."""
    assert (
        daemon.announce_microphone_fallback
        is microphone_fallback_card.announce_microphone_fallback
    )


def _imported_names(tree: ast.AST) -> set[str]:
    """Every module or name any import statement in *tree* reaches for, at any depth."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            # The card module sits directly in ``tersio``, so one dot means it.
            base = "tersio" if node.level else ""
            module = ".".join(part for part in (base, node.module) if part)
            names.add(module)
            names.update(f"{module}.{alias.name}" for alias in node.names)
        elif (
            isinstance(node, ast.Call)
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and getattr(node.func, "attr", getattr(node.func, "id", None))
            in ("import_module", "__import__")
        ):
            names.add(str(node.args[0].value))
    return names


def test_the_card_module_never_imports_the_daemon():
    """Goes red when the module imports ``tersio.daemon``, inside a function too."""
    source = Path(microphone_fallback_card.__file__).read_text(encoding="utf-8")
    reached = _imported_names(ast.parse(source))
    assert "tersio.daemon" not in reached
