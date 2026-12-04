"""Drawing the profile window: an ordinary GTK window on the one GTK thread.

The half of :mod:`tersio.profile_window` that touches a screen (ADR-0012,
GitHub issues #352, #354 and #355).  That module decides every word, and
:mod:`tersio.profile_edit` what every click does; this one only puts the words
in widgets and hands the clicks and keystrokes on.  It is reached only through
:func:`tersio.profile_window._import_window`, so no test imports it and none of
it runs without a compositor: it is hand-driven.

**The question takes the place of the note in the bottom bar, not a dialog**:
no second window to place or lose, and nothing that needs a newer toolkit, and
it stands beside the Save or Delete just pressed.  While it is there the list,
the tabs and the list's buttons cannot be used.

**The layout is the design card's** (``docs/design/components/ProfileWindow``,
issue #477): the warnings across the top; the list down the left with Copy,
Rename and Delete under it; the profile on the right on two tabs, *Settings*
(the only part that scrolls) and *The prompt as sent*; the bar across the
bottom with the last note, Reload, Save or the question's answers.  Copy and
Rename each open a small pop-over with a name field; a refusal about the name
is said in the pop-over, every other note in the bar.

**The parts** (#475's History): the window's body is a ``Gtk.Stack`` of parts,
``self._parts``.  The profiles are the page ``"profiles"``, built by
:meth:`GtkProfileWindow._make_profiles_part`; when the window was handed a
history (:meth:`GtkProfileWindow.attach_history`) the second page is
``"history"``, built by :meth:`GtkProfileWindow._make_history_part`, and a
``Gtk.StackSwitcher`` above the stack turns between them.  The warnings stay
above the stack, so every part shows them.

**The history draws from one snapshot of** :class:`tersio.history_window.HistoryPart`
**per redraw**, as the profiles draw from the editor's, and holds no decision
of its own: which rows, which words, what a press does are the part's.  The
part tells this module from any thread that its snapshot changed
(:meth:`GtkProfileWindow._history_changed`); the redraw is queued onto the GTK
thread with ``GLib.idle_add``, never run on the caller's thread.  At most
:data:`tersio.history.SHOWN_AT_MOST` rows are drawn.

**A row under an hour old works like the box** (#476): when the part judges
(``snapshot.judging``) and the row says it can be edited, its text is a field the
user may change, its Copy sends what the field holds, and a Wrong button (thumbs down)
sits beside it.  The row's ``fresh`` only chooses these buttons; the part decides
at the press whether a press judges.  A redraw (a dictation logged, a notice said)
would take an edit the user has not copied out of the field, so the edit is kept
per dictation in ``_drafts`` until the row's own text is that edit.

**An ordinary window, not a layer surface.**  The sign and the box are layer
surfaces (:mod:`tersio.desktop.layershell`) because a window cannot place or
raise itself.  This one wants neither: the desktop places it, it is in the task
switcher, and it takes the keyboard only as any window does, when the desktop
gives it focus.  Nothing here asks for more.

**On the same GTK thread as the sign and the box**
(:func:`tersio.desktop.layershell.gtk_thread`).  GTK has one main loop and one
thread may own it, so this module starts none.  Importing that module first
also keeps its load order: the layer-shell library goes into the process before
GTK does.

**One window for the life of the process.**  Closing it hides it, unless the
editor has a question about unsaved edits first.  The next
:meth:`GtkProfileWindow.show` fills the same one and presents it.  Whether a
compositor brings an already open window forward on ``present`` is its own
decision and is only measured by hand.

**Why it sits in the desktop layer.**  It imports the toolkit, and so it lives
beside the module that owns the GTK thread.  ADR-0003 keeps this layer for the
capabilities that differ between desktops.  This is the one module here that
serves none of them: the window is the same on every desktop, and no desktop
provides it differently.  Whether it belongs here is GitHub issue #370.
"""
from __future__ import annotations

