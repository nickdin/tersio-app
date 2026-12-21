"""Editing profiles in the window: unsaved edits, Save, Copy, Rename, Delete.

GitHub issue #354, ADR-0012.  The **window** edits every profile but Standard:
the five dials, each a choice among its levels shown as words, and both
additions.  Like :mod:`tersio.profile_window`, which says what the window
shows, this is plain data and no drawing:
:mod:`tersio.desktop.profile_window_gtk`, which draws the Profiles page, hands
every click and keystroke there to a :class:`ProfileEditor` and draws what it
answers.

* **Nothing applies until Save.**  Edits are held here and nowhere else, as the
  values that differ from what the file said.  No :class:`tersio.config.Config`
  and no :class:`tersio.config.Profile` is changed.
* **Save writes only what was edited**, into the file as it is now, when
  the file's contents match the reading apart from ``active_profile``; the
  ``active_profile`` the file holds now is kept
  (:func:`tersio.config.write_profiles`).  The next dictation re-reads it
  (:meth:`tersio.config.Config.reread_profiles`).
* **Leaving with unsaved edits asks** -- closing the window, choosing another
  profile, or choosing *Quit* in the tray (#379) -- whether to save, discard or
  stay.
* **Copy, Rename and Delete are written at once** (#355), through the writer
  and the changed-on-disk check Save uses.  Copy takes any profile, Standard
  included; Rename and Delete take any but Standard, and Delete asks first.
  All three wait while there are unsaved edits or a question: edits are held
  against one reading of the file, and a write would leave them on another.
* **Unsaved edits are only dropped when the user says so**: by Discard or by
  Reload.  A save that fails, a file that changed and the window being opened
  again from the tray all keep them.

**This module reads no addition field.**  It is handed the words as data and
hands them to :mod:`tersio.config`, which knows where they go.
"""
from __future__ import annotations

import dataclasses
import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from tersio.config import (
    ConfigChangedOnDisk,
    LockedProfile,
    copied_profile_entries,
    default_profile,
    deleted_profile_entries,
    edited_profile_entries,
    renamed_profile_entries,
    write_profiles,
)
from tersio.exception_text import exception_message, exception_text

if TYPE_CHECKING:
    from tersio.profile_window import ProfileView, WindowView

logger = logging.getLogger(__name__)

#: The three answers to :data:`UNSAVED_QUESTION`.
SAVE = "save"
DISCARD = "discard"
STAY = "stay"
#: The answers in the order their buttons stand, each with its button's words.
#: The main answer stands last, under the hand, as Copy does in the box (the
#: profile window's design card, issue #477).
ANSWERS: "tuple[tuple[str, str], ...]" = (
    (STAY, "Stay"),
    (DISCARD, "Discard"),
    (SAVE, "Save"),
)

#: The sentence names the answers in the order their buttons stand, as
#: :data:`ANSWERS` holds them (issue #512).
UNSAVED_QUESTION = "{name} has unsaved edits. Stay, discard them, or save them?"
LOCKED_NOTE = (
    "Standard is locked. Copy makes a profile of your own from it, which you "
    "can edit."
)
SAVED_NOTE = "Saved. It applies from the next dictation."
CHANGED_NOTE = (
    "config.json changed on disk since this window read it, so nothing was "
    "written. Reload shows the file as it is now and drops any unsaved edits."
)
NOT_SAVED = "Not saved: {why}. Your edits are still here."
NOT_RELOADED = "Not reloaded, and your edits are still here. {why}"

#: The two answers to :data:`DELETE_QUESTION`.
DELETE = "delete"
KEEP = "keep"
#: In the order their buttons stand, the main answer last.
DELETE_ANSWERS: "tuple[tuple[str, str], ...]" = (
    (KEEP, "Keep it"),
    (DELETE, "Delete"),
)

DELETE_QUESTION = "Delete {name}?"
NAME_EMPTY = "A profile needs a name: the name is empty, or only spaces."
NAME_TAKEN = "There is already a profile called {name}."
SAVE_FIRST = (
    "Nothing was changed: {name} has unsaved edits. Save them first, or choose "
    "another profile and discard them."
)
ANSWER_FIRST = "Nothing was changed: answer the question first."
#: Said beside the name field and again after a rename (ADR-0012).
RENAME_NOTE = (
    "In How often Tersio gets it right…, dictations made before a rename stay "
    "under the old name."
)
COPIED_NOTE = "Copied to {name}. It applies from the next dictation."
RENAMED_NOTE = "Renamed to {name}. It applies from the next dictation. " + RENAME_NOTE
DELETED_NOTE = "Deleted {name}. It applies from the next dictation."
NOT_CHANGED = "Nothing was changed: {why}."

