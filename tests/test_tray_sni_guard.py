"""The rule for ``tersio/tray_sni.py``'s bus methods, checked by reading them.

``dbus_fast`` decorates a service's methods, and a decorated method called from
Python runs its body and throws the return value away (``CLAUDE.md`` § Traps,
*The tray icon holds no logic*).  So nothing a decorated body computes can be
checked by a test that is not allowed to connect to the real session bus, and
the rule is that every such body hands its work to something plain, which is
what ``tests/test_tray_sni.py`` drives.

This file holds the checker for that rule.  It takes source text, so the rule
is shown to be able to fail on a sample written here as well as pass on the
real file.  It replaces a test that searched ``tray_sni.py`` for the word
"microphone": logic under any other name passed it.

What the checker accepts, per ``@method`` / ``@dbus_property`` function:

* a docstring, then exactly one statement: a ``return`` or a bare expression;
* optionally, before that statement, ``import`` lines — a deferred import
  decides nothing, and ``Title`` and ``ToolTip`` use one to avoid a circular
  import with ``tersio.tray``;
* the statement's value is a name, a constant, an attribute read, a list or
  tuple of those, or a call (awaited or not) of a name or an attribute whose
  arguments are themselves any of these. Anything else — arithmetic, a
  comparison, ``and`` / ``or``, ``x if y else z``, an f-string, an index, a
  comprehension, a lambda — is computing, and fails.
"""

from __future__ import annotations

import ast
from pathlib import Path

DECORATORS = {"method", "dbus_property"}

TRAY_SNI = Path(__file__).resolve().parent.parent / "tersio" / "tray_sni.py"


def _decorator_name(node: ast.expr) -> str | None:
    """The bare name of ``@name``, ``@name(...)`` or ``@module.name(...)``."""
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _is_plain(node: ast.expr) -> bool:
    """True when ``node`` only names, reads or hands over — never computes."""
    if isinstance(node, (ast.Constant, ast.Name)):
        return True
    if isinstance(node, ast.Attribute):
        return _is_plain(node.value)
    if isinstance(node, (ast.List, ast.Tuple)):
        return all(_is_plain(element) for element in node.elts)
    if isinstance(node, ast.Await):
        return _is_plain(node.value)
    if isinstance(node, ast.Call):
        return (
            isinstance(node.func, (ast.Name, ast.Attribute))
            and _is_plain(node.func)
            and all(_is_plain(argument) for argument in node.args)
            and all(_is_plain(keyword.value) for keyword in node.keywords)
        )
    return False


def _is_docstring(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
    )


def decorated_methods(source: str) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Every function in ``source`` decorated ``@method`` or ``@dbus_property``."""
    return [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(_decorator_name(d) in DECORATORS for d in node.decorator_list)
    ]


def breaches(source: str) -> list[str]:
    """One line per decorated function whose body is more than a hand-off."""
    found = []
    for function in decorated_methods(source):
        body = [s for s in function.body if not _is_docstring(s)]
        body = [s for s in body if not isinstance(s, (ast.Import, ast.ImportFrom))]
        where = f"{function.name} (line {function.lineno})"
        if len(body) != 1:
            found.append(f"{where}: {len(body)} statements, want exactly one")
            continue
        statement = body[0]
        if isinstance(statement, ast.Return):
            value = statement.value
        elif isinstance(statement, ast.Expr):
            value = statement.value
        else:
            found.append(f"{where}: a {type(statement).__name__} statement")
            continue
        if value is not None and not _is_plain(value):
            found.append(f"{where}: computes ({ast.unparse(value)})")
    return found


# ---------------------------------------------------------------------------
# The real file
# ---------------------------------------------------------------------------

def test_every_decorated_method_in_tray_sni_hands_its_work_on() -> None:
    assert breaches(TRAY_SNI.read_text()) == []


def test_the_checker_finds_the_methods_it_is_meant_to_judge() -> None:
    names = {f.name for f in decorated_methods(TRAY_SNI.read_text())}
    assert {"IconName", "ToolTip", "GetLayout", "Event", "AboutToShow"} <= names


# ---------------------------------------------------------------------------
# The checker can fail
# ---------------------------------------------------------------------------

def _sample(body: str, decorator: str = "@method()") -> str:
    indented = "\n".join("        " + line for line in body.splitlines())
    return f"class Sample:\n    {decorator}\n    def Thing(self):\n{indented}\n"


def test_a_method_holding_two_statements_fails() -> None:
    found = breaches(_sample("line = self._tray.tooltip\nreturn line"))
    assert len(found) == 1 and "2 statements" in found[0]


def test_a_computed_expression_fails() -> None:
    computed = [
        "return self._tray.a + self._tray.b",
        "return 'on' if self._tray.paused else 'off'",
        "return self._tray.a and self._tray.b",
        "return not self._tray.paused",
        "return f'{self._tray.name}!'",
        "return self._tray.lines[0]",
        "return [x for x in self._tray.lines]",
        "return layout(self._tray.a or 'default')",
    ]
    for line in computed:
        found = breaches(_sample(line))
        assert len(found) == 1 and "computes" in found[0], line


def test_a_property_and_an_async_method_are_judged_too() -> None:
    two = "line = 1\nreturn line"
    assert breaches(_sample(two, "@dbus_property(access=PropertyAccess.READ)"))
    assert breaches(_sample(two, "@dbus_fast.service.method()"))
    source = "class S:\n    @method()\n    async def Thing(self):\n        x = 1\n        await go(x)\n"
    assert breaches(source)


def test_a_control_flow_statement_fails() -> None:
    assert breaches(_sample("if self._tray.paused:\n    return 'a'"))


def test_undecorated_functions_and_signals_are_not_judged() -> None:
    source = (
        "def plain(x):\n    y = x + 1\n    return y\n"
        "class S:\n    @signal()\n    def Changed(self):\n        a = 1\n        return [a]\n"
    )
    assert breaches(source) == []


def test_the_shapes_tray_sni_uses_pass() -> None:
    passing = [
        "return 'ltr'",
        "return []",
        "return True",
        "return None",
        "return self._tray.icon_name",
        "return tooltip_value(self._tray.icon_name, TITLE, self._tray.tooltip)",
        "return group_properties(self._tray.menu(), ids)",
        "await handle_event(self._tray, item_id, event_id)",
        "return await handle_about_to_show(self._tray)",
        '"""A docstring."""\nreturn True',
        "from tersio.tray import TITLE\nreturn TITLE",
    ]
    for body in passing:
        assert breaches(_sample(body)) == [], body
