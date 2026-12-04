"""The road is decided in one place, ``tersio/road.py`` (#507, against #467).

**This is a guard built on reading text** (CLAUDE.md § Tests), not evidence of a
behaviour: ``tests/test_road_commands.py`` proves what each road says by calling
the code.  What this file keeps true is that no other module spells the road's
commands or reads its layout itself, which a behaviour test cannot see.

It reads every module under ``tersio/`` except ``road.py`` as a syntax tree and
fails on

* a string constant (comments excluded, f-string text included) that spells a
  road command: ``run.sh``, ``install.sh``, ``tersio setup``, ``tersio
  install``, ``.venv/bin/`` or ``pip install`` (#511 widened it from the five
  spellings #507 knew).  **Only true docstrings are left out**: the first
  statement of a module, class or function.  Any other free-standing string is
  scanned, because it can reach a message as easily as a literal can;
* a reading of the layout: the ``MARKER`` / ``PROGRAM_FOLDER`` / ``package_root``
  names, or the literals ``"PACKAGE"`` and ``"app"``.

There is no allow-list (#511 removed it): the four assignment targets it named
held no literal, so it exempted nothing and would have let one through later.
A literal that must spell a road command goes through ``tersio/road.py``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

TERSIO = Path(__file__).resolve().parent.parent / "tersio"

ROAD_COMMAND = re.compile(
    r"run\.sh|install\.sh|tersio setup|tersio install|\.venv/bin/|pip install"
    r"|apt install|pacman -S"
)
LAYOUT_NAMES = {"MARKER", "PROGRAM_FOLDER", "package_root"}
LAYOUT_LITERALS = {"PACKAGE", "app"}


def _docstring_ids(tree: ast.AST) -> set[int]:
    """The string constants that are true docstrings: the first statement of a
    module, class or function, and nothing else."""
    found: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue
        first = node.body[0] if node.body else None
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            found.add(id(first.value))
    return found


def _problems(source: str, name: str) -> list[str]:
    tree = ast.parse(source)
    docstrings = _docstring_ids(tree)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in docstrings:
                continue
            if ROAD_COMMAND.search(node.value):
                found.append(f"{name}:{node.lineno} spells a road command: {node.value!r}")
            elif node.value in LAYOUT_LITERALS:
                found.append(f"{name}:{node.lineno} reads the layout literal {node.value!r}")
        elif isinstance(node, ast.Name) and node.id in LAYOUT_NAMES:
            found.append(f"{name}:{node.lineno} reads the layout through {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in LAYOUT_NAMES:
            found.append(f"{name}:{node.lineno} reads the layout through {node.attr}")
    return found


def test_no_module_outside_road_spells_a_road_command_or_reads_the_layout() -> None:
    found = []
    for path in sorted(TERSIO.rglob("*.py")):
        if path == TERSIO / "road.py":
            continue
        found += _problems(path.read_text(), str(path.relative_to(TERSIO.parent)))
    assert not found, "the road is decided in tersio/road.py only:\n" + "\n".join(found)


# --- the scanner itself, so a green run above means something ---------------


def test_the_scan_catches_a_literal_road_command() -> None:
    assert _problems('MESSAGE = "Run ./run.sh setup first"\n', "x.py")
    assert _problems('MESSAGE = f"then run ./install.sh {x}"\n', "x.py")
    assert _problems('M = "use tersio install"\n', "x.py")
    assert _problems('M = ".venv/bin/python -m tersio"\n', "x.py")


def test_the_scan_catches_the_commands_511_added() -> None:
    """The break: the pattern of #507, which knew neither ``pip install`` nor a
    bare ``.venv/bin/pip`` nor ``./run.sh clean``."""
    assert _problems('M = "Run: pip install httpx"\n', "x.py")
    assert _problems('M = "Run: .venv/bin/pip install -r requirements.txt"\n', "x.py")
    assert _problems('M = "then ./run.sh clean"\n', "x.py")
    assert _problems('M = f"Install it with: {x} pip install av"\n', "x.py")


def test_the_scan_catches_the_system_package_commands_515_added() -> None:
    """The break: a pattern that knows neither ``apt install`` nor ``pacman -S``,
    so ``sudo apt install libportaudio2`` put back in the audio module, or an
    Arch command spelled outside ``tersio.road``, passes."""
    assert _problems('M = "install it with: sudo apt install libportaudio2"\n', "x.py")
    assert _problems('M = "Arch: sudo pacman -S portaudio"\n', "x.py")
    assert _problems('M = f"{a}; Arch: sudo pacman -S {b}"\n', "x.py")


def test_the_scan_catches_a_free_standing_string_that_is_not_a_docstring() -> None:
    """The break: #507 skipped every free-standing string expression as if it
    were a docstring, so a bare string naming a command went unseen."""
    assert _problems('x = 1\n"Run ./run.sh setup"\n', "x.py")
    assert _problems('def f():\n    x = 1\n    "pip install httpx"\n', "x.py")
    assert _problems('class C:\n    x = 1\n    ".venv/bin/pip"\n', "x.py")
    assert _problems('def f():\n    """Doc."""\n    "pip install httpx"\n', "x.py")


def test_the_scan_has_no_allow_list() -> None:
    """The break: bringing back an exemption by assignment target, which let a
    literal through that nothing checked."""
    assert _problems('SETUP_COMMAND = "./run.sh setup"\n', "x.py")
    assert _problems('REMEDY_SETUP = "tersio setup"\n', "x.py")
    assert "ALLOWED" not in globals()


def test_the_scan_catches_a_reading_of_the_layout() -> None:
    assert _problems("x = road.package_root()\n", "x.py")
    assert _problems('ok = (root / "PACKAGE").is_file()\n', "x.py")
    assert _problems('p = here.parent.name == "app"\n', "x.py")


def test_the_scan_lets_true_docstrings_and_comments_through() -> None:
    assert _problems('def f():\n    """Say ./run.sh setup."""\n', "x.py") == []
    assert _problems('async def f():\n    """Say ./run.sh setup."""\n', "x.py") == []
    assert _problems('class C:\n    """Say pip install x."""\n', "x.py") == []
    assert _problems('"""Module: ./install.sh."""\n', "x.py") == []
    assert _problems("# ./run.sh setup in a comment\nx = 1\n", "x.py") == []
