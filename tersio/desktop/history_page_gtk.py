"""Drawing the profile window's History page (GitHub issues #475, #476, #595).

The page is composed into :class:`tersio.desktop.profile_window_gtk.GtkProfileWindow`,
which builds one :class:`HistoryPage` and asks it to :meth:`~HistoryPage.draw`.
Like the rest of the drawing it runs only on the GTK thread, and no test imports
it into its own process.

**The history draws from one snapshot of** :class:`tersio.history_window.HistoryPart`
**per redraw**, as the profiles draw from the editor's, and holds no decision
of its own: which rows, which words, what a press does are the part's.  At most
:data:`tersio.history.SHOWN_AT_MOST` rows are drawn.

**A row under an hour old works like the box** (#476): when the part judges
(``snapshot.judging``) and the row says it can be edited, its text is a field the
user may change, its Copy sends what the field holds, and a Wrong button (thumbs down)
sits beside it.  The row's ``fresh`` only chooses these buttons; the part decides
at the press whether a press judges.

**A redraw keeps the rows that still show the same thing** (#581): an equal
``HistoryRow``, an equal ``judging`` and the same play-failure words keep the
row's widgets, and a changed play state only relabels its Play/Stop button, so
the keyboard stays on it.  Any other difference builds that one row again, rows
no longer shown are removed, and new ones are inserted in the view's order.  Two
shown rows with one stamp cannot be told apart, so then the whole list is built.
A row that is built again or hidden would take an edit the user has not copied
with it, so the edit is kept per dictation in ``_drafts`` until the row's own
text is that edit.
"""
from __future__ import annotations

# First, and before ``gi``: importing it loads the layer-shell library ahead of
# GTK, whichever of the window's modules is imported first.
import tersio.desktop.layershell  # noqa: F401

import dataclasses  # noqa: E402
from collections.abc import Iterator  # noqa: E402

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from tersio.desktop.history_row_layout import (  # noqa: E402
    buttons_in_a_line,
    line_width,
    text_room,
)
from tersio.desktop.window_widgets_gtk import (  # noqa: E402
    GROUP_SPACING_PX,
    SPACING_PX,
    TAB_MIN_HEIGHT_PX,
    _label,
    _plain_tag,
)
from tersio.history import DATE_HINT, Period  # noqa: E402
from tersio.history_window import RECORDING_GONE, HistoryPart  # noqa: E402

#: Inside a History row's right-hand column: between its buttons, in a stack
#: or in a line, and between the buttons and a play failure's words (#572).
BUTTON_GAP_PX = 4


class _FactsLine(Gtk.FlowBox):
    """A History row's facts line (#575): its time, its two tags and, on an
    editable row, ``Can be changed until HH:MM``.

    **Whole items move, nothing breaks.**  Each item is one unbreakable piece,
    and when the column is too narrow for all of them the flow box moves the
    last ones to a second line.  So the row is never wider than its widest
    item plus the buttons, and a narrow window never cuts the buttons off.  The
    list decides from :meth:`line_width` whether the buttons may stand in a
    line beside it (:func:`buttons_in_a_line`).

    It sits at the start of the column (``halign`` start), where the flow box
    gives no item the line's spare width; it takes neither the keyboard nor a
    selection; and every item stands at the start of its place and is centred
    on the line, so a tag keeps its own height and its own width.  The flow
    box lines its items up in columns once it wraps, so a place can be wider
    than its item (a tag under ``Can be changed until HH:MM``); the item does
    not fill it.  ``.tersio-facts > flowboxchild`` takes the theme's padding off the
    flow box's own wrappers, so the line is as wide as :meth:`line_width` says.
    """

    def __init__(self) -> None:
        super().__init__()
        self.set_selection_mode(Gtk.SelectionMode.NONE)
        self.set_can_focus(False)
        self.set_halign(Gtk.Align.START)
        self.set_column_spacing(GROUP_SPACING_PX)
        self.set_row_spacing(4)
        self.add_css_class("tersio-facts")
        self._items: "list[Gtk.Widget]" = []

    def add_item(self, item: "Gtk.Label") -> None:
        """One more fact, kept to its own width and centred on the line."""
        item.set_halign(Gtk.Align.START)
        item.set_valign(Gtk.Align.CENTER)
        self._items.append(item)
        self.append(item)

    def line_width(self) -> int:
        """How wide the facts stand in one line, from their natural widths."""
        return line_width(
            (item.measure(Gtk.Orientation.HORIZONTAL, -1)[1] for item in self._items),
            GROUP_SPACING_PX,
        )


