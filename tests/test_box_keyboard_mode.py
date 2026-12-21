"""#444: on Hyprland the box takes the keyboard on demand, on KDE exclusively.

While a box held ``KeyboardMode.EXCLUSIVE`` on Hyprland, no click and no pointer
movement reached any other window.  ``ON_DEMAND`` still takes the keyboard when
the surface *maps*, so the box keeps its "typing works without a click", but
only on a surface that is newly mapped: a box shown on a window that is still
mapped (during the previous box's fade-out, or replacing a standing box) has to
be mapped again to take it.

Three seams, all called rather than read:

* each desktop's implementation says what its box asks for
  (:attr:`tersio.desktop.Desktop.box_keyboard_on_demand`);
* :func:`tersio.desktop.detect` remembers the answer and
  :func:`tersio.desktop.box_surface` hands out the class that asks for it, and
  a machine that was never detected gets the exclusive one (*unknown is not
  Hyprland*);
* the real ``GtkBox`` methods, cut out of the drawing and run over the fake
  widgets of ``tests/test_abandoned_draw_restores.py``, which record every call.
"""

from __future__ import annotations

import ast
import dataclasses
import asyncio
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from test_abandoned_draw_restores import _DRAWING, _buttons, _real_drawing

from tersio import box, desktop
from tersio.desktop import hyprland, kde


# ---------------------------------------------------------------------------
# The drawing, run over fake widgets that keep a log
# ---------------------------------------------------------------------------


def _logged_drawing(*, on_demand: bool):  # noqa: ANN202
    """The real ``GtkBox`` methods; every window call lands in ``log``."""
    drawing, window = _real_drawing()
    log: list[str] = []
    layer_shell = drawing._show_now.__globals__["Gtk4LayerShell"]
    layer_shell.KeyboardMode.ON_DEMAND = "ON_DEMAND"

    def set_keyboard_mode(win, mode) -> None:  # noqa: ANN001
        win.keyboard = mode
        log.append(f"keyboard {mode}")

    layer_shell.set_keyboard_mode.side_effect = set_keyboard_mode
    real_present, real_set_visible = window.present, window.set_visible

    def present() -> None:
        log.append("present")
        real_present()

    def set_visible(visible: bool) -> None:
        log.append(f"visible {visible}")
        real_set_visible(visible)

    window.present, window.set_visible = present, set_visible
    if on_demand:
        drawing._keyboard_on_demand = True
    return drawing, window, log


def _show(drawing, text: str = "text") -> None:  # noqa: ANN001
    drawing._show_now(text, "note", None, _buttons(text), box.ShowTicket())


def _real_on_demand_drawing():  # noqa: ANN202
    """The real ``GtkBoxOnDemand``: ``GtkBox``'s methods plus its own class body.

    ``_real_drawing`` cuts ``GtkBox``'s methods out of the source; this adds a
    subclass made of the assignments in ``GtkBoxOnDemand``'s class body, read
    from the same source, so the flag the desktop hands out is the one in the
    file and not one a test set on the instance.
    """
    base, window = _real_drawing()
    source = _DRAWING.read_text(encoding="utf-8")
    cls = next(
        item
        for item in ast.parse(source).body
        if isinstance(item, ast.ClassDef) and item.name == "GtkBoxOnDemand"
    )
    own = [item for item in cls.body if isinstance(item, (ast.Assign, ast.AnnAssign))]
    namespace = {"Drawing": type(base)}
    exec(  # noqa: S102
        compile(
            ast.unparse(
                ast.Module(
                    body=[
                        ast.ClassDef(
                            name="OnDemand",
                            bases=[ast.Name("Drawing", ast.Load())],
                            keywords=[],
                            body=own or [ast.Pass()],
                            decorator_list=[],
                            type_params=[],
                        )
                    ],
                    type_ignores=[],
                )
            ),
            str(_DRAWING),
            "exec",
        ),
        namespace,
    )
    drawing = namespace["OnDemand"]()
    drawing.__dict__.update(base.__dict__)
    return drawing, window


