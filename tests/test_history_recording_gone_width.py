"""Ticket #609: beside *Copy*, in the line, *The recording is gone* is one line.

The real ``HistoryPage`` is drawn from a snapshot and allocated by the real
GTK 4, so the list itself chooses between line and stack.  It runs in the
subprocess of ``tests/test_history_play_failure_width.py``, on a display of its
own and with no window made, and is skipped where that file's tests are.
"""
from __future__ import annotations

import pytest

from tests.test_history_play_failure_width import measured_by_the_real_gtk

_CHILD = r'''
import json
import signal
import sys
from datetime import datetime, timedelta, timezone

# Ends this process, and with it xvfb-run and its display, if GTK ever hangs.
signal.alarm(40)
sys.path[:0] = [sys.argv[1], sys.argv[2]]

from tersio.desktop import history_page_gtk as page
from tersio.history import Filter, HistoryRow, HistoryView
from tersio.history_window import RECORDING_GONE, HistorySnapshot
from gi.repository import GLib, Gtk

if not Gtk.init_check():
    raise SystemExit("GTK found no display under xvfb-run")

ACROSS, DOWN = Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL
TEXTS = {"short": "Please send the file.", "long": "a dictation of some length " * 11}
NOON = datetime(2026, 12, 2, 12, 0, tzinfo=timezone(timedelta(hours=1)))


def dictation(stamp, text, recording):
    return HistoryRow(
        stamp=stamp, when=NOON, text=text, language="sv", mode="cleaned", judgment="copied",
        fresh=False, late=False, audio_path="", recording=recording, heard=None,
    )


KEPT = [dictation(f"{name} kept", text, True) for name, text in TEXTS.items()]
GONE = [dictation(f"{name} gone", text, False) for name, text in TEXTS.items()]


class Part:
    """The history's part as far as a drawing that nobody presses asks it."""

    def __init__(self, rows):
        self.rows = rows

    def snapshot(self):
        view = HistoryView(rows=tuple(self.rows))
        return HistorySnapshot(view=view, filter=Filter(), notice=None, problem=None)


def walk(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from walk(child)
        child = child.get_next_sibling()


def copy_and_the_other(column):
    """A row's *Copy*, and its *Play* or the words in its place."""
    copy, other = [
        each for each in walk(column)
        if isinstance(each, (Gtk.Button, Gtk.Label)) and not isinstance(each.get_parent(), Gtk.Button)
    ]
    return copy, other


class Shown:
    """The History page, given one width after another."""

    def __init__(self, rows):
        self.part = Part(rows)
        self.page = page.HistoryPage(self.part, focused=lambda: None)
        self.page.draw()

    def columns(self):
        found = [each for each in walk(self.page.widget) if isinstance(each, page._RowActions)]
        return dict(zip([row.stamp for row in self.part.rows], found, strict=True))

    def gone_columns(self):
        return [self.columns()[row.stamp] for row in GONE]

    def least(self):
        """The list's least width, as its buttons stand now."""
        (rows,) = [each for each in walk(self.page.widget) if isinstance(each, page._HistoryList)]
        return rows.measure(ACROSS, -1)[0]

    def allocate(self, width):
        self.page.widget.measure(ACROSS, -1)
        self.page.widget.allocate(width, 4000, -1, None)

    def give(self, width):
        """Allocate the page, let the list's idle turn the buttons, and allocate
        it again, as GTK does after the turn."""
        self.allocate(width)
        while GLib.MainContext.default().iteration(False):
            pass
        self.allocate(width)
        return self

    def in_a_line(self):
        (answer,) = {
            copy_and_the_other(column)[0].get_parent().get_orientation() == ACROSS
            for column in self.columns().values()
        }
        return answer

    def standing(self):
        return {stamp: self.row_standing(column) for stamp, column in self.columns().items()}

    def row_standing(self, column):
        copy, other = copy_and_the_other(column)
        _known, at = other.compute_bounds(self.page.widget)
        answer = {
            "in_a_line": self.in_a_line(),
            "column_width": column.get_width(),
            "copy_height": copy.get_height(),
            "ends_at": at.get_x() + at.get_width(),
        }
        if isinstance(other, Gtk.Label):
            layout = other.get_layout()
            answer["words"] = other.get_text()
            answer["lines"] = layout.get_line_count()
            # Where the letters end, not the label round them.
            answer["words_end_at"] = at.get_x() + other.get_layout_offsets()[0] + layout.get_pixel_size()[0]
        return answer


def across(widths, shown):
    return {width: shown.give(width).standing() for width in widths}


def column_measures(column):
    """What the column asks for at several heights and widths; a width under its
    least becomes that one, as GTK makes it, with a warning."""
    low, narrow = column.measure(DOWN, -1)[0], column.measure(ACROSS, -1)[0]
    return [list(column.measure(ACROSS, height)[:2]) for height in (-1, low, 60, 80, 200)] + [
        list(column.measure(DOWN, width)[:2]) for width in (-1, max(narrow, 100), 150, 300)
    ]


shown = Shown(KEPT + GONE)
for threshold in range(300, 1000):
    if shown.give(threshold).in_a_line():
        break
else:
    raise SystemExit("the list never stood in a line")
NARROW = [threshold - 1, threshold - 60, threshold - 120]
WIDE = [threshold, threshold + 1, threshold + 20, threshold + 100, threshold + 500, threshold + 900]

# The stack as it was before #609: a plain vertical box holding plain widgets.
plain = Gtk.Box(orientation=DOWN, spacing=page.BUTTON_GAP_PX)
plain.append(Gtk.Button(label="Copy"))
plain.append(page._label(RECORDING_GONE, css="dim-label"))

turned = Shown(KEPT + GONE)
stack_first = across(NARROW, turned)
columns_first = [column_measures(column) for column in turned.gone_columns()]
line = across(WIDE, turned)
least_in_the_line = turned.least()
stack_again = across(NARROW, turned)
columns_again = [column_measures(column) for column in turned.gone_columns()]

# Two rows drawn while the list already stands in a line.
late = Shown(KEPT).give(WIDE[-1])
late.part.rows = KEPT + GONE
late.page.draw()
late.allocate(WIDE[-1])

one_line = page._label(RECORDING_GONE, css="dim-label", wrap=False).measure(ACROSS, -1)[1]
copy = Gtk.Button(label="Copy").measure(ACROSS, -1)[1]
(row_width,) = {column.get_parent().get_width() for column in shown.columns().values()}
metrics = shown.page.widget.get_pango_context().get_metrics(None, None)

print(json.dumps({
    "threshold": threshold,
    "row_at_the_threshold": row_width,
    "gone_line": copy + page.BUTTON_GAP_PX + one_line,
    "forty_characters": round(40 * metrics.get_approximate_char_width() / 1024),
    "least_in_the_line": least_in_the_line,
    "line": line,
    "drawn_in_a_line": late.standing(),
    "stack": {
        "plain": column_measures(plain),
        "columns_first": columns_first, "columns_again": columns_again,
        "rows_first": stack_first, "rows_again": stack_again,
    },
}))
'''

