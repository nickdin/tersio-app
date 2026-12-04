"""Every stand-in for the daemon's screen and recorder accepts ``level=`` (GitHub issue #463).

#403 hands the one :class:`~tersio.microphone_level.MicrophoneLevel` to
``Recorder(level=...)`` and through ``overlay.wrap(level=...)`` to the sign.
Every test that runs the daemon past those two puts a stand-in in place of
the daemon's ``Recorder`` or the overlay's ``wrap``, and a stand-in written before
#403 refuses the keyword only when a run reaches it: a ``TypeError`` out of a
daemon task, far from the stand-in that caused it.

This guard reads every ``setattr`` in ``tests/`` that replaces one of those
names (the daemon's ``Recorder``, the daemon's whole overlay — whose ``wrap`` is
then the stand-in — and the overlay's ``wrap``, as an attribute call or a dotted
string),
finds the function, class or object it puts there, and calls its signature with
``level=MicrophoneLevel()``.  It fails naming each stand-in that refuses.
A stand-in it cannot find is named too: a guard that skips what it cannot read
guards nothing.

It reads the tests as text to *find* the stand-ins, and calls each one's own
parameters to judge it (the signature is rebuilt from the stand-in's syntax tree
with an empty body, so no stand-in's body, and nothing it closes over, runs).
"""

from __future__ import annotations

import ast
from pathlib import Path

from tersio.microphone_level import MicrophoneLevel

TESTS = Path(__file__).resolve().parent

#: The daemon module's name, kept out of the stand-in sources below as a
#: literal: ``tests/test_box.py`` and ``tests/test_profile_window.py`` read any
#: file that spells out how the daemon's overlay is replaced as a test that runs
#: the daemon, and would then demand that this file replace the box and the
#: profile window too.  This file runs no daemon; it only reads other files.
_D = "daemon"

#: Which attribute of which module a stand-in replaces, and how it is called:
#: ``"call"`` is a callable taking ``level=``; ``"object"`` is an object whose
#: ``wrap`` method takes it.
_TARGETS = {
    ("daemon", "Recorder"): "call",
    ("daemon", "overlay"): "object",
    (f"{_D}.overlay", "wrap"): "call",
    ("overlay", "wrap"): "call",
    ("tersio.daemon", "Recorder"): "call",
    ("tersio.daemon", "overlay"): "object",
    ("tersio.overlay", "wrap"): "call",
}


def _dotted(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _dotted(node.value)
        return None if inner is None else f"{inner}.{node.attr}"
    return None


def _replacement(call: ast.Call) -> tuple[str, ast.AST] | None:
    """``(kind, stand-in node)`` when *call* is a ``setattr`` replacing a watched name."""
    if not (isinstance(call.func, ast.Attribute) and call.func.attr == "setattr"):
        return None
    args = call.args
    if len(args) == 2 and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
        module, _, name = args[0].value.rpartition(".")
        value = args[1]
    elif len(args) == 3 and isinstance(args[1], ast.Constant) and isinstance(args[1].value, str):
        module, name, value = _dotted(args[0]), args[1].value, args[2]
    else:
        return None
    kind = _TARGETS.get((module, name))
    return None if kind is None else (kind, value)


class _Index:
    """Every function, class and plain assignment in ``tests/``, by name."""

    def __init__(self) -> None:
        self.trees: dict[Path, ast.Module] = {}
        for path in sorted(TESTS.glob("*.py")):
            if path.name != Path(__file__).name:
                self.trees[path] = ast.parse(path.read_text(encoding="utf-8"), str(path))

    def named(self, name: str, near: Path) -> list[ast.AST]:
        """What *name* is, in the file *near* first and then in the rest of ``tests/``."""
        for path in [near, *self.trees]:
            found = [
                node
                for node in ast.walk(self.trees[path])
                if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                    and node.name == name)
                or (isinstance(node, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == name for t in node.targets))
            ]
            if found:
                return found
        return []


