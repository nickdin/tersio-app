"""What the profile window shows, and the one window that shows it (ADR-0012).

The **window** is opened from the tray menu's *Profiles…* entry (GitHub issue
#352): the profiles with the active one and the locked one marked, the chosen
profile's dials as words, its two additions, the three prompts as they are
sent, and one line when cleaned dictation is off.  While the revision key is on,
the revision's prompt stands beside the three, the same under every profile
(#639).  Every profile but Standard
can be edited and saved there (#354), renamed and deleted, and any profile
copied (#355); what those do, and what is edited and not yet saved, is
:mod:`tersio.profile_edit`'s.

**Everything the window says is decided here, in plain data**, so a test reads
what it shows without drawing anything.  The drawing is
:mod:`tersio.desktop.profile_window_gtk` (the window and the Profiles page,
with the History page in :mod:`tersio.desktop.history_page_gtk`), which puts
these strings on screen and holds no decision of its own.  Nothing here imports GTK: the drawing is
reached only through :func:`_import_window`, the seam the tests replace, as
they replace :func:`tersio.box._import_box` for the box.  The two have one
shape: ``_import_box`` asks :func:`tersio.desktop.box_surface` for its class,
and ``_import_window`` asks :func:`tersio.desktop.profile_window_surface`.

**The profiles are read from the file at every opening**, never kept from
start-up: ``config.json`` is the one place a profile lives, and a change to it
takes effect without a restart (ADR-0012).  :func:`read_config` only reads: it
never moves, creates or writes the file, because showing a file somebody may be
half-way through editing is no reason to touch it.  The window writes it only
on Save, Copy, Rename and a confirmed Delete.

**This module assembles no prompt, and names no addition field.**  Each view is
what :func:`tersio.cleanup.build_system_prompt` returns, with the same closing
line about an unmeasured model that ``./run.sh prompt`` adds, taken from
:mod:`tersio.prompt_cli`.  The user's own words, in the two additions and in the
highlight, are found in that builder's output: what it returns with the
additions, past what it returns without them.  So the window shows an addition
as it is sent, and the builder stays the one reader that decides what is sent.
The field a user edits holds their words as the file has them, which
:func:`tersio.config.addition_text` reads for editing.

**The history is a second part of the same window** (GitHub issue #475): the
tray's *History…* entry opens it at :class:`tersio.history_window.HistoryPart`,
which the window is handed when there is one.  Everything the history shows is
decided in :mod:`tersio.history` and :mod:`tersio.history_window`; this module
only opens the window at it.  A window built with no history part, as every test
that does not ask for one builds it, has only the profiles.

**The cleanup-off line reads the tray's own** :class:`tersio.tray.CleanupState`
— the same object, never a second copy — each time the window is opened.  That
object tells one listener, the tray's icon, so a window already on screen shows
the new answer when it is opened again.
"""
from __future__ import annotations

import dataclasses
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from tersio import road
from tersio.cleanup import ENGLISH, SWEDISH, build_system_prompt
from tersio.config import (
    Config,
    ConfigNotUpdatable,
    Profile,
    addition_text,
    config_path,
    default_profile,
    loads_settings,
    not_an_object_message,
)
from tersio.exception_text import exception_message, exception_text
from tersio.history_window import HistoryPart
from tersio.profile_edit import AdditionField, DialField, ProfileEditor
from tersio.prompt_cli import measured_on, model_line
from tersio.revision_prompt import REVISION_PROMPT
from tersio.tray import CleanupState, cleanup_off_label

logger = logging.getLogger(__name__)

TITLE = "Tersio — Profiles"
#: The window's two parts, by the name :meth:`ProfileWindow.open` takes.
PROFILES_PART = "profiles"
HISTORY_PART = "history"
ACTIVE_MARK = "active"
LOCKED_MARK = "locked"
NO_ADDITION = "(none)"
#: Shown beside the English addition, which the translation prompt also carries
#: (ADR-0011).
TRANSLATION_NOTE = "This addition also goes under the translation prompt."
#: What the drawing says above a prompt that carries the user's own words.
MARKED_NOTE = "The highlighted text is your own addition."
#: For a level in ``config.json`` that is not a whole number.  ``2.0`` is one.
NOT_A_LEVEL = "not a level — check config.json"

