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
``"history"``, drawn by :class:`tersio.desktop.history_page_gtk.HistoryPage`, and
a ``Gtk.StackSwitcher`` above the stack turns between them.  The warnings stay
above the stack, so every part shows them, and so does the Tersio logo (#608),
to the left of the switcher and there without one too.

**The history is** :mod:`tersio.desktop.history_page_gtk`'s to draw.  The part
tells this module from any thread that its snapshot changed
(:meth:`GtkProfileWindow._history_changed`); the redraw is queued onto the GTK
thread with ``GLib.idle_add``, never run on the caller's thread.  What both
pages are drawn with is :mod:`tersio.desktop.window_widgets_gtk`.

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
capabilities that differ between desktops, and the window serves none of them:
it is the same on every desktop, and no desktop provides it differently.  GitHub
issue #370 settled that it stays here, reached through
:func:`tersio.desktop.profile_window_surface`.
"""
from __future__ import annotations

# First, and before ``gi``: it loads the layer-shell library ahead of GTK, which
# the sign and the box depend on whichever surface is built first.
from tersio.desktop.layershell import gtk_thread

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")

from gi.repository import GLib, Gtk  # noqa: E402

from tersio.desktop.history_page_gtk import HistoryPage  # noqa: E402
from tersio.desktop.window_widgets_gtk import (  # noqa: E402
    GROUP_SPACING_PX,
    SPACING_PX,
    TAB_MIN_HEIGHT_PX,
    _clear,
    _label,
    _load_style,
    _logo,
    _tag,
)
from tersio.history_window import HistoryPart  # noqa: E402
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
ADDITION_HEIGHT_PX = 90

#: The highlight behind the user's own words.  Both colours are set, so it
#: reads under a light theme and a dark one.
MINE_BACKGROUND = "#ffcc66"
MINE_FOREGROUND = "#000000"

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
        #: Whether a redraw of the history is queued and has not yet run.
        self._history_redraw_queued = False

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
                self._history_page.draw()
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
        # Above the pages, so it is there on each: the logo, which says whose
        # window this is where no title bar does (#608), then the switcher.
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=SPACING_PX)
        header.append(_logo())
        column.append(header)
        if self._history is None:
            parts.add_named(self._make_profiles_part(), PROFILES_PART)
        else:
            parts.add_titled(self._make_profiles_part(), PROFILES_PART, "Profiles")
            self._history_page = HistoryPage(self._history, self._focused_widget)
            parts.add_titled(self._history_page.widget, HISTORY_PART, "History")
            switcher = Gtk.StackSwitcher()
            switcher.set_stack(parts)
            switcher.set_halign(Gtk.Align.START)
            header.append(switcher)
            # Told whether the history is in front of the user, so it reads the
            # record when it becomes so and while it is, a new dictation.
            parts.connect("notify::visible-child-name", self._showing_changed)
            window.connect("notify::visible", self._showing_changed)
        column.append(parts)
        window.set_child(column)

        self._top, self._parts = top, parts
        self._window = window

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
    # The history: the page draws it; the window says when
    # ------------------------------------------------------------------

    def _history_changed(self) -> None:
        """The part's snapshot changed.  Called from any thread: the redraw is
        queued onto the GTK thread, never made here.  Changes announced before
        the queued redraw has run share it (#581)."""
        if self._history_redraw_queued:
            return
        self._history_redraw_queued = True
        GLib.idle_add(self._history_redraw)

    def _history_redraw(self) -> bool:
        # Cleared before the page reads its snapshot, so a change announced
        # while it draws queues a redraw of its own.
        self._history_redraw_queued = False
        if self._window is not None:
            self._history_page.draw()
        return GLib.SOURCE_REMOVE

    def _focused_widget(self) -> "Gtk.Widget | None":
        """The widget holding the keyboard in the window, ``None`` when none
        does or the window is not built."""
        return self._window.get_focus() if self._window is not None else None

    def _showing_changed(self, *_ignored) -> None:  # noqa: ANN002
        shown = (
            self._window.get_visible()
            and self._parts.get_visible_child_name() == HISTORY_PART
        )
        self._history.showing(shown)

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
