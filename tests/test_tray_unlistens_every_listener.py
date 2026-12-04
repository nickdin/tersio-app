"""Every listener ``Tray.__init__`` registers, ``Tray.close`` removes (issue #275).

The tray registers itself with the shared state objects other parts of Tersio
write to (``MicrophoneFallback``, ``CardFailure``, ``CleanupState``).  A
listener left registered after ``close`` keeps a closed tray reachable and keeps
scheduling work for it.  That hole was opened and fixed twice — #261 for the
microphone state, #272 for the card-failure state — and nothing said the rule,
so the next shared state would have opened it a third time.

This file holds the checker.  It takes source text, so the rule is shown to be
able to fail on a sample written here as well as pass on the real file, the way
``tests/test_tray_sni_guard.py`` does for ``tray_sni.py``.

The rule, per registration in ``Tray.__init__``:

* ``<receiver>.listen(<argument>)`` needs ``<receiver>.unlisten(<argument>)``
  in ``Tray.close``;
* ``<receiver>.watch(<argument>)`` needs ``<receiver>.unwatch(<argument>)``.

The receiver and the argument must read the same on both sides.  A source with
no ``Tray`` class, or a ``Tray`` with no ``__init__`` or no ``close``, raises
rather than reporting nothing: a check that found nothing to check has not
passed.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

TRAY = Path(__file__).resolve().parent.parent / "tersio" / "tray.py"

#: Registering call -> the call that removes it.
REMOVED_BY = {"listen": "unlisten", "watch": "unwatch"}

_Function = ast.FunctionDef | ast.AsyncFunctionDef


def _tray_method(source: str, name: str) -> _Function:
    """``Tray.<name>`` in ``source``; raises ``ValueError`` when it is not there."""
    classes = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ClassDef) and node.name == "Tray"
    ]
    if not classes:
        raise ValueError("the source has no class named Tray")
    for statement in classes[0].body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            statement.name == name
        ):
            return statement
    raise ValueError(f"Tray has no method named {name}")


def _calls(function: _Function) -> list[tuple[str, ast.expr, list[ast.expr]]]:
    """Every ``<receiver>.<method>(<args>)`` call in ``function``."""
    found = []
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            found.append((node.func.attr, node.func.value, node.args))
    return found


def _key(receiver: ast.expr, arguments: list[ast.expr]) -> tuple[str, tuple[str, ...]]:
    """Two calls name the same registration when this is equal."""
    return ast.dump(receiver), tuple(ast.dump(argument) for argument in arguments)


def unmatched_registrations(source: str) -> list[str]:
    """The listeners ``Tray.__init__`` registers that ``Tray.close`` does not remove.

    Each entry reads like the registering call, e.g. ``self._x.listen(self._x_listener)``.
    Raises ``ValueError`` when ``source`` has no ``Tray``, or ``Tray`` lacks
    ``__init__`` or ``close``.
    """
    registering = _calls(_tray_method(source, "__init__"))
    removals = {
        (method, _key(receiver, arguments))
        for method, receiver, arguments in _calls(_tray_method(source, "close"))
    }
    missing = []
    for method, receiver, arguments in registering:
        if method not in REMOVED_BY:
            continue
        if (REMOVED_BY[method], _key(receiver, arguments)) not in removals:
            rendered = ", ".join(ast.unparse(argument) for argument in arguments)
            missing.append(f"{ast.unparse(receiver)}.{method}({rendered})")
    return missing


# --- the real file -----------------------------------------------------------


def test_the_real_tray_removes_every_listener_it_registers():
    assert unmatched_registrations(TRAY.read_text(encoding="utf-8")) == []


def test_the_real_tray_registers_something_so_the_check_is_not_vacuous():
    """The real file holds registrations; an empty list above means they matched.

    Without this, a change that made the checker see no registrations at all
    (say, a renamed method) would leave the test above green over nothing.
    """
    source = TRAY.read_text(encoding="utf-8")
    registrations = [
        method
        for method, _, _ in _calls(_tray_method(source, "__init__"))
        if method in REMOVED_BY
    ]
    assert len(registrations) >= 3


# --- samples: the check can fail ---------------------------------------------

_MATCHED = """
class Tray:
    def __init__(self):
        self._x.listen(self._x_listener)
        self._y.watch(self._repaint)

    async def close(self):
        self._x.unlisten(self._x_listener)
        self._y.unwatch(self._repaint)