#: Each dial's heading and one word per level, lowest first.  Labels for the
#: levels described in :class:`tersio.config.Profile`, carried from Dikta; the
#: levels themselves are not changed.
DIAL_WORDS: "tuple[tuple[str, str, tuple[str, ...]], ...]" = (
    ("polish", "Polish", ("Minimal", "Light", "More", "Hard")),
    (
        "written_language",
        "Written language",
        ("Keep spoken", "Light", "Conventional", "Formal"),
    ),
    (
        "freedom",
        "Freedom",
        ("Exact words", "Grammar and word order", "Rephrase for flow", "Free rewrite"),
    ),
    (
        "structure",
        "Structure",
        ("None", "Paragraphs", "Lists where they fit", "Active structuring"),
    ),
    ("emoji", "Emoji", ("Never", "Keep if spoken", "Add where they fit")),
)

#: The three prompt views: heading, the language heard, and whether it was
#: spoken on the translate key.
PROMPT_VIEWS: "tuple[tuple[str, str, bool], ...]" = (
    ("Swedish", SWEDISH, False),
    ("English", ENGLISH, False),
    ("Translation", SWEDISH, True),
)
#: The heading of the revision's prompt, shown only while the revision key is
#: on.  It belongs to no profile: no builder is asked and nothing is added to it
#: (:mod:`tersio.revision_prompt`).
REVISION_VIEW_TITLE = "Revision"


@dataclasses.dataclass(frozen=True)
class PromptView:
    """One prompt as sent.  *mine* is where the user's own addition sits in
    *text*, as a pair of character offsets, or ``None`` when there is none."""

    title: str
    text: str
    mine: "tuple[int, int] | None" = None


@dataclasses.dataclass(frozen=True)
class AdditionView:
    """One of the two additions, as it is sent, with the note that goes with it."""

    title: str
    text: str
    note: "str | None" = None


@dataclasses.dataclass(frozen=True)
class ProfileView:
    """Everything the window shows about one profile."""

    name: str
    active: bool
    locked: bool
    dials: "tuple[tuple[str, str], ...]"
    additions: "tuple[AdditionView, ...]"
    prompts: "tuple[PromptView, ...]"
    #: The same dials and additions as fields to edit.
    dial_fields: "tuple[DialField, ...]"
    addition_fields: "tuple[AdditionField, ...]"

    @property
    def tags(self) -> "tuple[str, ...]":
        """The words beside the name in the list, active first: drawn as small
        tags, not as a parenthesis after the name (issue #477)."""
        return tuple(
            mark
            for mark, applies in ((ACTIVE_MARK, self.active), (LOCKED_MARK, self.locked))
            if applies
        )


@dataclasses.dataclass(frozen=True)
class WindowView:
    """The whole window.  *cleanup_off* and *problem* are the lines at the top,
    each ``None`` when there is nothing to say.  *file_text* is the whole of
    ``config.json`` as read for this, which Save compares the file with."""

    cleanup_off: "str | None"
    profiles: "tuple[ProfileView, ...]"
    problem: "str | None" = None
    file_text: "str | None" = None

    def chosen(self, previous: "str | None" = None) -> "int | None":
        """Which profile the window shows: *previous* if it is still there,
        otherwise the active one.  ``None`` when there is no profile at all."""
        names = [profile.name for profile in self.profiles]
        if previous in names:
            return names.index(previous)
        for index, profile in enumerate(self.profiles):
            if profile.active:
                return index
        return 0 if self.profiles else None


def dial_word(profile: Profile, dial: str) -> str:
    """The word for *profile*'s level on *dial*.

    Held inside the dial's range the way the prompt builder holds it, so the
    word names the level the prompt is actually built from.
    """
    words = next(words for name, _, words in DIAL_WORDS if name == dial)
    try:
        # The builder's own clamp, so ``2.0`` is level 2 here as it is there.
        level = max(0, min(len(words) - 1, getattr(profile, dial)))
    except TypeError:
        return NOT_A_LEVEL
    if level != int(level):
        return NOT_A_LEVEL
    return words[int(level)]


