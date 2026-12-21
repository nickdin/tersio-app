"""The History page's whole widget tree, held to the one drawn before its code
moved out of the profile window's module (GitHub issue #595).

The drawing runs against the stand-in toolkit of
``tests/test_profile_window_drawing_stubbed.py``, in a subprocess, and every
widget under the History page is written down as one line: its class, its words,
its style classes, and, for a box, how it stacks and its spacing.  Indentation is
nesting, so order is held too.  The rows are fixed, with fixed times: one that
can still be edited, one past its hour (shown as playing), one with a heard line
(with a play that failed) and one whose recording is gone.

``tests/goldens/595-history-page-tree.txt`` was written from the drawing as it
was before the move.  A change to what the page draws is meant to change that
file, in the commit that makes the change.  The stand-in has no layout, so this
says nothing about how the page looks on a screen.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from test_profile_window_drawing_stubbed import (
    _CHILD,
    MEMORY_CEILING_BYTES,
    ROOT,
    TIMEOUT_SECONDS,
)

GOLDEN = Path(__file__).resolve().parent / "goldens" / "595-history-page-tree.txt"

_RUN_LINE = re.search(r"\n# -+ the run\n", _CHILD)
assert _RUN_LINE is not None, (
    "tests/test_profile_window_drawing_stubbed.py lost its 'the run' line, where "
    "this file takes its fakes from"
)
_FAKES = _CHILD[: _RUN_LINE.start()]

_SCENARIO = r'''
from datetime import datetime, timedelta, timezone

from tersio import history as H
from tersio import history_window as HW
from tersio.desktop.profile_window_gtk import GtkProfileWindow  # noqa: E402


class SearchEntry(Entry):
    pass


class Frame(Widget):
    pass


Gtk.SearchEntry = SearchEntry
Gtk.Frame = Frame
SelectionMode.NONE = "none"
Stack.get_visible_child_name = lambda self: self.props.get("set_visible_child_name")
Window.get_visible = lambda self: True
Window.get_focus = lambda self: None

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)


def row(n, *, age, fresh, recording, heard=None, language="sv", mode="cleaned"):
    return H.HistoryRow(
        stamp="stamp-%d" % n, when=NOW - timedelta(minutes=age), text="text %d" % n,
        language=language, mode=mode, judgment="unjudged", fresh=fresh, late=False,
        audio_path="/nowhere/%d.wav" % n, recording=recording, heard=heard,
    )


ROWS = (
    row(1, age=1, fresh=True, recording=True),
    row(2, age=200, fresh=False, recording=True, language="sv → en", mode="translated"),
    row(3, age=5, fresh=True, recording=True, heard="what was heard"),
    row(4, age=10, fresh=True, recording=False, mode="raw"),
)


class FakePart:
    def watch(self, listener):
        pass

    def snapshot(self):
        return HW.HistorySnapshot(
            view=H.HistoryView(rows=ROWS, total=len(ROWS)),
            filter=H.Filter(), notice="a notice", problem="a problem", judging=True,
            playing="stamp-2", play_failure=("stamp-3", "it would not play"),
        )

    def showing(self, flag):
        pass


editor = FakeEditor()
drawing = GtkProfileWindow(editor)
drawing.attach_history(FakePart())
drawing.show_history(editor.content)
(window,) = [w for w in CREATED if isinstance(w, Window)]


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


(parts,) = [
    s for s in walk(window)
    if isinstance(s, Stack) and [n for n, _ in getattr(s, "names", [])][:1] == ["profiles"]
]


def describe(widget):
    said = [type(widget).__name__]
    if isinstance(widget, Label):
        said.append(repr(widget.text))
    if isinstance(widget, TextView):
        said.append(repr(widget.buffer.text))
    if isinstance(widget, Entry):
        said.append("placeholder=%r" % widget.props.get("set_placeholder_text"))
    if isinstance(widget, DropDown):
        said.append("choices=%r" % widget.strings)
    css = [args[0] for name, args in widget.calls if name == "add_css_class"]
    if css:
        said.append("css=%r" % css)
    orientation = widget.props.get("set_orientation", widget.props.get("orientation"))
    if orientation is not None:
        said.append("orientation=%s" % orientation)
    if "spacing" in widget.props:
        said.append("spacing=%s" % widget.props["spacing"])
    if widget.props.get("set_visible") is False:
        said.append("hidden")
    return " ".join(said)


def tree(widget, depth=0):
    yield "  " * depth + describe(widget)
    for child in widget.children:
        yield from tree(child, depth + 1)


sys.stdout.write("\n".join(tree(parts.children[1])) + "\n")
'''


def _drawn_tree() -> str:
    done = subprocess.run(
        [sys.executable, "-I", "-c", _FAKES + _SCENARIO, str(ROOT), str(MEMORY_CEILING_BYTES)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert done.returncode == 0, (
        f"the stubbed history drawing failed ({done.returncode}):\n{done.stderr[-3000:]}"
    )
    return done.stdout


def test_guard_the_history_page_draws_the_tree_it_drew_before_the_split() -> None:
    """Red if the page gains, loses or reorders a widget, changes a word or a
    style class, or a box takes another spacing, as moving the drawing with the
    wrong constant would."""
    assert _drawn_tree() == GOLDEN.read_text(encoding="utf-8")