"""


def test_a_sample_that_removes_what_it_registers_passes():
    assert unmatched_registrations(_MATCHED) == []


def test_a_listener_with_no_unlisten_fails_and_names_the_receiver():
    source = """
class Tray:
    def __init__(self):
        self._x.listen(self._x_listener)

    async def close(self):
        pass
"""
    missing = unmatched_registrations(source)
    assert len(missing) == 1
    assert "_x" in missing[0]


def test_an_unlisten_of_a_different_argument_fails():
    source = """
class Tray:
    def __init__(self):
        self._x.listen(self._x_listener)

    async def close(self):
        self._x.unlisten(self._other_listener)
"""
    assert len(unmatched_registrations(source)) == 1


def test_an_unlisten_on_a_different_receiver_fails():
    source = """
class Tray:
    def __init__(self):
        self._x.listen(self._x_listener)

    async def close(self):
        self._z.unlisten(self._x_listener)
"""
    assert len(unmatched_registrations(source)) == 1


def test_a_watch_with_no_unwatch_fails():
    source = """
class Tray:
    def __init__(self):
        self._y.watch(self._repaint)

    async def close(self):
        pass
"""
    missing = unmatched_registrations(source)
    assert len(missing) == 1
    assert "_y" in missing[0]


def test_a_watch_removed_by_unlisten_fails():
    """The pairs are ``listen``/``unlisten`` and ``watch``/``unwatch``, not either-or."""
    source = """
class Tray:
    def __init__(self):
        self._y.watch(self._repaint)

    async def close(self):
        self._y.unlisten(self._repaint)
"""
    assert len(unmatched_registrations(source)) == 1


def test_only_the_unremoved_registration_is_named():
    source = """
class Tray:
    def __init__(self):
        self._x.listen(self._x_listener)
        self._y.listen(self._y_listener)

    async def close(self):
        self._x.unlisten(self._x_listener)
"""
    missing = unmatched_registrations(source)
    assert len(missing) == 1
    assert "_y" in missing[0]


def test_a_removal_in_a_sync_close_counts_too():
    source = """
class Tray:
    def __init__(self):
        self._x.listen(self._x_listener)

    def close(self):
        self._x.unlisten(self._x_listener)
"""
    assert unmatched_registrations(source) == []


# --- samples: nothing to check fails loudly ----------------------------------


def test_a_source_with_no_tray_class_raises():
    source = """
class Other:
    def __init__(self):
        self._x.listen(self._x_listener)

    async def close(self):
        self._x.unlisten(self._x_listener)
"""
    with pytest.raises(ValueError, match="Tray"):
        unmatched_registrations(source)


def test_a_tray_with_no_close_raises():
    source = """
class Tray:
    def __init__(self):
        self._x.listen(self._x_listener)
"""
    with pytest.raises(ValueError, match="close"):
        unmatched_registrations(source)


def test_a_tray_with_no_init_raises():
    source = """
class Tray:
    async def close(self):
        pass
"""
    with pytest.raises(ValueError, match="__init__"):
        unmatched_registrations(source)


def test_a_close_defined_outside_the_tray_class_does_not_count():
    source = """
class Tray:
    def __init__(self):
        self._x.listen(self._x_listener)

class Other:
    async def close(self):
        self._x.unlisten(self._x_listener)
"""
    with pytest.raises(ValueError, match="close"):
        unmatched_registrations(source)