NAME_HINT = "Name for the copy, or the new name"
COPY_LABEL = "Copy"
RENAME_LABEL = "Rename"
DELETE_LABEL = "Delete…"
SAVE_LABEL = "Save"
RELOAD_LABEL = "Reload"

#: What a pending question leads to once it is answered, when it is not a
#: switch to another profile.
_CLOSE = (None, None)
#: The same, when the question was raised by *Quit* in the tray: an answer that
#: lets go of the edits then ends in :attr:`ProfileEditor._quit_now`.  No
#: switch has ``None`` for a place, so this equals nothing but itself.
_QUIT = (None, "quit")


@dataclasses.dataclass(frozen=True)
class DialField:
    """One dial as a choice.  *words* has one word per level, lowest first;
    *stored* is the word for what the file holds."""

    dial: str
    title: str
    words: "tuple[str, ...]"
    stored: str

    @property
    def choices(self) -> "tuple[str, ...]":
        """What can be chosen.  A stored value that is no level comes first, so
        it can be shown, and goes back to being the file's own when chosen."""
        return self.words if self.stored in self.words else (self.stored, *self.words)


@dataclasses.dataclass(frozen=True)
class AdditionField:
    """One addition as text to edit: the user's words as the file holds them."""

    language: str
    title: str
    text: str
    note: "str | None" = None


@dataclasses.dataclass(frozen=True)
class EditorSnapshot:
    """Everything one redraw of the window reads, taken in one call under the
    editor's lock (#382).

    Fixed once made: a tray opening that replaces the editor's reading a moment
    later cannot change it, so the list, the row chosen, the words in the
    dials and the question are all of one reading.  The drawing builds a whole
    redraw from one of these and never reads the editor in between.
    """

    content: "WindowView | None"
    chosen: "int | None"
    profile: "ProfileView | None"
    notice: "str | None"
    offer_reload: bool
    dirty: bool
    lock_note: "str | None"
    question: "str | None"
    answers: "tuple[tuple[str, str], ...]"
    can_rename_and_delete: bool
    rename_note: "str | None"
    #: dial -> the word chosen, edited or not, for each dial of :attr:`profile`.
    dials: "dict[str, str]"
    #: language -> the words in the addition, edited or not.
    additions: "dict[str, str]"

    def dial(self, dial: str) -> str:
        """The word chosen on *dial*, edited or not."""
        return self.dials[dial]

    def addition(self, language: str) -> str:
        """The words in the addition for *language*, edited or not."""
        return self.additions[language]