def _signature_takes_level(arguments: ast.arguments) -> bool:
    """Call a function with exactly these parameters, empty-bodied, with ``level=``."""
    bare = ast.arguments(
        posonlyargs=arguments.posonlyargs,
        args=arguments.args,
        vararg=arguments.vararg,
        kwonlyargs=arguments.kwonlyargs,
        kw_defaults=[None if d is None else ast.Constant(None) for d in arguments.kw_defaults],
        kwarg=arguments.kwarg,
        defaults=[ast.Constant(None) for _ in arguments.defaults],
    )
    function = ast.FunctionDef(
        name="stand_in", args=bare, body=[ast.Pass()], decorator_list=[], returns=None,
        type_comment=None, type_params=[],
    )
    module = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
    namespace: dict[str, object] = {}
    exec(compile(module, "<stand-in>", "exec"), namespace)  # noqa: S102 — a body of `pass`
    stand_in = namespace["stand_in"]
    # Every positional parameter without a default is given None (a method's
    # ``self`` and a wrap's presenter included); ``level`` goes by keyword.
    positional = [a for a in [*bare.posonlyargs, *bare.args] if a.arg != "level"]
    filled = [None] * max(len(positional) - len(bare.defaults), 0)
    try:
        stand_in(*filled, level=MicrophoneLevel())  # type: ignore[operator]
    except TypeError:
        return False
    return True


class _Unreadable(Exception):
    """A stand-in this guard cannot find the parameters of."""


def _callable_accepts(node: ast.AST, index: _Index, near: Path, seen: frozenset[str] = frozenset()) -> bool:
    """Whether calling what *node* evaluates to with ``level=`` is accepted."""
    if isinstance(node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)):
        return _signature_takes_level(node.args)
    if isinstance(node, ast.ClassDef):
        return _class_accepts(node, index, near, seen)
    if isinstance(node, ast.Name):
        definitions = index.named(node.id, near)
        if not definitions:
            raise _Unreadable(f"nothing named {node.id!r} in tests/")
        values = [d.value if isinstance(d, ast.Assign) else d for d in definitions]
        return all(_callable_accepts(v, index, near, seen) for v in values)
    raise _Unreadable(f"a {type(node).__name__}: {ast.unparse(node)[:60]}")


def _class_accepts(node: ast.ClassDef, index: _Index, near: Path, seen: frozenset[str]) -> bool:
    """A class is called with ``level=``: its ``__init__`` decides, else its base's."""
    for item in node.body:
        if isinstance(item, ast.FunctionDef) and item.name == "__init__":
            return _signature_takes_level(item.args)
    for base in node.bases:
        if isinstance(base, ast.Name) and base.id not in seen:
            for definition in index.named(base.id, near):
                if isinstance(definition, ast.ClassDef):
                    return _class_accepts(definition, index, near, seen | {base.id})
    return False  # object.__init__ takes no keyword


def _object_wrap_accepts(node: ast.AST, index: _Index, near: Path) -> bool:
    """An object put in place of the daemon's overlay: its ``wrap`` takes ``level=``."""
    if isinstance(node, ast.Call):
        name = _dotted(node.func)
        if name is not None and name.split(".")[-1] == "SimpleNamespace":
            for keyword in node.keywords:
                if keyword.arg == "wrap":
                    return _callable_accepts(keyword.value, index, near)
            raise _Unreadable("a SimpleNamespace with no wrap")
        return _object_wrap_accepts(node.func, index, near)
    if isinstance(node, ast.Name):
        definitions = index.named(node.id, near)
        if not definitions:
            raise _Unreadable(f"nothing named {node.id!r} in tests/")
        return all(
            _object_wrap_accepts(d.value if isinstance(d, ast.Assign) else d, index, near)
            for d in definitions
        )
    if isinstance(node, ast.ClassDef):
        for item in node.body:
            if isinstance(item, ast.FunctionDef) and item.name == "wrap":
                return _signature_takes_level(item.args)
        raise _Unreadable(f"class {node.name} has no wrap")
    raise _Unreadable(f"a {type(node).__name__}: {ast.unparse(node)[:60]}")


def _verdicts(index: _Index) -> list[tuple[str, int, str, str]]:
    """``(file, line, stand-in, verdict)`` for every watched replacement in the index."""
    found: list[tuple[str, int, str, str]] = []
    for path, tree in index.trees.items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            replacement = _replacement(node)
            if replacement is None:
                continue
            kind, value = replacement
            try:
                accepted = (
                    _callable_accepts(value, index, path)
                    if kind == "call"
                    else _object_wrap_accepts(value, index, path)
                )
                verdict = "ok" if accepted else "refuses level="
            except _Unreadable as why:
                verdict = f"unreadable: {why}"
            found.append((path.name, node.lineno, ast.unparse(value)[:50], verdict))
    return found


