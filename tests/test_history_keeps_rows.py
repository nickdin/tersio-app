"""A History redraw keeps the rows that still show the same thing (GitHub issue #581).

The real drawing runs against the stand-in toolkit of
``tests/test_profile_window_drawing_stubbed.py``, in a child process.  Each part
of the scenario opens a window of its own over a part whose snapshot the
scenario sets, redraws it and reads which widgets are the same objects as before.
The stand-in has no layout and no real keyboard, so scrolling and the focus on a
button are the laptop's to check.
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tests.test_history_window import _FAKES
from tests.test_profile_window_drawing_stubbed import (
    MEMORY_CEILING_BYTES,
    ROOT,
    TIMEOUT_SECONDS,
)

_SCENARIO = r'''
import dataclasses, json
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

FOCUS = {"widget": None}
PLACED = []  # every cursor the drawing placed
Window.get_focus = lambda self: FOCUS["widget"]
TextView.grab_focus = lambda self: FOCUS.__setitem__("widget", self)
TextBuffer.cursor = 0
TextBuffer.place_cursor = lambda self, where: PLACED.append(where)
TextBuffer.get_property = lambda self, name: self.cursor

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)


def row(n, **changes):
    made = H.HistoryRow(
        stamp="stamp-%d" % n, when=NOW - timedelta(minutes=n), text="text %d" % n,
        language="sv", mode="cleaned", judgment="unjudged", fresh=True, late=False,
        audio_path="/nowhere/%d.wav" % n, recording=True, heard=None,
    )
    return dataclasses.replace(made, **changes)


class FakePart:
    def __init__(self, rows):
        self.rows = rows
        self.notice = None
        self.judging = True
        self.playing = None
        self.play_failure = None
        self.during = []  # run once each, inside a snapshot

    def watch(self, listener):
        self.announce = listener

    def snapshot(self):
        while self.during:
            self.during.pop()()
        return HW.HistorySnapshot(
            view=H.HistoryView(rows=tuple(self.rows), total=len(self.rows)),
            filter=H.Filter(), notice=self.notice, problem=None, judging=self.judging,
            playing=self.playing, play_failure=self.play_failure,
        )

    def showing(self, flag):
        pass


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


def find(root, kind):
    return [w for w in walk(root) if type(w).__name__ == kind]


class Opened:
    """One window at the History over a part of its own."""

    def __init__(self, *numbers_or_rows, **state):
        self.part = FakePart([row(n) if isinstance(n, int) else n for n in numbers_or_rows])
        # What the part holds at the first drawing, besides its rows.
        for name, value in state.items():
            setattr(self.part, name, value)
        editor = FakeEditor()
        self.drawing = GtkProfileWindow(editor)
        self.drawing.attach_history(self.part)
        before = len(CREATED)
        self.drawing.show_history(editor.content)
        (window,) = [w for w in CREATED[before:] if isinstance(w, Window)]
        (parts,) = [
            s for s in walk(window)
            if isinstance(s, Stack) and [n for n, _ in getattr(s, "names", [])][:1] == ["profiles"]
        ]
        self.page = parts.children[1]
        (self.list,) = [w for w in walk(self.page) if isinstance(w, ListBox)]
        IDLE.clear()

    def redraw(self, *numbers_or_rows):
        if numbers_or_rows:
            self.part.rows = [row(n) if isinstance(n, int) else n for n in numbers_or_rows]
        self.drawing._history_redraw()

    def rows(self):
        """The list's rows by the minute each was said, in the list's order."""
        found = []
        for each in self.list.children:
            (when,) = [
                w.text for w in walk(each)
                if isinstance(w, Label) and w.text.startswith("2026-")
            ]
            found.append((60 * 15 - int(when[11:13]) * 60 - int(when[14:16]), each))
        return found

    def order(self):
        return [n for n, _ in self.rows()]

    def widgets(self, n):
        """Every widget of row *n*, to be compared by identity."""
        # A list gone wrong may hold none or two: the assertions say so, so
        # this answers instead of stopping the whole scenario.
        found = [list(walk(each)) for m, each in self.rows() if m == n]
        return found[0] if found else []

    def button(self, n, *labels):
        found = [w for w in self.widgets(n) if type(w).__name__ == "Button" and w.text in labels]
        return found[0] if found else None

    def field(self, n):
        found = [w for w in self.widgets(n) if isinstance(w, TextView)]
        return found[0] if found else None

    def says(self, n, words):
        return any(isinstance(w, Label) and w.text == words for w in self.widgets(n))


def same(before, after):
    return len(before) == len(after) and all(a is b for a, b in zip(before, after))


facts = {}

# ---- only the notice changed
o = Opened(1, 2, 3)
before = [o.widgets(n) for n in (1, 2, 3)]
o.part.notice = "Copied."
o.redraw()
(said,) = [w for w in walk(o.page) if isinstance(w, Label) and w.text == "Copied."]
facts["notice"] = {
    "rows_same": [same(before[i], o.widgets(n)) for i, n in enumerate((1, 2, 3))],
    "shown": said.props.get("set_visible"),
}

# ---- playing: None, row 2, None
o = Opened(1, 2, 3)
button = o.button(2, "Play")
before = [o.widgets(n) for n in (1, 2, 3)]
labels, kept = [], []
for playing in ("stamp-2", None):
    o.part.playing = playing
    o.redraw()
    labels.append(button.text)
    kept.append([o.button(2, "Play", "Stop") is button]
                + [same(before[i], o.widgets(n)) for i, n in enumerate((1, 2, 3))])
facts["playing"] = {"labels": labels, "kept": kept}

# ---- a play failure comes and goes
o = Opened(1, 2, 3)
others = [o.widgets(1), o.widgets(3)]
o.part.play_failure = ("stamp-2", "it would not play")
o.redraw()
on = [o.says(n, "it would not play") for n in (1, 2, 3)]
o.part.play_failure = None
o.redraw()
facts["failure"] = {
    "said_on": on,
    "said_after": [o.says(n, "it would not play") for n in (1, 2, 3)],
    "others_same": [same(others[0], o.widgets(1)), same(others[1], o.widgets(3))],
}

# ---- a new newest row
o = Opened(2, 3)
before = [o.widgets(2), o.widgets(3)]
o.redraw(1, 2, 3)
facts["newest"] = {
    "order": o.order(),
    "older_same": [same(before[0], o.widgets(2)), same(before[1], o.widgets(3))],
}

# ---- narrowed and widened
o = Opened(1, 2, 3, 4, 5)
before = [o.widgets(2), o.widgets(4)]
orders, kept = [], []
for rows in ((2, 4), (1, 2, 3, 4, 5)):
    o.redraw(*rows)
    orders.append(o.order())
    kept.append([same(before[0], o.widgets(2)), same(before[1], o.widgets(4))])
facts["narrowed"] = {"orders": orders, "kept": kept}

# ---- typed text survives its row being hidden
o = Opened(1, 2)
untouched = o.widgets(1)
o.field(2).buffer.set_text("typed words")
o.redraw(1)
hidden = o.order()
o.redraw(1, 2)
facts["draft"] = {
    "hidden": hidden,
    "back": o.field(2).buffer.text,
    "other_same": same(untouched, o.widgets(1)),
}

# ---- a changed row is drawn anew
o = Opened(1, 2, 3, 4)
before = {n: o.widgets(n) for n in (1, 2, 3, 4)}
o.redraw(row(1, text="other words"), row(2, judgment="wrong"), row(3, fresh=False), 4)
facts["changed"] = {
    "order": o.order(),
    "text": o.field(1).buffer.text,
    "fields": [o.field(n) is not None for n in (2, 3)],
    "wrong_buttons": [o.button(n, "Wrong") is not None for n in (2, 3)],
    "same": [same(before[n], o.widgets(n)) for n in (1, 2, 3, 4)],
}
o.part.judging = False
o.redraw()
facts["judging_off"] = {"field": o.field(4) is not None, "wrong": o.button(4, "Wrong") is not None}

# ---- announcements share the queued redraw
o = Opened(1)
for _ in range(3):
    o.part.announce()
queued = len(IDLE)
run_idle()
o.part.announce()
after_it_ran = len(IDLE)
callback, args = IDLE.pop(0)
o.part.during.append(o.part.announce)
callback(*args)
facts["queued"] = {
    "three": queued,
    "after_it_ran": after_it_ran,
    "during_the_snapshot": len(IDLE),
}

# ---- the list chooses line or stack from exactly its rows
o = Opened(1, 2, 3, 4)
before = o.widgets(4)
o.redraw(row(2, text="other words"), 4)
chosen_from = [line for line, _column, _facts in o.list._rows]
in_the_list = [each.children[0] for each in o.list.children]
facts["choosing"] = {
    "kept": same(before, o.widgets(4)),
    "counts": [len(chosen_from), len(in_the_list)],
    "same_rows": sorted(map(id, chosen_from)) == sorted(map(id, in_the_list)),
}

# ---- a kept field with the keyboard is left alone
o = Opened(1, 2)
field = o.field(2)
field.buffer.cursor = 3
field.grab_focus()
PLACED.clear()
o.part.notice = "Copied."
o.redraw()
facts["focus"] = {
    "same_field": o.field(2) is field and FOCUS["widget"] is field,
    "cursor_placed": list(PLACED),
}

# ---- two rows with one stamp: the whole list, and it stays right afterwards
o = Opened(1, 2)
first = o.widgets(1)
twin = row(2, text="twin", when=NOW - timedelta(minutes=3))
o.redraw(1, 2, twin)
doubled = [o.order(), same(first, o.widgets(1))]
first = o.widgets(1)
o.redraw()
doubled.append(same(first, o.widgets(1)))
o.redraw(1, 2)
facts["twins"] = {"doubled": doubled, "after": o.order()}


# ---- kept and rebuilt rows together draw what a fresh window draws
def describe(widget):
    said = [type(widget).__name__]
    if isinstance(widget, Label):
        said.append(repr(widget.text))
    if isinstance(widget, TextView):
        said.append(repr(widget.buffer.text))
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


o = Opened(2, 3, 4, 5)
o.part.playing = "stamp-3"
o.redraw()
o.part.playing = "stamp-2"
o.part.play_failure = ("stamp-5", "it would not play")
o.part.notice = "a notice"
o.redraw(1, 2, 3, row(5, heard="what was heard"), 6)
fresh = Opened(
    *o.part.rows, playing=o.part.playing, play_failure=o.part.play_failure,
    notice=o.part.notice,
)
facts["tree"] = {"redrawn": list(tree(o.page)), "fresh": list(tree(fresh.page))}

print(json.dumps(facts))
'''


@pytest.fixture(scope="module")
def drawn() -> dict:
    done = subprocess.run(
        [sys.executable, "-I", "-c", _FAKES + _SCENARIO, str(ROOT), str(MEMORY_CEILING_BYTES)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert done.returncode == 0, (
        f"the stubbed history drawing failed ({done.returncode}):\n{done.stderr[-3000:]}"
    )
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_a_new_notice_leaves_every_row_as_it_was(drawn: dict) -> None:
    """Red if the list is rebuilt."""
    assert drawn["notice"] == {"rows_same": [True, True, True], "shown": True}


def test_playing_relabels_the_one_button_and_keeps_every_row(drawn: dict) -> None:
    """Red if the playing row is rebuilt."""
    assert drawn["playing"]["labels"] == ["Stop", "Play"]
    assert drawn["playing"]["kept"] == [[True] * 4, [True] * 4]


def test_a_play_failure_comes_and_goes_on_its_own_row(drawn: dict) -> None:
    """Red if a kept row goes on saying it (rows matched without the failure
    words), or if the other rows are rebuilt."""
    assert drawn["failure"] == {
        "said_on": [False, True, False],
        "said_after": [False, False, False],
        "others_same": [True, True],
    }


def test_a_new_newest_row_is_first_and_the_older_rows_are_kept(drawn: dict) -> None:
    """Red if the list is rebuilt or the new row is put last."""
    assert drawn["newest"] == {"order": [1, 2, 3], "older_same": [True, True]}


def test_narrowing_and_widening_keep_the_order_and_the_rows_present(drawn: dict) -> None:
    """Red if the order is wrong or a row present throughout is rebuilt."""
    assert drawn["narrowed"] == {
        "orders": [[2, 4], [1, 2, 3, 4, 5]],
        "kept": [[True, True], [True, True]],
    }


def test_typed_text_is_back_when_its_hidden_row_is(drawn: dict) -> None:
    """Red if drafts are pruned against the rows shown."""
    assert drawn["draft"] == {"hidden": [1], "back": "typed words", "other_same": True}


def test_a_row_that_changed_is_drawn_anew_and_only_that_row(drawn: dict) -> None:
    """Red if rows are matched by stamp alone."""
    assert drawn["changed"] == {
        "order": [1, 2, 3, 4],
        "text": "other words",
        "fields": [False, False],
        "wrong_buttons": [False, False],
        "same": [False, False, False, True],
    }


def test_guard_a_part_that_stops_judging_redraws_the_kept_rows_without_a_field(drawn: dict) -> None:
    """Red if ``judging`` is left out of what makes a row the same."""
    assert drawn["judging_off"] == {"field": False, "wrong": False}


def test_announcements_share_the_queued_redraw_until_it_reads(drawn: dict) -> None:
    """Red if the mark is cleared after the snapshot, or each announcement
    queues its own redraw."""
    assert drawn["queued"] == {"three": 1, "after_it_ran": 1, "during_the_snapshot": 1}


def test_a_removed_row_is_out_of_the_lists_choosing(drawn: dict) -> None:
    """Red if a removed row is still measured."""
    assert drawn["choosing"] == {"kept": True, "counts": [2, 2], "same_rows": True}


def test_a_kept_field_keeps_the_keyboard_and_its_cursor_is_not_placed(drawn: dict) -> None:
    """Red if the redraw rebuilds the focused row, or places the cursor in a kept
    field, which would drop a selection."""
    assert drawn["focus"] == {"same_field": True, "cursor_placed": []}


def test_guard_two_rows_with_one_stamp_are_built_as_a_whole_list(drawn: dict) -> None:
    """Red if rows sharing a stamp are matched by it: one is lost or a row kept."""
    assert drawn["twins"] == {"doubled": [[1, 2, 3], False, False], "after": [1, 2]}


def test_guard_a_redraw_draws_the_tree_a_fresh_window_draws(drawn: dict) -> None:
    """Red if a kept row shows something stale or a new one lands in the wrong place."""
    assert drawn["tree"]["redrawn"] == drawn["tree"]["fresh"]
    assert any("'it would not play'" in line for line in drawn["tree"]["fresh"])
