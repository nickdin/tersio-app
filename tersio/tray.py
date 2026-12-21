"""The icon in the panel: Tersio saying it is here, and the two things it does.

Tersio is an application you do not start (GitHub issue #39).  It comes up at
login, and from then on nothing about it is visible: no window, no terminal, no
task in the switcher.  That is the point and it is also the danger — an
application nobody can see is indistinguishable from one that died at login,
and the hotkey that answers nothing looks the same either way.  This icon is
the difference.  It sits in the right-hand always-running area of the panel and
says, by existing, that Tersio is there.

**Two entries and no more.**  *Pause* and *Quit*.  Everything else Tersio can be
asked has a hotkey already, and a menu that grows is a menu somebody has to
read.  The one thing above them is not an entry: when cleaned dictation cannot
work, a line that cannot be clicked says so and names the fix (GitHub issue
#43).  It is there only while that is true, so the menu somebody reads every
day is still two entries long.

Pause is not quit
-----------------
A paused Tersio still holds its four global shortcuts and still has both
Whisper models in memory, so coming back is instantaneous.  What it does is
refuse to *begin* anything: a press on any of the three dictation keys opens no
microphone, and a press on the mark key writes no judgment.  It is for a phone
call, a game, or somebody else at the keyboard.

**A dictation already being spoken is not thrown away by a pause.**  Only the
beginnings are refused; an ending goes through as it always did, so the
sentence in the microphone when the pause was clicked is transcribed and
delivered like any other.  ``tersio/daemon.py`` states the rule Tersio has kept
since GitHub issue #36 — nothing recorded is ever thrown away — and a pause is
not an exception to it.

**And the picture changes.**  A pause the user forgot about is a Tersio that
appears broken, so the icon has to be readable across the room: a microphone
when Tersio is listening for its hotkeys, a crossed-out microphone when it is
not.  The tooltip says the same thing in words, for the hover.

Three states, three pictures
----------------------------
A pause is not the only way Tersio can be less than well, and GitHub issue #43
is the other one: **cleaned dictation needs an API key, and the key can be
missing while everything else works.**  Raw dictation is untouched by that — it
needs no key and no network — so this is a Tersio that is half there, and half
there is exactly the state an icon has to be able to say out loud.

So the icon has three pictures: *listening*, *paused*, and a warning triangle.
The warning was first only *cleaned dictation is off*; since GitHub issue #278
it is the picture for any of five warnings (below).  Each picture is
distinguishable from the other two at a glance, which is the criterion; the
words behind the first two and the cleanup warning are :data:`RUNNING_TOOLTIP`,
:data:`PAUSED_TOOLTIP` and :data:`CLEANUP_OFF_TOOLTIP`.

**The third picture covers five warnings, since GitHub issue #278** — cleaned
dictation off, hotkeys missing, a card that could not be shown, the chosen
microphone missing, and pasting with no focus guard (:attr:`Tray.needs_attention`
lists them).  Omarchy's
bar shows only a tray item's title on hover and never the description, so a
hotkey with no key, a card that could not be shown, a missing microphone or a
paste with no focus guard were invisible there.  The warning triangle now means
"something here needs you" for all of them, and the tooltip's title says so
(:data:`NEEDS_ATTENTION_TITLE`) exactly when :attr:`Tray.needs_attention`.  A
hotkey check that could not ask is not one of them: unknown is not missing.
Short of a warning, a running recording takes the title
(:data:`RECORDING_TITLE`, GitHub issue #291), because "ready — press a
dictation hotkey to talk" was false while the microphone was open; it changes
the words only, never the picture.

**A pause wins the picture when both are true.**  Pausing is something the user
just did and will forget having done, and the whole reason this icon exists is
that a forgotten pause looks like a fault; a picture that hid it behind the
cleanup warning would re-open that.  The tooltip and the menu say both.

**The two ways of having no key read differently, in words rather than in
pictures.**  Nothing stored yet and a keyring that could not be asked at all
need different repairs, and telling somebody with a locked keyring to store a
key sends them to the command that repeats the failure.  Both arrive here
already phrased, as :attr:`tersio.cleanup.CleanupUnavailable.remedy`, so this
module never has to know which is which — it prints what it was handed.

Where the facts live
--------------------
:class:`Pause` holds one and :class:`CleanupState` holds the other, and each is
passed to both halves rather than copied into them.  The tray is the only thing
that writes the pause and :class:`tersio.daemon.Dictation` is the only thing
that reads it.  Two copies would drift, and the shape that drift takes is the
worst one available: a hotkey that does nothing beside an icon that says
everything is fine.

The cleanup flag runs the other way round — the daemon writes it, every time a
cleaned dictation asks whether there is a key, and this module reads it.  It is
the same argument in reverse, and it has one more edge: **the answer is never
held from start-up.**  Since GitHub issue #95 the key lives in the desktop
secret store, which answers a running process at any moment, so an icon painted
once at login would go on saying "no key" for the rest of the day after the key
was stored.

How the picture gets onto the panel
-----------------------------------
Not by drawing.  A tray icon on this desktop is a *StatusNotifierItem* — two
D-Bus objects the panel reads and calls back into, with no window and no
toolkit anywhere near it.  :mod:`tersio.tray_sni` is that half, and it is kept
out of this module for the reason :mod:`tersio.desktop.layershell` is kept out of
:mod:`tersio.overlay`: everything worth testing is here, and nothing here needs
a desktop to run.

Failure
-------
**A tray that cannot be put on the panel costs the tray and nothing else.**
:func:`build` says so in the log and hands back a tray with no icon attached,
and Tersio dictates exactly as it did before this ticket.  That is the same
trade :func:`tersio.overlay.wrap` makes, and it is worth stating what it costs
here, because it costs more: with no terminal, a Tersio whose icon failed is
invisible again, and the log line nobody will read is the only sign.  That gap
is still open and always will be: an icon is what says "no key", so a desktop
with no tray at all falls back to the notification card :func:`tersio.daemon.run`
raises at start-up, which is what GitHub issue #59 left behind and #43 keeps.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Protocol

from tersio.cleanup import (
    CleanupUnavailable,
    REMEDY_OWN_SERVER_PASSWORD,
    REMEDY_SETUP,
    off_keys_words,
    remedy_own_server_password,
    remedy_setup,
)
from tersio.card_failure import CardFailure, card_failure_label
from tersio.config import (
    ProfileGone,
    read_profile_names,
    refusal_in_log,
    write_active_profile,
)
from tersio import road
from tersio.desktop import DesktopError
from tersio.exception_text import exception_text
from tersio.microphone_fallback import MicrophoneFallback, fallback_words
from tersio.recording_state import RecordingState

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from pathlib import Path

    from tersio.cleanup import Cleaner
    from tersio.desktop import MissingHotkeys

logger = logging.getLogger(__name__)

#: Tersio's own icons (GitHub issue #404), shipped in :data:`ICON_THEME_PATH`.
#: They are one-colour symbolic icons the panel recolours to its text colour,
#: told apart by shape, never by colour: the mark (Ready), a pause sign
#: (Paused) and two bars with a "!" (Needs attention).  Before issue #404 the
#: tray asked the desktop's theme for a microphone, a crossed-out microphone
#: and a warning triangle, so every theme drew it differently.  The names are
#: decided here and :mod:`tersio.tray_sni` only carries them.
#:
#: What the icon shows while Tersio is answering its hotkeys.
RUNNING_ICON = "tersio-ready-symbolic"

#: And while it is paused.  Pause wins over every warning.
PAUSED_ICON = "tersio-paused-symbolic"

#: And while the tray has anything to warn about (GitHub issue #43 began it with
#: a missing cleanup key; issue #278 widened it to every warning): it is the
#: picture for :attr:`Tray.needs_attention`.  The states it reports are not
#: about the microphone working, so the shape is the mark's first two bars with
#: a "!" and the tooltip and the menu then explain.  Never amber or red: this
#: one is told by its shape.
#:
#: **The protocol has another way to say this and Tersio does not use it.**
#: *StatusNotifierItem* has a ``NeedsAttention`` status with a second icon
#: property of its own; taking that road would mean a third announcement and a
#: second picture to keep correct, and it would hand the panel a decision about
#: how loudly to say it.  Changing the one picture says the same thing with
#: what is already here.
CLEANUP_OFF_ICON = "tersio-attention-symbolic"

#: The folder the tray item reports as its icon theme path: it holds
#: ``hicolor/{16x16,22x22,24x24}/status/<name>.svg`` for the three names above.
#: Inside the package, so it is there wherever Tersio runs from; the files are
#: the exact ones in ``docs/design/handoff/icons/hicolor/`` (they keep the
#: colour-scheme stylesheet the panel needs to recolour them).
#:
#: **The same folder also holds three flat files with no extension, named
#: exactly like the icon** (``tersio-ready-symbolic`` and the other two), and
#: Omarchy's bar needs them (issue #404, measured 2026-12-02).  Quickshell, the
#: toolkit behind that bar, looks a tray icon up in the desktop theme and then
#: opens ``<icon theme path>/<icon name>`` as one bare file; it never walks the
#: ``hicolor/<size>/status/`` tree below the path, so without these the bar
#: draws a missing-image checkerboard.  They are the 22 px design icons made
#: 64 px wide (the bar only shrinks a picture, never grows it) and filled white,
#: because the bar recolours by brightness and a dark fill would come out dim
#: on a dark bar; ``tests/test_own_icons.py`` derives them from the design icons
#: so they cannot drift.  Hosts that read the theme tree ignore them.
ICON_THEME_PATH = Path(__file__).resolve().parent / "icons"

#: What the panel calls this item when it has to name it — the tooltip's title,
#: and what appears in System Settings' list of tray icons.
TITLE = "Tersio"

#: The tooltip's title while :attr:`Tray.needs_attention` (GitHub issue #278).
#: Omarchy's bar shows only a tray item's title on hover and never its
#: description, which is where every state line goes, so the title has to say
#: that there is something to read and where.  The ``Title`` property the
#: panel lists the item under stays :data:`TITLE`.
NEEDS_ATTENTION_TITLE = "Tersio — needs attention: open the menu"

#: The tooltip's title while a recording runs and nothing needs attention
#: (GitHub issue #291): on Omarchy the title is all the hover shows, and
#: :data:`TITLE` alone said nothing while the microphone was open.
RECORDING_TITLE = "Tersio — recording"

#: The tooltip in each state.  It names Tersio because a panel holds a dozen
#: small pictures and none of them is labelled, and it names the state because
#: the whole reason the icon exists is to keep a pause from looking like a
#: fault.
RUNNING_TOOLTIP = "Tersio — ready. Press a dictation hotkey to talk."
PAUSED_TOOLTIP = "Tersio — paused. The hotkeys do nothing until you resume."

#: And the third state.  It says what still works as well as what does not,
#: because "cleaned dictation is off" on its own reads as "Tersio is off" to
#: somebody who is not thinking about the cleaned and translate hotkeys at that moment.  The
#: remedy is added after it by :attr:`Tray.tooltip`, from the state itself.
#: The three places that say cleaned dictation is off are functions of whether
#: the revision key is switched on (GitHub issue #639); each constant is the
#: wording with it off.
def cleanup_off_tooltip(revision_key: bool) -> str:
    return (
        f"Tersio — ready, but cleaned dictation is off, {off_keys_words(revision_key)}. "
        "Raw dictation works as usual."
    )


CLEANUP_OFF_TOOLTIP = cleanup_off_tooltip(False)

#: Both at once.  Two sentences rather than one, because they are two
#: independent things that happen to be true together, and a reader who fixes
#: one has to be told the other is still there.
def paused_and_cleanup_off_tooltip(revision_key: bool) -> str:
    return (
        "Tersio — paused. The hotkeys do nothing until you resume. "
        f"Cleaned dictation is off as well, {off_keys_words(revision_key)}."
    )


PAUSED_AND_CLEANUP_OFF_TOOLTIP = paused_and_cleanup_off_tooltip(False)

PAUSE_LABEL = "Pause"
RESUME_LABEL = "Resume"
QUIT_LABEL = "Quit"
#: The entry that ends a running recording (GitHub issue #279): the way out for
#: a dictation whose own key went silent.  Shown only while one runs.
FINISH_LABEL = "Finish the dictation"
#: And the same entry while what is being recorded is a revision's instruction
#: (GitHub issue #639).
FINISH_INSTRUCTION_LABEL = "Finish the instruction"

#: The hover's first sentence while a recording runs and Tersio is neither
#: paused nor without its cleanup key (GitHub issue #291), in place of
#: :data:`RUNNING_TOOLTIP`, whose "press a dictation hotkey to talk" is false
#: at that moment.  It names the menu entry that is there to click.
def recording_tooltip(finish_label: str) -> str:
    return (
        "Tersio — recording. Finish it with the same hotkey, "
        f"or with {finish_label} in this menu."
    )


#: The same news when the first sentence has to stay a paused or cleanup-off
#: one: it follows that sentence and its remedy, ahead of the fault lines.  The
#: cleanup-off sentence keeps its "ready" there on purpose — it is about the
#: key, and the note right after it says what the microphone is doing.
def recording_note(finish_label: str) -> str:
    return (
        "A recording is running: finish it with the same hotkey, "
        f"or with {finish_label} in this menu."
    )


RECORDING_TOOLTIP = recording_tooltip(FINISH_LABEL)
RECORDING_NOTE = recording_note(FINISH_LABEL)

#: The first half of the line the menu carries while cleaned dictation is off.
#: The second half is the remedy, which arrives already phrased — see
#: :func:`cleanup_off_label`.
CLEANUP_OFF_LABEL = f"Cleaned dictation is off, {off_keys_words(False)}"

#: The same first half while the revision key is on, which it is by default
#: (GitHub issue #640): the menu names the revision key as off too.
CLEANUP_OFF_REVISION_LABEL = f"Cleaned dictation is off, {off_keys_words(True)}"

#: How long the panel is kept waiting while the key is looked up again on a
#: menu opening.  A bound rather than a measurement: with a key stored the
#: answer is already in this process and costs nothing, and the case that can
#: be slow is the one where the answer is the "off" the menu is already showing
#: (``tersio/secretstore.py`` — an absence is deliberately never cached).  So
#: the wait buys the one case worth having, a key stored a moment ago, and
#: refuses to hang a menu for the rest.
MENU_ASK_TIMEOUT_S = 1.0

#: The two menu entries' numbers.  A menu item on this protocol is identified
#: by an integer, and the numbers arrive back from the panel when one is
#: clicked, so they have to be fixed rather than positional — a menu that
#: renumbered itself when its labels changed would act on the wrong entry.
#: ``0`` is reserved: the protocol uses it for the root of the menu.
PAUSE_ITEM = 1
QUIT_ITEM = 2
#: The line about cleaned dictation being off.  It is in the menu only while
#: that is true.  **With a terminal opener wired it is the clickable
#: :data:`SET_UP_CLEANUP_LABEL`** (GitHub issue #699), which starts the running
#: road's setup command in a terminal; **without one it is the greyed statement**
#: naming that command, because a clickable entry that did nothing would be worse
#: than a label.  It has one number either way, because every entry the protocol
#: carries needs one and reusing another entry's would send its clicks to the
#: wrong place.
CLEANUP_ITEM = 3
SET_UP_CLEANUP_LABEL = "Set up cleanup…"


def setup_repairs(remedy: str) -> bool:
    """Whether the setup command is what *remedy* tells the user to run (#724).

    Only those remedies get the clickable :data:`SET_UP_CLEANUP_LABEL`: no key
    stored yet (:func:`tersio.cleanup.remedy_setup`) and the own server's
    password (:func:`tersio.cleanup.remedy_own_server_password`, which the
    remedy carries as its opening words).  A locked keyring, a mistyped
    ``cleanup_provider`` or ``cleanup_address`` and a missing library are
    repaired elsewhere, and setup would repeat the failure, so those keep the
    greyed line that names their own fix.
    """
    # Each in the running road's words and in the script road's constant: a
    # remedy is phrased where the error is made, which may be before the road
    # is read, and either spelling means setup.
    return remedy in (remedy_setup(), REMEDY_SETUP) or remedy.startswith(
        (remedy_own_server_password(), REMEDY_OWN_SERVER_PASSWORD)
    )
#: The line that says some hotkeys have no keyboard shortcut yet (GitHub issue #136).  Like
#: :data:`CLEANUP_ITEM` it is a statement, never enabled, present only while
#: it is true, and numbered on its own so no click can reach another entry.
MISSING_HOTKEYS_ITEM = 4
#: The entry that builds the mirror page and opens it (GitHub issue #139).
#: Present only when the tray was handed something to open it with.
MIRROR_ITEM = 5
MIRROR_LABEL = "How often Tersio gets it right…"
#: The entry that opens the profile window (GitHub issue #352), directly under
#: the mirror's.  Present only when the tray was handed a window to open.
PROFILES_ITEM = 11
PROFILES_LABEL = "Profiles…"
#: The entry that opens the same window at the history (GitHub issue #475),
#: directly under *Profiles…*.  Present only when the tray was handed something
#: to open it with.
HISTORY_ITEM = 12
HISTORY_LABEL = "History…"
#: The greyed line naming the running version (GitHub issue #137).  A statement,
#: never enabled, present only when the tray was handed the words for it.
VERSION_ITEM = 6
#: The greyed line saying the chosen microphone is missing and the system default
#: is in use (GitHub issue #57).  A statement like :data:`MISSING_HOTKEYS_ITEM`:
#: never enabled, present only while it is true.
MICROPHONE_ITEM = 7
#: The greyed line saying the last message card could not be shown (GitHub issue
#: #246).  A statement: never enabled, present only while it is true.
CARD_FAILURE_ITEM = 9
#: The greyed line saying pasting is on and the wrong-window check is off (GitHub
#: issue #247).  A statement like :data:`MISSING_HOTKEYS_ITEM`: never enabled,
#: present only while it is true, which is the whole run once the start-up
#: decided it — the guard is not turned on or off again while Tersio runs.
PASTE_GUARD_ITEM = 8
#: *Finish the dictation* (GitHub issue #279).  Present only while a recording
#: runs, and only in a tray that was handed something to finish it with.
FINISH_ITEM = 10
#: The first number of the profile entries (GitHub issue #353), far above every
#: fixed one.  How many there are changes with the file, so each profile *name*
#: is given the next free number the first time it is listed and keeps it for as
#: long as Tersio runs.  Never its place in the list: a panel still holding an
#: older menu would send its click to whoever had moved into that place.  A
#: number is never handed to a second name.
FIRST_PROFILE_ITEM = 1000


def profile_label(name: str, *, active: bool) -> str:
    """One profile's line in the menu.  The mark is words, so that it shows on
    every panel."""
    return f"Profile: {name} (active)" if active else f"Profile: {name}"


class ProfileList:
    """The profiles the tray lists, as ``config.json`` last read.

    The file is the store (ADR-0012) and this holds only the last reading of it,
    for :meth:`Tray.menu`, which may not touch the disk.  Nothing sets the mark
    but a reading: a switch writes the file, and the file is read again.

    *path* is the file the running settings came from,
    :attr:`tersio.config.Config.source`.  Before the first reading, and after
    one that failed, there is nothing to list.
    """

    def __init__(self, path: "Path") -> None:
        self._path = path
        self._names: "tuple[str, ...]" = ()
        self._active: "str | None" = None
        self._numbers: "dict[str, int]" = {}
        self._begun = 0
        self._recorded = 0

    def items(self) -> "tuple[MenuItem, ...]":
        return tuple(
            MenuItem(
                self._numbers[name], profile_label(name, active=name == self._active)
            )
            for name in self._names
        )

    def name_of(self, item_id: int) -> "str | None":
        """The name *item_id* was given to, listed now or not."""
        for name, number in self._numbers.items():
            if number == item_id:
                return name
        return None

    async def reread(self) -> bool:
        """Read the file again, off the event loop.  Whether the entries changed.

        Never raises.  A file that cannot be read is said in the log and leaves
        nothing listed, rather than names it may no longer hold.  A reading that
        comes back after a newer one has been taken in is dropped.
        """
        self._begun += 1
        ticket = self._begun
        try:
            names, active = await asyncio.to_thread(read_profile_names, self._path)
        except Exception as exc:  # noqa: BLE001 — opening a menu never raises
            logger.warning(
                "the tray menu cannot list the profiles: %s", refusal_in_log(exc)
            )
            names, active = (), None
        if ticket < self._recorded:
            return False
        self._recorded = ticket
        before = self.items()
        for name in names:
            self._numbers.setdefault(name, FIRST_PROFILE_ITEM + len(self._numbers))
        self._names, self._active = names, active
        return self.items() != before

    async def switch_to(self, name: str) -> None:
        """Write *name* as the active profile, off the event loop.  Never raises.

        The next dictation reads it (:meth:`tersio.config.Config.reread_profiles`);
        one already under way keeps the profile it began with.
        """
        try:
            written = await asyncio.to_thread(
                write_active_profile, name, path=self._path
            )
        except ProfileGone as exc:
            logger.warning(
                "the profile %r is no longer there, so the active profile was "
                "not changed: %s",
                name,
                exception_text(exc),
            )
        except Exception as exc:  # noqa: BLE001 — a menu click never raises
            logger.error(
                "the active profile was not changed to %r: %s",
                name,
                exception_text(exc),
            )
        else:
            if written:
                logger.info("the active profile is now %r, chosen in the tray menu", name)
            else:
                logger.info("%r is already the active profile", name)


def _running_loop_or_none() -> "asyncio.AbstractEventLoop | None":
    """The loop this tray is built in, or ``None`` when built outside one."""
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def cleanup_off_label(remedy: str, *, revision_key: bool = False) -> str:
    """The menu's one line about a missing key: what is off, and what to do.

    *remedy* arrives already phrased from
    :attr:`tersio.cleanup.CleanupUnavailable.remedy`, which is what keeps the
    two ways of having no key apart — nothing stored yet, and a keyring that
    could not be asked — without this module knowing they are two.  With
    *revision_key* on, the revision key is named as off too.
    """
    return f"Cleaned dictation is off, {off_keys_words(revision_key)} — {remedy}"


def missing_hotkeys_label(missing: "MissingHotkeys") -> str:
    """The menu's one line about shortcuts with no key: which, and what to do.

    A plain function beside the tray, so the words are decided where a test can
    read them rather than inside a decorated bus method.  The desktop's own
    sentence, :attr:`tersio.desktop.MissingHotkeys.remedy`, is carried through
    unread: this module does not learn which desktop needs it.  A desktop that
    could not ask at all hands up an *unknown* answer (GitHub issue #249), which
    reads as its own sentence and names no shortcut.
    """
    if missing.unknown:
        return missing.unknown_text
    return f"No keyboard shortcut yet for {missing.names}. {missing.remedy}"


class TrayError(RuntimeError):
    """The icon cannot be put on the panel of this desktop.

    Carries the reason in its message, the way :class:`tersio.overlay.OverlayError`
    does: this is a failure a user meets on a desktop with no tray, and a stack
    trace does not tell them that is what happened.
    """


class MenuItem(NamedTuple):
    """One entry of the menu, as the panel needs to be told about it.

    *enabled* is what the panel greys out.  It defaults to true because every
    entry that does something is, and the one that is not — the line naming a
    missing key — is a statement rather than a move.
    """

    id: int
    label: str
    enabled: bool = True


class CleanupState:
    """Whether cleaned dictation can work right now.  One flag, one home.

    The counterpart of :class:`Pause`, and it is written from the other end:
    the daemon asks :meth:`tersio.cleanup.CleanupSource.current` whenever a
    cleaned dictation needs a key, and hands the answer here; the tray reads it
    and paints.  Two copies of this fact would drift into an icon that says
    cleaned dictation is fine beside a hotkey that delivers nothing, which is
    the failure GitHub issue #43 exists to remove.

    **It is never asked at start-up and then believed for the day.**  Since
    GitHub issue #95 the key lives in the desktop secret store, which answers a
    running process at any moment: a key stored at nine o'clock reaches a
    dictation spoken at nine-oh-one, and the icon has to follow it there.  What
    this class holds is therefore the *newest answer anybody got*, not a
    setting.

    **And nothing here polls.**  A timer asking every few seconds would be a
    D-Bus round trip for ever, to learn nothing about a state that changes when
    somebody runs one command.  The two moments that ask are the two moments
    the answer matters: a cleaned dictation, and the menu being opened
    (:meth:`Tray.menu_opening`).
    """

    def __init__(self) -> None:
        self._unavailable: CleanupUnavailable | None = None
        self._listener: "Callable[[], object] | None" = None
        #: The last ticket :meth:`begin` handed out, and the ticket of the
        #: answer now stored.  An answer is ordered by when its lookup
        #: *started*, never by when it arrived (GitHub issue #112).
        self._issued = 0
        self._stored = 0

    def begin(self) -> int:
        """Take a ticket for a lookup that is about to start.

        Call it *before* the lookup and hand the number to :meth:`record`
        with the answer.  Tickets only grow, so a lookup that started later
        always outranks one that started earlier, whichever comes back first.
        """
        self._issued += 1
        return self._issued

    @property
    def available(self) -> bool:
        """Whether a cleaned dictation would find a key right now."""
        return self._unavailable is None

    @property
    def remedy(self) -> str | None:
        """One sentence naming the fix, or ``None`` when there is nothing to fix.

        It is the sentence :mod:`tersio.cleanup` phrased, carried through
        unread — see :func:`cleanup_off_label`.
        """
        return None if self._unavailable is None else self._unavailable.remedy

    @property
    def reason(self) -> str | None:
        """The full diagnosis, for the log.  ``None`` when all is well.

        Longer than anything the panel has room for, which is why the tooltip
        and the menu carry :attr:`remedy` instead.
        """
        return None if self._unavailable is None else self._unavailable.reason

    def watch(self, listener: "Callable[[], object]") -> None:
        """Register the one thing to tell when this changes.

        :class:`Tray` registers its own repaint.  One listener rather than a
        list: there is exactly one icon, and a second registration replacing
        the first is a truer picture of that than a growing list would be.
        """
        self._listener = listener

    def unwatch(self, listener: "Callable[[], object]") -> None:
        """Stop telling *listener*; a no-op when it is not the registered one."""
        if self._listener == listener:
            self._listener = None

    async def record(
        self, answer: "Cleaner | CleanupUnavailable", ticket: int | None = None
    ) -> bool:
        """Remember the newest answer, and say whether it was news.

        *answer* is whatever :meth:`tersio.cleanup.CleanupSource.current` gave
        back — a Cleaner, or the stand-in carrying the reason there is none.

        *ticket* is the number :meth:`begin` gave the lookup when it started.
        **An answer whose ticket is older than the stored one is ignored**, so
        a slow lookup cannot put back what a newer one already replaced.  With
        no ticket the answer counts as asked for now.

        **The listener is only told when something changed.**  This is called
        once per cleaned dictation, and a repaint per dictation would be three
        D-Bus announcements each time to redraw the same picture.
        """
        if ticket is None:
            ticket = self.begin()
        if ticket < self._stored:
            logger.debug("ignored a cleanup answer asked for before the stored one")
            return False
        self._stored = ticket
        was = self._unavailable
        self._unavailable = answer if isinstance(answer, CleanupUnavailable) else None
        if not _is_news(was, self._unavailable):
            return False
        logger.info(
            "cleaned dictation is %s",
            "available again"
            if self._unavailable is None
            else f"off: {self._unavailable.reason}",
        )
        if self._listener is not None:
            await self._listener()
        return True


def _is_news(
    was: CleanupUnavailable | None, now: CleanupUnavailable | None
) -> bool:
    """Whether two answers differ in a way the screen would show.

    Two refusals with the same reason and the same remedy are the same state
    said twice — every cleaned dictation of a keyless morning produces one —
    and redrawing for them would be three announcements to the panel per
    dictation.  A refusal whose *remedy* changed is news, because the remedy is
    what the menu prints: a keyring that locked while Tersio ran turns "store a
    key" into "unlock your keyring", and that is a different instruction to
    somebody standing in front of it.
    """
    if was is None or now is None:
        return was is not now
    return (was.reason, was.remedy) != (now.reason, now.remedy)


class Pause:
    """Whether Tersio is answering its hotkeys.  One flag, one home.

    Passed to the tray and to :class:`tersio.daemon.Dictation`, which is what
    makes them agree by construction rather than by discipline.  It is a class
    rather than a bare ``bool`` for exactly that reason: a bool would have to be
    copied, and two copies of this particular fact drift into a hotkey that does
    nothing next to an icon that says all is well.
    """

    def __init__(self) -> None:
        self._paused = False

    @property
    def paused(self) -> bool:
        """Whether a hotkey press should begin anything at all."""
        return self._paused

    def toggle(self) -> bool:
        """Swap the two states and return the one now in force."""
        self._paused = not self._paused
        return self._paused


class Icon(Protocol):
    """The panel half, reduced to the three things the tray asks of it.

    :class:`tersio.tray_sni.SniIcon` is the implementation; the tests pass one
    that counts instead of registering anything.
    """

    async def start(self) -> None:
        """Put the icon on the panel."""
        ...

    async def refresh(self) -> None:
        """Tell the panel the picture, the tooltip or a label has changed."""
        ...

    async def close(self) -> None:
        """Take the icon off the panel."""
        ...


class Tray:
    """What the icon shows, and what happens when its menu is used.

    Parameters
    ----------
    pause:
        The shared flag.  This class is the only thing that writes it.
    stop:
        What every road that ends in quitting calls: *Quit* at once, or the
        answer to the profile window's question about unsaved edits (*ask_to_quit*).
        It asks :func:`tersio.daemon.run` to stop waiting; it does not shut
        anything down itself.  A second shutdown path would be a second thing
        to keep correct, and the first one to fall behind.  It is called on the
        event loop only: an answer given on another thread reaches it through
        ``loop.call_soon_threadsafe``, because the event it sets is not
        thread-safe.
    cleanup:
        Whether cleaned dictation can work, shared with the daemon that writes
        it (GitHub issue #43).  A tray built without one is a tray that believes
        cleanup is fine and never says otherwise, which is every tray before
        that ticket.
    ask:
        How to find out again — :meth:`tersio.cleanup.CleanupSource.current`,
        which never raises.  It is called off the event loop and only when the
        menu opens; ``None`` is a tray that reports what it is told and asks
        nothing itself.
    missing_hotkeys:
        Shortcuts the desktop registered and attached no key to, or ``None``
        (GitHub issue #136).  What the desktop said at start-up; it is asked
        again each time the menu opens (*recheck_missing*), because the user
        pastes the lines and reloads the desktop while Tersio runs.  It is
        words and, since issue #278, the warning picture (unless the answer is
        *unknown*, which stays words only).
    recheck_missing:
        How to ask the desktop again: :attr:`tersio.desktop.Desktop.recheck_missing_hotkeys`.
        Called only when the menu opens, never on a timer; it raises when the
        desktop cannot be asked, and the last answer then stands.  ``None`` is a
        tray that keeps what it was told.
    profiles:
        The profiles to list in the menu, one entry each with the active one
        marked (GitHub issue #353).  Read again each time the menu opens and
        after a click.  ``None`` is a tray with no profile entries.
    version:
        The words naming the running version, read once at start-up
        (:func:`tersio.version.running_version`); shown as a greyed line.
        ``None`` is a tray with no such line.
    open_mirror:
        Builds the mirror page and opens it (:func:`tersio.mirror.open_mirror`).
        Blocking, so a click calls it on a thread; a failure is logged and never
        reaches the event loop.  ``None`` is a tray with no mirror entry.
    open_profiles:
        Opens the profile window, or brings the open one forward
        (:meth:`tersio.profile_window.ProfileWindow.open`).  Blocking, so a
        click calls it on a thread; a failure is logged and never reaches the
        event loop.  ``None`` is a tray with no profiles entry.
    open_history:
        Opens the same window at the history, or brings it forward there
        (:meth:`tersio.profile_window.ProfileWindow.open_history`).  Blocking,
        so a click calls it on a thread; a failure is logged and never reaches
        the event loop.  ``None`` is a tray with no history entry.
    ask_to_quit:
        Asked when *Quit* is chosen, given a callable that is safe to call from
        any thread and that quits (GitHub issue #379):
        :meth:`tersio.profile_window.ProfileWindow.ask_to_quit`.  ``True`` means
        the profile window now asks about unsaved edits and will call it from
        its answer; ``False`` means nothing is unsaved and Tersio quits at once.
        Blocking, so *Quit* calls it on a thread.  ``None`` is a tray that
        quits at once.
    recording:
        Whether a recording runs, shared with the daemon that writes it (GitHub
        issue #279).  The menu offers *Finish the dictation* exactly while it is
        true; a tray built without one never sees a recording.
    finish:
        Ends the running recording, :meth:`tersio.daemon.Dictation.finish_from_tray`.
        A click starts it as a task and returns at once, because the ending
        takes the whole pipeline.  ``None`` is a tray with no such entry.
    revision_key:
        Whether the revision key is switched on, so that the words about a
        missing cleanup key name it (GitHub issue #639).
    open_terminal:
        The desktop's way to open a terminal running a command
        (:attr:`tersio.desktop.Desktop.open_terminal`, GitHub issue #699).
        Blocking, so a click calls it on a thread; raises
        :class:`tersio.desktop.DesktopError` when no terminal can be started.
        With it, the cleanup-off line is the clickable *Set up cleanup…*;
        ``None`` leaves the greyed statement.
    say:
        Raises a message card (:meth:`tersio.notify.Notifier.say`), told when
        no terminal can be opened and given the command to copy.  Never raises.
    """

    def __init__(
        self,
        *,
        pause: Pause,
        stop: "Callable[[], None]",
        cleanup: CleanupState | None = None,
        ask: "Callable[[], Cleaner | CleanupUnavailable] | None" = None,
        missing_hotkeys: "MissingHotkeys | None" = None,
        recheck_missing: "Callable[[], Awaitable[MissingHotkeys | None]] | None" = None,
        open_mirror: "Callable[[], object] | None" = None,
        open_profiles: "Callable[[], object] | None" = None,
        ask_to_quit: "Callable[[Callable[[], None]], bool] | None" = None,
        profiles: "ProfileList | None" = None,
        version: str | None = None,
        microphone: MicrophoneFallback | None = None,
        card_failure: CardFailure | None = None,
        paste_guard: str | None = None,
        recording: RecordingState | None = None,
        finish: "Callable[[], Awaitable[object]] | None" = None,
        open_history: "Callable[[], object] | None" = None,
        revision_key: bool = False,
        open_terminal: "Callable[[str, Path | None], None] | None" = None,
        say: "Callable[[str], Awaitable[object]] | None" = None,
    ) -> None:
        self._revision_key = revision_key
        self._open_terminal = open_terminal
        self._say = say
        #: The sentence to show while pasting is on and the wrong-window check
        #: is off (GitHub issue #247), or ``None`` when there is nothing to say.
        #: Words rather than a flag, and handed over rather than decided here:
        #: which desktop's guard failed is not this module's to know.
        self._paste_guard = paste_guard
        self._microphone = microphone if microphone is not None else MicrophoneFallback()
        self._microphone_listener = self._state_changed(_running_loop_or_none())
        self._microphone.listen(self._microphone_listener)
        self._card_failure = card_failure if card_failure is not None else CardFailure()
        self._card_failure_listener = self._state_changed(_running_loop_or_none())
        self._card_failure.listen(self._card_failure_listener)
        self._recording = recording if recording is not None else RecordingState()
        self._recording_listener = self._state_changed(_running_loop_or_none())
        self._recording.listen(self._recording_listener)
        self._finish = finish
        #: Finishes a click started and that have not come back, held so that
        #: asyncio does not drop them part-way (it keeps only a weak reference).
        self._finishing: "set[asyncio.Task]" = set()
        self._open_mirror = open_mirror
        self._open_profiles = open_profiles
        self._open_history = open_history
        self._ask_to_quit = ask_to_quit
        self._profiles = profiles
        self._reading_profiles: "set[asyncio.Task]" = set()
        self._version = version
        self._missing_hotkeys = missing_hotkeys
        self._recheck_missing = recheck_missing
        self._checking_hotkeys: "asyncio.Task | None" = None
        self._pause = pause
        self._stop = stop
        self._cleanup = cleanup if cleanup is not None else CleanupState()
        self._ask = ask
        self._icon: Icon | None = None
        #: The newest menu-opening check, and every one still running.  An
        #: opening shares an in-flight check only while that check has not begun
        #: asking, and otherwise starts a lookup of its own (GitHub issue #112):
        #: sharing one already asking would answer the opening with a
        #: measurement taken before it.  The set keeps the tasks from being collected and lets
        #: :meth:`close` cancel them all.
        self._checking: "asyncio.Task | None" = None
        self._checks: "set[asyncio.Task]" = set()
        #: The checks whose lookup has begun asking.  An opening may share a
        #: check that has not begun yet — its measurement will be taken after
        #: the opening — and never one that has.
        self._asking: "set[asyncio.Task]" = set()
        # The daemon writes the flag and this object draws it, so the drawing
        # has to be told.  Registered here rather than in :meth:`attach`
        # because a tray with no icon still has to swallow the news harmlessly,
        # which :meth:`_repaint` already does.
        self._cleanup.watch(self._repaint)

    def _state_changed(self, loop: "asyncio.AbstractEventLoop | None"):  # noqa: ANN202
        """The listener a shared state calls when it changes: the microphone
        fallback (told from a worker thread) or the card failure (told on the
        event loop).  Both are safe from either, since it crosses with
        ``call_soon_threadsafe``.

        It only crosses to the event loop and asks for a repaint; nothing is
        decided here or in the bus layer.  A tray built outside a running loop
        has nowhere to cross to and paints from :attr:`tooltip` when asked.
        """

        def changed(_is_new: bool) -> None:
            if loop is None or loop.is_closed():
                return
            loop.call_soon_threadsafe(
                lambda: asyncio.ensure_future(self._repaint())
            )

        return changed

    def attach(self, icon: Icon) -> None:
        """Tell this tray which icon to ask for a redraw.

        Separate from the constructor because the icon needs the tray in order
        to know what to draw, so one of the two has to be built first.  The
        same shape as :meth:`tersio.daemon.Dictation.attach`.
        """
        self._icon = icon

    @property
    def paused(self) -> bool:
        return self._pause.paused

    @property
    def cleanup_available(self) -> bool:
        """Whether a cleaned dictation would find a key right now."""
        return self._cleanup.available

    @property
    def icon_name(self) -> str:
        """Which picture the panel should be showing right now.

        A pause wins over every warning — see the module docstring, "Three
        states, three pictures".
        """
        if self.paused:
            return PAUSED_ICON
        if self.needs_attention:
            return CLEANUP_OFF_ICON
        return RUNNING_ICON

    @property
    def needs_attention(self) -> bool:
        """Whether any warning is showing, pause aside (GitHub issue #278).

        Five facts count: cleaned dictation is off, hotkeys are missing, a card
        could not be shown, the chosen microphone is missing, and pasting runs
        with no focus guard.  **A hotkey check that could not ask does not
        count**: unknown is not missing (issue #249), and it raises no card for
        the same reason.  Every one is read here, now, from the object that
        holds it — never remembered — so clearing the last one clears this.
        """
        return (
            not self._cleanup.available
            or (self._missing_hotkeys is not None and not self._missing_hotkeys.unknown)
            or self._card_failure.message is not None
            or self._microphone.missing is not None
            or self._paste_guard is not None
        )

    @property
    def tooltip_title(self) -> str:
        """The tooltip's title: attention, then recording, then plain.

        :data:`NEEDS_ATTENTION_TITLE` follows :attr:`needs_attention` alone, so
        a paused Tersio with a warning still tells the reader to open the menu
        while its picture says paused, and it wins over a running recording.
        Short of that, :data:`RECORDING_TITLE` while a recording runs (GitHub
        issue #291), and :data:`TITLE` otherwise.
        """
        if self.needs_attention:
            return NEEDS_ATTENTION_TITLE
        if self._recording.running:
            return RECORDING_TITLE
        return TITLE

    @property
    def _finish_label(self) -> str:
        """What the entry that ends the running recording is called: the daemon
        says whether it is a dictation or a revision's instruction."""
        if self._recording.instruction:
            return FINISH_INSTRUCTION_LABEL
        return FINISH_LABEL

    @property
    def tooltip(self) -> str:
        """What the hover says right now.

        The one place all three states are said in full: unlike the picture,
        the words have room for both a pause and a missing key at once.  A
        running recording replaces "ready" with :data:`RECORDING_TOOLTIP`, or,
        where the first sentence must stay a paused or cleanup-off one, adds
        :data:`RECORDING_NOTE` after it and its remedy (GitHub issue #291).
        """
        remedy = self._cleanup.remedy
        if remedy is None:
            words = PAUSED_TOOLTIP if self.paused else RUNNING_TOOLTIP
        else:
            off_words = (
                paused_and_cleanup_off_tooltip if self.paused else cleanup_off_tooltip
            )
            words = f"{off_words(self._revision_key)} {remedy}."
        if self._recording.running:
            if words == RUNNING_TOOLTIP:
                words = recording_tooltip(self._finish_label)
            else:
                words = f"{words} {recording_note(self._finish_label)}"
        if self._missing_hotkeys is not None:
            words = f"{words} {missing_hotkeys_label(self._missing_hotkeys)}"
        if self._microphone.missing is not None:
            words = f"{words} {fallback_words(self._microphone.missing)}"
        if self._card_failure.message is not None:
            words = f"{words} {card_failure_label(self._card_failure.message)}"
        if self._paste_guard is not None:
            words = f"{words} {self._paste_guard}"
        return words

    def menu(self) -> tuple[MenuItem, ...]:
        """The entries, with the labels this moment calls for.

        *Pause* and *Resume* are one entry under two labels rather than two
        entries, because a menu that offers a move already made cannot be read
        for the state — and being readable for the state is half of what this
        icon is for.

        **The line about a missing key is first, and clickable when a terminal
        opener is wired** (GitHub issue #699): *Set up cleanup…* starts the
        running road's setup command in a terminal.  Storing a key is still
        only that command (``./run.sh setup``, or ``tersio setup`` on the
        package road), and :mod:`tersio.setup_cli` is the one thing in Tersio
        that ever writes to the secret store: the tray starts it and never
        asks for or holds a key (ADR-0016).  Without an opener the line is the
        greyed statement naming the command.

        **The other fault lines follow it, greyed out too**: the hotkeys that
        have no key (GitHub issue #136) and, while the chosen microphone is
        missing and the system default is in use, the microphone line (issue
        #57).  Then, only while a recording runs, *Finish the dictation* (issue
        #279), or *Finish the instruction* while a revision's instruction is
        heard (issue #639) — shown paused or not, and not a fault line.  Then *Pause* or
        *Resume*, *How often Tersio gets it right…*, *Profiles…*, *History…*, one
        entry per profile with the active one marked (issue #353), the version, and *Quit*.
        """
        remedy = self._cleanup.remedy
        if remedy is None:
            entries = ()
        elif self._open_terminal is not None and setup_repairs(remedy):
            entries = (MenuItem(CLEANUP_ITEM, SET_UP_CLEANUP_LABEL),)
        else:
            entries = (
                MenuItem(
                    CLEANUP_ITEM,
                    cleanup_off_label(remedy, revision_key=self._revision_key),
                    enabled=False,
                ),
            )
        if self._missing_hotkeys is not None:
            entries = (
                *entries,
                MenuItem(
                    MISSING_HOTKEYS_ITEM,
                    missing_hotkeys_label(self._missing_hotkeys),
                    enabled=False,
                ),
            )
        missing_microphone = self._microphone.missing
        if missing_microphone is not None:
            entries = (
                *entries,
                MenuItem(
                    MICROPHONE_ITEM, fallback_words(missing_microphone), enabled=False
                ),
            )
        card_failure = self._card_failure.message
        if card_failure is not None:
            entries = (
                *entries,
                MenuItem(
                    CARD_FAILURE_ITEM, card_failure_label(card_failure), enabled=False
                ),
            )
        if self._paste_guard is not None:
            entries = (
                *entries,
                MenuItem(PASTE_GUARD_ITEM, self._paste_guard, enabled=False),
            )
        # *Finish the dictation* is not news about a fault, so it is not among the
        # greyed lines above; it sits directly above Pause, the first entry that
        # is always clickable, and is there only while a recording runs.
        if self._recording.running and self._finish is not None:
            entries = (*entries, MenuItem(FINISH_ITEM, self._finish_label))
        # Between Pause and Quit: the entries before Pause are news about a
        # fault, and an existing test reads ``menu()[0]`` as Pause once none is
        # left, so the mirror joins the always-there entries rather than the news.
        mirror = (
            () if self._open_mirror is None else (MenuItem(MIRROR_ITEM, MIRROR_LABEL),)
        )
        profiles = (
            ()
            if self._open_profiles is None
            else (MenuItem(PROFILES_ITEM, PROFILES_LABEL),)
        )
        history = (
            ()
            if self._open_history is None
            else (MenuItem(HISTORY_ITEM, HISTORY_LABEL),)
        )
        profile_entries = () if self._profiles is None else self._profiles.items()
        version_entry = (
            ()
            if self._version is None
            else (MenuItem(VERSION_ITEM, f"Tersio {self._version}", enabled=False),)
        )
        return (
            *entries,
            MenuItem(PAUSE_ITEM, RESUME_LABEL if self.paused else PAUSE_LABEL),
            *mirror,
            *profiles,
            *history,
            *profile_entries,
            *version_entry,
            MenuItem(QUIT_ITEM, QUIT_LABEL),
        )

    async def menu_opening(self) -> bool:
        """The panel is about to draw the menu: check the key first, briefly.

        Returns whether anything the panel is holding went out of date, which
        is what ``AboutToShow`` answers with.

        **This is the second of the two moments that ask** — the first being a
        cleaned dictation — and it is the one that makes the icon correct
        itself after the running road's setup command without anybody having to dictate to
        find out.  It is not a poll: nothing asks unless the user opened the
        menu.

        **The wait is bounded** (:data:`MENU_ASK_TIMEOUT_S`) and the lookup
        outlives it.  On a key road with a key stored the answer is already in
        this process and the menu is right immediately; **on the own-server
        road nothing is remembered and every ask is a network request** — a
        ``GET`` bounded at :data:`tersio.cleanup.OWN_SERVER_REACH_TIMEOUT_S`, 3 s,
        so a server that is down outlasts this wait; with nothing stored the
        lookup can take seconds, and that is the case where the menu is
        already showing
        the right thing, so it is drawn without waiting and corrected by the
        repaint when the answer lands.
        """
        running = []
        if self._ask is not None:
            if (
                self._checking is None
                or self._checking.done()
                or self._checking in self._asking
            ):
                self._checking = asyncio.ensure_future(self._check_cleanup())
                self._checks.add(self._checking)
                self._checking.add_done_callback(self._checks.discard)
                self._checking.add_done_callback(self._asking.discard)
            running.append(self._checking)
        if self._recheck_missing is not None:
            if self._checking_hotkeys is None or self._checking_hotkeys.done():
                self._checking_hotkeys = asyncio.ensure_future(self._check_hotkeys())
            running.append(self._checking_hotkeys)
        if self._profiles is not None:
            # A reading of its own for every opening: an earlier one may have
            # read the file before the user's latest edit to it.
            reading = asyncio.ensure_future(self._reread_profiles())
            self._reading_profiles.add(reading)
            reading.add_done_callback(self._reading_profiles.discard)
            running.append(reading)
        if not running:
            return False
        # ``asyncio.wait`` leaves a task running when its time is up, which is
        # what "the lookup outlives the wait" needs; none of these tasks raises.
        done, pending = await asyncio.wait(running, timeout=MENU_ASK_TIMEOUT_S)
        if pending:
            logger.debug("the menu opened before every lookup answered")
        return any(not task.cancelled() and task.result() for task in done)

    async def _reread_profiles(self) -> bool:
        """Read the profiles again, and repaint if the entries changed."""
        if not await self._profiles.reread():  # type: ignore[union-attr]
            return False
        await self._repaint()
        return True

    async def _check_hotkeys(self) -> bool:
        """Ask the desktop again which shortcuts have no key, and repaint on a change.

        Bounded by the desktop (its own lookup has its own timeout) and never
        blocking the loop.  Never raises: a desktop that
        cannot be asked leaves the last answer standing — unknown is neither
        missing nor found.
        """
        try:
            answer = await self._recheck_missing()  # type: ignore[misc]
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "could not check whether the hotkeys have their keys (%s) — the "
                "tray is still showing the last answer",
                exception_text(exc),
            )
            return False
        if answer == self._missing_hotkeys:
            return False
        self._missing_hotkeys = answer
        await self._repaint()
        return True

    async def _check_cleanup(self) -> bool:
        """Ask again whether cleaned dictation can work, and record the answer.

        **Off the event loop.**  The lookup ends in a bounded ``thread.join``
        in ``tersio/secretstore_dbus.py`` — up to seven seconds when there is
        nothing to find, and up to three more for the own server's reply — and
        this loop is the one carrying every hotkey, every
        notification and every box confirmation.  It is the same crossing
        :meth:`tersio.daemon.Dictation._run_pipeline` makes, for the same
        reason.

        Never raises: a check that failed leaves the last known answer standing,
        which is a stale picture rather than a Tersio that stopped answering its
        menu.
        """
        try:
            ticket = self._cleanup.begin()
            self._asking.add(asyncio.current_task())  # type: ignore[arg-type]
            answer = await asyncio.to_thread(self._ask)  # type: ignore[misc]
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "could not check whether cleaned dictation has a key (%s) — the "
                "icon is still showing the last answer",
                exception_text(exc),
            )
            return False
        return await self._cleanup.record(answer, ticket)

    async def clicked(self, item_id: int) -> None:
        """One menu entry was chosen.

        *item_id* arrives from the message bus, so it is somebody else's
        number: an id this menu does not have is ignored rather than trusted.
        """
        if item_id == PAUSE_ITEM:
            now = self._pause.toggle()
            logger.info("Tersio is %s", "paused" if now else "listening again")
            await self._repaint()
        elif item_id == QUIT_ITEM:
            await self._quit()
        elif item_id == MIRROR_ITEM and self._open_mirror is not None:
            await self._show_mirror(self._open_mirror)
        elif item_id == PROFILES_ITEM and self._open_profiles is not None:
            await self._show_profiles(self._open_profiles)
        elif item_id == HISTORY_ITEM and self._open_history is not None:
            await self._show_history(self._open_history)
        elif (
            item_id == CLEANUP_ITEM
            and self._open_terminal is not None
            and self._cleanup.remedy is not None
            and setup_repairs(self._cleanup.remedy)
        ):
            await self._set_up_cleanup(self._open_terminal)
        elif item_id == FINISH_ITEM and self._finish is not None:
            logger.info(
                "finishing the running %s, asked from the tray menu",
                "instruction" if self._recording.instruction else "dictation",
            )
            task = asyncio.ensure_future(self._finish())
            self._finishing.add(task)
            task.add_done_callback(self._finish_done)
        elif (
            self._profiles is not None
            and (name := self._profiles.name_of(item_id)) is not None
        ):
            await self._profiles.switch_to(name)
            await self._reread_profiles()
        else:
            logger.debug("ignoring a click on menu item %d, which is not ours", item_id)

    async def _quit(self) -> None:
        """*Quit*: at once, or after the profile window's question (#379).

        The window is asked off the event loop, because the answer may have to
        draw and wait for the GTK thread.  When it asks, Tersio keeps running
        and the answer quits through :meth:`_quit_from_answer`.  When the window
        cannot ask, it has said so in the log and Tersio quits; so it does when
        asking raises, which is logged as an error, never a hang.
        """
        if self._ask_to_quit is not None:
            loop = asyncio.get_running_loop()
            try:
                asked = await asyncio.to_thread(
                    self._ask_to_quit,
                    lambda: loop.call_soon_threadsafe(self._quit_from_answer),
                )
            except Exception as exc:  # noqa: BLE001 — Quit must still quit
                logger.error(
                    "could not ask about unsaved profile edits, quitting anyway: %s",
                    exception_text(exc),
                )
                asked = False
            if asked:
                logger.info(
                    "not quitting yet: the profile window asks about unsaved edits"
                )
                return
        logger.info("quitting, asked from the tray menu")
        self._stop()

    def _quit_from_answer(self) -> None:
        """The answer to the quit question let go of the edits.  On the loop."""
        logger.info("quitting, after the answer about unsaved profile edits")
        self._stop()

    def _finish_done(self, task: "asyncio.Task") -> None:
        """Drop a finished ending, and never let one fail quietly."""
        self._finishing.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error(
                "finishing the dictation from the tray menu failed: %s",
                exception_text(exc),
                exc_info=exc,
            )

    @staticmethod
    async def _show_mirror(open_mirror: "Callable[[], object]") -> None:
        """Build and open the mirror off the event loop; say in the log if it fails.

        Reading the record and starting the opener both block, so neither runs
        on the loop.  A failure never propagates: the page itself says when the
        record could not be read, and a page that could not be opened has its
        path in the error line.
        """
        try:
            await asyncio.to_thread(open_mirror)
        except Exception as exc:  # noqa: BLE001 — a menu click never raises
            logger.error("the mirror could not be opened: %s", exception_text(exc))

    @staticmethod
    async def _show_profiles(open_profiles: "Callable[[], object]") -> None:
        """Open the profile window off the event loop; say in the log if it fails.

        Reading the settings and waiting for the window both block, so neither
        runs on the loop.  A failure never propagates.
        """
        try:
            await asyncio.to_thread(open_profiles)
        except Exception as exc:  # noqa: BLE001 — a menu click never raises
            logger.error(
                "the profile window could not be opened: %s", exception_text(exc)
            )

    @staticmethod
    async def _show_history(open_history: "Callable[[], object]") -> None:
        """Open the window at the history off the event loop; say in the log if
        it fails.  Reading the record and waiting for the window both block, so
        neither runs on the loop.  A failure never propagates."""
        try:
            await asyncio.to_thread(open_history)
        except Exception as exc:  # noqa: BLE001 — a menu click never raises
            logger.error("the history could not be opened: %s", exception_text(exc))

    async def _set_up_cleanup(
        self, open_terminal: "Callable[[str, Path | None], None]"
    ) -> None:
        """Open a terminal running the setup command; a card with the command if not.

        The command and the folder it runs from are the running road's
        (:mod:`tersio.road`), read now.  **A terminal that cannot be opened is
        never a click that did nothing**: the card says so and gives the command
        to copy, written so that pasting it into any terminal works.
        """
        command = road.setup_command()
        try:
            await asyncio.to_thread(open_terminal, command, road.setup_folder())
        except DesktopError as exc:
            logger.error("setup could not be opened in a terminal: %s", exception_text(exc))
            message = (
                f"Tersio could not open a terminal ({exception_text(exc)}). "
                f"To set up cleanup, run this in a terminal yourself: {road.setup_command_to_copy()}"
            )
            if self._say is not None:
                await self._say(message)
        except Exception as exc:  # noqa: BLE001 — a menu click never raises
            logger.error("setup could not be opened in a terminal: %s", exception_text(exc))
        else:
            logger.info("setup opened in a terminal, from the tray menu")

    async def close(self) -> None:
        """Take the icon off the panel.  Harmless when there never was one."""
        # A menu-opening check still waiting on the secret store has nothing
        # left to draw into. Cancelling drops the await; the thread behind it
        # finishes on its own and is not waited for, because a shutdown must
        # never be made to wait on a keyring that is not answering.
        for check in (*self._checks, *self._reading_profiles):
            check.cancel()
        # Nothing is left to draw into, so stop being told about the flag: a
        # cleaned dictation still in flight would otherwise repaint an
        # unexported icon and log an ERROR on an ordinary Quit (issue #112).
        self._cleanup.unwatch(self._repaint)
        # The same for the microphone fallback (issue #261): a report or clear
        # after this must schedule nothing for a tray that is gone.
        self._microphone.unlisten(self._microphone_listener)
        # And the card failure (issue #272): the loss card announced during
        # shutdown can still be refused after this point.
        self._card_failure.unlisten(self._card_failure_listener)
        # And the recording flag (issue #279): a recording starting or ending
        # after this must schedule nothing for a tray that is gone.  A finish a
        # click started is left to run: it ends a dictation and nothing here
        # draws into it.
        self._recording.unlisten(self._recording_listener)
        icon, self._icon = self._icon, None
        if icon is None:
            return
        try:
            await icon.close()
        except Exception as exc:  # noqa: BLE001 — teardown never raises
            logger.warning(
                "could not take the tray icon off the panel: %s", exception_text(exc)
            )

    async def _repaint(self) -> None:
        """Ask the panel to re-read the icon, the tooltip and the labels.

        **A failure here never undoes the pause.**  The flag is what stops the
        dictation and the picture only reports it, so a panel that will not
        redraw leaves a Tersio that is genuinely paused behind an icon that says
        otherwise.  That is bad, and it is said out loud — but a pause that
        silently did not happen is worse, because the next thing the user does
        is speak into a microphone they believe is closed.

        **The line names the pause and the cleanup state, and no other
        warning.**  Since GitHub issue #43 the cleanup state is this method's
        other caller, and a line that reported only *paused* or *listening*
        would name the wrong fact for a repaint that failed on a missing key.
        Since issue #278 four more warnings set the picture (missing hotkeys,
        a card that could not be shown, a missing microphone, pasting with no
        focus guard — :attr:`Tray.needs_attention`), and the line does not name
        them: each is also on the tooltip and the menu once the icon can be
        redrawn, and :meth:`_what_it_should_be_showing` says so.  Found by the
        standards review of ``a0d3ac2..HEAD``.
        """
        if self._icon is None:
            return
        try:
            await self._icon.refresh()
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the tray icon could not be redrawn (%s) — Tersio is %s, and the "
                "icon in the panel may still be showing something else.",
                exception_text(exc),
                self._what_it_should_be_showing(),
            )

    def _what_it_should_be_showing(self) -> str:
        """The state in plain words, for the one line that says a repaint failed.

        Two facts, because both can be true at once and each has its own way
        of being invisible: a pause the user cannot see costs them a dictation
        they think they made, and a missing key the user cannot see costs them
        the cleaned and translate hotkeys with no explanation left on screen.

        It does **not** name the other warnings that set the picture since
        GitHub issue #278 — missing hotkeys, a card that could not be shown,
        the microphone fallback (issue #57), pasting with no focus guard:
        hotkeys, the microphone and the guard are also on the card that stays,
        and the tooltip and menu carry all four as soon as the icon can be
        redrawn.  So a repaint that failed while one of them was the only
        warning is logged as plain *listening* (or *paused*).
        """
        paused = "paused" if self.paused else "listening"
        if not self._cleanup.available:
            return (
                f"{paused}, and cleaned dictation is off, "
                f"{off_keys_words(self._revision_key)}"
            )
        return paused


def _import_icon() -> "type":
    """Import and return the class that actually talks to the panel.

    A module-level function on purpose, in the same shape as
    :func:`tersio.overlay._import_sign` and
    :func:`tersio.audio._import_sounddevice`: the tests replace it, so
    everything above is driven without a message bus and without anything
    appearing in anybody's panel.
    """
    try:
        from tersio.tray_sni import SniIcon  # noqa: PLC0415
    except ImportError as exc:
        raise TrayError(f"the tray icon cannot be built: {exc}") from exc

    return SniIcon


async def build(
    bus: object,
    *,
    pause: Pause,
    stop: "Callable[[], None]",
    cleanup: CleanupState | None = None,
    ask: "Callable[[], Cleaner | CleanupUnavailable] | None" = None,
    missing_hotkeys: "MissingHotkeys | None" = None,
    recheck_missing: "Callable[[], Awaitable[MissingHotkeys | None]] | None" = None,
    open_mirror: "Callable[[], object] | None" = None,
    open_profiles: "Callable[[], object] | None" = None,
    ask_to_quit: "Callable[[Callable[[], None]], bool] | None" = None,
    profiles: "ProfileList | None" = None,
    version: str | None = None,
    microphone: MicrophoneFallback | None = None,
    card_failure: CardFailure | None = None,
    paste_guard: str | None = None,
    recording: RecordingState | None = None,
    finish: "Callable[[], Awaitable[object]] | None" = None,
    open_history: "Callable[[], object] | None" = None,
    revision_key: bool = False,
    open_terminal: "Callable[[str, Path | None], None] | None" = None,
    say: "Callable[[str], Awaitable[object]] | None" = None,
    icon: Icon | None = None,
) -> Tray:
    """Put Tersio's icon on the panel, or say why it is not there.

    The one call :mod:`tersio.daemon` makes, so that "this desktop has no tray"
    is decided here rather than in the middle of starting up.  **Never raises**:
    every way this can fail ends with a working Tersio and a line in the log.

    *icon* is for the tests, which pass one that counts instead of registering.
    """
    tray = Tray(
        pause=pause,
        stop=stop,
        cleanup=cleanup,
        ask=ask,
        missing_hotkeys=missing_hotkeys,
        recheck_missing=recheck_missing,
        open_mirror=open_mirror,
        open_profiles=open_profiles,
        open_history=open_history,
        ask_to_quit=ask_to_quit,
        profiles=profiles,
        version=version,
        microphone=microphone,
        card_failure=card_failure,
        paste_guard=paste_guard,
        recording=recording,
        finish=finish,
        revision_key=revision_key,
        open_terminal=open_terminal,
        say=say,
    )

    if icon is None:
        try:
            icon = _import_icon()(bus, tray)
        except TrayError as exc:
            logger.error(
                "%s — Tersio is starting without it, so nothing in the panel will "
                "say that Tersio is running, and there is no menu to pause or quit "
                "from. The hotkeys are unaffected.",
                exception_text(exc),
            )
            return tray
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the tray icon could not be built (%s) — Tersio is starting without "
                "it, so nothing in the panel will say that Tersio is running, and "
                "there is no menu to pause or quit from. The hotkeys are "
                "unaffected.",
                exception_text(exc),
            )
            return tray

    try:
        await icon.start()
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "the tray icon could not be put on the panel (%s) — Tersio is running "
            "without it, so nothing in the panel will say so, and there is no menu "
            "to pause or quit from. The hotkeys are unaffected.",
            exception_text(exc),
        )
        return tray

    tray.attach(icon)
    return tray


__all__ = [
    "CLEANUP_ITEM",
    "CLEANUP_OFF_ICON",
    "SET_UP_CLEANUP_LABEL",
    "setup_repairs",
    "CLEANUP_OFF_LABEL",
    "CLEANUP_OFF_TOOLTIP",
    "FINISH_INSTRUCTION_LABEL",
    "MENU_ASK_TIMEOUT_S",
    "MIRROR_ITEM",
    "MICROPHONE_ITEM",
    "MIRROR_LABEL",
    "MISSING_HOTKEYS_ITEM",
    "PAUSED_AND_CLEANUP_OFF_TOOLTIP",
    "PAUSED_ICON",
    "PAUSED_TOOLTIP",
    "PAUSE_ITEM",
    "PAUSE_LABEL",
    "HISTORY_ITEM",
    "HISTORY_LABEL",
    "PROFILES_ITEM",
    "PROFILES_LABEL",
    "QUIT_ITEM",
    "QUIT_LABEL",
    "RECORDING_NOTE",
    "RECORDING_TITLE",
    "RECORDING_TOOLTIP",
    "RESUME_LABEL",
    "RUNNING_ICON",
    "RUNNING_TOOLTIP",
    "NEEDS_ATTENTION_TITLE",
    "TITLE",
    "VERSION_ITEM",
    "CARD_FAILURE_ITEM",
    "PASTE_GUARD_ITEM",
    "CleanupState",
    "Icon",
    "MenuItem",
    "Pause",
    "Tray",
    "TrayError",
    "build",
    "cleanup_off_label",
    "cleanup_off_tooltip",
    "missing_hotkeys_label",
    "paused_and_cleanup_off_tooltip",
    "recording_note",
    "recording_tooltip",
]
