"""The instruction field on a revision's box (GitHub issues #629 and #632).

An entry with the instruction's words as its placeholder, and *Enter sends*
beside it from the first typed character.  The box drawing hands in ``Gtk`` and
``Gdk``, so this module loads nothing itself and its rules can be run over fake
widgets.

During a revision it also shows the progress (GitHub issue #633): the sign's
moving graphic for the stage, and for the stages that take no typing the stage's
word where the entry was.  :class:`FieldProgress` draws it and keeps the clock;
which stage it is comes from the box.

What a character means is not decided here: the field asks the box's
:class:`~tersio.box.Buttons` whether it takes one (``may_type``), reports the
first one it takes (``typed``) and hands back the line on Enter (``entered``).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from tersio.box import PROGRESS_LISTENING, TYPED_INSTRUCTION_HINT
from tersio.desktop import copykeys, signgeometry
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: GDK's modifier bits, under the names a shortcut's trigger uses.
_MODIFIERS = (
    (copykeys.SHIFT_MASK, "SHIFT"),
    (copykeys.CONTROL_MASK, "CTRL"),
    (copykeys.ALT_MASK, "ALT"),
    (copykeys.SUPER_MASK, "LOGO"),
)

#: A framed field on the dark plate, from the revision box's mock-up.
STYLE = """
.tersio-box-field {
    background-color: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 8px;
    padding: 4px 8px;
}
.tersio-box-field entry {
    background: transparent;
    border: none;
    box-shadow: none;
    outline: none;
    padding: 0;
    min-height: 0;
    color: #f4f2ee;
    caret-color: #f4f2ee;
}
.tersio-box-field entry placeholder {
    color: rgba(244, 242, 238, 0.66);
}
.tersio-box-field-word {
    color: rgba(244, 242, 238, 0.66);
}
"""


class FieldProgress:
    """The field's moving graphic and the word that stands for the entry.

    The strokes are :mod:`tersio.desktop.signgeometry`'s, as the sign's are.
    The frame clock runs only while a stage is set, the field is shown and
    GTK's animation setting is on; with it off the picture is the still frame.
    Everything runs on the drawing's thread.
    """

    def __init__(
        self,
        graphic,  # noqa: ANN001
        word,  # noqa: ANN001
        *,
        paint: "Callable[[object, tuple], None]",
        animations_on: "Callable[[], bool]",
        continue_ticking: object = True,
        stop_ticking: object = False,
    ) -> None:
        self.graphic = graphic
        self.word = word
        self._paint = paint
        self._animations_on = animations_on
        self._continue, self._stop = continue_ticking, stop_ticking
        #: The recorder's microphone level, read by Listening's bars; ``None``
        #: draws the stand-in loop.  The one object the sign reads too.
        self.level = None
        self.stage: str | None = None
        self._shown = False
        self._animate = False
        self._tick_id: object = None
        self._started = self._bars_at = 0.0
        self._bars = signgeometry.LevelBars()
        self._failure: str | None = None
        graphic.set_visible(False)
        word.set_visible(False)
        graphic.set_draw_func(self.draw)

    def show(self, stage: "str | None", words: str) -> None:
        """Draw *stage* from its beginning, or nothing for ``None``."""
        self.stage = stage
        self._started = self._bars_at = time.monotonic()
        self._bars = signgeometry.LevelBars()
        self.graphic.set_visible(stage is not None)
        self.word.set_text(words)
        self.word.set_visible(stage not in (None, PROGRESS_LISTENING))
        self._follow_the_clock()
        self.graphic.queue_draw()

    def set_shown(self, shown: bool) -> None:
        """Whether the field is on the box."""
        self._shown = shown
        self._follow_the_clock()

    def _follow_the_clock(self) -> None:
        self._animate = bool(self._animations_on())
        wanted = self.stage is not None and self._shown and self._animate
        if wanted and self._tick_id is None:
            self._tick_id = self.graphic.add_tick_callback(self.tick)
        elif not wanted and self._tick_id is not None:
            self.graphic.remove_tick_callback(self._tick_id)
            self._tick_id = None

    def _follows_the_microphone(self) -> bool:
        return (
            self._animate
            and self.level is not None
            and self.stage == PROGRESS_LISTENING
        )

    def tick(self, _widget, _frame_clock) -> object:  # noqa: ANN001
        """One frame."""
        try:
            if self._follows_the_microphone():
                now = time.monotonic()
                self._bars.step(self.level.value, now - self._bars_at)
                self._bars_at = now
            self.graphic.queue_draw()
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the field's frame failed and its picture stops: %s",
                exception_text(exc),
            )
            self._tick_id = None
            return self._stop
        return self._continue

    def strokes(self) -> tuple:
        """What the picture shows now."""
        if self.stage is None:
            return ()
        if self._follows_the_microphone():
            return self._bars.strokes()
        if self._animate:
            return signgeometry.shapes(self.stage, time.monotonic() - self._started)
        return signgeometry.still(self.stage)

    def draw(self, _area, cr, _width, _height) -> None:  # noqa: ANN001
        try:
            self._paint(cr, self.strokes())
        except Exception as exc:  # noqa: BLE001
            # Said once, not at the frame rate.
            reason = exception_text(exc)
            if reason != self._failure:
                self._failure = reason
                logger.error("the field's picture could not be drawn: %s", reason)


class InstructionField:
    """The field's rules over three widgets: the frame, the entry and the hint."""

    def __init__(
        self,
        widget,  # noqa: ANN001
        entry,  # noqa: ANN001
        hint,  # noqa: ANN001
        *,
        to_drawing_thread=lambda run: run(),  # noqa: ANN001
        progress: "FieldProgress | None" = None,
    ) -> None:
        self.progress = progress
        #: Set while the progress stands where the entry was.
        self._busy = False
        #: Runs a function on the drawing's thread, from any other.
        self.to_drawing_thread: "Callable[[Callable[[], None]], None]" = (
            to_drawing_thread
        )
        self.widget = widget
        self.entry = entry
        self._hint = hint
        self._buttons: "Callable[[], object]" = lambda: None
        #: Whether this box's first character has been reported.
        self._started = False
        #: Set while the line is one Tersio put back after a message, so the
        #: user's first change to it is reported (GitHub issue #635).
        self._kept = False
        #: Which box the entry's line belongs to, and what the box before it
        #: held, so that a box put back after a failed draw keeps its line.
        self._owner: object = None
        self._before: "tuple[object, str, bool]" = (None, "", False)
        #: The last line the field accepted, put back when a change is refused.
        self._accepted = ""
        #: Set while this class writes the entry itself.
        self._writing = False
        #: The modifiers down at the entry's last key press, or ``None`` before
        #: the first one.
        self._modifiers: "frozenset[str] | None" = None
        #: Whether that key press was the paste key (GitHub issue #688).
        self._pasting = False
        hint.set_visible(False)
        entry.connect("changed", self._changed)
        entry.connect("activate", self._activated)

    def report_to(self, buttons: "Callable[[], object]") -> None:
        """*buttons* answers the standing box's presses, or ``None``."""
        self._buttons = buttons

    def key_pressed(self, state: int, keyval: int = 0) -> None:
        """A key *keyval* went down in the entry with the GDK modifier *state*."""
        self._modifiers = frozenset(n for bit, n in _MODIFIERS if int(state) & bit)
        self._pasting = copykeys.is_paste_key(keyval, int(state))

    def set_text(self, words: str, kept: str | None = None) -> None:
        """Lay the field out with *words* shown while it is empty.

        A box other than the one the line was typed in starts with *kept*, the
        instruction a message's box keeps, or empty.
        """
        self.entry.set_placeholder_text(words)
        owner = self._buttons()
        if owner is self._owner:
            return
        before, line, was_kept = self._before
        self._before = (self._owner, self.text(), self._kept)
        self._owner = owner
        self._modifiers = None
        self._pasting = False
        if owner is not None and owner is before:
            self._write(line)
            self._kept = was_kept
        elif kept is not None:
            self.set_typed_text(kept)
        else:
            self._write("")

    def set_visible(self, visible: bool) -> None:
        self.widget.set_visible(visible)
        if self.progress is not None:
            self.progress.set_shown(visible)

    def show_progress(self, stage: "str | None", words: str) -> None:
        """Show *stage*'s graphic, or none for ``None`` (GitHub issue #633).

        Listening keeps the entry, whose placeholder is its word, so the user
        can type; a later stage stands where the entry and the hint were.
        """
        if self.progress is None:
            return
        self.progress.show(stage, words)
        busy = stage not in (None, PROGRESS_LISTENING)
        if busy != self._busy:
            self._busy = busy
            self.entry.set_visible(not busy)
        self._show_hint()

    def _show_hint(self) -> None:
        self._hint.set_visible(self._started and not self._busy)

    def text(self) -> str:
        """The line in the field now."""
        return self.entry.get_text()

    def has_focus(self, focused) -> bool:  # noqa: ANN001
        """Whether *focused*, the window's focused widget, is in the entry.

        GTK gives the focus to a text widget inside the entry, so asking the
        entry itself would answer no while the user types in it.
        """
        if focused is None:
            return False
        if focused is self.entry:
            return True
        is_ancestor = getattr(focused, "is_ancestor", None)
        return is_ancestor is not None and bool(is_ancestor(self.entry))

    def selection(self) -> str:
        """The selected part of the line, or ``""`` for none."""
        bounds = self.entry.get_selection_bounds()
        return self.text()[bounds[0] : bounds[1]] if bounds else ""

    def set_typed_text(self, line: str) -> None:
        """Put *line* in the field, as text already typed: Enter sends it, and
        the first change to it is reported as typing."""
        self._write(line)
        self._kept = True

    def clear(self) -> None:
        """The box is gone: nothing typed is kept."""
        self.show_progress(None, "")
        self._owner = None
        self._before = (None, "", False)
        self._write("")

    def _refuse(self, owner: object) -> None:
        """The flow did not take the first character of *owner*'s box.

        Any thread: the field is emptied, and the hint goes, on the drawing's
        (GitHub issue #654).  A box that has since taken its place is left
        alone.
        """

        def empty() -> None:
            if owner is self._owner:
                self._write("")

        self.to_drawing_thread(empty)

    def _write(self, line: str) -> None:
        self._writing = True
        try:
            self.entry.set_text(line)
        finally:
            self._writing = False
        self._accepted = line
        self._started = bool(line)
        self._kept = False
        self._show_hint()

    def _changed(self, _entry) -> None:  # noqa: ANN001
        if self._writing:
            return
        try:
            buttons = self._buttons()
            # ``paste`` is passed only when true, so a hook written before
            # GitHub issue #688 keeps its one-argument shape.
            extra = {"paste": True} if self._pasting else {}
            if buttons is None or not buttons.may_type(self._modifiers, **extra):
                # Not emptied: after Enter the line that was sent stays
                # (GitHub issue #647).  During a hold the line is empty anyway.
                self._write(self._accepted)
                return
            self._accepted = self.text()
            # Told here, on the drawing's thread, so the line the flow keeps is
            # the one the user left (GitHub issue #666).
            buttons.changed(self._accepted)
            if self._kept or (not self._started and self.text()):
                self._kept = False
                self._started = True
                self._show_hint()
                owner = self._owner
                buttons.typed(lambda: self._refuse(owner))
        except Exception as exc:  # noqa: BLE001
            logger.error("a typed character could not be taken: %s", exception_text(exc))

    def _activated(self, _entry) -> None:  # noqa: ANN001
        try:
            buttons = self._buttons()
            # Enter with nothing ever typed is not an instruction: the
            # microphone is still listening.
            if buttons is not None and self._started:
                buttons.entered(self.text())
        except Exception as exc:  # noqa: BLE001
            logger.error("Enter could not be answered: %s", exception_text(exc))