class _HistoryField(Gtk.TextView):
    """A history row's text field, which keeps its own height right (#513, #551).

    A wrapping text view in a list row is allocated before its layout is known
    and nothing asks again, so it draws 0 px high (or one letter per line) until
    a scroll.  The fix is a frame callback that asks for a new layout when the
    height its text needs at its width is not the height it was laid out for.
    **Both numbers are content heights**: the height ``size_allocate`` was given
    against what ``measure()`` says for the current width, less the theme's
    margin, border and padding (:meth:`_insets`), which ``measure()`` counts and
    the allocated height does not.  Compared bare they differ under any theme
    that pads a text view, every frame, for good (#551).

    **The callback stops itself.**  A tick callback keeps GTK's frame clock
    running for as long as the widget is mapped, so one that never ended would
    wake the window every frame, on the Profiles page too.  It is installed by
    :meth:`watch`, and removed once :data:`SETTLED_FRAMES` frames in a row found
    the height unchanged.  :meth:`watch` is called when the field is allocated
    (a new width, a new list), when it is mapped (its page is shown), and
    by a frame that had to ask for a new layout; a call while the callback is
    installed only restarts the count, so there is never a second one.

    Runs on the GTK thread and nowhere else.
    """

    #: Frames in a row with the height unchanged before the callback removes
    #: itself; the layout a frame asks for shows in the next one, the rest is margin.
    SETTLED_FRAMES = 8

    def __init__(self) -> None:
        super().__init__()
        self._tick: "int | None" = None
        self._quiet = 0
        self._laid_out_for: "int | None" = None  # what size_allocate was given
        self.connect("map", lambda _field: self.watch())
        self.connect("unmap", lambda _field: self._stop())

    def watch(self) -> None:
        """Check the height on each frame until it has stayed put for a few."""
        self._quiet = 0
        if self._tick is None:
            self._tick = self.add_tick_callback(self._frame)

    def _stop(self) -> None:
        # An unmapped widget has no frame clock to run it; the next map watches.
        if self._tick is not None:
            self.remove_tick_callback(self._tick)
            self._tick = None

    def _insets(self) -> "tuple[int, int]":
        """Horizontal and vertical room the theme takes around the text: its
        margin, border and padding, which ``measure()`` counts and the height
        ``size_allocate`` is given does not."""
        context = self.get_style_context()
        pad, border, margin = (
            context.get_padding(), context.get_border(), context.get_margin(),
        )
        return (
            sum(b.left + b.right for b in (pad, border, margin)),
            sum(b.top + b.bottom for b in (pad, border, margin)),
        )

    def _needed(self) -> "int | None":
        """The content height the wrapped text needs at the current width."""
        width = self.get_width()
        if width <= 0:
            return None
        across, down = self._insets()
        return self.measure(Gtk.Orientation.VERTICAL, width + across)[1] - down

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        Gtk.TextView.do_size_allocate(self, width, height, baseline)
        self._laid_out_for = height
        self.watch()

    def _frame(self, _field, _clock) -> bool:  # noqa: ANN001
        needed = self._needed()
        if needed is not None and needed != self._laid_out_for:
            self._quiet = 0
            self.queue_resize()
        else:
            self._quiet += 1
        if self._quiet >= self.SETTLED_FRAMES:
            self._tick = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE


def _play_label(playing: bool) -> str:
    return "Stop" if playing else "Play"


def _shows(
    row, judging: bool, play_failure: "tuple[str, str] | None"  # noqa: ANN001
) -> "tuple[object, bool, str | None]":
    """What a row is drawn from, apart from its play state: the row itself,
    whether the part judges, and the words of a play that failed on it."""
    failed, words = play_failure or (None, None)
    return row, judging, words if row.stamp == failed else None