# First, and before ``gi``: it loads the layer-shell library ahead of GTK, which
# the sign and the box depend on whichever surface is built first.
from tersio.desktop.layershell import gtk_thread

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from tersio.history import DATE_HINT, Period  # noqa: E402
from tersio.history_window import RECORDING_GONE, HistoryPart  # noqa: E402
from tersio.profile_edit import (  # noqa: E402
    COPY_LABEL,
    DELETE,
    DELETE_LABEL,
    NAME_EMPTY,
    NAME_HINT,
    NAME_TAKEN,
    RELOAD_LABEL,
    RENAME_LABEL,
    SAVE,
    SAVE_LABEL,
    ProfileEditor,
)
from tersio.profile_window import (  # noqa: E402
    HISTORY_PART,
    MARKED_NOTE,
    PROFILES_PART,
    TITLE,
    ProfileView,
    WindowView,
)

DEFAULT_WIDTH_PX = 960
DEFAULT_HEIGHT_PX = 700
LIST_WIDTH_PX = 220
#: The least a tab's scrolling part asks for, so the window can shrink below
#: its default height and only the *Settings* tab scrolls.
TAB_MIN_HEIGHT_PX = 120
ADDITION_HEIGHT_PX = 90
#: Between the window's areas, and its margin (``space-12`` in the design).
SPACING_PX = 12
#: Inside a group (``space-8``).
GROUP_SPACING_PX = 8

#: The highlight behind the user's own words.  Both colours are set, so it
#: reads under a light theme and a dark one.
MINE_BACKGROUND = "#ffcc66"
MINE_FOREGROUND = "#000000"

#: The few things the theme has no class for: the list's tags, the locked
#: banner and the history's rows.  Written in the text's own colour, so they follow a light or a dark
#: theme without naming one.  Everything else is the theme's.
STYLE = """
.tersio-tag { font-size: smaller; padding: 0 6px; border-radius: 9px;
              border: 1px solid transparent; }
.tersio-tag-active { border-color: currentColor; }
.tersio-tag-locked { opacity: 0.6; }
.tersio-history-row { padding: 6px 4px; }
.tersio-banner { padding: 8px 12px; border-radius: 6px;
                 background-color: alpha(currentColor, 0.08); }
"""

#: Whether :data:`STYLE` is already loaded for the process: it goes on the
#: display, once, however many times the window is built.
_styled = False

# What a refusal of the name looks like, as the two notes the editor says for
# it (``NAME_TAKEN`` has the name in the middle).  Said in the pop-over, never
# in the bar.
_TAKEN_BEFORE, _, _TAKEN_AFTER = NAME_TAKEN.partition("{name}")


def _is_name_refusal(notice: "str | None") -> bool:
    """Whether *notice* is the editor refusing the name typed in a pop-over."""
    if notice is None:
        return False
    if notice == NAME_EMPTY:
        return True
    return (
        len(notice) >= len(_TAKEN_BEFORE) + len(_TAKEN_AFTER)
        and notice.startswith(_TAKEN_BEFORE)
        and notice.endswith(_TAKEN_AFTER)
    )


def _load_style() -> None:
    global _styled
    if _styled:
        return
    display = Gdk.Display.get_default()
    if display is None:
        raise RuntimeError("the profile window has no display to put its style on")
    provider = Gtk.CssProvider()
    provider.load_from_string(STYLE)
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    _styled = True


def _label(words: str, *, css: "str | None" = None) -> "Gtk.Label":
    label = Gtk.Label(label=words)
    label.set_xalign(0.0)
    label.set_wrap(True)
    label.set_selectable(False)
    if css is not None:
        label.add_css_class(css)
    return label


def _tag(mark: str) -> "Gtk.Label":
    """One of a profile's marks in the list: small, outlined or muted."""
    tag = Gtk.Label(label=mark)
    tag.add_css_class("tersio-tag")
    tag.add_css_class(f"tersio-tag-{mark}")
    return tag