def build_instruction_field(
    Gtk,  # noqa: ANN001, N803
    Gdk,  # noqa: ANN001, N803
    GLib,  # noqa: ANN001, N803
    *,
    paint: "Callable[[object, tuple], None]" = lambda cr, strokes: None,
    animations_on: "Callable[[], bool]" = lambda: True,
) -> InstructionField:
    """Make the real field.  Runs on the GTK thread."""
    provider = Gtk.CssProvider()
    provider.load_from_string(STYLE)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    frame = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    frame.add_css_class("tersio-box-field")
    entry = Gtk.Entry()
    entry.set_hexpand(True)
    graphic = Gtk.DrawingArea()
    graphic.set_content_width(signgeometry.WIDTH)
    graphic.set_content_height(signgeometry.HEIGHT)
    word = Gtk.Label(label="")
    word.add_css_class("tersio-box-field-word")
    word.set_hexpand(True)
    word.set_xalign(0.0)
    hint = Gtk.Label(label=TYPED_INSTRUCTION_HINT)
    hint.add_css_class("tersio-box-note")
    frame.append(graphic)
    frame.append(word)
    frame.append(entry)
    frame.append(hint)
    frame.set_visible(False)

    def to_drawing_thread(run: "Callable[[], None]") -> None:
        # ``None`` from *run* tells GLib not to call it again.
        GLib.idle_add(run)

    progress = FieldProgress(
        graphic,
        word,
        paint=paint,
        animations_on=animations_on,
        continue_ticking=GLib.SOURCE_CONTINUE,
        stop_ticking=GLib.SOURCE_REMOVE,
    )
    field = InstructionField(
        frame, entry, hint, to_drawing_thread=to_drawing_thread, progress=progress
    )

    def key_pressed(_controller, keyval, _keycode, state) -> bool:  # noqa: ANN001
        field.key_pressed(state, keyval)
        return False  # The entry still gets the key.

    # In the capture phase: before the entry changes for this press.
    keys = Gtk.EventControllerKey()
    keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    keys.connect("key-pressed", key_pressed)
    entry.add_controller(keys)
    return field
