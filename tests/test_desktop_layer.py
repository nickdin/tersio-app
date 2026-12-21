"""The desktop layer is a boundary, not a folder (GitHub issue #98, ADR-0003).

Three things are held here.  Nothing above ``tersio/desktop/`` names a desktop
or reaches past the layer's surface; which desktop runs is decided from the
machine; and a machine offering none is a failure that says what was looked
for.  Nothing here reaches a real bus or a real desktop.

**The tree is read, not imported**, for the reason ``tests/surfaces.py``
gives: importing every module would load a real GTK library into the test
process, and an import proves nothing about what a file says.
"""
from __future__ import annotations

import ast
import asyncio
import inspect
import re
from pathlib import Path

import pytest
from dbus_fast import Message, MessageType

from tersio import desktop, single_instance
from tersio.desktop import Desktop, NoDesktop, detect
from tersio.desktop import kde
from tersio.desktop.kde import focus
from tersio.desktop.kde.deliver import Delivery
from tersio.desktop.kde.focus import FocusGuard
from tersio.desktop.portal_hotkeys import HotkeyListener

PACKAGE = Path(__file__).resolve().parents[1] / "tersio"
LAYER = PACKAGE / "desktop"

#: Words that name a desktop, a compositor, a portal interface or a desktop's
#: config file — the two desktops Tersio has implementations for, and their
#: parts.  Not a distribution (the key store's security trade names one, and
#: ADR-0002 is why) and not GNOME, which ADR-0003 rules out on a fact and which
#: the key store names only as one maker of the portable Secret Service.
#:
#: ``kde`` in any case is a leak — a pointer into ``tersio/desktop/kde/`` is a
#: caller that knows which desktop it is on — with one exception: the tray
#: protocol's own names, ``org.kde.StatusNotifierItem`` and
#: ``org.kde.StatusNotifierWatcher``, which every panel Tersio meets speaks
#: under that name (ADR-0003).
FORBIDDEN = re.compile(
    r"(?i:\bkde\b)(?!\.StatusNotifier)|\bPlasma\b|plasmashell|KWin|\bkwin|KRunner|krunner"
    r"|Hyprland|hyprland|hyprctl"
    r"|kglobalshortcutsrc|kglobalaccel"
    r"|org\.freedesktop\.portal\.|xdg-desktop-portal"
)

#: Modules outside the layer that may name a desktop anyway, each with why.
EXEMPT = {
    # GitHub issue #98, "What must not move": the systemd-scope re-launch is a
    # measurement of KDE (#5, #58) and runs before anything else — it decides
    # what the desktop thinks Tersio is called, which is not one of the
    # layer's four capabilities.
    "identity.py",
}


def _outside_the_layer() -> list[Path]:
    return sorted(
        path
        for path in PACKAGE.rglob("*")
        if path.suffix in (".py", ".js")
        and LAYER not in path.parents
        and "__pycache__" not in path.parts
    )


def test_nothing_above_the_layer_names_a_desktop() -> None:
    """The acceptance criterion as written: a leak is named by file and line."""
    leaks = [
        f"{path.relative_to(PACKAGE.parent)}:{number}: {match.group(0)}"
        for path in _outside_the_layer()
        if path.name not in EXEMPT
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        for match in [FORBIDDEN.search(line)]
        if match
    ]
    assert leaks == []


def test_the_leak_test_would_see_a_leak() -> None:
    """A guard that matches nothing passes for ever; prove this one bites."""
    for word in ("KWin", "kglobalshortcutsrc", "org.freedesktop.portal.RemoteDesktop",
                 "hyprctl", "on KDE", "Hyprland"):
        assert FORBIDDEN.search(word), word
    for word in ("org.kde.screensaver", "tersio/desktop/kde/focus.py", "tersio.desktop.kde"):
        assert FORBIDDEN.search(word), word
    assert not FORBIDDEN.search("org.kde.StatusNotifierItem")
    assert not FORBIDDEN.search("org.kde.StatusNotifierWatcher")


def _submodules_of_the_layer() -> set[str]:
    """Every module and package directly inside ``tersio/desktop/``, by name."""
    return {
        entry.stem if entry.is_file() else entry.name
        for entry in LAYER.iterdir()
        if (entry.suffix == ".py" or (entry.is_dir() and (entry / "__init__.py").exists()))
        and entry.name not in ("__init__.py", "__pycache__")
    }


def _package_of(path: Path) -> str:
    """The dotted package a module under ``tersio/`` lives in, for relative imports."""
    return ".".join(path.parent.relative_to(PACKAGE.parent).parts)