@dataclasses.dataclass
class _Drawn:
    """One row as it stands in the list: what it was drawn from, and the widgets
    a later redraw reaches into."""

    #: :func:`_shows` of the drawing; equal, the row may stay.
    shows: "tuple[object, bool, str | None]"
    playing: bool
    line: "Gtk.Widget"
    play: "Gtk.Button | None"
    field: "Gtk.TextView | None"


def _clear_list(rows: "Gtk.ListBox") -> None:
    while (row := rows.get_row_at_index(0)) is not None:
        rows.remove(row)


class _FixedColumn(Gtk.LayoutManager):
    """One child under the other, like a vertical ``Gtk.Box``, but of **one fixed
    size**: the width its children ask for when no height is named, and the
    height they need at that width (#607).

    GTK lays a row out by asking each part its width for the row's height.  A
    wrapping label then answers the width its text needs at that height, whatever
    ``set_max_width_chars`` says: hundreds of pixels for a sentence.  Asked with
    no height, the label keeps to its limit.

    The height is as fixed as the width, and must be: the list gives a row the
    least height at which its parts' widths fit, so a column of one width that
    also answered a lower height for a wider place would get a row one line of
    words tall, with the rest cut off.
    """

    def do_get_request_mode(self, _widget) -> "Gtk.SizeRequestMode":  # noqa: ANN001
        return Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_measure(self, widget, orientation, _for_size: int):  # noqa: ANN001, ANN201
        children = list(_shown_children(widget))
        across = [child.measure(Gtk.Orientation.HORIZONTAL, -1) for child in children]
        least = max(each[0] for each in across)
        if orientation == Gtk.Orientation.HORIZONTAL:
            return least, max(each[1] for each in across), -1, -1
        height = sum(child.measure(orientation, least)[1] for child in children)
        height += BUTTON_GAP_PX * (len(children) - 1)
        return height, height, -1, -1

    def do_allocate(self, widget, width: int, _height: int, _baseline: int) -> None:  # noqa: ANN001
        top = 0
        for child in _shown_children(widget):
            place = Gdk.Rectangle()
            place.x, place.y, place.width = 0, top, width
            place.height = child.measure(Gtk.Orientation.VERTICAL, width)[1]
            child.size_allocate(place, -1)
            top += place.height + BUTTON_GAP_PX


def _shown_children(widget: "Gtk.Widget") -> "Iterator[Gtk.Widget]":
    child = widget.get_first_child()
    while child is not None:
        if child.should_layout():
            yield child
        child = child.get_next_sibling()


