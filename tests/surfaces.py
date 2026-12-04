"""Finding the classes that answer a surface, by reading files rather than importing them.

Two surfaces in this program are answered by more than one class, and both are
caught by the same trap: **every caller of a presenter and of a notifier
catches whatever it throws**, so a class that has lost a method does not fail —
it swallows one ``AttributeError`` and the sign, or the message, silently never
happens.  ``tests/test_no_cleanup_key.py`` stood that way for a day (GitHub
issue #61) and :class:`tersio.daemon._PrefixedNotifier` shipped that way
(GitHub issue #71).

So there are four sets of classes to keep whole — fake presenters, shipped
presenters, fake notifiers, shipped notifiers — and this module is the one
place that finds them.  It was one guard per surface until GitHub issue #76,
each reading only one of the two roots, so each had the other's hole.

**The files are read, not imported.**  Importing every module in ``tersio``
would load a real GTK library into the process (``tersio/desktop/layershell.py`` loads
one with ``ctypes.CDLL`` above its ``import gi``), and importing every test
module would start whatever those modules start.  A guard that needs a desktop
is a guard that gets skipped.

**The surface itself is not read here.**  Each guard reads its own surface off
the real class — :class:`tersio.present.Presenter`,
:class:`tersio.notify.Notifier` — so that a method added there is covered the
day it is written, with nothing in the tests to update.  Two mechanisms, on
purpose: the names of the methods come from the code, and the classes that owe
them come from the files.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Iterable


def answering(paths: Iterable[Path], marker: str) -> dict[str, set[str]]:
    """Every class in *paths* that answers *marker*, and what else it answers.

    *marker* is the one method that makes a class a member of the surface —
    ``present`` for a presenter, ``say`` for a notifier.  Each is chosen because
    nothing else in either root has an awaitable method by that name, so the
    marker identifies the surface without a naming convention to keep.

    Returns ``{"file.py::ClassName": {method names}}``, so a caller can both ask
    what is missing and see which classes were found at all.  Only ``async def``
    methods count: every method on both surfaces is awaited by its callers, and
    a synchronous stand-in for one would fail loudly at the ``await`` rather
    than silently.

    **A base class defined in the same file is folded in** (GitHub issue #76).
    Several fakes here subclass a complete one and override a single method, and
    the guards used to skip *any* class that named a base — which was true of
    those and false of everything else.  ``class TrayNotifier(SomeMixin)``
    defining ``say`` and not ``stay`` passed the guard and re-opened the hole
    the guard exists to close.

    **What that does not guarantee**, stated plainly: a base this function
    cannot see contributes nothing.  That is any base named with a dot
    (``daemon.Something``), any base imported from another module, and
    ``Protocol`` — so a class inheriting a complete surface from an imported
    class is reported as incomplete.  Nothing in this repository does that, and
    the answer if something ever does is to write the methods out or move the
    base, not to widen the exemption back into a hole.  A class name defined
    twice in one file is treated the same way: ambiguous, so it contributes
    nothing to whatever subclasses it.
    """
    found: dict[str, set[str]] = {}
    for path in sorted(paths):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # Module-level classes only.  ``ast.walk`` also finds classes nested
        # inside functions or other classes, and a nested class that happens to
        # share a name with an *imported* base was folded into it — a class the
        # runtime never uses vouching for one it never touches (wave review of
        # c021483..HEAD, 2026-08-27).  A base defined anywhere but at module
        # level is one this reader deliberately cannot see.
        classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]

        # Keyed by the node itself rather than by name: a name defined twice in
        # one file is two different classes, and reading the second one's
        # methods off the first is how a hole would be papered over.
        # An ``async def`` that is a generator counts for *finding* a class —
        # a fake whose marker method yields is still trying to be one — but
        # never for *satisfying* the surface: calling it returns an async
        # generator and never runs the body, which is exactly the silent
        # nothing these guards exist to prevent (same review).
        own: dict[int, set[str]] = {}
        own_sound: dict[int, set[str]] = {}
        for node in classes:
            every: set[str] = set()
            sound: set[str] = set()
            for child in node.body:
                if not isinstance(child, ast.AsyncFunctionDef):
                    continue
                every.add(child.name)
                if not any(
                    isinstance(inner, (ast.Yield, ast.YieldFrom))
                    for inner in ast.walk(child)
                ):
                    sound.add(child.name)
            own[id(node)] = every
            own_sound[id(node)] = sound
        by_name: dict[str, ast.ClassDef] = {}
        ambiguous: set[str] = set()
        for node in classes:
            if node.name in by_name:
                ambiguous.add(node.name)
            by_name[node.name] = node

        def resolve(
            node: ast.ClassDef,
            table: dict[int, set[str]],
            seen: frozenset[str] = frozenset(),
        ) -> set[str]:
            methods = set(table[id(node)])
            for base in node.bases:
                # Only a bare name can be looked up here; anything else is a
                # base this file cannot see, and the docstring says what follows.
                if not isinstance(base, ast.Name):
                    continue
                if base.id in ambiguous or base.id in seen or base.id not in by_name:
                    continue
                methods |= resolve(by_name[base.id], table, seen | {node.name})
            return methods

        for node in classes:
            if marker in resolve(node, own):
                found[f"{path.name}::{node.name}"] = resolve(node, own_sound)
    return found


def incomplete(
    paths: Iterable[Path], marker: str, surface: set[str]
) -> dict[str, set[str]]:
    """What each class answering *marker* is missing from *surface*.

    Empty when every one of them is whole, which is what the guards assert.
    """
    return {
        name: surface - methods
        for name, methods in answering(paths, marker).items()
        if not surface <= methods
    }


def test_files() -> list[Path]:
    """Every test module in this suite: where the fakes live."""
    return sorted(Path(__file__).resolve().parent.glob("test_*.py"))


def package_files() -> list[Path]:
    """Every module Tersio ships: where the wrappers live."""
    return sorted((Path(__file__).resolve().parent.parent / "tersio").glob("*.py"))