def _on_source(source: str) -> list[tuple[str, int, str, str]]:
    """The verdicts for one piece of test source, as if it were the whole suite."""
    index = _Index.__new__(_Index)
    index.trees = {Path("synthetic.py"): ast.parse(source)}
    return _verdicts(index)


# ---------------------------------------------------------------------------
# The guard, on the suite
# ---------------------------------------------------------------------------


def test_every_stand_in_for_the_recorder_and_the_screen_accepts_the_level() -> None:
    verdicts = _verdicts(_Index())
    assert verdicts, "the guard found no stand-in at all: it is not reading the suite"
    bad = [v for v in verdicts if v[3] != "ok"]
    assert not bad, "stand-ins that refuse or hide `level=`:\n" + "\n".join(
        f"  tests/{name}:{line}  {value}  -> {verdict}" for name, line, value, verdict in bad
    )


# ---------------------------------------------------------------------------
# The guard, on stand-ins written for it
# ---------------------------------------------------------------------------


def test_a_lambda_without_the_catch_all_is_refused() -> None:
    [(_, _, _, verdict)] = _on_source(
        f'monkeypatch.setattr({_D}.overlay, "wrap", lambda inner: inner)\n'
    )
    assert verdict == "refuses level="


def test_a_lambda_with_the_catch_all_or_the_keyword_is_accepted() -> None:
    verdicts = _on_source(
        f'monkeypatch.setattr({_D}.overlay, "wrap", lambda inner, **_: inner)\n'
        'monkeypatch.setattr(daemon, "Recorder", lambda **_kwargs: None)\n'
        'monkeypatch.setattr(overlay, "wrap", lambda inner, *, level=None: inner)\n'
    )
    assert [v[3] for v in verdicts] == ["ok", "ok", "ok"]


def test_a_function_defined_in_the_test_is_judged_by_its_parameters() -> None:
    source = (
        "def test_x(monkeypatch):\n"
        "    def old_wrap(inner):\n"
        "        return inner\n"
        f'    monkeypatch.setattr({_D}.overlay, "wrap", old_wrap)\n'
        "    def new_wrap(inner, **kwargs):\n"
        "        return inner\n"
        f'    monkeypatch.setattr({_D}.overlay, "wrap", new_wrap)\n'
    )
    assert [v[3] for v in _on_source(source)] == ["refuses level=", "ok"]


def test_a_recorder_class_is_judged_by_its_init() -> None:
    source = (
        "class Old:\n"
        "    def __init__(self, fallback=None): ...\n"
        "class New:\n"
        "    def __init__(self, **kwargs): ...\n"
        "class Bare: ...\n"
        'monkeypatch.setattr(daemon, "Recorder", Old)\n'
        'monkeypatch.setattr(daemon, "Recorder", New)\n'
        'monkeypatch.setattr(daemon, "Recorder", Bare)\n'
    )
    assert [v[3] for v in _on_source(source)] == ["refuses level=", "ok", "refuses level="]


def test_an_object_put_in_place_of_the_overlay_is_judged_by_its_wrap() -> None:
    source = (
        "class Old:\n"
        "    @staticmethod\n"
        "    def wrap(presenter): ...\n"
        "class New:\n"
        "    @staticmethod\n"
        "    def wrap(presenter, **_): ...\n"
        f'monkeypatch.setattr({_D}, "overlay", Old())\n'
        f'monkeypatch.setattr({_D}, "overlay", New())\n'
    )
    assert [v[3] for v in _on_source(source)] == ["refuses level=", "ok"]


def test_the_dotted_string_form_is_read_too() -> None:
    [(_, _, _, verdict)] = _on_source(
        'monkeypatch.setattr("tersio.daemon.Recorder", lambda: None)\n'
    )
    assert verdict == "refuses level="


def test_a_stand_in_the_guard_cannot_find_is_named_not_skipped() -> None:
    [(_, _, _, verdict)] = _on_source(
        'monkeypatch.setattr(daemon, "Recorder", made.recorder)\n'
    )
    assert verdict.startswith("unreadable")


def test_a_replacement_of_anything_else_is_not_the_guards_business() -> None:
    assert _on_source('monkeypatch.setattr(daemon, "Notifier", lambda bus: None)\n') == []
