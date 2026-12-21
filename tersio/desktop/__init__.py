"""The desktop layer: the five things Linux never standardised, behind one surface.

ADR-0003 is the decision and GitHub issue #96 the spec.  Tersio needs five
things an ordinary window never asks for, and every desktop provides them
differently:

1. **Claim these hotkeys**, and say when one is pressed and released —
   :attr:`Desktop.hotkeys`.
2. **Show this on screen**, and take it down — :func:`sign_surface` and
   :func:`box_surface` and :func:`profile_window_surface`: the sign, the box
   and the profile window.
3. **Which window has focus**, as an identity that can be compared later —
   :attr:`Desktop.focus`, answering :class:`Window` — **and bring a window to
   the front** and wait for focus to arrive (:meth:`Focus.bring_forward`,
   :meth:`Focus.wait_for_focus`, GitHub issue #710).
4. **Put this text into the focused window** — :attr:`Desktop.delivery`.
5. **Read the text marked anywhere** — :attr:`Desktop.read_marked_text`,
   answering :data:`MarkedText` (GitHub issue #626, for the revision).

Everything else in Tersio — the microphone, both speech models, the cleanup,
the tray icon, notifications, the key storage — is already portable and never
comes through here.

Three rules make this a boundary rather than a folder
-----------------------------------------------------
* **Nothing above the layer names a desktop.**  No module outside
  ``tersio/desktop/`` mentions a desktop, a compositor, a portal interface or a
  desktop's config file.  ``tests/test_desktop_layer.py`` reads the tree as
  text and names any module that does.
* **Which implementation runs is decided from what the machine offers**, by
  :func:`detect` at start-up, never from a setting.  A user cannot select the
  wrong one.
* **A machine offering none is a loud failure**, :class:`NoDesktop`, naming
  what was looked for and not found.  There is no silent degrade.

The corner is not detected, and that is a fact rather than an omission: both
surfaces are drawn with the ``wlr-layer-shell`` protocol, which every desktop
Tersio supports serves the same way, so there is one drawing for all of them
(:mod:`tersio.desktop.layershell`).

**The permission model differs per desktop and this surface does not paper
over it** (ADR-0003, Consequences).  :meth:`Delivery.start` is where a desktop
that asks the user for consent asks; a desktop that asks nothing has nothing to
do there, and must not pretend a consent step happened.
"""
from __future__ import annotations

import logging
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from tersio.desktop.front import (
    FOCUS_WAIT_S,
    FrontOutcome,
    FrontResult,
)
from tersio.exception_text import exception_text

if TYPE_CHECKING:
    from dbus_fast.aio import MessageBus

    from tersio.shortcuts import Shortcut

logger = logging.getLogger(__name__)

#: The page the start-up refusal on an unknown desktop points at (ADR-0008).
DESKTOPS_PAGE = "docs/desktops.md"

class DesktopError(Exception):
    """A desktop refused something Tersio cannot run without — the keyboard, the
    hotkeys.  Its message is written for the user.

    Each implementation raises its own subclass (the portal's is
    :class:`tersio.desktop.portal.PortalError`); above the layer only this name
    is caught.
    """


class DesktopTimeout(DesktopError):
    """A desktop never answered a request Tersio cannot run without.

    A subclass of :class:`DesktopError`, so a caller that only needs "it did not
    work" catches both; its message names, in plain words, what was left pending.
    """


class NoDesktop(Exception):
    """This machine offers none of the desktops Tersio has an implementation for.

    The message names every desktop that was looked for and what its absence
    looked like, so the user reading it knows what Tersio expected to find.
    """


class DeliveryError(Exception):
    """The text could not be delivered into the focused window.

    *text_saved* says whether the text reached the clipboard before the failure,
    and it is the difference between two pieces of news the user needs told
    apart: the dictation is gone, or the dictation is one Ctrl+V away.  It is
    ``False`` by default because that is the safe direction to be wrong in —
    claiming the text is on the clipboard when it is not sends the user to
    press Ctrl+V and paste something else.
    """

    def __init__(self, message: str, text_saved: bool = False) -> None:
        super().__init__(message)
        self.text_saved = text_saved


class Window(str):
    """A focused window: an identity to compare, plus a readable name for the log.

    A ``str`` subclass rather than a pair, so comparing two readings is the
    ordinary ``==`` on the identity and cannot accidentally compare captions —
    a caption changes every time the user types in the window, and a guard
    that fired on a changed title would refuse to paste into the very window
    the dictation was spoken into.

    What the identity string *is* belongs to the desktop that read it; above the
    layer it is only ever compared with another reading from the same desktop.
    """

    __slots__ = ("caption", "resource_class")

    def __new__(cls, uuid: str, resource_class: str = "", caption: str = "") -> "Window":
        self = super().__new__(cls, uuid)
        self.resource_class = resource_class
        self.caption = caption
        return self

    def describe(self) -> str:
        """A short name for a log line — never the identity, which says nothing."""
        return self.caption or self.resource_class or str(self)