class _RowActions(Gtk.Box):
    """A History row's right-hand column (#572): its buttons, which stand in a
    stack or in one line as the list chooses, and under them the words of a
    play that failed (#544), when there are any.

    The buttons are a box of their own, and :meth:`lay_out` turns only that
    box, so the failure words are never one more item in the line.  In a line
    they wrap within the line's width, right-aligned, and never widen it (#607).
    Three things together hold them to it: the label asks for one character's
    width (``set_max_width_chars(1)``), it may break inside a word, so a long
    one asks for no more, and :class:`_FixedColumn` never asks it for a width
    in the way that makes it forget the first.  In the stack they are put back
    as :func:`_label` drew them, as wide as they need, in the box's own layout.

    The words that stand in *Play*'s place when the recording is gone are an
    item in the line, and there they do not wrap (#609): GTK can give a wrapping
    label in the line less than its one-line width, though there is room for it.
    In the stack they wrap, so the text column keeps its width.
    """

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=BUTTON_GAP_PX)
        self._buttons = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=BUTTON_GAP_PX)
        self._items: "list[Gtk.Widget]" = []
        self._failure: "Gtk.Label | None" = None
        self._gone: "Gtk.Label | None" = None
        self._in_a_line = False  # as drawn: a stack
        self._box_layout = self.get_layout_manager()
        self.append(self._buttons)

    def add_item(self, item: "Gtk.Widget") -> None:
        """A button, or the words that stand in *Play*'s place."""
        self._items.append(item)
        self._buttons.append(item)

    def say_recording_gone(self, words: str) -> None:
        """The words that stand in *Play*'s place, drawn for the stack;
        :meth:`lay_out` shapes them for the line."""
        self._gone = _label(words, css="dim-label")
        self.add_item(self._gone)

    def say_failure(self, words: str) -> None:
        """The words of a play that failed, under the buttons, shaped for the
        way the buttons stand now."""
        self._failure = _label(words, css="dim-label")
        self.append(self._failure)
        if self._in_a_line:
            self._shape_failure()

    def lay_out(self, in_a_line: bool) -> None:
        if in_a_line == self._in_a_line:
            return
        self._in_a_line = in_a_line
        self._buttons.set_orientation(
            Gtk.Orientation.HORIZONTAL if in_a_line else Gtk.Orientation.VERTICAL
        )
        if self._gone is not None:
            self._gone.set_wrap(not in_a_line)
        if self._failure is not None:
            self._shape_failure()

    def _shape_failure(self) -> None:
        line = self._in_a_line
        self.set_layout_manager(_FixedColumn() if line else self._box_layout)
        self._failure.set_max_width_chars(1 if line else -1)
        self._failure.set_wrap_mode(Pango.WrapMode.WORD_CHAR if line else Pango.WrapMode.WORD)
        self._failure.set_xalign(1.0 if line else 0.0)
        self._failure.set_justify(Gtk.Justification.RIGHT if line else Gtk.Justification.LEFT)

    def line_width(self) -> int:
        """How wide the buttons stand in one line, from their natural widths."""
        return line_width(
            (item.measure(Gtk.Orientation.HORIZONTAL, -1)[1] for item in self._items),
            BUTTON_GAP_PX,
        )


class _HistoryList(Gtk.ListBox):
    """The History's list, which chooses for all its rows at once whether their
    buttons stand in a line or a stack (#572).

    **Decided at allocation, applied on an idle.**  Each time the list is given
    a size it asks :func:`buttons_in_a_line` with a row's width, the widest
    button line among its rows (so every row stands the same way), forty
    characters of its own font and the widest facts line among its rows laid
    out in one line (#575); a different answer is applied on the next idle,
    never inside the allocation, which a change of orientation would upset.
    Turning the buttons changes the text column's width, so each editable
    field is allocated again, and its own ``do_size_allocate`` watches its
    height (#513, #551, #553).  Rows drawn later take the list's current choice.

    Runs on the GTK thread and nowhere else.
    """

    def __init__(self) -> None:
        super().__init__()
        self._rows: "list[tuple[Gtk.Widget, _RowActions, _FactsLine]]" = []
        self._in_a_line = False
        self._queued = False

    def clear(self) -> None:
        """Every row out of the list, and out of the list's choosing."""
        _clear_list(self)
        self._rows = []

    def drop(self, index: int, line: "Gtk.Widget") -> None:
        """The row at *index*, holding *line*, out of the list and out of the
        list's choosing."""
        self.remove(self.get_row_at_index(index))
        self._rows = [kept for kept in self._rows if kept[0] is not line]

    def track(self, row: "Gtk.Widget", column: _RowActions, facts: _FactsLine) -> None:
        """A row just drawn, *column* its right-hand column and *facts* its
        facts line: it stands as the list does now."""
        self._rows.append((row, column, facts))
        column.lay_out(self._in_a_line)

    def choose(self, in_a_line: bool) -> None:
        """Every row's buttons in a line, or every row's in a stack."""
        self._in_a_line = in_a_line
        for _row, column, _facts in self._rows:
            column.lay_out(in_a_line)

    def _wanted(self) -> "bool | None":
        """The choice for the list as it is allocated now; ``None`` with no row."""
        if not self._rows:
            return None
        metrics = self.get_pango_context().get_metrics(None, None)
        char_width = metrics.get_approximate_char_width() / Pango.SCALE
        return buttons_in_a_line(
            # Every row is as wide as the list; the first one says how wide that is.
            row_width=self._rows[0][0].get_width(),
            widest_line=max(column.line_width() for _row, column, _facts in self._rows),
            spacing=SPACING_PX,
            room=text_room(char_width),
            widest_facts=max(facts.line_width() for _row, _column, facts in self._rows),
        )

    def do_size_allocate(self, width: int, height: int, baseline: int) -> None:
        Gtk.ListBox.do_size_allocate(self, width, height, baseline)
        if not self._queued and self._wanted() not in (None, self._in_a_line):
            self._queued = True
            GLib.idle_add(self._choose_again)

    def _choose_again(self) -> bool:
        self._queued = False
        wanted = self._wanted()
        if wanted is not None:
            self.choose(wanted)
        return GLib.SOURCE_REMOVE