@pytest.mark.parametrize(
    ("real_class", "asked"), [("GtkBoxOnDemand", "ON_DEMAND"), ("GtkBox", "EXCLUSIVE")]
)
def test_the_real_box_classes_ask_for_the_mode_they_are_named_for(
    real_class: str, asked: str
) -> None:
    """Nothing is set on the instance: the class body in the source decides."""
    if real_class == "GtkBoxOnDemand":
        drawing, window = _real_on_demand_drawing()
    else:
        drawing, window = _real_drawing()
    layer_shell = drawing._show_now.__globals__["Gtk4LayerShell"]
    layer_shell.KeyboardMode.ON_DEMAND = "ON_DEMAND"
    layer_shell.set_keyboard_mode.side_effect = lambda win, mode: setattr(
        win, "keyboard", mode
    )
    _show(drawing)
    assert window.keyboard == asked


@pytest.mark.parametrize(
    ("on_demand", "asked"), [(True, "ON_DEMAND"), (False, "EXCLUSIVE")]
)
def test_a_shown_box_asks_for_the_mode_its_desktop_chose(
    on_demand: bool, asked: str
) -> None:
    drawing, window, log = _logged_drawing(on_demand=on_demand)
    _show(drawing)
    assert log == [f"keyboard {asked}", "present"]
    assert window.keyboard == asked
    assert "keyboard EXCLUSIVE" not in log or not on_demand


@pytest.mark.parametrize("on_demand", [True, False])
def test_hiding_drops_the_keyboard_before_the_window_goes_down(
    on_demand: bool,
) -> None:
    drawing, window, log = _logged_drawing(on_demand=on_demand)
    _show(drawing)
    log.clear()
    drawing._hide_now()
    assert log == ["keyboard NONE", "visible False"]
    assert window.keyboard == "NONE"


def _fading(drawing) -> list:  # noqa: ANN001
    """A leave that waits: the box has dropped to NONE and is still mapped."""
    waiting: list = []
    drawing._motion = SimpleNamespace(
        arriving=lambda animate: None,
        leave=lambda animate, finish: waiting.append(finish),
        end_the_other_leaves=lambda: None,  # no other surface here (#444)
    )
    return waiting


def test_a_box_shown_during_the_fade_out_is_mapped_again_on_hyprland() -> None:
    """The mode change alone does not focus a surface that is already mapped."""
    drawing, window, log = _logged_drawing(on_demand=True)
    waiting = _fading(drawing)
    _show(drawing, "first")
    drawing._hide_now()
    assert window.visible and window.keyboard == "NONE" and waiting
    log.clear()

    _show(drawing, "second")

    assert log == ["visible False", "keyboard ON_DEMAND", "present"], (
        "a surface that stays mapped is not focused by a mode change"
    )
    assert window.visible and window.keyboard == "ON_DEMAND"


def test_a_box_replacing_a_standing_box_is_mapped_again_on_hyprland() -> None:
    """The user clicked elsewhere, so the standing box no longer has the keys."""
    drawing, window, log = _logged_drawing(on_demand=True)
    _show(drawing, "first")
    log.clear()

    _show(drawing, "second")

    assert log == ["visible False", "keyboard ON_DEMAND", "present"]
    assert drawing._text.get_buffer().text == "second"


def test_a_box_shown_during_the_fade_out_is_not_remapped_on_kde() -> None:
    """KDE keeps today's behaviour exactly: a mode change on a mapped window."""
    drawing, window, log = _logged_drawing(on_demand=False)
    _fading(drawing)
    _show(drawing, "first")
    drawing._hide_now()
    log.clear()

    _show(drawing, "second")

    assert log == ["keyboard EXCLUSIVE", "present"]


def test_a_first_box_is_not_remapped_on_hyprland() -> None:
    """Nothing is mapped yet, so there is nothing to map again."""
    drawing, window, log = _logged_drawing(on_demand=True)
    _show(drawing)
    assert "visible False" not in log


def test_a_remapped_box_whose_draw_fails_leaves_the_standing_box_up() -> None:
    """The remap hides the window first; a failing draw must not leave it hidden."""
    drawing, window, log = _logged_drawing(on_demand=True)
    _show(drawing, "first")
    real_present = window.present
    calls = {"n": 0}

    def present_fails_once() -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("the compositor refused")
        real_present()

    window.present = present_fails_once
    _show(drawing, "second")
    assert window.visible, "the standing box is gone with the remap"
    assert drawing._text.get_buffer().text == "first"