class Signals(Protocol):
    """The layer's own bus connection, lent to a listener above it.

    :class:`tersio.lostrelease.LostReleaseWatch` hears the screen lock on the
    connection the desktop already holds rather than opening a second one
    (GitHub issue #55).
    """

    bus: "MessageBus"

    async def add_match(self, rule: str) -> None:
        """Ask the bus to start forwarding signals matching *rule*."""
        ...


class TerminalNotFound(DesktopError):
    """No terminal could be found, or the one found would not start (#699).

    A named failure, never a silent nothing: the message says what was looked
    for, and the caller turns it into a card that gives the command to copy.
    """


def cannot_open_terminal(command: str, folder: "Path | None") -> None:  # noqa: ARG001
    """The answer of a desktop nobody taught to open a terminal: said, not skipped."""
    raise TerminalNotFound("this desktop has no way for Tersio to open a terminal")


class Hotkeys(Protocol):
    """Capability 1: Tersio's shortcuts, claimed and listened to."""

    async def start(self) -> None:
        """Claim every shortcut.  Raises :class:`DesktopError` if refused."""
        ...

    def held(self, shortcut_id: str) -> bool:
        """Whether one shortcut's key is down right now."""
        ...

    def release_loss_modifiers(self, shortcut_id: str) -> frozenset[str]:
        """The modifiers whose release first loses this key's release here.

        Named as the XDG shortcut spec does (``CTRL``, ``ALT``, ``SHIFT``,
        ``LOGO``).  Empty where every release arrives, and for a key with no
        modifier: then :meth:`held` can be believed as it stands.
        """
        ...

    def reset(self, shortcut_id: str, generation: "int | None" = None) -> "bool | None":
        """Tell one shortcut's gesture that a dictation it reported is over.

        Either a start the caller refused, or a dictation ended without the key
        saying so.  *generation* names the start being reset; a later start
        makes the reset do nothing, and then the answer is ``False`` (GitHub
        issue #733); ``True`` says it applied.
        """
        ...


#: What :attr:`Desktop.hotkeys` is: given the gesture callback and the
#: shortcuts, it builds the listener.  A factory rather than a listener,
#: because the callback belongs to the daemon's ``Dictation``, which needs the
#: rest of the desktop in order to be built.
HotkeysFactory = Callable[
    [Callable[..., Awaitable[None]], "Sequence[Shortcut]"], Hotkeys
]


class Focus(Protocol):
    """Capability 3: which window has focus, on demand.

    **Never guard on a missing fact.**  Every way the answer can fail to arrive
    is ``None``, and ``None`` means *paste normally*, never *withhold*.
    """

    async def start(self) -> bool:
        """Prove a reading works.  Never raises; says why when it answers False."""
        ...

    async def current(self) -> "Window | None":
        """The window with focus now, or ``None`` if that is unknown."""
        ...

    async def bring_forward(self, window: "Window | None") -> FrontResult:
        """Put *window* in front of the others, switching workspace if it must.

        *window* is a reading of :meth:`current`, usually an earlier one.  Never
        raises for a desktop's failure and never hangs: a desktop that does not
        answer within its bound is a ``FAILED`` result saying so (GitHub issue
        #710).  A bug in Tersio's own code propagates rather than hiding as one.

        * ``NOTHING_TO_DO`` for no window — **unknown is not a failure**.
        * ``FAILED`` for a window the desktop could not bring forward: gone,
          refused, or not answering.
        * ``DONE`` when the desktop took the request.  That is not yet proof the
          window has focus; :meth:`wait_for_focus` is.
        """
        ...

    async def wait_for_focus(
        self, window: "Window | None", timeout: float = FOCUS_WAIT_S
    ) -> FrontResult:
        """Wait, at most *timeout* seconds, until focus is on *window*.

        ``DONE`` once focus is on it, ``NOTHING_TO_DO`` for no window, ``FAILED``
        — with what was seen — when it is not within the bound.  No fixed sleep
        and no unbounded wait.  A desktop's failure is an answer, never an
        exception; a bug in Tersio's own code propagates.
        """
        ...

    async def close(self) -> None:
        """Leave nothing of Tersio's behind in the desktop.  Never raises."""
        ...