def _built(profile: Profile, language: str, translated: bool) -> "tuple[str, str]":
    """The prompt for *profile*, and the user's own words at the end of it
    (empty when none are sent)."""
    prompt = build_system_prompt(profile, language, translate=translated)
    shipped = build_system_prompt(
        dataclasses.replace(profile, addition_swedish="", addition_english=""),
        language,
        translate=translated,
    )
    if prompt == shipped:
        return prompt, ""
    if not prompt.startswith(shipped):
        raise ValueError("the addition is not at the end of the prompt")
    # What follows the shipped prompt is a blank line, the one-line heading, a
    # blank line and the user's words; only the words are theirs.
    after = prompt[len(shipped) :]
    return prompt, after[after.index("\n\n", 2) + 2 :]


def _addition_as_sent(profile: Profile, language: str) -> str:
    """*profile*'s addition for *language*, as the builder sends it.

    Asked at Standard's dials, so a dial the builder cannot read does not hide
    the user's words.
    """
    standard = default_profile()
    readable = dataclasses.replace(
        profile, **{dial: getattr(standard, dial) for dial, _, _ in DIAL_WORDS}
    )
    return _built(readable, language, False)[1] or NO_ADDITION


def _prompt_view(
    cfg: Config, profile: Profile, title: str, language: str, translated: bool
) -> PromptView:
    """The prompt as ``./run.sh prompt`` prints it, with the addition located."""
    try:
        prompt, words = _built(profile, language, translated)
    except Exception as exc:  # noqa: BLE001 — said in the view it belongs to
        logger.error(
            "the %s prompt of profile %r could not be built: %s",
            title,
            profile.name,
            exception_text(exc),
        )
        return PromptView(title, f"This prompt cannot be built: {exception_message(exc)}")
    mine = (len(prompt) - len(words), len(prompt)) if words else None
    text = prompt
    if cfg.cleanup_model != measured_on(cfg.cleanup_provider):
        text += (
            "\n"
            + model_line(cfg.cleanup_model, language, translated=translated)
            + "\n"
        )
    return PromptView(title, text, mine)


def _profile_view(cfg: Config, profile: Profile, *, active: bool) -> ProfileView:
    return ProfileView(
        name=profile.name,
        active=active,
        locked=profile.name == default_profile().name,
        dials=tuple(
            (heading, dial_word(profile, dial)) for dial, heading, _ in DIAL_WORDS
        ),
        additions=(
            AdditionView("Swedish addition", _addition_as_sent(profile, SWEDISH)),
            AdditionView(
                "English addition",
                _addition_as_sent(profile, ENGLISH),
                TRANSLATION_NOTE,
            ),
        ),
        prompts=(
            *(_prompt_view(cfg, profile, *prompt_view) for prompt_view in PROMPT_VIEWS),
            *(
                (PromptView(REVISION_VIEW_TITLE, REVISION_PROMPT),)
                if cfg.revision_key
                else ()
            ),
        ),
        dial_fields=tuple(
            DialField(
                dial,
                heading,
                words,
                dial_word(profile, dial),
            )
            for dial, heading, words in DIAL_WORDS
        ),
        addition_fields=(
            AdditionField(
                SWEDISH, "Swedish addition", addition_text(profile, SWEDISH)
            ),
            AdditionField(
                ENGLISH,
                "English addition",
                addition_text(profile, ENGLISH),
                TRANSLATION_NOTE,
            ),
        ),
    )


def _cleanup_off(cleanup: CleanupState, revision_key: bool) -> "str | None":
    remedy = cleanup.remedy
    if remedy is None:
        return None
    return cleanup_off_label(remedy, revision_key=revision_key)


def view(cfg: Config, cleanup: CleanupState) -> WindowView:
    """What the window shows for the settings *cfg* and the state *cleanup*."""
    in_force = cfg.get_active_profile()
    return WindowView(
        cleanup_off=_cleanup_off(cleanup, cfg.revision_key),
        profiles=tuple(
            # The very object a dictation is cleaned with: two profiles may
            # share a name, or be equal in every field.
            _profile_view(cfg, profile, active=profile is in_force)
            for profile in cfg.profiles
        ),
    )