TEXT_TO_BUTTONS_PX = 12


@pytest.fixture(scope="module")
def measured(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return measured_by_the_real_gtk(_CHILD, str(tmp_path_factory.mktemp("home")))


def _assert_one_line_ending_where_play_ends(rows: dict, text: str) -> None:
    gone, kept = rows[f"{text} gone"], rows[f"{text} kept"]
    assert gone["in_a_line"] is True
    assert gone["words"] == "The recording is gone"
    assert gone["lines"] == 1
    assert gone["words_end_at"] == gone["ends_at"] == kept["ends_at"]
    assert gone["copy_height"] == kept["copy_height"]


@pytest.mark.parametrize("text", ["short", "long"])
def test_in_the_line_the_gone_words_are_one_line_ending_where_play_ends(
    measured: dict, text: str
) -> None:
    """Break it forbids (#609): the words left wrapping in the line.  GTK can
    then give them less than their one-line width: 4.18.6 puts them on two lines
    at every width here, 4.24.1 only in the narrowest window."""
    assert len(measured["line"]) == 6
    for rows in measured["line"].values():
        _assert_one_line_ending_where_play_ends(rows, text)


@pytest.mark.parametrize("text", ["short", "long"])
def test_a_gone_row_drawn_while_the_list_stands_in_a_line_is_right_from_the_start(
    measured: dict, text: str
) -> None:
    """Break it forbids (#609): the wrapping following only a turn of rows
    already in the list, so a row drawn into a line wraps until the next turn."""
    _assert_one_line_ending_where_play_ends(measured["drawn_in_a_line"], text)


def test_in_the_stack_the_gone_words_wrap_as_before_also_after_a_turn_to_the_line(
    measured: dict,
) -> None:
    """Break it forbids (#609): the words held to one line in the stack too, or
    still held there after a turn to the line and back, which takes width from
    the text.  *plain* is the stack built from plain GTK widgets."""
    stack = measured["stack"]
    assert stack["columns_first"] == [stack["plain"]] * 2
    assert stack["columns_again"] == [stack["plain"]] * 2
    assert stack["rows_again"] == stack["rows_first"]
    for rows in stack["rows_first"].values():
        assert rows["long gone"]["in_a_line"] is False
        assert rows["long gone"]["lines"] == 2, "beside a long text the words give way"


def test_the_buttons_turn_where_they_did_and_the_list_can_still_narrow_to_the_stack(
    measured: dict,
) -> None:
    """Breaks it forbids (#609): the point where the buttons turn moved by the
    words' new shape, or a line that asks for more width than the point where
    it turns, which would stop the window from ever narrowing to the stack."""
    assert measured["row_at_the_threshold"] == (
        measured["gone_line"] + TEXT_TO_BUTTONS_PX + measured["forty_characters"]
    )
    assert measured["least_in_the_line"] < measured["threshold"]