class Delivery(Protocol):
    """Capability 4: text into the focused window, and onto the clipboard."""

    async def start(self) -> None:
        """Obtain whatever the desktop requires before a paste is possible.

        Raises :class:`DesktopError` / :class:`DesktopTimeout` if it is refused
        or never answered — at start-up, so an unanswered dialog is found then
        rather than mid-sentence.
        """
        ...

    async def deliver(self, text: str) -> None:
        """Put *text* into the focused window.  Raises :class:`DeliveryError`."""
        ...

    async def copy(self, text: str) -> None:
        """Put *text* on the clipboard and nothing else.  Raises :class:`DeliveryError`."""
        ...


@dataclass(frozen=True)
class MissingHotkeys:
    """Shortcuts the desktop has registered but attached no key to (GitHub issue #136).

    Desktop-neutral on purpose: the desktop says *which* shortcuts have no key
    and *where the user gets the lines that fix it*, and everything above the
    layer only prints the two.  It is what turns a warning in the log into a
    card and a tray line, because a Tersio started at login has no terminal to
    read a log in.

    *shortcuts* are the descriptions the user knows the shortcuts by, never
    their ids.  *remedy* is one sentence, already phrased, naming the command
    that prints the lines and where they go; it is carried through unread, the
    way :attr:`tersio.cleanup.CleanupUnavailable.remedy` is.

    **The same object also says "could not check"** (GitHub issue #249): a
    desktop that could not ask whether its shortcuts have keys hands up
    :meth:`could_not_check` — no shortcuts, :attr:`unknown` true, and a *remedy*
    that says what to do if a key does nothing.  *Unknown* is not *missing*, so
    it never names a shortcut; it travels the road *missing* already has, to
    the tray, so that road stays the one place the tray looks.  It raises no
    card (issue #266): nothing would take the card down once a later check
    succeeds.
    """

    shortcuts: tuple[str, ...]
    remedy: str
    unknown: bool = False

    @classmethod
    def could_not_check(cls, remedy: str) -> "MissingHotkeys":
        """The answer of a desktop that could not ask: no shortcut named, *remedy* given."""
        return cls((), remedy, unknown=True)

    @property
    def unknown_text(self) -> str:
        """The sentence for an unknown answer, for the tray's line."""
        return f"Could not check whether your hotkeys are bound. {self.remedy}"

    @property
    def names(self) -> str:
        """The shortcuts as one phrase: ``a``, ``a and b``, ``a, b and c``."""
        if not self.shortcuts:
            return ""
        *head, last = self.shortcuts
        return f"{', '.join(head)} and {last}" if head else last

    @property
    def card_text(self) -> str:
        """The start-up card: which shortcuts have no keyboard shortcut, and the remedy.

        ``key`` is the cleanup key's word in this project, so the card says
        *keyboard shortcut*, and *that hotkey* when only one is missing.  Only
        a *missing* answer gets a card; an unknown one is the tray's alone
        (issue #266), so this is never asked of it.
        """
        these = "that hotkey does" if len(self.shortcuts) == 1 else "those hotkeys do"
        return (
            f"Tersio has no keyboard shortcut yet for {self.names}, so {these} "
            f"nothing. {self.remedy}"
        )


def nothing_exposed() -> "list[str]":
    """The answer of a desktop whose saved grant, if any, is private: no cards."""
    return []


def nothing_missing() -> "MissingHotkeys | None":
    """The answer of a desktop that attaches the keys itself: nothing to say."""
    return None


async def recheck_nothing() -> "MissingHotkeys | None":
    """The recheck of a desktop whose portal attaches the keys: still nothing."""
    return None


@dataclass(frozen=True)
class Marked:
    """Capability 5's first answer: the text most recently marked, whole."""

    text: str


@dataclass(frozen=True)
class NothingMarked:
    """Capability 5's second answer: nothing is marked anywhere.

    Also what a read answers when the desktop's middle-click setting could not
    be read: **unknown is not off**, as the focus guard's rule is, and the
    user is not told to change a setting nobody saw switched off.
    """


@dataclass(frozen=True)
class MiddleClickOff:
    """Capability 5's third answer: the read came back empty, and the desktop's
    middle-click paste is switched off, which empties it whatever is marked.

    *setting* is the desktop's own name for the switch, ready to show the user
    as it is; nothing above the layer names it or knows which desktop it is.
    """

    setting: str


@dataclass(frozen=True)
class Unreadable:
    """Capability 5's fourth answer: the marked text could not be read.

    *reason* says why, in words for the log and the user.  A read that ran out
    of time is this, never :class:`NothingMarked`: a read that did not finish
    has not seen that nothing is marked.
    """

    reason: str