# ---------------------------------------------------------------------------
# Which mode comes from the detected desktop
# ---------------------------------------------------------------------------


def test_each_desktop_says_what_its_box_asks_for() -> None:
    assert hyprland.build(MagicMock()).box_keyboard_on_demand is True
    assert kde.build(MagicMock()).box_keyboard_on_demand is False


@pytest.fixture
def stub_drawing(monkeypatch):  # noqa: ANN001, ANN201
    """A stand-in for the GTK module, which cannot be imported here."""
    module = types.ModuleType("tersio.desktop.layershell")

    class GtkBox:
        pass

    class GtkBoxOnDemand(GtkBox):
        pass

    module.GtkBox, module.GtkBoxOnDemand = GtkBox, GtkBoxOnDemand
    monkeypatch.setitem(sys.modules, "tersio.desktop.layershell", module)
    monkeypatch.setattr(desktop, "_box_keyboard_on_demand", False)
    return module


def _detected(monkeypatch, implementation) -> None:  # noqa: ANN001
    monkeypatch.setattr(desktop, "_implementations", lambda: (implementation,))
    asyncio.run(desktop.detect(MagicMock()))


class _Offers:
    LOOKS_FOR = "a stub desktop"

    def __init__(self, built) -> None:  # noqa: ANN001
        self._built = built

    async def offered(self, bus) -> bool:  # noqa: ANN001
        return True

    def build(self, bus):  # noqa: ANN001, ANN201
        return self._built


def test_the_class_handed_out_follows_the_detected_desktop(
    monkeypatch, stub_drawing  # noqa: ANN001
) -> None:
    _detected(monkeypatch, _Offers(hyprland.build(MagicMock())))
    assert desktop.box_surface() is stub_drawing.GtkBoxOnDemand
    _detected(monkeypatch, _Offers(kde.build(MagicMock())))
    assert desktop.box_surface() is stub_drawing.GtkBox


def test_a_desktop_that_was_never_detected_keeps_the_exclusive_box(
    stub_drawing,  # noqa: ANN001
) -> None:
    """Unknown is not Hyprland (``CLAUDE.md`` § Delivering text)."""
    assert desktop.box_surface() is stub_drawing.GtkBox


def test_a_remapped_box_whose_draw_and_restore_both_fail_stays_down() -> None:
    """#481: a standing box that cannot be put back is taken down, and stays so.

    The remap hides the window first; the draw raises; putting the standing box
    back raises too, so it is taken down and the presenter is told.  The window
    must not be presented again after that: it would be an empty box nobody can
    press, which the presenter believes is gone.
    """
    drawing, window, log = _logged_drawing(on_demand=True)
    gone: list[str] = []
    standing_buttons = dataclasses.replace(
        _buttons("first"), gone=lambda: gone.append("gone") or log.append("gone")
    )
    drawing._show_now("first", "note", None, standing_buttons, box.ShowTicket())

    real_present = window.present
    calls = {"n": 0}

    def present_fails_once() -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("the compositor refused")
        real_present()

    window.present = present_fails_once

    class _TextBufferThatRefusesTheRestore:
        """The new text goes in; putting the old text back raises."""

        def __init__(self, inner) -> None:  # noqa: ANN001
            self._inner = inner
            self.sets = 0

        def set_text(self, text: str) -> None:
            self.sets += 1
            if self.sets == 2:
                raise RuntimeError("the text view refused")
            self._inner.set_text(text)

        def __getattr__(self, name: str):  # noqa: ANN204
            return getattr(self._inner, name)

    real_buffer = drawing._text.get_buffer()
    refusing = _TextBufferThatRefusesTheRestore(real_buffer)
    drawing._text.get_buffer = lambda: refusing

    _show(drawing, "second")

    assert gone == ["gone"], "the presenter was not told the box went down"
    assert not window.visible, "an empty box was shown again after it went down"
    after_gone = log[log.index("gone"):]
    assert "present" not in after_gone