def read_config() -> Config:
    """``config.json`` as it is now, without moving or writing anything.

    The file is read once, and what the window shows is built from that one
    reading, with the checks :meth:`tersio.config.Config.reread_profiles` makes.
    :meth:`tersio.config.Config.load` is never called from here: it creates a
    missing file and sets an unusable one aside.  A file that cannot be read as
    settings raises :class:`tersio.config.ConfigNotUpdatable` and is left where
    it is.  So does a missing file: a running Tersio keeps the profiles it last
    read, so the defaults would name an active profile that may not be in use.
    """
    path = config_path()
    try:
        return _read_once(path)
    except FileNotFoundError as exc:
        raise ConfigNotUpdatable(
            f"{path} is missing. Until it is back, a running Tersio keeps the "
            "profiles it last read."
        ) from exc
    # The two clauses below are what a re-read also gives up on: a file nested
    # too deeply, and one that cannot be read or decoded (see
    # :meth:`tersio.config.Config.reread_profiles`).
    except RecursionError as exc:
        why, cause = "it is nested too deeply to be followed", exc
    except (OSError, ValueError, TypeError) as exc:
        why, cause = str(exc), exc
    raise ConfigNotUpdatable(f"{path} could not be read as settings ({why})") from cause


def _read_once(path: Path) -> Config:
    """The settings the window uses, from one reading of *path*."""
    text = path.read_text(encoding="utf-8")
    data = loads_settings(text)
    if not isinstance(data, dict):
        raise ConfigNotUpdatable(not_an_object_message(path, data))
    shown = {
        key: data[key]
        for key in ("profiles", "active_profile", "cleanup_provider", "cleanup_model")
        if key in data
    }
    Config._coerce_profiles(shown)  # noqa: SLF001
    cfg = Config(**shown)
    cfg._settle_profiles()  # noqa: SLF001
    cfg._reset_invalid_additions()  # noqa: SLF001
    cfg.file_text = text
    return cfg


class Drawing(Protocol):
    """The window on screen, reduced to the one thing asked of it.  It is built
    with the window's :class:`tersio.profile_edit.ProfileEditor`, which it
    hands every click and keystroke to."""

    def show(self, content: WindowView) -> None:
        """Put *content* in the window and bring the window forward.  The same
        window every time, whether it is on screen, behind another or closed.
        Raises when it cannot be done."""
        ...


class ProfileWindowError(RuntimeError):
    """The window cannot be drawn.  Carries the reason and the fix."""


def _import_window() -> "type":
    """Import and return the class that draws the window.

    A module-level function on purpose, in the same shape as
    :func:`tersio.box._import_box`: the tests replace it, and the toolkit is
    imported only when somebody opens the window.  The class comes from
    :func:`tersio.desktop.profile_window_surface`, the layer's surface, never
    from the drawing's module.
    """
    try:
        from tersio.desktop import profile_window_surface  # noqa: PLC0415

        return profile_window_surface()
    except (ImportError, OSError, ValueError) as exc:
        raise ProfileWindowError(
            f"the profile window cannot be drawn: {exc}. It needs the same system "
            f"packages as the box. {road.cannot_draw_remedy()}"
        ) from exc