class ProfileEditor:
    """What the window is showing, and what has been edited and not saved.

    The tray's opening arrives on a worker thread and every click on the GTK
    thread, so each method and property takes :attr:`_lock`: a read never
    finds :attr:`chosen` from one reading beside :attr:`content` from another.
    The lock is never held while the drawing is called, so never while waiting
    for the GTK thread.

    Parameters
    ----------
    load:
        Reads the settings anew and returns what the window shows for them.
        Asked after a save and by :meth:`reload`.
    """

    def __init__(self, load: "Callable[[], WindowView]") -> None:
        self._load = load
        self._lock = threading.RLock()
        #: What the window shows.  ``None`` until it is first opened.
        self.content: "WindowView | None" = None
        #: Which of ``content.profiles`` is shown, or ``None`` for none.
        self.chosen: "int | None" = None
        #: What the last Save or Reload has to say, or ``None``.
        self.notice: "str | None" = None
        #: Whether Reload is offered with :attr:`notice`.
        self.offer_reload = False
        # Only what differs from the file: dial -> word, language -> words.
        self._dials: "dict[str, str]" = {}
        self._additions: "dict[str, str]" = {}
        # Where the pending question leads: (index, name), _CLOSE or _QUIT.
        self._pending: "tuple[int | None, str | None] | None" = None
        # What a question raised by Quit does once it is answered with Save
        # that worked, or Discard.  Set by :meth:`request_quit`.
        self._quit_now: "Callable[[], None] | None" = None
        # Whether "Delete X?" is asked, of the profile shown.  Whatever changes
        # which profile that is takes the question back.
        self._deleting = False

    # ------------------------------------------------------------------
    # What is on screen
    # ------------------------------------------------------------------

    @property
    def profile(self) -> "ProfileView | None":
        """The profile shown, as the file has it."""
        with self._lock:
            if self.content is None or self.chosen is None:
                return None
            return self.content.profiles[self.chosen]

    @property
    def dirty(self) -> bool:
        """Whether there are unsaved edits."""
        with self._lock:
            return bool(self._dials or self._additions)

    @property
    def lock_note(self) -> "str | None":
        """The line under a locked profile, or ``None`` for an editable one."""
        shown = self.profile
        return LOCKED_NOTE if shown is not None and shown.locked else None

    @property
    def question(self) -> "str | None":
        """The question waiting for :meth:`answer`, or ``None``."""
        with self._lock:
            if self.profile is None:
                return None
            if self._deleting:
                return DELETE_QUESTION.format(name=self.profile.name)
            if self._pending is None:
                return None
            return UNSAVED_QUESTION.format(name=self.profile.name)

    @property
    def answers(self) -> "tuple[tuple[str, str], ...]":
        """The answers :attr:`question` takes, each with its button's words."""
        with self._lock:
            return DELETE_ANSWERS if self._deleting else ANSWERS

    @property
    def can_rename_and_delete(self) -> bool:
        """Whether the profile shown is one Rename and Delete work on."""
        shown = self.profile
        return shown is not None and not shown.locked

    @property
    def rename_note(self) -> "str | None":
        """The line beside the name field, or ``None`` when Rename is not
        offered."""
        return RENAME_NOTE if self.can_rename_and_delete else None

    def dial(self, dial: str) -> str:
        """The word chosen on *dial*, edited or not."""
        with self._lock:
            return self._dials.get(dial, self._dial_field(dial).stored)

    def addition(self, language: str) -> str:
        """The words in the addition for *language*, edited or not."""
        with self._lock:
            return self._additions.get(language, self._addition_field(language).text)

    def _dial_field(self, dial: str) -> DialField:
        return next(f for f in self.profile.dial_fields if f.dial == dial)

    def _addition_field(self, language: str) -> AdditionField:
        return next(f for f in self.profile.addition_fields if f.language == language)

    def snapshot(self) -> EditorSnapshot:
        """What one redraw of the window reads, all of one reading.

        The drawing calls this once per redraw and draws from the answer, so a
        tray opening on another thread cannot put one reading's list beside
        another's selection or dial words (#382, #395).
        """
        with self._lock:
            shown = self.profile
            return EditorSnapshot(
                content=self.content,
                chosen=self.chosen,
                profile=shown,
                notice=self.notice,
                offer_reload=self.offer_reload,
                dirty=self.dirty,
                lock_note=self.lock_note,
                question=self.question,
                answers=self.answers,
                can_rename_and_delete=self.can_rename_and_delete,
                rename_note=self.rename_note,
                dials={}
                if shown is None
                else {f.dial: self.dial(f.dial) for f in shown.dial_fields},
                additions={}
                if shown is None
                else {
                    f.language: self.addition(f.language)
                    for f in shown.addition_fields
                },
            )

    # ------------------------------------------------------------------
    # Editing
    # ------------------------------------------------------------------

    def set_dial(self, dial: str, word: str) -> None:
        """Choose *word* on *dial*.  Nothing is written."""
        with self._lock:
            self._refuse_if_locked()
            field = self._dial_field(dial)
            if word not in field.choices:
                raise ValueError(f"{word!r} is not a choice on the {dial} dial")
            _keep_if_changed(self._dials, dial, word, field.stored)
            self._edited()

    def set_addition(self, language: str, words: str) -> None:
        """Make *words* the addition for *language*.  Nothing is written."""
        with self._lock:
            self._refuse_if_locked()
            stored = self._addition_field(language).text
            _keep_if_changed(self._additions, language, words, stored)
            self._edited()

    def _edited(self) -> None:
        self._deleting = False
        # "Saved" would be untrue of the next edit.  That the file changed is
        # still so, and Reload stays offered.
        if not self.offer_reload:
            self._say(None)

    def _refuse_if_locked(self) -> None:
        shown = self.profile
        if shown is None:
            raise ValueError("no profile is shown")
        if shown.locked:
            raise LockedProfile(f"{shown.name} is locked and cannot be changed")

    # ------------------------------------------------------------------
    # Opening, saving, reloading
    # ------------------------------------------------------------------

    def opened(self, content: "WindowView") -> None:
        """The window was opened, and *content* is what the file says now.

        With unsaved edits the window keeps what it had read: the edits stay,
        and Save still compares the file with that reading.  Only the two
        lines at the top are brought up to date.
        """
        with self._lock:
            if self.dirty:
                self.content = dataclasses.replace(
                    self.content,
                    cleanup_off=content.cleanup_off,
                    problem=content.problem,
                )
                return
            self._pending = None
            self._deleting = False
            self._say(None)
            self._take(content)

    def save(self) -> bool:
        """Write the edits.  ``True`` when nothing is left unsaved.

        When it cannot, :attr:`notice` says why, nothing is written and the
        edits stay.  After a write the file is read again, so the window shows
        what was saved and the next Save compares against it.
        """
        with self._lock:
            if not self.dirty:
                return True
            name = self.profile.name
            if not self._written(
                lambda: self._write(name),
                f"profile {name!r} was not saved",
                NOT_SAVED,
            ):
                return False
            logger.info("profile %r saved", name)
            self._drop_edits()
            self._say(SAVED_NOTE)
            self._take(self._load())
            return True

    def _written(
        self, write: "Callable[[], object]", failed: str, not_written: str
    ) -> bool:
        """Run *write*.  When it cannot be done, :attr:`notice` says why, with
        *not_written* for anything but a changed file, and *failed* is logged."""
        try:
            write()
        except ConfigChangedOnDisk as exc:
            logger.warning("%s: %s", failed, exception_text(exc))
            self._say(CHANGED_NOTE, offer_reload=True)
            return False
        except Exception as exc:  # noqa: BLE001 — said in the window
            logger.error("%s: %s", failed, exception_text(exc))
            self._say(not_written.format(why=exception_message(exc)))
            return False
        return True

    def _nth(self) -> int:
        """How many profiles above the one shown share its name."""
        name = self.profile.name
        return sum(p.name == name for p in self.content.profiles[: self.chosen])

    def _write(self, name: str) -> None:
        read_as = self.content.file_text
        entries = edited_profile_entries(
            read_as,
            name,
            self._nth(),
            dials={
                dial: self._dial_field(dial).words.index(word)
                for dial, word in self._dials.items()
            },
            additions=dict(self._additions),
        )
        write_profiles(entries, read_as=read_as)

    def reload(self) -> bool:
        """Show the file as it is now, dropping any unsaved edits.

        A file that cannot be shown drops nothing: ``False``, with
        :attr:`notice` saying why and Reload still offered.
        """
        with self._lock:
            fresh = self._load()
            if not fresh.profiles:
                self._say(
                    NOT_RELOADED.format(why=fresh.problem or ""), offer_reload=True
                )
                return False
            self._drop_edits()
            self._pending = None
            self._deleting = False
            self._say(None)
            self._take(fresh)
            return True

    # ------------------------------------------------------------------
    # Copy, rename and delete
    # ------------------------------------------------------------------

    def copy(self, new_name: str) -> bool:
        """Make a new profile from the one shown, called *new_name* without the
        spaces around it, and show it.  ``False`` when nothing was written, with
        :attr:`notice` saying why."""
        with self._lock:
            shown = self.profile
            if shown is None:
                raise ValueError("no profile is shown")
            if self._has_to_wait():
                return False
            new_name = new_name.strip()
            if not self._name_is_free(new_name):
                return False
            read_as, nth = self.content.file_text, self._nth()
            return self._change(
                lambda: write_profiles(
                    copied_profile_entries(read_as, shown.name, nth, new_name),
                    read_as=read_as,
                    keep_standard=True,
                ),
                f"profile {shown.name!r} copied to {new_name!r}",
                COPIED_NOTE.format(name=new_name),
                show=new_name,
            )

    def rename(self, new_name: str) -> bool:
        """Call the profile shown *new_name*, without the spaces around it.  The
        name it already has changes nothing.  ``False`` when it was refused or
        could not be written, with :attr:`notice` saying why."""
        with self._lock:
            self._refuse_if_locked()
            if self._has_to_wait():
                return False
            old = self.profile.name
            new_name = new_name.strip()
            if new_name == old:
                self._say(None)
                return True
            if not self._name_is_free(new_name):
                return False
            read_as, nth = self.content.file_text, self._nth()
            return self._change(
                lambda: write_profiles(
                    renamed_profile_entries(read_as, old, nth, new_name),
                    read_as=read_as,
                    # Of two profiles with one name, the first is in force.
                    active_move=(old, new_name) if nth == 0 else None,
                    keep_standard=True,
                ),
                f"profile {old!r} renamed to {new_name!r}",
                RENAMED_NOTE.format(name=new_name),
                show=new_name,
            )

    def request_delete(self) -> bool:
        """The user chose Delete.  ``True`` when :attr:`question` now asks
        whether to; nothing is written until :meth:`answer` says so."""
        with self._lock:
            self._refuse_if_locked()
            if self._has_to_wait():
                return False
            self._say(None)
            self._deleting = True
            return True

    def _delete(self) -> None:
        name, nth = self.profile.name, self._nth()
        read_as = self.content.file_text
        standard = default_profile().name
        self._change(
            lambda: write_profiles(
                deleted_profile_entries(read_as, name, nth),
                read_as=read_as,
                active_move=(name, standard) if nth == 0 else None,
                keep_standard=True,
            ),
            f"profile {name!r} deleted",
            DELETED_NOTE.format(name=name),
            # Whichever is active now.
            show=None,
        )

    def _has_to_wait(self) -> bool:
        if self.question is not None:
            self._say(ANSWER_FIRST)
        elif self.dirty:
            self._say(SAVE_FIRST.format(name=self.profile.name))
        else:
            return False
        return True

    def _name_is_free(self, name: str) -> bool:
        if not name:
            self._say(NAME_EMPTY)
            return False
        # Standard is taken even where the window lists none.
        taken = {default_profile().name, *(p.name for p in self.content.profiles)}
        if name in taken:
            self._say(NAME_TAKEN.format(name=name))
            return False
        return True

    def _change(
        self,
        write: "Callable[[], object]",
        done: str,
        notice: str,
        *,
        show: "str | None",
    ) -> bool:
        """One action: write, read the file again and show the profile called
        *show*, or else the active one."""
        if not self._written(write, f"not done: {done}", NOT_CHANGED):
            return False
        logger.info("%s", done)
        self._say(notice)
        fresh = self._load()
        self.chosen = fresh.chosen(show)
        self.content = fresh
        return True

    # ------------------------------------------------------------------
    # Leaving a profile
    # ------------------------------------------------------------------

    def request_profile(self, index: int) -> bool:
        """The user chose the profile at *index*.  ``True`` when it is shown;
        ``False`` when :attr:`question` has to be answered first, or when
        *index* is no row of the current reading.

        A row from a list the window has since replaced (a tray opening on a
        shorter file) is refused with nothing changed, raised or asked, and a
        WARNING; the drawing then shows the current list (#382).  An in-range
        index from an older list is not told apart.
        """
        with self._lock:
            if self.content is None or not 0 <= index < len(self.content.profiles):
                logger.warning(
                    "ignored a click on row %d: the window now lists %d "
                    "profile(s)",
                    index,
                    0 if self.content is None else len(self.content.profiles),
                )
                return False
            self._deleting = False
            if index == self.chosen:
                self._pending = None
                return True
            if self.dirty:
                self._pending = (index, self.content.profiles[index].name)
                return False
            self._say(None)
            self.chosen = index
            return True

    def request_close(self) -> bool:
        """The user is closing the window.  ``True`` when it may close;
        ``False`` when :attr:`question` has to be answered first."""
        with self._lock:
            self._deleting = False
            if self.dirty:
                self._pending = _CLOSE
                return False
            return True

    def close_requested(self, ask: "Callable[[], None]") -> bool:
        """What the drawing's close handler returns: ``True`` keeps the window
        up, ``False`` lets it hide.

        When it is kept up, *ask* is called to put :attr:`question` on screen,
        after the lock is given back.
        """
        keep_up = not self.request_close()
        if keep_up:
            ask()
        return keep_up

    def request_quit(self, quit_now: "Callable[[], None]") -> bool:
        """The user chose *Quit* in the tray (#379).  ``True`` when Tersio may
        quit at once; ``False`` when :attr:`question` has to be answered first,
        and then *quit_now* is called once the answer lets go of the edits.

        A question already pending, about closing or switching, becomes the
        quit question.  A delete question does not block Quit while nothing is
        unsaved.  *quit_now* is called on whichever thread answers, after the
        lock is given back, so it must itself be safe to call from any thread.
        """
        with self._lock:
            if not self.dirty:
                return True
            self._deleting = False
            self._pending = _QUIT
            self._quit_now = quit_now
            return False

    def answer(self, choice: str) -> bool:
        """Answer :attr:`question` with one of :attr:`answers`: :data:`SAVE`,
        :data:`DISCARD` or :data:`STAY` about unsaved edits, :data:`DELETE` or
        :data:`KEEP` about a delete.  ``True`` when the window is now to close.

        A save that fails stays, with the edits and :attr:`notice`.  A question
        raised by :meth:`request_quit` that ends in a Save that worked, or in
        Discard, calls the *quit_now* it was given, and the window is left up.
        """
        if choice not in (SAVE, DISCARD, STAY, DELETE, KEEP):
            raise ValueError(f"{choice!r} is not an answer")
        quit_now = self._answer_quit(choice)
        if quit_now is not None:
            quit_now()
            return False
        return self._answer(choice)

    def _answer_quit(self, choice: str) -> "Callable[[], None] | None":
        """What to call when *choice* answers a quit question by letting go of
        the edits, after doing what the answer does; ``None`` otherwise, with
        nothing done.

        Keep and Delete answer a delete question, never this one: like any
        answer to a question no longer asked they do nothing, and the quit
        question stays up."""
        with self._lock:
            if self._deleting or self._pending != _QUIT or choice in (DELETE, KEEP):
                return None
            quit_now = self._quit_now
            self._pending = None
            self._quit_now = None
            if choice == STAY or quit_now is None:
                return _nothing
            if choice == SAVE:
                return quit_now if self.save() else _nothing
            self._discard()
            return quit_now

    def _answer(self, choice: str) -> bool:
        with self._lock:
            # An answer to a question no longer asked does nothing: it must
            # not be read as one to the other question.
            if choice in (DELETE, KEEP):
                if self._deleting:
                    self._deleting = False
                    if choice == DELETE:
                        self._delete()
                return False
            if self._deleting:
                raise ValueError(f"{choice!r} does not answer {self.question!r}")
            leads_to = self._pending
            self._pending = None
            if leads_to is None or choice == STAY:
                return False
            if choice == SAVE:
                if not self.save():
                    return False
            else:
                self._discard()
            if leads_to == _CLOSE:
                return True
            index, name = leads_to
            self.chosen = _place(self.content, index, name)
            return False

    def _discard(self) -> None:
        self._drop_edits()
        # A reading already known to be stale is not left on screen.
        if self.offer_reload:
            fresh = self._load()
            if fresh.profiles:
                self._take(fresh)
        self._say(None)

    # ------------------------------------------------------------------

    def _take(self, content: "WindowView") -> None:
        """Show *content*, staying on the profile shown if it is still there."""
        name = None if self.profile is None else self.profile.name
        self.chosen = _place(content, self.chosen, name)
        self.content = content

    def _drop_edits(self) -> None:
        self._dials.clear()
        self._additions.clear()

    def _say(self, notice: "str | None", *, offer_reload: bool = False) -> None:
        self.notice = notice
        self.offer_reload = offer_reload