#: What :attr:`Desktop.read_marked_text` answers: exactly one of the four.
MarkedText = Marked | NothingMarked | MiddleClickOff | Unreadable


async def cannot_read_marked_text() -> MarkedText:
    """The answer of a desktop with no way to read marked text: said, not empty."""
    return Unreadable("this desktop has no way for Tersio to read the marked text")


@dataclass(frozen=True)
class Desktop:
    """One desktop's implementation of the layer, as :func:`detect` found it."""

    #: The desktop's name, for the log.  Nothing above the layer branches on it.
    name: str
    hotkeys: HotkeysFactory
    focus: Focus
    delivery: Delivery
    signals: Signals
    #: Session-bus interfaces whose ``ActiveChanged`` announces the screen
    #: locking (:class:`tersio.lostrelease.LostReleaseWatch`).  Empty for a
    #: desktop whose locker announces nothing, which leaves the timeout.
    screen_lock_interfaces: tuple[str, ...]
    #: Asked once, after :meth:`Hotkeys.start` returned: which shortcuts the
    #: desktop registered and attached no key to, or ``None`` when every one
    #: has a key or the desktop cannot tell.  **Unknown is not missing** — a
    #: desktop that could not be asked answers ``None``, as the focus guard's
    #: rule is.  Defaults to :func:`nothing_missing`, which is the whole answer
    #: of a desktop whose portal attaches the keys.
    missing_hotkeys: Callable[[], "MissingHotkeys | None"] = nothing_missing
    #: Asked again each time the tray's menu opens, never on a timer: the same
    #: question as :attr:`missing_hotkeys`, put to the desktop now, because the
    #: user fixes it outside Tersio while Tersio runs.  **Raises when the desktop
    #: cannot be asked** — the caller keeps its last answer, since unknown is not
    #: missing and is not found either.  Bounded by the desktop: it must answer
    #: or raise within a few seconds and never block the event loop.
    recheck_missing_hotkeys: Callable[[], Awaitable["MissingHotkeys | None"]] = recheck_nothing
    #: Asked once, after :meth:`Delivery.start` returned: one sentence for each
    #: saved permission file or folder that other accounts can reach and the
    #: desktop could not tighten, each already phrased for the user (what, who,
    #: the command that fixes it) and carried through unread (GitHub issue #248).
    #: Empty when nothing is exposed, which is the whole answer of a desktop that
    #: saves no such grant.
    grant_exposures: Callable[[], "Sequence[str]"] = nothing_exposed
    #: Whether the box takes the keyboard *on demand* rather than exclusively
    #: (GitHub issue #444).  An exclusive surface stops every click and pointer
    #: movement reaching any other window on a desktop that treats it so; a
    #: desktop that does answers ``True``.  **Defaults to ``False``, the
    #: exclusive box**: a desktop nobody measured keeps today's behaviour.
    box_keyboard_on_demand: bool = False
    #: Capability 5: read the text most recently marked in any window, at the
    #: moment it is asked, with no dialog, no focus change and the clipboard
    #: untouched (GitHub issue #626).  Answers one of the four
    #: :data:`MarkedText` answers and never raises; bounded by the desktop, so
    #: it answers within a few seconds.  Defaults to
    #: :func:`cannot_read_marked_text`, the honest answer of a desktop nobody
    #: taught to read it.
    read_marked_text: Callable[[], Awaitable[MarkedText]] = cannot_read_marked_text
    #: Capability 6: open a terminal window running *command* in *folder*
    #: (``None``: wherever the terminal starts), left open when the command ends
    #: so its output can be read (GitHub issue #699).  Returns once the terminal
    #: has been started, never waiting for the command.  **Raises
    #: :class:`TerminalNotFound`** when no terminal can be found or started,
    #: which the caller turns into a card; never does nothing.  Blocking but
    #: quick: a program lookup and a spawn.  Defaults to
    #: :func:`cannot_open_terminal`.
    open_terminal: Callable[["str", "Path | None"], None] = cannot_open_terminal


class _Implementation(Protocol):
    """What a desktop's package offers :func:`detect`."""

    #: What was looked for, in words, for :class:`NoDesktop`'s message.
    LOOKS_FOR: str

    async def offered(self, bus: "MessageBus") -> bool: ...

    def build(self, bus: "MessageBus") -> Desktop: ...


#: What :func:`detect` found for the box's keyboard (:attr:`Desktop.box_keyboard_on_demand`),
#: read by :func:`box_surface`.  ``False`` until a desktop is detected, so a
#: process that never detected one — a test — keeps the exclusive box.
_box_keyboard_on_demand = False


