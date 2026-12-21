"""What a revision's result adds to the box (GitHub issue #634).

The underlines in the editable text, the *Show changes* button with the view it
swaps in, and the instruction's quoted line.  What differs is
:mod:`tersio.word_changes`'s; this only draws it.

**It imports no GTK.**  :class:`tersio.desktop.layershell.GtkBox` hands its
toolkit in, which has the layer-shell library loaded first, and the suite hands
in a fake one.  The widgets are made the first time a result is laid out, which
is on the GTK thread; a box that never shows a revision is drawn without them.
"""

from __future__ import annotations

from tersio.box import CHANGES_NOTE, HIDE_CHANGES, MAX_TEXT_HEIGHT_PX, SHOW_CHANGES
from tersio.desktop.copykeys import routed
from tersio.word_changes import NEW, REMOVED, compare, plain_range

#: ``Pango.Underline.SINGLE``, as the number, so that nothing here imports GTK.
_UNDERLINE_SINGLE = 1
#: ``on-plate-muted``, for the removed words: a tag cannot take a stylesheet
#: class.  No colour marks a change; this only makes what went quieter.
_MUTED = "rgba(244, 242, 238, 0.66)"


class RevisionResult:
    """The result's parts on one box.

    *box* is the :class:`~tersio.desktop.layershell.GtkBox`, whose window, text
    view and note these parts sit between.
    """

    def __init__(self, gtk, box) -> None:  # noqa: ANN001
        self._gtk = gtk
        self._box = box
        self._button = None
        #: The label of the box's one message place, once one was needed.
        self._message = None
        #: The picked-up text of the result on screen.
        self._picked_up = ""
        #: The pieces of the *Show changes* view while it is up, else ``None``.
        self._pieces: "tuple[tuple[str, str], ...] | None" = None

    def lay_out(self, shape) -> None:  # noqa: ANN001
        """Draw the parts for *shape* (:class:`tersio.box.Layout`), or take them away.

        The text is in the edit field already.  The differences handed over are
        used when they are that text's; a box put back with the user's typing in
        it is compared again.
        """
        self._say(shape.message)
        changes = shape.changes
        if changes is None:
            self._clear_result()
            return
        if self._button is None:
            self._build()
        self._picked_up = changes.old
        self._instruction.set_text(f"“{shape.instruction}”")
        self._instruction.set_visible(True)
        self._button.set_visible(True)
        current = self._box._whole_text()
        self._show_the_text(
            changes if changes.new == current else compare(changes.old, current)
        )

    def clear(self) -> None:
        """Nothing of a revision's on the box: no result and no message."""
        self._say(None)
        self._clear_result()

    def _say(self, message: "str | None") -> None:
        """The box's one message place (GitHub issue #635): *message* in plain
        text under the box's text, or nothing there."""
        if self._message is None:
            if message is None:
                return
            label = self._gtk.Label(label="")
            label.add_css_class("tersio-box-message")
            label.set_wrap(True)
            label.set_xalign(0.0)
            label.set_max_width_chars(48)
            self._box._window.get_child().insert_child_after(
                label, self._box._text.get_parent()
            )
            self._message = label
        self._message.set_text(message or "")
        self._message.set_visible(message is not None)

    def _clear_result(self) -> None:
        """No revision's result on the box: the edit field and nothing of ours."""
        if self._button is None:
            return
        self._pieces = None
        self._picked_up = ""
        self._marked.get_buffer().set_text("")
        self._marked_scroll.set_visible(False)
        self._text_scroll.set_visible(True)
        self._instruction.set_text("")
        self._instruction.set_visible(False)
        self._button.set_visible(False)

    @property
    def showing(self) -> bool:
        """Whether the *Show changes* view is the one on the box."""
        return self._pieces is not None

    def selection(self) -> "str | None":
        """The plain words selected in the *Show changes* view, or ``None``.

        Read when a copy asks, and never mirrored into the edit field: both
        fields claim the one middle-click clipboard, so selecting there clears
        the selection here from inside its own signal (GitHub issue #652).
        """
        bounds = self._marked.get_buffer().get_selection_bounds()
        if not bounds:
            return None
        start, end = plain_range(
            self._pieces, bounds[0].get_offset(), bounds[1].get_offset()
        )
        return self._box._whole_text()[start:end] or None

    def _build(self) -> None:
        gtk = self._gtk
        box = self._box
        column = box._window.get_child()
        self._text_scroll = box._text.get_parent()

        self._marked = gtk.TextView()
        self._marked.add_css_class("tersio-box-text")
        self._marked.set_wrap_mode(gtk.WrapMode.WORD_CHAR)
        self._marked.set_editable(False)
        self._marked.set_cursor_visible(False)
        marked = self._marked.get_buffer()
        self._removed_tag = marked.create_tag(
            "tersio-removed", strikethrough=True, foreground=_MUTED
        )
        self._new_tag = marked.create_tag("tersio-new", underline=_UNDERLINE_SINGLE)
        # The view really holds the struck words, so no road of GTK's own may
        # hand them over: not its *Copy*, not a middle-click, not a drag.
        self._marked.connect("copy-clipboard", self._copy_from_view)
        self._marked.connect("realize", self._off_the_middle_click)
        press = gtk.GestureClick()
        press.set_button(1)
        press.set_propagation_phase(gtk.PropagationPhase.CAPTURE)
        press.connect("pressed", self._pressed_in_the_view)
        self._marked.add_controller(press)
        self._changed_tag = box._text.get_buffer().create_tag(
            "tersio-changed", underline=_UNDERLINE_SINGLE
        )

        self._marked_scroll = gtk.ScrolledWindow()
        self._marked_scroll.add_css_class("tersio-box-scroll")
        self._marked_scroll.set_policy(
            gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC
        )
        self._marked_scroll.set_propagate_natural_height(True)
        self._marked_scroll.set_max_content_height(MAX_TEXT_HEIGHT_PX)
        self._marked_scroll.set_child(self._marked)
        self._marked_scroll.set_visible(False)
        column.insert_child_after(self._marked_scroll, self._text_scroll)

        self._instruction = gtk.Label(label="")
        self._instruction.add_css_class("tersio-box-instruction")
        self._instruction.set_wrap(True)
        self._instruction.set_xalign(0.0)
        self._instruction.set_max_width_chars(48)
        # Between the text and the row: after the mark's line, which sits last
        # before it.
        column.insert_child_after(self._instruction, box._mark)

        # On the row right after the note, so it reads note, *Show changes*,
        # *Dismiss*, *Copy* (*Wrong* is hidden on a revision's box).
        self._button = gtk.Button(label=SHOW_CHANGES)
        self._button.add_css_class("tersio-box-button")
        self._button.connect("clicked", self._toggle)
        box._note.get_parent().insert_child_after(self._button, box._note)

    def _show_the_text(self, changes) -> None:  # noqa: ANN001
        """The edit field, underlined as *changes* says, and the note's counts."""
        self._pieces = None
        buffer = self._box._text.get_buffer()
        buffer.remove_tag(
            self._changed_tag, buffer.get_start_iter(), buffer.get_end_iter()
        )
        for start, end in changes.spans:
            buffer.apply_tag(
                self._changed_tag,
                buffer.get_iter_at_offset(start),
                buffer.get_iter_at_offset(end),
            )
        self._box._note.set_text(
            CHANGES_NOTE.format(new=changes.new_count, removed=changes.removed_count)
        )
        self._button.set_label(SHOW_CHANGES)
        self._marked_scroll.set_visible(False)
        self._text_scroll.set_visible(True)

    def _show_the_changes(self) -> None:
        """The view that cannot be typed in, over the text as it stands now."""
        changes = compare(self._picked_up, self._box._whole_text())
        marked = self._marked.get_buffer()
        marked.set_text("".join(text for _kind, text in changes.pieces))
        offset = 0
        for kind, text in changes.pieces:
            tag = {NEW: self._new_tag, REMOVED: self._removed_tag}.get(kind)
            if tag is not None:
                marked.apply_tag(
                    tag,
                    marked.get_iter_at_offset(offset),
                    marked.get_iter_at_offset(offset + len(text)),
                )
            offset += len(text)
        self._pieces = changes.pieces
        self._box._note.set_text(
            CHANGES_NOTE.format(new=changes.new_count, removed=changes.removed_count)
        )
        self._button.set_label(HIDE_CHANGES)
        self._text_scroll.set_visible(False)
        self._marked_scroll.set_visible(True)

    def _toggle(self, _button) -> None:  # noqa: ANN001
        if self._pieces is None:
            self._show_the_changes()
        else:
            self._show_the_text(compare(self._picked_up, self._box._whole_text()))
            self._box._window.set_focus(self._box._text)
        # The plate may have changed height with no show.
        self._box._window.input_region.watch()

    def _off_the_middle_click(self, view) -> None:  # noqa: ANN001
        """GTK gives a view's selection to a middle-click once it is on screen."""
        view.get_buffer().remove_selection_clipboard(view.get_primary_clipboard())

    def _copy_from_view(self, view) -> None:  # noqa: ANN001
        """The view's own *Copy*, from its mouse menu: the plain words only.

        The clipboard is written by the box's own road, as for a copy key.
        """
        view.stop_emission_by_name("copy-clipboard")
        words = self.selection() if self.showing else None
        if words:
            self._box._press(
                "copy menu", routed("copy menu", words, self._box._whole_text)
            )

    def _pressed_in_the_view(self, _gesture, _presses, _x, _y) -> None:  # noqa: ANN001
        """Collapse the selection before the view sees the press.

        A text view drags its selection out when a press lands on it.
        """
        buffer = self._marked.get_buffer()
        bounds = buffer.get_selection_bounds()
        if bounds:
            buffer.place_cursor(bounds[0])