def _plain_tag(words: str) -> "Gtk.Label":
    """A small outlined word that names no class of its own: a row's language
    or its mode."""
    tag = Gtk.Label(label=words)
    tag.add_css_class("tersio-tag")
    tag.add_css_class("tersio-tag-active")
    return tag


def _clear(box: "Gtk.Box") -> None:
    while (child := box.get_first_child()) is not None:
        box.remove(child)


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


def _clear_list(rows: "Gtk.ListBox") -> None:
    while (row := rows.get_row_at_index(0)) is not None:
        rows.remove(row)


def _list_row(profile: ProfileView) -> "Gtk.Widget":
    """A line in the list: the name, then its tags."""
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=GROUP_SPACING_PX)
    name = _label(profile.name)
    name.set_hexpand(True)
    row.append(name)
    for mark in profile.tags:
        row.append(_tag(mark))
    return row


def _prompt_page(prompt) -> "Gtk.Widget":  # noqa: ANN001
    """One prompt, read-only, with the user's addition highlighted."""
    column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    if prompt.mine is not None:
        column.append(_label(MARKED_NOTE, css="dim-label"))
    text = Gtk.TextView()
    text.set_editable(False)
    text.set_cursor_visible(False)
    text.set_monospace(True)
    text.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
    buffer = text.get_buffer()
    buffer.set_text(prompt.text)
    if prompt.mine is not None:
        tag = buffer.create_tag(
            "mine", background=MINE_BACKGROUND, foreground=MINE_FOREGROUND
        )
        start, end = prompt.mine
        buffer.apply_tag(
            tag, buffer.get_iter_at_offset(start), buffer.get_iter_at_offset(end)
        )
    scroller = Gtk.ScrolledWindow()
    scroller.set_min_content_height(TAB_MIN_HEIGHT_PX)
    scroller.set_vexpand(True)
    scroller.set_child(text)
    column.append(scroller)
    return column


class _NamePopover:
    """A button that opens a small pop-over with a name field and one button.

    Holds only widgets: what the pop-over says comes from the window's one
    snapshot per redraw (:meth:`set_note`, :meth:`show_refusal`), and what it
    does goes through *confirm*.  Enter confirms; Escape closes it, as the
    toolkit does for every pop-over.
    """

    def __init__(self, words: str, confirm, *, with_note: bool) -> None:  # noqa: ANN001
        self.button = Gtk.MenuButton(label=words)
        self._popover = Gtk.Popover()
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=GROUP_SPACING_PX)
        for side in ("top", "bottom", "start", "end"):
            getattr(column, f"set_margin_{side}")(GROUP_SPACING_PX)
        self._entry = Gtk.Entry()
        self._entry.set_placeholder_text(NAME_HINT)
        self._entry.connect("activate", confirm)
        self._entry.connect("changed", self._typed)
        go = Gtk.Button(label=words)
        go.set_halign(Gtk.Align.END)
        go.connect("clicked", confirm)
        self._refusal = _label("", css="error")
        self._refusal.set_visible(False)
        column.append(self._entry)
        column.append(self._refusal)
        self._note = None
        if with_note:
            self._note = _label("", css="dim-label")
            self._note.set_visible(False)
            column.append(self._note)
        column.append(go)
        self._popover.set_child(column)
        self._popover.connect("closed", self._closed)
        self.button.set_popover(self._popover)

    def text(self) -> str:
        return self._entry.get_text()

    def clear(self) -> None:
        """Empty the name field."""
        self._entry.set_text("")

    def close(self) -> None:
        self._popover.popdown()

    def show_refusal(self, words: str) -> None:
        """Say why the name was refused, in the pop-over, which stays open."""
        self._refusal.set_label(words)
        self._refusal.set_visible(True)

    def set_note(self, words: "str | None") -> None:
        """The line under the name field, ``None`` for none (the rename note)."""
        if self._note is None:
            return
        self._note.set_label(words or "")
        self._note.set_visible(words is not None)

    def _typed(self, _entry) -> None:  # noqa: ANN001
        self._refusal.set_visible(False)

    def _closed(self, _popover) -> None:  # noqa: ANN001
        self._refusal.set_visible(False)