def _implementations() -> "tuple[_Implementation, ...]":
    """Every desktop Tersio has an implementation for, in the order asked.

    Imported here rather than at the top, so importing the surface does not
    import every desktop's code.
    """
    from tersio.desktop import hyprland, kde  # noqa: PLC0415

    return (kde, hyprland)  # type: ignore[return-value]


async def detect(bus: "MessageBus") -> Desktop:
    """Build the implementation for the desktop this machine is running.

    Each implementation is asked, in turn, whether the machine offers what it
    needs; the first that answers yes is built.  An implementation whose
    question itself fails is reported as not found *with that failure named*,
    and the next is asked.

    Raises :class:`NoDesktop` naming everything looked for when none answers
    yes — never a Tersio that starts and then cannot hear a key.
    """
    missing: list[str] = []
    for implementation in _implementations():
        try:
            found = await implementation.offered(bus)
        except Exception as exc:  # noqa: BLE001 - logged now, named in any failure
            logger.warning(
                "could not ask whether this machine offers %s: %s",
                implementation.LOOKS_FOR,
                exception_text(exc),
            )
            missing.append(f"{implementation.LOOKS_FOR} (could not ask: {exc})")
            continue
        if found:
            desktop = implementation.build(bus)
            global _box_keyboard_on_demand  # noqa: PLW0603 - set once, at start-up
            _box_keyboard_on_demand = desktop.box_keyboard_on_demand
            logger.info("desktop: %s", desktop.name)
            return desktop
        missing.append(implementation.LOOKS_FOR)
    raise NoDesktop(
        "Tersio found no desktop it can work with, so it cannot claim a hotkey "
        "or deliver text. It looked for: " + "; ".join(missing) + ". "
        "Which desktops Tersio works on, and how far each is trusted, is in "
        + DESKTOPS_PAGE + ", a file in Tersio's own folder."
    )


def sign_surface() -> type:
    """Capability 2, the sign: the class that draws it.

    Imports GTK, so it is only ever called through
    :func:`tersio.overlay._import_sign`, the seam the tests replace.  The
    import errors of a machine missing the system packages pass through
    unchanged for that seam to turn into a fix.
    """
    from tersio.desktop.layershell import GtkSign  # noqa: PLC0415

    return GtkSign


def box_surface() -> type:
    """Capability 2, the box: the class that draws it.  See :func:`sign_surface`.

    Which class is the detected desktop's answer
    (:attr:`Desktop.box_keyboard_on_demand`): the box that takes the keyboard on
    demand, or the one that takes it exclusively.  Asked before any desktop was
    detected, it answers the exclusive one.
    """
    from tersio.desktop.layershell import GtkBox, GtkBoxOnDemand  # noqa: PLC0415

    return GtkBoxOnDemand if _box_keyboard_on_demand else GtkBox


def profile_window_surface() -> type:
    """Capability 2, the profile window: the class that draws it.

    The same shape as :func:`box_surface`: it imports GTK, so it is only ever
    called through :func:`tersio.profile_window._import_window`, the seam the
    tests replace, and the import errors of a machine missing the system
    packages pass through unchanged for that seam to turn into a fix.
    """
    from tersio.desktop.profile_window_gtk import GtkProfileWindow  # noqa: PLC0415

    return GtkProfileWindow


def stop_drawing_thread(timeout_s: "float | None" = None) -> bool:
    """Stop the thread that draws the surfaces, if one was started (issue #691).

    Returns whether nothing is left running: ``True`` when the thread ended
    within the bound, and also when no thread was ever started.  **It never
    starts one, and never loads GTK to ask**: a run that built no surface never
    imported the drawing module, and then there is nothing to stop.  ``False``
    is a thread that did not end in time; the caller ends the process without
    the interpreter's shutdown.
    """
    layershell = sys.modules.get("tersio.desktop.layershell")
    if layershell is None:
        return True
    return layershell.stop_gtk_thread(timeout_s)


__all__ = [
    "DeliveryError",
    "Delivery",
    "Desktop",
    "DesktopError",
    "DesktopTimeout",
    "FOCUS_WAIT_S",
    "Focus",
    "FrontOutcome",
    "FrontResult",
    "Hotkeys",
    "HotkeysFactory",
    "Marked",
    "MarkedText",
    "MiddleClickOff",
    "MissingHotkeys",
    "NoDesktop",
    "NothingMarked",
    "Signals",
    "TerminalNotFound",
    "Unreadable",
    "Window",
    "box_surface",
    "cannot_open_terminal",
    "cannot_read_marked_text",
    "detect",
    "nothing_missing",
    "profile_window_surface",
    "recheck_nothing",
    "sign_surface",
    "stop_drawing_thread",
]