def _resolved(name: str, package: str) -> str | None:
    """``name`` as an absolute dotted name; ``None`` when it climbs out of the package."""
    dots = len(name) - len(name.lstrip("."))
    if not dots:
        return name
    base = package.split(".")
    if dots - 1 >= len(base):
        return None
    base = base[: len(base) - (dots - 1)]
    rest = name[dots:]
    return ".".join(base + ([rest] if rest else []))


def _string_arguments(call: ast.Call) -> tuple[str | None, str | None]:
    """The constant name and constant ``package`` a call to an import function passes."""
    def constant(node: ast.expr | None) -> str | None:
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None

    name = constant(call.args[0]) if call.args else None
    package = constant(call.args[1]) if len(call.args) > 1 else None
    for keyword in call.keywords:
        if keyword.arg == "package":
            package = constant(keyword.value)
        elif keyword.arg == "name" and name is None:
            name = constant(keyword.value)
    return name, package


def _imports_past_the_surface(source: str, submodules: set[str], package: str = "tersio") -> list[str]:
    """The ``tersio.desktop.<submodule>`` imports in ``source``, as written.

    Read from the syntax tree, so a parenthesised or multi-line import is seen
    as plainly as a one-line one, and a mention in a docstring or comment is
    not an import.  ``package`` is the dotted package the file lives in
    (``tersio`` for ``tersio/x.py``), which a relative import is resolved
    against.  Every spelling that counts, for a submodule ``x``: ``from
    tersio.desktop.x import …``, ``import tersio.desktop.x``, ``from
    tersio.desktop import x``, the same two ``from`` forms written relative
    (``from .desktop.x import …``, ``from .desktop import x``), and a call
    ``importlib.import_module("tersio.desktop.x")`` or ``__import__(…)`` whose
    name is a string constant (a ``".desktop.x"`` with a ``package`` constant
    included).  A name built at run time is not read.  The surface's own names
    (``from tersio.desktop import Delivery``) are not submodules and pass.
    """
    found: list[str] = []

    def past_the_surface(dotted: str | None) -> bool:
        parts = (dotted or "").split(".")
        return parts[:2] == ["tersio", "desktop"] and len(parts) > 2

    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if past_the_surface(alias.name):
                    found.append(f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = _resolved("." * node.level + (node.module or ""), package)
            written = "." * node.level + (node.module or "")
            if past_the_surface(module):
                found.append(f"from {written} import …")
            elif module == "tersio.desktop":
                found.extend(
                    f"from {written} import {alias.name}"
                    for alias in node.names
                    if alias.name in submodules
                )
        elif isinstance(node, ast.Call):
            function = node.func
            called = function.id if isinstance(function, ast.Name) else getattr(function, "attr", "")
            if called in ("import_module", "__import__"):
                name, imported_from = _string_arguments(node)
                if name is None:
                    continue
                dotted = _resolved(name, imported_from) if name.startswith(".") and imported_from else name
                if past_the_surface(dotted):
                    found.append(f"{called}({name!r})")
    return found


def test_nothing_above_the_layer_reaches_past_its_surface() -> None:
    """Every caller goes through ``tersio.desktop``, never a desktop's own code.

    Only the surface module may be imported from above.  An import of any
    submodule of ``tersio/desktop/`` — a desktop's own folder, the portal
    handshake, the drawing, the clipboard — would be a caller that picked a
    desktop for itself, which is the decision :func:`detect` owns.  The
    drawing is reached through :func:`tersio.desktop.sign_surface`,
    :func:`~tersio.desktop.box_surface` and
    :func:`~tersio.desktop.profile_window_surface`.
    """
    submodules = _submodules_of_the_layer()
    offenders = [
        f"{path.relative_to(PACKAGE.parent)}: {imported}"
        for path in _outside_the_layer()
        if path.suffix == ".py"
        for imported in _imports_past_the_surface(
            path.read_text(encoding="utf-8"), submodules, _package_of(path)
        )
    ]
    assert offenders == []


def test_the_surface_guard_sees_every_spelling_of_an_import_past_it() -> None:
    """A guard that matches nothing passes for ever; prove this one bites.

    Each spelling the ticket lists, for a submodule that is neither of the three
    the old pattern knew (``profile_window_gtk``, ``clipboard``), and the
    one-line and the parenthesised form of the third.
    """
    submodules = _submodules_of_the_layer()
    assert {"kde", "hyprland", "portal", "layershell", "profile_window_gtk", "clipboard"} <= submodules
    spellings = [
        "from tersio.desktop.profile_window_gtk import GtkProfileWindow",
        "def f():\n    from tersio.desktop.clipboard import copy  # noqa: PLC0415",
        "import tersio.desktop.profile_window_gtk",
        "import tersio.desktop.kde.focus as focus",
        "from tersio.desktop import clipboard",
        "from tersio.desktop import Delivery, clipboard",
        "from tersio.desktop import (\n    Delivery,\n    clipboard,\n)",
        "from tersio.desktop import (\n    Delivery,\n    layershell as drawing,\n)",
    ]
    for spelling in spellings:
        assert _imports_past_the_surface(spelling, submodules), spelling
    # Relative and string-named imports, from a module at ``tersio/<name>.py``
    # (#419).  Each is found by its own name for the file's package.
    relative_and_named = [
        "from .desktop.layershell import GtkSign",
        "from .desktop import layershell",
        "from .desktop import Delivery, clipboard",
        "from . import desktop\nfrom .desktop.kde import focus",
        "from tersio.desktop import (\n    Delivery,\n    layershell,\n)",
        'import importlib\nimportlib.import_module("tersio.desktop.layershell")',
        'from importlib import import_module\nimport_module("tersio.desktop.kde")',
        '__import__("tersio.desktop.kde")',
        'importlib.import_module(".desktop.layershell", "tersio")',
        'importlib.import_module(".desktop.layershell", package="tersio")',
    ]
    for spelling in relative_and_named:
        assert _imports_past_the_surface(spelling, submodules, package="tersio"), spelling
    # A module in a sub-package of tersio resolves one level deeper.
    assert _imports_past_the_surface(
        "from ..desktop import layershell", submodules, package="tersio.sub"
    )
    for allowed in (
        "from .desktop import Delivery",
        "from . import desktop",
        "from .other import thing",
        'importlib.import_module("tersio.box")',
        'importlib.import_module(name)',
        '__import__("os")',
    ):
        assert _imports_past_the_surface(allowed, submodules, package="tersio") == [], allowed
    for allowed in (
        "from tersio.desktop import Delivery",
        "from tersio.desktop import (\n    Delivery,\n    Desktop,\n    sign_surface,\n)",
        "from tersio.desktop import sign_surface, box_surface, profile_window_surface",
        "import tersio.desktop",
        "from tersio import desktop",
        'text = "from tersio.desktop.layershell import GtkSign"',
        '"""See :mod:`tersio.desktop.layershell`."""',
    ):
        assert _imports_past_the_surface(allowed, submodules) == [], allowed


def test_the_exemptions_are_still_needed() -> None:
    """An exemption nobody needs any more is a hole left open for the next leak."""
    for name in EXEMPT:
        assert FORBIDDEN.search((PACKAGE / name).read_text(encoding="utf-8")), name


# ---------------------------------------------------------------------------
# Choosing the desktop
# ---------------------------------------------------------------------------


class _Bus:
    """Answers ``NameHasOwner`` as told, and is enough of a bus to build on."""

    unique_name = ":1.42"

    def __init__(self, owned: set[str] | None = None, fail: Exception | None = None) -> None:
        self.owned = owned or set()
        self.fail = fail
        self.asked: list[str] = []
        self.handlers: list[object] = []

    async def call(self, message: Message) -> Message:
        if self.fail is not None:
            raise self.fail
        assert message.member == "NameHasOwner", message.member
        (name,) = message.body
        self.asked.append(name)
        return Message(
            message_type=MessageType.METHOD_RETURN,
            reply_serial=1,
            signature="b",
            body=[name in self.owned],
        )

    def add_message_handler(self, handler: object) -> None:
        self.handlers.append(handler)


@pytest.fixture(autouse=True)
def _not_on_hyprland(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests are about KDE and a bare machine; the host's own session is neither."""
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)


def test_kde_is_chosen_when_kwin_is_running() -> None:
    bus = _Bus(owned={focus.KWIN_BUS})

    found = asyncio.run(detect(bus))

    assert isinstance(found, Desktop)
    assert isinstance(found.focus, FocusGuard)
    assert isinstance(found.delivery, Delivery)
    listener = found.hotkeys(lambda *_: asyncio.sleep(0), None)
    assert isinstance(listener, HotkeyListener)
    assert bus.asked == [focus.KWIN_BUS]


def test_all_three_kde_capabilities_share_one_portal() -> None:
    """One bus, one place that knows how to listen on it (GitHub issue #55)."""
    found = asyncio.run(detect(_Bus(owned={focus.KWIN_BUS})))
    listener = found.hotkeys(lambda *_: asyncio.sleep(0), None)

    assert found.delivery._portal is found.signals
    assert listener._portal is found.signals


def test_a_machine_offering_no_known_desktop_is_a_named_failure() -> None:
    with pytest.raises(NoDesktop) as refused:
        asyncio.run(detect(_Bus(owned={"org.freedesktop.Notifications"})))

    assert kde.LOOKS_FOR in str(refused.value)
    assert focus.KWIN_BUS in str(refused.value)
    assert "docs/desktops.md" in str(refused.value)


def test_a_bus_that_cannot_answer_is_named_in_the_failure() -> None:
    """Never guessed as a desktop, and never swallowed into a bare 'not found'."""
    with pytest.raises(NoDesktop) as refused:
        asyncio.run(detect(_Bus(fail=RuntimeError("the bus went away"))))

    assert "the bus went away" in str(refused.value)
    assert kde.LOOKS_FOR in str(refused.value)


def test_the_choice_is_made_from_the_machine_and_nothing_else() -> None:
    """No setting can select a desktop, because none reaches the question."""
    assert list(inspect.signature(detect).parameters) == ["bus"]
    for path in LAYER.rglob("*.py"):
        if path.name == "__main__.py":
            # An entry point a person runs, not part of the choice.
            continue
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+tersio\.config\b", text, re.M), path


# ---------------------------------------------------------------------------
# What must not move
# ---------------------------------------------------------------------------


def test_the_single_instance_lock_is_defined_with_the_lock() -> None:
    """The name is the lock; the focus guard only borrows it (GitHub issue #98)."""
    source = (PACKAGE / "single_instance.py").read_text(encoding="utf-8")

    assert 'SERVICE_NAME = "org.tersio.FocusGuard"' in source
    assert focus.SERVICE_NAME is single_instance.SERVICE_NAME
    assert "SERVICE_NAME =" not in (LAYER / "kde" / "focus.py").read_text(encoding="utf-8")


def test_the_box_geometry_stays_above_the_layer() -> None:
    """Readable without starting GTK (GitHub issue #86)."""
    source = (PACKAGE / "box.py").read_text(encoding="utf-8")
    assert "import gi" not in source
    assert desktop.box_surface.__module__ == "tersio.desktop"


# ---------------------------------------------------------------------------
# The profile window's drawing is reached through the surface (GitHub issue #370)
# ---------------------------------------------------------------------------


@pytest.mark.real_window_builder
def test_the_profile_window_asks_the_surface_for_its_drawing(monkeypatch: pytest.MonkeyPatch) -> None:
    """``_import_window`` returns what ``profile_window_surface`` hands it, untouched."""
    from tersio import profile_window

    class Drawing:
        pass

    monkeypatch.setattr(desktop, "profile_window_surface", lambda: Drawing)

    assert profile_window._import_window() is Drawing


@pytest.mark.real_window_builder
@pytest.mark.parametrize("failure", [ImportError("no gi"), OSError("no library"), ValueError("no namespace")])
def test_a_surface_that_cannot_be_imported_becomes_the_windows_own_error(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    """The error keeps its fix and its cause, as it did when the import was inline."""
    from tersio import profile_window

    def refuse() -> type:
        raise failure

    monkeypatch.setattr(desktop, "profile_window_surface", refuse)

    with pytest.raises(profile_window.ProfileWindowError, match="run ./install.sh") as raised:
        profile_window._import_window()
    assert raised.value.__cause__ is failure


def test_importing_the_surface_loads_no_toolkit() -> None:
    """The accessor imports its drawing inside the function, so ``tersio.desktop`` stays light.

    A fresh interpreter records every import *attempted*, not only the ones that
    succeed: on a machine without GTK a module-level import fails and leaves
    nothing in ``sys.modules`` to find.
    """
    import subprocess
    import sys

    code = (
        "import sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "attempted = []\n"
        "class Recorder:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        attempted.append(name)\n"
        "sys.meta_path.insert(0, Recorder())\n"
        "import tersio.desktop as d\n"
        "assert callable(d.profile_window_surface)\n"
        "toolkit = [n for n in attempted if n == 'gi' or n.startswith('gi.')\n"
        "           or n in ('tersio.desktop.profile_window_gtk', 'tersio.desktop.history_page_gtk',\n"
        "                    'tersio.desktop.window_widgets_gtk', 'tersio.desktop.layershell',\n"
        "                    'tersio.desktop.instruction_field_gtk', 'tersio.desktop.revision_result_gtk')]\n"
        "assert toolkit == [], toolkit\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, str(PACKAGE.parent)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