class HistoryPage:
    """The History page: its widgets, the edits not yet copied, the drawing of
    the list and the handlers of its controls and buttons.

    *focused* answers the widget holding the keyboard in the window, or ``None``;
    a redraw asks it so the field being typed in keeps the keyboard (#510).
    :attr:`widget` is the page, for the window to put in its stack.
    """

    def __init__(self, history: HistoryPart, focused) -> None:  # noqa: ANN001
        self._history = history
        self._focused = focused
        #: Set while this code fills the widgets, whose signals are then not
        #: the user's doing.
        self._filling = False
        #: What the user typed into a fresh row's text, by the dictation's stamp,
        #: until the row's own text is that (it would otherwise be lost when the
        #: row is built again, or hidden by a search or a period and shown again).
        self._drafts: "dict[str, str]" = {}
        #: The text field each fresh row drew, by dictation: what a redraw asks
        #: which of them holds the keyboard (#510).
        self._history_fields: "dict[str, Gtk.TextView]" = {}
        #: The rows in the list, by dictation, in the list's order; ``None`` when
        #: the list cannot be matched by stamp and the next draw builds all of it.
        self._drawn: "dict[str, _Drawn] | None" = {}
        self.widget = self._make_history_part()

    def _make_history_part(self) -> "Gtk.Widget":
        """The period, the dates and the search above, the rows under them, and
        the line a press answers on at the bottom."""
        part = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=SPACING_PX)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=GROUP_SPACING_PX)
        periods = Gtk.DropDown.new_from_strings([period.value for period in Period])
        periods.connect("notify::selected", self._period_chosen)
        first = Gtk.Entry()
        first.set_placeholder_text(f"From {DATE_HINT}")
        first.connect("activate", self._dates_entered)
        last = Gtk.Entry()
        last.set_placeholder_text(f"To {DATE_HINT}")
        last.connect("activate", self._dates_entered)
        search = Gtk.SearchEntry()
        search.set_placeholder_text("Search the text")
        search.set_hexpand(True)
        search.connect("search-changed", self._words_changed)
        for widget in (periods, first, last, search):
            controls.append(widget)
        # The dates are asked for only when the period is two dates.
        first.set_visible(False)
        last.set_visible(False)

        problem = _label("", css="warning")
        problem.set_visible(False)
        empty = _label("", css="dim-label")
        empty.set_visible(False)
        rows = _HistoryList()
        rows.set_selection_mode(Gtk.SelectionMode.NONE)
        scroller = Gtk.ScrolledWindow()
        scroller.set_min_content_height(TAB_MIN_HEIGHT_PX)
        scroller.set_vexpand(True)
        scroller.set_child(rows)
        more = _label("", css="dim-label")
        more.set_visible(False)
        notice = _label("", css="dim-label")

        for widget in (controls, problem, empty, scroller, more, notice):
            part.append(widget)
        self._periods, self._first, self._last = periods, first, last
        self._problem, self._empty, self._rows = problem, empty, rows
        self._more, self._history_notice = more, notice
        return part

    def draw(self) -> None:
        """The list, from one snapshot of the history's part."""
        snap = self._history.snapshot()
        typing = self._focused_history_field()
        self._filling = True
        try:
            self._draw_rows(snap)
        finally:
            self._filling = False
        self._give_the_field_back(typing)
        self._problem.set_label(snap.problem or "")
        self._problem.set_visible(snap.problem is not None)
        self._empty.set_label(snap.empty_line or "")
        self._empty.set_visible(snap.empty_line is not None)
        self._more.set_label(snap.more_line or "")
        self._more.set_visible(snap.more_line is not None)
        self._history_notice.set_label(snap.notice or "")
        self._history_notice.set_visible(snap.notice is not None)
        dates = snap.filter.period is Period.DATES
        self._first.set_visible(dates)
        self._last.set_visible(dates)

    def _draw_rows(self, snap) -> None:  # noqa: ANN001
        """Bring the list to *snap*'s rows, keeping every row that still shows
        the same thing."""
        rows = snap.view.shown
        wanted = {row.stamp: _shows(row, snap.judging, snap.play_failure) for row in rows}
        by_stamp = len(wanted) == len(rows)
        drawn = self._drawn if by_stamp else None
        # Unknown until the list is whole again: a draw that fails part way
        # leaves the next one to build everything.
        self._drawn = None
        kept: "dict[str, _Drawn]" = {}
        if drawn is not None:
            kept = {
                stamp: old
                for stamp, old in drawn.items()
                if stamp in wanted and old.shows == wanted[stamp]
            }
            # A kept row never moves, so one that changed place means all anew.
            if list(kept) != [stamp for stamp in wanted if stamp in kept]:
                drawn, kept = None, {}
        if drawn is None:
            self._rows.clear()
        else:
            # From the end, so the indexes still to come stay true.
            for index, (stamp, old) in reversed(list(enumerate(drawn.items()))):
                if stamp not in kept:
                    self._rows.drop(index, old.line)
        self._history_fields = {}
        now_drawn: "dict[str, _Drawn]" = {}
        for index, row in enumerate(rows):
            playing = row.stamp == snap.playing
            entry = kept.get(row.stamp)
            if entry is None:
                entry = self._history_row(row, snap.judging, snap.playing, snap.play_failure)
                self._rows.insert(entry.line, index)
            else:
                if entry.play is not None and entry.playing != playing:
                    entry.play.set_label(_play_label(playing))
                entry.playing = playing
                if entry.field is not None:
                    self._history_fields[row.stamp] = entry.field
            now_drawn[row.stamp] = entry
        self._drawn = now_drawn if by_stamp else None

    def _focused_history_field(self) -> "tuple[str, Gtk.TextView, int] | None":
        """The dictation whose text field holds the keyboard, that field, and
        where its cursor stands; ``None`` when the keyboard is elsewhere (#510)."""
        focused = self._focused()
        if focused is None:
            return None
        for stamp, field in self._history_fields.items():
            if field is focused:
                return stamp, field, field.get_buffer().get_property("cursor-position")
        return None

    def _give_the_field_back(
        self, typing: "tuple[str, Gtk.TextView, int] | None"
    ) -> None:
        """Put the keyboard and the cursor back in the new field the same
        dictation has now.  A field that was kept is left alone, so a selection
        in it stays.  A dictation the list no longer holds has no field to give it
        to, and nothing is focused."""
        if typing is None:
            return
        stamp, before, offset = typing
        field = self._history_fields.get(stamp)
        if field is None or field is before:
            return
        buffer = field.get_buffer()
        field.grab_focus()
        buffer.place_cursor(buffer.get_iter_at_offset(offset))

    def _history_row(
        self,
        row,  # noqa: ANN001
        judging: bool = False,
        playing: "str | None" = None,
        play_failure: "tuple[str, str] | None" = None,
    ) -> _Drawn:
        """One dictation: its text, when it was, what it is, and what a row does:
        copy and play (*Stop* while its own recording plays, #514), and on a row that can still be judged, edit and thumbs down.
        An editable row (#553) also gets its text in a ``Gtk.Frame`` and
        ``Can be changed until HH:MM`` (``row.deadline_words``) at the end of
        its facts line.  A row whose view gives a heard line (#573), or a
        revision's instruction (#638), shows it under the text, above the facts
        line.  A revision has no language tag."""
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=SPACING_PX)
        line.add_css_class("tersio-history-row")
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        words.set_hexpand(True)
        facts = _FactsLine()
        facts.add_item(_label(row.when_words, css="dim-label", wrap=False))
        if row.language:
            facts.add_item(_plain_tag(row.language))
        facts.add_item(_plain_tag(row.mode))
        copy = Gtk.Button(label="Copy")
        if judging and row.can_be_edited:
            facts.add_item(_label(row.deadline_words, css="dim-label", wrap=False))
            buffer = self._editable_text(row, words)
            copy.connect("clicked", self._history_copy_edited, row.stamp, buffer)
        else:
            words.append(_label(row.text))
            copy.connect("clicked", self._history_copy, row.stamp)
        if row.under_words is not None:
            # What Whisper heard, when it differs from the text (#573), or a
            # revision's instruction: decided by the view, drawn as the list was
            # built, never editable.
            words.append(_label(row.under_words, css="dim-label"))
        words.append(facts)
        actions = _RowActions()
        actions.add_item(copy)
        play = None
        if judging and row.can_be_thumbed_down:
            wrong = Gtk.Button(label="Wrong")
            wrong.connect("clicked", self._history_thumbs_down, row.stamp)
            actions.add_item(wrong)
        if row.recording:
            # The same press, read by the part: a second press stops it.
            play = Gtk.Button(label=_play_label(row.stamp == playing))
            play.connect("clicked", self._history_play, row.stamp)
            actions.add_item(play)
            if play_failure is not None and play_failure[0] == row.stamp:
                # Said on the row the press was made on (#544), under the buttons.
                actions.say_failure(play_failure[1])
        elif not row.never_recorded:
            # Said, not hidden: the history never promises what it cannot do.
            actions.say_recording_gone(RECORDING_GONE)
        line.append(words)
        line.append(actions)
        # In a line or a stack, as the list stands now (#572).
        self._rows.track(line, actions, facts)
        return _Drawn(
            shows=_shows(row, judging, play_failure),
            playing=row.stamp == playing,
            line=line,
            play=play,
            field=self._history_fields.get(row.stamp),
        )

    def _editable_text(self, row, words: "Gtk.Widget") -> "Gtk.TextBuffer":  # noqa: ANN001
        """Put the row's text in *words* as a field the user may edit, showing the
        edit they had not yet copied if there is one; answers its buffer."""
        field = _HistoryField()
        field.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        field.set_hexpand(True)
        buffer = field.get_buffer()
        shown = self._drafts.get(row.stamp, row.text)
        if shown == row.text:
            self._drafts.pop(row.stamp, None)
        buffer.set_text(shown)
        # Connected after the text is put in, so filling it is not an edit.
        buffer.connect("changed", self._history_draft_changed, row.stamp, row.text)
        self._history_fields[row.stamp] = field
        # The theme's own frame, so the text reads as a field under any theme.
        # A Frame and never a ScrolledWindow: a scroller in a list row hands the
        # field another height and brings the 0-px-high row back (#513, #551).
        frame = Gtk.Frame()
        frame.set_child(field)
        words.append(frame)
        return buffer

    def _history_draft_changed(self, buffer, stamp: str, original: str) -> None:  # noqa: ANN001
        text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        if text == original:
            self._drafts.pop(stamp, None)
        else:
            self._drafts[stamp] = text

    def _period_chosen(self, choice, _property) -> None:  # noqa: ANN001
        if not self._filling:
            self._history.set_period(tuple(Period)[choice.get_selected()])

    def _dates_entered(self, _entry) -> None:  # noqa: ANN001
        self._history.set_dates(self._first.get_text(), self._last.get_text())

    def _words_changed(self, entry) -> None:  # noqa: ANN001
        self._history.set_words(entry.get_text())

    def _history_copy(self, _button, stamp: str) -> None:  # noqa: ANN001
        self._history.copy(stamp)

    def _history_copy_edited(self, _button, stamp: str, buffer) -> None:  # noqa: ANN001
        """Copy what the row's field holds now: the edit, or the text unchanged."""
        self._history.copy(
            stamp, buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        )

    def _history_thumbs_down(self, _button, stamp: str) -> None:  # noqa: ANN001
        self._history.thumbs_down(stamp)

    def _history_play(self, _button, stamp: str) -> None:  # noqa: ANN001
        self._history.play(stamp)


__all__ = ["HistoryPage"]