class ProfileWindow:
    """The one profile window.  Opening it again brings the same one forward.

    Parameters
    ----------
    cleanup:
        The tray's own :class:`tersio.tray.CleanupState`.
    load:
        How to read the settings, asked at every opening.
    running:
        The daemon's own settings.  Only the profiles and the active one are
        re-read while Tersio runs, so the model note under a prompt takes the
        engine and the model from here, and whether the revision key is on
        (which was settled when the hotkeys were claimed).  Without it they
        come from what *load* read.
    history:
        The history's part of the window (:class:`tersio.history_window.HistoryPart`).
        Without it the window has no history and :meth:`open_history` raises.
    """

    def __init__(
        self,
        *,
        cleanup: CleanupState,
        load: "Callable[[], Config]" = read_config,
        running: "Config | None" = None,
        history: "HistoryPart | None" = None,
    ) -> None:
        self._cleanup = cleanup
        #: The history's part of the window, or ``None`` for a window with only
        #: the profiles.  Handed to the drawing when it is built.
        self.history = history
        self._running = running
        self._load = load
        self._drawing: "Drawing | None" = None
        #: What is shown, and what is edited and not saved.
        self.editor = ProfileEditor(self._content)
        #: Two clicks arrive on two worker threads, and only one may build.
        self._lock = threading.Lock()

    def _content(self) -> WindowView:
        try:
            cfg = self._load()
        except ConfigNotUpdatable as exc:
            logger.error(
                "the profile window cannot show the profiles: %s", exception_text(exc)
            )
            return WindowView(
                cleanup_off=_cleanup_off(
                    self._cleanup,
                    self._running is not None and self._running.revision_key,
                ),
                profiles=(),
                problem=f"The profiles cannot be shown: {exception_message(exc)}",
            )
        # Taken first: ``replace`` makes a new object without it.
        file_text = cfg.file_text
        if self._running is not None:
            cfg = dataclasses.replace(
                cfg,
                cleanup_provider=self._running.cleanup_provider,
                cleanup_model=self._running.cleanup_model,
                revision_key=self._running.revision_key,
            )
        return dataclasses.replace(view(cfg, self._cleanup), file_text=file_text)

    def open(self) -> None:
        """Read the settings and show them.  With unsaved edits the window comes
        forward with them still in it.  Blocks, so the tray calls it on a
        thread.  Raises when the window cannot be drawn."""
        with self._lock:
            self.editor.opened(self._content())
            self._show()

    def open_history(self) -> None:
        """Read the record and show the window at the history; the settings are
        read as well, so the profiles are as they are now when the user turns to
        them.  Blocks, so the tray calls it on a thread.  Raises when the window
        cannot be drawn, and when this window has no history part."""
        if self.history is None:
            raise ProfileWindowError("this window has no history part to open")
        with self._lock:
            self.editor.opened(self._content())
            self.history.refresh_for_opening()
            self._show(HISTORY_PART)

    def _show(self, part: str = PROFILES_PART) -> None:
        """Draw the window at *part*, built the first time, and bring it
        forward.  The caller holds :attr:`_lock`."""
        if self._drawing is None:
            drawing = _import_window()(self.editor)
            if self.history is not None:
                drawing.attach_history(self.history)
            self._drawing = drawing
        if part == HISTORY_PART:
            self._drawing.show_history(self.editor.content)
        else:
            self._drawing.show(self.editor.content)

    def ask_to_quit(self, quit_now: "Callable[[], None]") -> bool:
        """*Quit* was chosen in the tray (#379).  ``True`` when the window now
        asks Save / Discard / Stay about unsaved edits, and *quit_now* is called
        from the answer that lets go of them; ``False`` when Tersio may quit
        at once.  Blocks, so the tray calls it on a thread.

        With nothing unsaved, or no window ever opened, nothing is drawn.  When
        the question cannot be drawn Tersio quits anyway, and a WARNING names
        the profile whose edits are dropped: a quit that hangs on a window that
        cannot appear would be worse, and a silent drop worse again.
        """
        with self._lock:
            if self.editor.request_quit(quit_now):
                return False
            name = self.editor.profile.name
            try:
                self._show()
            except Exception as exc:  # noqa: BLE001 — Tersio quits, said in the log
                logger.warning(
                    "quitting without asking: the profile window could not be "
                    "drawn to ask about the unsaved edits to profile %r, which "
                    "are dropped: %s",
                    name,
                    exception_text(exc),
                )
                return False
            return True


def build(
    *,
    cleanup: CleanupState,
    running: "Config | None" = None,
    history: "HistoryPart | None" = None,
) -> ProfileWindow:
    """The window :mod:`tersio.daemon` hands the tray.  Draws nothing yet, so
    it cannot fail: the toolkit is first asked when the window is opened."""
    return ProfileWindow(cleanup=cleanup, running=running, history=history)


__all__ = [
    "ACTIVE_MARK",
    "HISTORY_PART",
    "PROFILES_PART",
    "DIAL_WORDS",
    "LOCKED_MARK",
    "MARKED_NOTE",
    "NOT_A_LEVEL",
    "NO_ADDITION",
    "PROMPT_VIEWS",
    "REVISION_VIEW_TITLE",
    "TITLE",
    "TRANSLATION_NOTE",
    "AdditionView",
    "Drawing",
    "ProfileView",
    "ProfileWindow",
    "ProfileWindowError",
    "PromptView",
    "WindowView",
    "build",
    "dial_word",
    "read_config",
    "view",
]