def _nothing() -> None:
    """What a quit answer calls when Tersio is to keep running."""


def _keep_if_changed(edits: "dict[str, str]", key: str, value: str, stored: str) -> None:
    if value == stored:
        edits.pop(key, None)
    else:
        edits[key] = value


def _place(
    content: "WindowView", index: "int | None", name: "str | None"
) -> "int | None":
    """Where the profile that was at *index* under *name* is in *content*.

    The place is tried first: two profiles may share a name.
    """
    profiles = content.profiles
    if index is not None and index < len(profiles) and profiles[index].name == name:
        return index
    return content.chosen(name)


__all__ = [
    "ANSWERS",
    "ANSWER_FIRST",
    "CHANGED_NOTE",
    "COPIED_NOTE",
    "COPY_LABEL",
    "DELETE",
    "DELETED_NOTE",
    "DELETE_ANSWERS",
    "DELETE_LABEL",
    "DELETE_QUESTION",
    "DISCARD",
    "KEEP",
    "LOCKED_NOTE",
    "NAME_EMPTY",
    "NAME_HINT",
    "NAME_TAKEN",
    "NOT_CHANGED",
    "NOT_RELOADED",
    "NOT_SAVED",
    "RELOAD_LABEL",
    "RENAMED_NOTE",
    "RENAME_LABEL",
    "RENAME_NOTE",
    "SAVE",
    "SAVE_FIRST",
    "SAVED_NOTE",
    "SAVE_LABEL",
    "STAY",
    "UNSAVED_QUESTION",
    "AdditionField",
    "DialField",
    "ProfileEditor",
]