class GtkProfileWindow:
    """The window, built at the first :meth:`show` and kept."""

    def __init__(self, editor: ProfileEditor) -> None:
        self._gtk = gtk_thread()
        self._editor = editor
        self._window = None
        #: Set while this code fills the widgets, whose signals are then not
        #: the user's doing.
        self._filling = False
        #: The history's part of the window, or ``None`` for a window with only
        #: the profiles (:meth:`attach_history`).
        self._history: "HistoryPart | None" = None
        #: What the user typed into a fresh row's text, by the dictation's stamp,
        #: until the row's own text is that (a redraw would otherwise lose it).
        self._drafts: "dict[str, str]" = {}
        #: The text field each fresh row drew, by dictation: what a redraw asks
        #: which of them holds the keyboard (#510).
        self._history_fields: "dict[str, Gtk.TextView]" = {}

    def attach_history(self, history: HistoryPart) -> None:
        """Give the window a history, before its first :meth:`show`.  The part
        is watched, so a change to what it holds redraws the list."""
        self._history = history
        history.watch(self._history_changed)

    def show(self, content: WindowView) -> None:
        """Fill the window with *content*, the editor's unsaved edits over it,
        and bring it forward.

        Safe from any thread; waits, bounded, and raises when it could not be
        done (:meth:`tersio.desktop.layershell._GtkThread.build`).
        """
        self._gtk.build(lambda: self._show_now(content))

    # ------------------------------------------------------------------
    # Everything below runs on the GTK thread and nowhere else.
    # ------------------------------------------------------------------

    def show_history(self, content: WindowView) -> None:
        """As :meth:`show`, with the window at the history.  Only for a window
        that was given one."""
        self._gtk.build(lambda: self._show_now(content, HISTORY_PART))

    def _show_now(self, content: WindowView, part: str = PROFILES_PART) -> None:
        if self._window is None:
            self._make()
        self._fill()
        if self._history is not None:
            # A question about unsaved edits is drawn on the profiles page only,
            # so while one stands that page is what the user is shown (#486).
            if part == HISTORY_PART and self._editor.snapshot().question is not None:
                part = PROFILES_PART
            self._parts.set_visible_child_name(part)
            if part == HISTORY_PART:
                self._draw_history()
        self._window.present()

    def _make(self) -> None:
        _load_style()
        window = Gtk.Window()
        window.set_title(TITLE)
        window.set_default_size(DEFAULT_WIDTH_PX, DEFAULT_HEIGHT_PX)
        # Closing hides it, so there is one window to bring forward next time.
        window.set_hide_on_close(True)
        window.connect("close-request", self._close_requested)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=SPACING_PX)
        for side in ("top", "bottom", "start", "end"):
            getattr(column, f"set_margin_{side}")(SPACING_PX)
        # The warnings: no room taken while there is nothing to say.
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        top.set_visible(False)

        # The window's parts, one page each; the profiles are the first.
        parts = Gtk.Stack()
        parts.set_vexpand(True)
        column.append(top)
        if self._history is None:
            parts.add_named(self._make_profiles_part(), PROFILES_PART)
        else:
            parts.add_titled(self._make_profiles_part(), PROFILES_PART, "Profiles")
            parts.add_titled(self._make_history_part(), HISTORY_PART, "History")
            switcher = Gtk.StackSwitcher()
            switcher.set_stack(parts)
            switcher.set_halign(Gtk.Align.START)
            column.append(switcher)
            # Told whether the history is in front of the user, so it reads the
            # record when it becomes so and while it is, a new dictation.
            parts.connect("notify::visible-child-name", self._showing_changed)
            window.connect("notify::visible", self._showing_changed)
        column.append(parts)
        window.set_child(column)

        self._top, self._parts = top, parts
        self._window = window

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
        rows = Gtk.ListBox()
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

    def _make_profiles_part(self) -> "Gtk.Widget":
        """The list and the profile beside it, and the bar under both."""
        part = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=SPACING_PX)
        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=SPACING_PX)
        body.set_vexpand(True)
        body.append(self._make_list_side())
        body.append(self._make_profile_side())
        part.append(body)
        part.append(self._make_bar())
        self._body = body
        return part

    def _make_list_side(self) -> "Gtk.Widget":
        """The profiles, and under them the buttons that act on a whole one."""
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=GROUP_SPACING_PX)
        names = Gtk.ListBox()
        names.set_selection_mode(Gtk.SelectionMode.BROWSE)
        names.connect("row-selected", self._row_selected)
        scroller = Gtk.ScrolledWindow()
        scroller.set_size_request(LIST_WIDTH_PX, -1)
        scroller.set_vexpand(True)
        scroller.set_child(names)

        copy = _NamePopover(COPY_LABEL, self._copy_confirmed, with_note=False)
        rename = _NamePopover(RENAME_LABEL, self._rename_confirmed, with_note=True)
        delete = Gtk.Button(label=DELETE_LABEL)
        delete.connect("clicked", self._delete_clicked)
        buttons = Gtk.Grid(row_spacing=GROUP_SPACING_PX, column_spacing=GROUP_SPACING_PX)
        buttons.attach(copy.button, 0, 0, 1, 1)
        buttons.attach(rename.button, 1, 0, 1, 1)
        buttons.attach(delete, 0, 1, 1, 1)

        side.append(scroller)
        side.append(buttons)
        self._names, self._copy, self._rename, self._delete = names, copy, rename, delete
        return side

    def _make_profile_side(self) -> "Gtk.Widget":
        """The locked banner, the name, and the two tabs."""
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=GROUP_SPACING_PX)
        side.set_hexpand(True)
        banner = _label("", css="tersio-banner")
        title = _label("", css="title-3")

        # The settings scroll, and nothing around them; the prompt fills the
        # tab and scrolls inside itself.
        settings = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=SPACING_PX)
        settings_scroller = Gtk.ScrolledWindow()
        settings_scroller.set_min_content_height(TAB_MIN_HEIGHT_PX)
        settings_scroller.set_child(settings)
        prompts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=GROUP_SPACING_PX)
        prompts.set_vexpand(True)

        tabs = Gtk.Stack()
        tabs.set_vexpand(True)
        tabs.add_titled(settings_scroller, "settings", "Settings")
        tabs.add_titled(prompts, "prompt", "The prompt as sent")
        switcher = Gtk.StackSwitcher()
        switcher.set_stack(tabs)
        switcher.set_halign(Gtk.Align.START)

        side.append(banner)
        side.append(title)
        side.append(switcher)
        side.append(tabs)
        self._profile_side, self._banner, self._title = side, banner, title
        self._settings, self._prompts = settings, prompts
        return side

    def _make_bar(self) -> "Gtk.Widget":
        """The last note, or the question; Reload and Save, or the answers."""
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=GROUP_SPACING_PX)
        note = _label("", css="dim-label")
        note.set_hexpand(True)
        question = _label("", css="heading")
        question.set_hexpand(True)
        reload = Gtk.Button(label=RELOAD_LABEL)
        reload.connect("clicked", self._reload_clicked)
        answers = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=GROUP_SPACING_PX)
        save = Gtk.Button(label=SAVE_LABEL)
        save.add_css_class("suggested-action")
        save.connect("clicked", self._save_clicked)
        for widget in (note, question, reload, answers, save):
            bar.append(widget)
        self._note, self._question = note, question
        self._reload, self._answers, self._save = reload, answers, save
        return bar

    def _fill(self) -> None:
        """Draw everything anew from one snapshot of the editor, so the list,
        the row chosen and the detail are all of one reading (#382)."""
        snap = self._editor.snapshot()
        self._filling = True
        try:
            while (row := self._names.get_row_at_index(0)) is not None:
                self._names.remove(row)
            for profile in snap.content.profiles:
                self._names.append(_list_row(profile))
            self._select_chosen(snap)
            self._draw_detail(snap)
        finally:
            self._filling = False
        self._draw_status(snap)

    def _select_chosen(self, snap) -> None:  # noqa: ANN001
        if snap.chosen is not None:
            self._names.select_row(self._names.get_row_at_index(snap.chosen))

    def _draw_status(self, snap=None) -> None:  # noqa: ANN001
        """The warnings, the bar, and what can be pressed.

        From *snap* when the caller has one of the same redraw; else from a
        snapshot of its own.
        """
        if snap is None:
            snap = self._editor.snapshot()
        content = snap.content
        _clear(self._top)
        warnings = [line for line in (content.cleanup_off, content.problem) if line]
        for line in warnings:
            self._top.append(_label(line, css="warning"))
        self._top.set_visible(bool(warnings))

        asking = snap.question is not None
        if asking and self._history is not None:
            # The question is drawn in this page's bar and nowhere else, so a
            # window that is asking is turned to this page (#486): the close
            # button's handler stays the one line it is guarded to be, because
            # it asks through here.
            self._parts.set_visible_child_name(PROFILES_PART)
        # A refusal of the name is said in the pop-over, never here.
        said = None if _is_name_refusal(snap.notice) else snap.notice
        self._note.set_label(said or "")
        self._note.set_visible(not asking)
        self._question.set_label(snap.question or "")
        self._question.set_visible(asking)
        _clear(self._answers)
        for choice, words in snap.answers if asking else ():
            button = Gtk.Button(label=words)
            if choice == DELETE:
                button.add_css_class("destructive-action")
            elif choice == SAVE:
                button.add_css_class("suggested-action")
            button.connect("clicked", self._answered, choice)
            self._answers.append(button)
        self._answers.set_visible(asking)
        self._reload.set_visible(snap.offer_reload and not asking)
        self._save.set_visible(not asking)
        self._save.set_sensitive(snap.dirty)

        # While a question stands, the list, the tabs and the list's buttons
        # cannot be used; the bar, where it is answered, can.
        self._body.set_sensitive(not asking)
        self._copy.button.set_sensitive(snap.profile is not None)
        self._rename.button.set_sensitive(snap.can_rename_and_delete)
        self._delete.set_sensitive(snap.can_rename_and_delete)
        self._rename.set_note(snap.rename_note)

    def _draw_detail(self, snap=None) -> None:  # noqa: ANN001
        """The profile shown, from *snap* or a snapshot of its own."""
        if snap is None:
            snap = self._editor.snapshot()
        _clear(self._settings)
        _clear(self._prompts)
        profile = snap.profile
        self._profile_side.set_visible(profile is not None)
        if profile is None:
            return
        self._banner.set_label(snap.lock_note or "")
        self._banner.set_visible(snap.lock_note is not None)
        self._title.set_label(profile.name)

        dials = Gtk.Grid(row_spacing=4, column_spacing=SPACING_PX)
        for index, field in enumerate(profile.dial_fields):
            choice = Gtk.DropDown.new_from_strings(list(field.choices))
            choice.set_selected(field.choices.index(snap.dial(field.dial)))
            choice.set_sensitive(not profile.locked)
            # Connected after the selection is set, so that is not an edit.
            choice.connect("notify::selected", self._dial_chosen, field)
            dials.attach(_label(field.title, css="dim-label"), 0, index, 1, 1)
            dials.attach(choice, 1, index, 1, 1)
        self._settings.append(dials)

        for field in profile.addition_fields:
            group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            group.append(_label(field.title, css="heading"))
            group.append(
                self._addition_box(field, snap.addition(field.language), locked=profile.locked)
            )
            if field.note is not None:
                group.append(_label(field.note, css="dim-label"))
            self._settings.append(group)

        views = Gtk.Notebook()
        for prompt in profile.prompts:
            views.append_page(_prompt_page(prompt), Gtk.Label(label=prompt.title))
        views.set_vexpand(True)
        self._prompts.append(views)

    def _addition_box(self, field, words: str, *, locked: bool) -> "Gtk.Widget":  # noqa: ANN001
        text = Gtk.TextView()
        text.set_editable(not locked)
        text.set_cursor_visible(not locked)
        text.set_sensitive(not locked)
        text.set_accepts_tab(False)
        text.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        buffer = text.get_buffer()
        buffer.set_text(words)
        # Connected after the text is set, so that is not an edit.
        buffer.connect("changed", self._addition_typed, field.language)
        scroller = Gtk.ScrolledWindow()
        scroller.set_min_content_height(ADDITION_HEIGHT_PX)
        scroller.set_has_frame(True)
        scroller.set_child(text)
        return scroller

    # ------------------------------------------------------------------
    # The history: drawn from the part's snapshot, handed the presses
    # ------------------------------------------------------------------

    def _history_changed(self) -> None:
        """The part's snapshot changed.  Called from any thread: the redraw is
        queued onto the GTK thread, never made here."""
        GLib.idle_add(self._history_redraw)

    def _history_redraw(self) -> bool:
        if self._window is not None:
            self._draw_history()
        return GLib.SOURCE_REMOVE

    def _draw_history(self) -> None:
        """The list, from one snapshot of the history's part."""
        snap = self._history.snapshot()
        typing = self._focused_history_field()
        self._filling = True
        try:
            _clear_list(self._rows)
            self._history_fields = {}
            for row in snap.view.shown:
                self._rows.append(
                    self._history_row(row, snap.judging, snap.playing, snap.play_failure)
                )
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

    def _focused_history_field(self) -> "tuple[str, int] | None":
        """The dictation whose text field holds the keyboard, and where its
        cursor stands; ``None`` when the keyboard is elsewhere (#510)."""
        focused = self._window.get_focus() if self._window is not None else None
        if focused is None:
            return None
        for stamp, field in self._history_fields.items():
            if field is focused:
                return stamp, field.get_buffer().get_property("cursor-position")
        return None

    def _give_the_field_back(self, typing: "tuple[str, int] | None") -> None:
        """Put the keyboard and the cursor back in the field the same dictation
        has now.  A dictation the list no longer holds has no field to give it
        to, and nothing is focused."""
        if typing is None:
            return
        stamp, offset = typing
        field = self._history_fields.get(stamp)
        if field is None:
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
    ) -> "Gtk.Widget":
        """One dictation: its text, when it was, what it is, and what a row does:
        copy and play (*Stop* while its own recording plays, #514), and on a row that can still be judged, edit and thumbs down."""
        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=SPACING_PX)
        line.add_css_class("tersio-history-row")
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        words.set_hexpand(True)
        meta = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=GROUP_SPACING_PX)
        meta.append(_label(row.when_words, css="dim-label"))
        meta.append(_plain_tag(row.language))
        meta.append(_plain_tag(row.mode))
        copy = Gtk.Button(label="Copy")
        if judging and row.can_be_edited:
            buffer = self._editable_text(row, words)
            copy.connect("clicked", self._history_copy_edited, row.stamp, buffer)
        else:
            words.append(_label(row.text))
            copy.connect("clicked", self._history_copy, row.stamp)
        words.append(meta)
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        actions.append(copy)
        if judging and row.can_be_thumbed_down:
            wrong = Gtk.Button(label="Wrong")
            wrong.connect("clicked", self._history_thumbs_down, row.stamp)
            actions.append(wrong)
        if row.recording:
            # The same press, read by the part: a second press stops it.
            play = Gtk.Button(label="Stop" if row.stamp == playing else "Play")
            play.connect("clicked", self._history_play, row.stamp)
            actions.append(play)
            if play_failure is not None and play_failure[0] == row.stamp:
                # Said on the row the press was made on (#544), under the button.
                actions.append(_label(play_failure[1], css="dim-label"))
        else:
            # Said, not hidden: the history never promises what it cannot do.
            actions.append(_label(RECORDING_GONE, css="dim-label"))
        line.append(words)
        line.append(actions)
        return line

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
        words.append(field)
        return buffer

    def _history_draft_changed(self, buffer, stamp: str, original: str) -> None:  # noqa: ANN001
        text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        if text == original:
            self._drafts.pop(stamp, None)
        else:
            self._drafts[stamp] = text

    def _showing_changed(self, *_ignored) -> None:  # noqa: ANN002
        shown = (
            self._window.get_visible()
            and self._parts.get_visible_child_name() == HISTORY_PART
        )
        self._history.showing(shown)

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

    # ------------------------------------------------------------------
    # What the user does, handed to the editor
    # ------------------------------------------------------------------

    def _row_selected(self, _names, row) -> None:  # noqa: ANN001
        if row is None or self._filling:
            return
        index = row.get_index()
        if index == self._editor.snapshot().chosen:
            return
        if self._editor.request_profile(index):
            snap = self._editor.snapshot()
            self._draw_detail(snap)
            self._draw_status(snap)
        else:
            # Refused: either the profile whose edits are in question stays
            # shown, or the row was from a list the editor no longer has.  The
            # list is built again from the editor's current reading either way,
            # but not inside this handler: GTK goes on to use the clicked row
            # after the signal, and the rebuild would have removed it (#425).
            GLib.idle_add(self._refill_after_a_refused_click)

    def _refill_after_a_refused_click(self) -> bool:
        self._fill()
        return GLib.SOURCE_REMOVE

    def _dial_chosen(self, choice, _property, field) -> None:  # noqa: ANN001
        self._editor.set_dial(field.dial, field.choices[choice.get_selected()])
        self._draw_status()

    def _addition_typed(self, buffer, language: str) -> None:  # noqa: ANN001
        words = buffer.get_text(
            buffer.get_start_iter(), buffer.get_end_iter(), True
        )
        self._editor.set_addition(language, words)
        self._draw_status()

    def _save_clicked(self, _button) -> None:  # noqa: ANN001
        if self._editor.save():
            self._fill()
        else:
            # The fields are left as they are, with the user's cursor in them.
            self._draw_status()

    def _reload_clicked(self, _button) -> None:  # noqa: ANN001
        if self._editor.reload():
            self._fill()
        else:
            self._draw_status()

    def _copy_confirmed(self, _widget) -> None:  # noqa: ANN001
        self._after_naming(self._editor.copy(self._copy.text()), self._copy)

    def _rename_confirmed(self, _widget) -> None:  # noqa: ANN001
        self._after_naming(self._editor.rename(self._rename.text()), self._rename)

    def _after_naming(self, done: bool, asked: _NamePopover) -> None:
        if done:
            for popover in (self._copy, self._rename):
                popover.clear()
            asked.close()
            self._fill()
            return
        snap = self._editor.snapshot()
        if _is_name_refusal(snap.notice):
            # The name stays, to be put right, in the pop-over that stays open.
            asked.show_refusal(snap.notice)
        else:
            # Whatever else was said is said in the bar, which the pop-over
            # would cover.
            asked.close()
        self._draw_status(snap)

    def _delete_clicked(self, _button) -> None:  # noqa: ANN001
        self._editor.request_delete()
        self._draw_status()

    def _answered(self, _button, choice: str) -> None:  # noqa: ANN001
        close = self._editor.answer(choice)
        self._fill()
        if close:
            self._window.set_visible(False)

    def _close_requested(self, _window) -> bool:  # noqa: ANN001
        """``True`` keeps the window up; ``False`` lets it hide."""
        return self._editor.close_requested(self._draw_status)


__all__ = ["GtkProfileWindow"]
