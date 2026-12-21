"""Tersio's five shortcuts, and the tap-versus-hold gesture four of them carry.

Nothing here talks to a desktop.  Which desktop delivers the key presses, and
how, is :mod:`tersio.desktop`'s business; this module is what a press *means*
once it has arrived, so it can be reasoned about and tested with timestamps
alone.

A desktop reports the key going down and coming back up as two separate
events.  That is what makes one key able to mean two things:

* **Tap** — pressed and released quickly.  Dictation starts and keeps running;
  the same key tapped again ends it.  Hands free while speaking.
* **Hold** — pressed and held past the threshold.  Dictation ends the moment
  the key is released.  Walkie-talkie style, for a short phrase.

The split is at 300 ms, which is what Dikta uses on Windows
(``gesture_hold_threshold_ms``).  The decision is made at *release*, by
comparing two timestamps — nothing is ever delayed waiting for it.

**Three dictation shortcuts, one registration.**  Since Phase 5 there were two:
one for a dictation that gets cleaned up and one for a dictation delivered
exactly as Whisper heard it; since issue #299 a third translates a Swedish
dictation into English.  Which key was pressed *is* the whole cleanup
decision — there is no cleanup setting for it to combine with, which is what
the plan chose over Dikta's default-plus-modifier arrangement.  Each carries its
own :class:`Gesture`, and the gesture callback is told which one spoke.
"""
from __future__ import annotations

import logging
from contextvars import ContextVar
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from tersio.config import Config

logger = logging.getLogger(__name__)

#: Identifier Tersio gives its shortcut.  The desktop remembers a binding under
#: this name, and shows it under the description below in its own settings.
#:
#: **Do not rename this casually.**  The desktop keys its record on this string,
#: and a rename leaves the old name still holding the key — which is the exact
#: state that produces a silently dead hotkey.
SHORTCUT_ID = "tersio-dictate"

#: The raw dictation's shortcut id.  New in Phase 5, and new on purpose: the
#: cleaned one keeps the name it has held since Phase 1, because renaming it is
#: what would leave the old name holding the key.
SHORTCUT_ID_RAW = "tersio-dictate-raw"

#: The shortcut that marks the last dictation wrong.  New in GitHub issue #35.
#:
#: Unlike the two above it starts nothing and stops nothing: one press means one
#: thing, and the release means nothing at all (:data:`PRESS`).
SHORTCUT_ID_MARK = "tersio-mark-wrong"

#: The translate dictation's shortcut id (GitHub issue #299, ADR-0011).  A third
#: dictation key: it starts a dictation in translated mode (Swedish heard,
#: English delivered).  **Chosen once and never renamed**, for the reason the
#: first id above gives.
SHORTCUT_ID_TRANSLATE = "tersio-translate"

#: The revision key's shortcut id (GitHub issue #629, spec #624).  Held or
#: tapped like a dictation key, but **not a dictation key**: it starts a
#: revision of the marked text, and the instruction it records is never a
#: dictation.  :data:`tersio.daemon.MODE_BY_SHORTCUT` leaves it out by name.
#: **Chosen once and never renamed**, for the reason the first id above gives.
SHORTCUT_ID_REVISE = "tersio-revise"

#: The key combinations asked for the first time each shortcut is registered.
#:
#: **These are wishes, not settings.**  A desktop owns a shortcut's key once it
#: exists, and the desktop's own settings are where it is changed; nothing here
#: can take a key back or hand one over afterwards.  The config fields that
#: override them (``hotkey_cleaned`` / ``hotkey_raw`` / ``hotkey_mark_wrong``)
#: therefore only ever matter on a machine where the shortcut has not been
#: registered yet.
#:
#: **Every combination inside the one you pick has to be free too** — drop one
#: modifier from a three-key combination and what is left may belong to
#: something else.  Why these three were chosen, the spelling ``LOGO`` and what
#: was measured choosing them, are measurements of one desktop and live with
#: its implementation: :mod:`tersio.desktop`.
DEFAULT_TRIGGER = "LOGO+D"
DEFAULT_TRIGGER_RAW = "CTRL+SPACE"
DEFAULT_TRIGGER_MARK = "CTRL+ALT+B"
#: A first-registration wish for the translate key, like the three above; the
#: real key is Nicklas's to choose on the laptop.  ``CTRL+ALT+D`` is
#: **unmeasured** on either desktop: nobody has pressed it, and only pressing a
#: key answers whether something already holds it or a combination inside it
#: (``CLAUDE.md`` § Traps, *Choosing a hotkey*).  It does avoid ``Alt+Space``
#: and the cleaned key's ``LOGO+D``, which is a reason to try it first, not a
#: measurement.
#: A held key with a modifier can lose its release if the modifier is let go
#: first on some desktops (``docs/internals/desktop-and-input.md``); tapping always
#: works.
DEFAULT_TRIGGER_TRANSLATE = "CTRL+ALT+D"
#: The revision key's first-registration wish (spec #624 § The key and the
#: gesture).  **Unmeasured** on both desktops, as ``CTRL+ALT+D`` was; the real
#: key is Nicklas's to choose on the laptop.
DEFAULT_TRIGGER_REVISE = "CTRL+ALT+R"

#: What a shortcut that cannot be held reports when it is pressed.
#:
#: Not a :class:`Gesture` constant, because no gesture machine produces it: the
#: tap-versus-hold machine exists to tell a dictation's start from its end, and
#: a mark has neither.  Putting it there would imply a state machine that is not
#: running.
PRESS = "press"

#: Held at least this long, the release ends the dictation; released sooner, the
#: dictation stays running until the next tap.
HOLD_THRESHOLD_S = 0.3

#: A hold of a dictating key let go before this many seconds **and with no speech
#: in the audio so far** is read as a tap, not as the end of a dictation: the
#: recording runs on, the sign or the box stays on listening, and the key's next
#: press ends it, as after any tap (GitHub issue #694).
#:
#: **Decided by Nicklas on 2026-12-14, Option A: 1.0 s, checked on the audio
#: recorded so far, before anything on screen or in sound changes.**  Letting go
#: of Super before E is a normal way to tap Super+E, and it takes longer than
#: :data:`HOLD_THRESHOLD_S`: on the laptop the release came 0.37 s and 0.81 s
#: after the press (journal, 2026-12-14 07:59:40 and 08:01:24).  Each was a hold,
#: the voice-activity filter removed all of it, and the box said *No instruction
#: heard* for a press meant as a tap.  A real hold-to-talk always carries
#: speech, so it is not touched by this.  :data:`HOLD_THRESHOLD_S` itself does
#: not change, because moving it would change every key.
#:
#: A hold of this length or longer is never checked and ends as it always did.
SILENT_HOLD_LIMIT_S = 1.0

#: How long the key was held, in seconds, as the handler task for a
#: :data:`Gesture.STOP_HOLD` sees it, and ``None`` for every other action.  A
#: context variable for the reason :data:`START_GENERATION` is one: the number is
#: read in the step that changed the gesture, and every handler keeps the
#: two-argument shape ``(shortcut id, action)`` (GitHub issue #694).
HOLD_SECONDS: ContextVar["float | None"] = ContextVar(
    "tersio_hold_seconds", default=None
)

#: A key marked as held, with no press of any kind arriving for this long, has
#: had its release lost somewhere — a screen lock, a suspend, a portal restart
#: while the key was down.  The next press is then read as a fresh one.
#:
#: **Silence is the detector, not elapsed time, and that is the whole of GitHub
#: issue #36.**  The old rule measured from the moment the press began and gave
#: up after 30 seconds, so speaking into a held key for longer than that was
#: read as a lost release and the running dictation was thrown away.  A held key
#: is not a stuck key, however long it is held, so the question to ask is "has
#: anything arrived lately", never "how long has this gone on".  A real hold can
#: now run for an hour untouched.
#:
#: **Measured 2026-08-24, hand-driven by Nicklas, closing issue #36's second
#: acceptance criterion: the desktop does NOT repeat a held portal shortcut.**
#: One ``Activated`` at the press and nothing more until the release, across a
#: 92-second hold that produced 1091 characters in one dictation.  Do not cite
#: ``docs/wayland-input.md`` § The program can press its own hotkey against
#: this — the two ``Activated`` signals inside one 600 ms press recorded there
#: are a different phenomenon and were wrongly read as autorepeat when this
#: constant was first written.
#:
#: So on this desktop **every press arriving while the key is marked down is a
#: lost release**, and this window has no repeats to tell apart.  It is kept as
#: insurance against a desktop that does repeat, where without it a held key
#: would start and stop a dictation over and over.  Its only cost here is the
#: first bullet below, and that cost is one keypress.
#:
#: **What is now unexplained is issue #36's original report.**  Holding the key
#: past 30 seconds destroyed a dictation — but with no repeats, no press ever
#: arrived at the 30-second mark, so the old rule could not have been what fired.
#: Something else lost those dictations.  Anything diagnosing a repeat of it
#: should start there rather than here.
#:
#: Neither direction of a wrong answer can lose a dictation any more, and the
#: second bullet is where that was won.  They still do not cost the same, so
#: when in doubt this value goes **up**: one extra press is cheaper than a
#: sentence cut in half.
#:
#: * Too **long**, and a genuine press that ends a stranded dictation is
#:   swallowed as a repeat.  Its own release then arrives, and that release
#:   ends the dictation the normal way (:data:`Gesture.STOP_HOLD`) — so every
#:   word is delivered and the cost is one extra press.
#: * Too **short**, and a repeat that arrives late reads as a lost release while
#:   a dictation is running.  That press then reports
#:   :data:`Gesture.STOP_STRANDED`, and ``Dictation._stop`` in
#:   ``tersio/daemon.py`` finishes the dictation — transcribed, logged, its text
#:   put on the clipboard rather than pasted — so the cost is a dictation ending
#:   earlier than the user meant it to plus one keystroke, never a dictation
#:   lost.  That is issue #36's fourth acceptance criterion, and it is what
#:   stops this number being able to cost anybody a sentence.
_LOST_RELEASE_QUIET_S = 2.0


#: The :attr:`Gesture.generation` a ``START`` was reported at, visible to the
#: handler task the listener creates for it and to nothing else.  A context
#: variable rather than a third argument because a task copies the context it
#: is created in: the number is read in the same step that changed the gesture,
#: which is the whole point of it (GitHub issues #206, #209), and every handler
#: keeps the two-argument shape ``(shortcut id, action)``.  ``None`` outside a
#: listener's ``START`` task.
START_GENERATION: ContextVar["int | None"] = ContextVar(
    "tersio_start_generation", default=None
)


class EndedAtCap(int):
    """A start's generation, saying that its dictation was ended by the cap.

    GitHub issues #243 and #258.  It *is* the generation :meth:`Gesture.reset`
    takes — an ``int`` the machine compares to its own count — and carries one
    fact more: the dictation was not ended by the user or by a lost release but
    by the recorder's ten-minute cap, which the user may not have noticed.  It
    rides on the argument every listener's ``reset(shortcut_id, generation)``
    already passes through, so no listener or desktop needs to know it exists.
    """


class BoxLeft(int):
    """A start's generation, saying the box showing its capped dictation left.

    GitHub issue #263, decided by Nicklas on 2026-10-23.  The mirror of
    :class:`EndedAtCap`: the same ``int`` the machine compares to its own count,
    riding the argument every listener's ``reset(shortcut_id, generation)``
    already passes through, so no listener or desktop needs to know it exists.
    It means the box left the screen — copied, dismissed, replaced by a
    newer dictation's box, taken down by a thumbs-down (the button or the mark
    key: both close it the same way), or taken down by the drawing itself after
    a failed restore (issue #281) — so the user has seen that the dictation
    ended and the key's pending swallow is over.
    :meth:`Gesture.reset` forgets that swallow and **nothing else**.
    """


class HeardNothing(int):
    """A start's generation, saying its cap-ended dictation turned out empty.

    GitHub issue #290, decided by Nicklas on 2026-10-29.  The swallow
    :class:`EndedAtCap` arms is for a user still mid-sentence who does not know
    the cap ended them.  Ten minutes in which nothing was heard means nobody
    was talking, so the next press is meant as a new start.  Such a dictation
    gets no box, so :class:`BoxLeft` never comes for it; this ends the swallow
    in its place, and :meth:`Gesture.reset` treats the two alike — the swallow
    ends and **nothing else** changes, and a key that has started again since
    is left alone.  A type of its own rather than :class:`BoxLeft` because no
    box left, and a reset that said one had would be false.
    """


class FinishedElsewhere(int):
    """A start's generation, saying its dictation was finished from somewhere else.

    GitHub issue #279.  The recording was ended by the *other* dictation key or
    by the tray menu's *Finish the dictation*, not by this key's own tap or
    release, so this machine still believes in a dictation that is over (or, for
    the key that was pressed, in one it never got).  Same ``int`` the machine
    compares to its own count, riding the argument every listener's
    ``reset(shortcut_id, generation)`` already passes through.
    :meth:`Gesture.reset` forgets that a dictation is running and **nothing
    else**: it neither arms a cap swallow (:class:`EndedAtCap`) nor ends one
    (:class:`BoxLeft`), because the user ended this recording knowingly and a
    swallow standing from an earlier cap ending is that dictation's business.
    """


class HoldWasATap(int):
    """A start's generation, saying that the hold which ended it was really a tap.

    GitHub issue #694.  The key was let go after :data:`HOLD_THRESHOLD_S`, so the
    machine reported :data:`Gesture.STOP_HOLD` and went idle; the daemon then
    found no speech in the audio so far and under :data:`SILENT_HOLD_LIMIT_S`
    seconds of it, and takes the hold back.  The machine is then exactly where a
    tap leaves it: the dictation still running, the key up, the next press the
    one that ends it.  Like the other generation types it *is* the number
    :meth:`Gesture.reset` compares to its own count, so a start reported since
    makes the undo do nothing (GitHub issues #206, #209).
    """


class Gesture:
    """The tap-versus-hold state machine, with no D-Bus in it.

    Deliberately free of anything but timestamps, so it can be reasoned about
    and tested on its own.  Feed it :meth:`pressed` and :meth:`released`; it
    returns the action the press or release means, or ``None`` for the many
    flanks that mean nothing.
    """

    #: Begin a dictation.
    START = "start"
    #: End it because the key was tapped a second time.
    STOP_TOGGLE = "stop-toggle"
    #: End it because a held key was let go.
    STOP_HOLD = "stop-hold"
    #: End a dictation whose key never reported a release — a screen lock, a
    #: suspend, a portal restart while the key was down.
    #:
    #: **Why this is its own action rather than a** :data:`STOP_TOGGLE`
    #: (GitHub issue #66, decided 2026-08-25).  A dictation ending this way must
    #: not be pasted: the press that ends it is a press on a key the desktop
    #: still believes is down, so a finger may be on it right now, and Tersio
    #: pastes by sending Ctrl+V — with LOGO or CTRL already held the desktop
    #: sees a different keystroke and nothing lands in the field, while the log
    #: records a delivery that happened
    #: (``tersio.daemon._ClipboardOnlyPresenter`` has the whole argument).  So
    #: the daemon has to be able to tell this ending apart from an ordinary one.
    #:
    #: The alternative shape considered was leaving :data:`STOP_TOGGLE` in place
    #: and having the daemon work out for itself that this recording's key had
    #: lost its release.  It was rejected because the fact is discovered *here*
    #: — this class is the only thing that watches for a lost release — so the
    #: daemon would have had to reach back into the gesture machine to ask a
    #: question it had just been given the answer to, and the two could then
    #: disagree.  A returned constant carries the fact to the one place that
    #: acts on it, and it can be driven in a test with no D-Bus in the room.
    #:
    #: **The distinction holds only while pasting is on** (GitHub issues #41
    #: and #152).  The box does not paste, so with pasting off nothing needs
    #: protecting from a held modifier and a stranded dictation goes to the box
    #: like any other; with ``paste_into_focused_window`` on the daemon still
    #: keeps it off the paste road.
    STOP_STRANDED = "stop-stranded"

    def __init__(
        self,
        hold_threshold_s: float = HOLD_THRESHOLD_S,
        *,
        shortcut_id: str = "a hotkey",
    ) -> None:
        self._hold_threshold_s = hold_threshold_s
        #: For the log only (GitHub issue #290): the listener knows which key
        #: this machine is, and this machine is the only thing that knows a
        #: press was swallowed.  A machine built bare, as tests build it, is
        #: "a hotkey" in the line.
        self._shortcut_id = shortcut_id
        self._active = False           # a dictation is running
        self._starts = 0               # how many STARTs this machine has reported
        self._down = False             # the key is physically held right now
        self._pressed_at = 0.0         # when the current press began
        self._last_press_at = 0.0      # when a press last arrived, repeats included
        self._press_started = False    # this press began the running dictation
        self._swallow_next_press = False  # the next press stops a dictation the cap ended
        self._swallow_ends_at_release = False  # ... unless the key's release arrives first
        self._last_hold_s: "float | None" = None  # how long the last STOP_HOLD's key was down

    @property
    def last_hold_s(self) -> "float | None":
        """How long the key was down when :data:`STOP_HOLD` was last returned.

        What the listener hands the daemon with that action, so it can tell a
        hold that is nearly a tap from one that is not (GitHub issue #694).
        """
        return self._last_hold_s

    @property
    def active(self) -> bool:
        """Whether a dictation is currently running."""
        return self._active

    @property
    def held(self) -> bool:
        """Whether the key is down right now, as far as the desktop has said."""
        return self._down

    @property
    def generation(self) -> int:
        """How many times this machine has reported :data:`START`.

        The number a caller carries back to :meth:`reset` to say *which* start
        its reset is about (GitHub issues #206, #209).
        """
        return self._starts

    def reset(self, generation: int | None = None) -> bool:
        """Forget that a dictation is running, without forgetting the key.

        Three callers, for three reasons.  A press that *would* have started a
        dictation and was refused — because the microphone would not open, or
        Tersio is paused: left alone, this machine would think it owns a
        dictation it never got, and the next press would be read as the second
        tap that ends it.  A stranded ending, whose dictation *did* begin but
        whose key never said it was over: the machine still believes in that
        dictation and the next press would be spent clearing it.  And a
        recording finished from elsewhere (:class:`FinishedElsewhere`, below):
        the other key's press, which started nothing, and the key whose
        recording it was.  Never called to end a recording the caller means to
        keep (GitHub issue #70), with one exception that keeps it by design: a
        :class:`HoldWasATap` takes a hold back, so the recording goes on and the
        key's next press ends it (GitHub issue #694).

        **Returns whether the reset applied**: ``False`` when it names a start
        and a later one has been reported (GitHub issue #733), so the caller can
        tell a hold that was not taken back from one that was.

        *generation* is :attr:`generation` as it stood when the start being
        reset was reported.  **A reset that names one does nothing if a later
        start has been reported since** (GitHub issues #206, #209): ``_active``
        changes the moment the key event arrives, while the caller hears of it
        only when its task gets the state lock, so a stop and a fresh start can
        both be waiting behind the ending being applied, and clearing
        ``_active`` then would wipe a start the caller has not heard yet.
        ``None`` resets unconditionally.

        **A generation that is an** :class:`EndedAtCap` **also makes the next
        press a swallowed one, when the dictation was started by a tap** (GitHub
        issues #243 and #258, decided by Nicklas on 2026-10-02).  The user is
        still talking and does not know the cap ended it, so the next tap of
        that key is the tap meant as *stop*; read as an ordinary first press it
        would record ten minutes of the room.  It returns ``None`` instead —
        once — and the press after it is a first press.  A tap is told from a
        hold by the key being up: a held key is down at the cap, and its
        release is already ignored (``_press_started`` is cleared), so nothing
        is owed to it.  The test is also what leaves a lost release's ending
        alone (:data:`STOP_STRANDED`, GitHub issue #56): there the user's press
        is the one that finds the dictation, and a timer's ending resets without
        this.  Nothing is swallowed if ``_active`` is already False — the user's
        own stop got there first.

        **A key still marked down at the cap is a hold or a tap whose release
        was lost, and the key's next sign of life tells which** (GitHub issue
        #264).  A desktop can drop a release when the modifier comes up first, so
        a tap can look held.  The swallow is armed for both; a release that
        arrives first was a hold's, and disarms it, while a press that arrives
        with no release between is a lost-release tap's stop and is swallowed
        — and for a hold whose release never arrives either, that press is a
        stranded one in #56's sense anyway.

        The key's own state — held or not, since when, and when it last said
        anything — is deliberately kept, so the autorepeat guard and the
        way :meth:`pressed` ends a stranded dictation go on working across the
        refusal.

        **A generation that is a** :class:`BoxLeft` **ends that swallow and does
        nothing else** (GitHub issue #263, decided by Nicklas on 2026-10-23).
        The swallow exists because the user may not know the cap ended their
        dictation; once the box showing it has been copied, dismissed or
        replaced they do, and a press an hour later, or a hold, must start a
        dictation rather than vanish.  It names the start whose cap ending armed
        the swallow, so a box leaving after a *later* start of this key — whose
        own cap ending armed a swallow of its own — finds a different count and
        changes nothing.  ``_active``, ``_down``, ``_press_started`` and the
        press timestamps are never touched: another dictation may be running
        on this key's account, and the autorepeat guard still needs them.
        **A** :class:`HeardNothing` **does exactly the same** (GitHub issue
        #290): the capped dictation turned out empty, so nobody was mid-sentence.

        **A generation that is a** :class:`FinishedElsewhere` **clears the running
        dictation and nothing else** (GitHub issue #279): the other dictation
        key or the tray menu finished it.  Used for both keys of that ending —
        the one whose recording it was, which may be stuck, and the one that
        was pressed, which believes it started a dictation it never got.  The
        release of either does nothing afterwards, and the next press of either
        starts a dictation.
        """
        if generation is not None and generation != self._starts:
            return False
        if isinstance(generation, (BoxLeft, HeardNothing)):
            self._swallow_next_press = False
            self._swallow_ends_at_release = False
            return True
        if isinstance(generation, HoldWasATap):
            # The hold that ended this dictation was a tap (GitHub issue #694):
            # put the machine back where a tap leaves it.  Only if the hold did
            # end it (``_active`` False) and the key is up; the generation check
            # above already dropped the undo when a start has been reported since.
            if not self._active and not self._down:
                self._active = True
                self._press_started = False
            return True
        if isinstance(generation, FinishedElsewhere):
            # The recording was finished by the other key or the tray menu
            # (GitHub issue #279): nothing is owed to this key's next press, so
            # no swallow is armed, and a swallow already standing from a cap
            # ending is left exactly as it is.  The key's own state (held or
            # not, since when) stays too, so a stuck key's next press still
            # reads as a fresh one.
            self._active = False
            self._press_started = False
            return True
        self._swallow_next_press = isinstance(generation, EndedAtCap) and self._active
        self._swallow_ends_at_release = self._swallow_next_press and self._down
        self._active = False
        self._press_started = False
        return True

    def pressed(self, now: float) -> str | None:
        """Register the key going down.  *now* is a monotonic timestamp.

        Two presses can arrive without a release between them, and the two
        reasons are told apart by how long the key was quiet
        (:data:`_LOST_RELEASE_QUIET_S`) rather than by how long it has been
        held.  **Never by how long it has been held** — that was GitHub issue
        #36, and it cost a dictation every time somebody spoke for half a
        minute without letting go.

        The two mean different things.  A repeat is swallowed; a press that
        finds the dictation stranded ends it (:data:`STOP_STRANDED`) and starts
        nothing, so the user presses once more to dictate (GitHub issue #56,
        and the guard below says why).

        **A key whose release is lost twice still works.**  Ending a stranded
        dictation below marks the key down again, because as far as anything
        here knows it *is* down — so if that release goes missing too, the next
        press arrives at the same branch.  Finding nothing left to clear, it is an ordinary first
        press and starts a dictation.  Returning ``None`` there instead is
        GitHub issue #66's second defect: the branch would then be waiting for a
        release it has just been shown can go missing, and the key was dead for
        the rest of the run with one warning per press as the only sign.
        """
        quiet_s = now - self._last_press_at
        was_down = self._down
        self._down = True
        # Every press moves this, repeats included: it is the last sign of life
        # from the key, not the start of anything.
        self._last_press_at = now

        if self._swallow_next_press:
            # The tap meant as *stop* for a dictation the cap already ended
            # (:meth:`reset`).  The key was up, so this is not a repeat and not
            # a lost release; the release that follows finds ``_press_started``
            # False and means nothing.  Logged, because a press that does
            # nothing and says nothing is the silent failure the tree's
            # fail-loud rule forbids (GitHub issue #290).
            self._swallow_next_press = False
            self._swallow_ends_at_release = False
            logger.info(
                "%s was pressed and taken as the stop for the dictation the "
                "ten-minute cap had already ended, so it started nothing",
                self._shortcut_id,
            )
            return None

        if was_down and quiet_s < _LOST_RELEASE_QUIET_S:
            # A press arrived while the key is already held, soon enough that
            # it could be the desktop repeating itself.  On THIS desktop it
            # cannot be — measured 2026-08-24, a held portal shortcut is never
            # repeated (see `_LOST_RELEASE_QUIET_S`) — so this branch is
            # unreachable here and is kept for a desktop that does repeat,
            # where without it a held key would start and stop a dictation over
            # and over.  The press is swallowed and `_pressed_at` is left alone
            # below, so a long hold is still measured from its own beginning.
            return None
        if was_down:
            # Marked as held, and the repeats stopped: the release was lost — a
            # screen lock, a suspend, a portal restart while the key was down.
            # Without this the guard above would swallow every press for the
            # rest of the run, silently, and the hotkey would simply stop
            # working with nothing said about it.
            logger.warning(
                "a hotkey has been marked held for %.0f s with nothing arriving "
                "from it for %.1f s — its release was lost, so this press %s",
                now - self._pressed_at,
                quiet_s,
                "only clears the dictation that was left running"
                if self._active
                else "is read as a fresh one",
            )
            if self._active:
                # **A press that ends a stranded dictation starts
                # nothing.**  Decided by Nicklas on 2026-08-25, GitHub issue
                # #56, and written here because the opposite reading is the
                # natural one: one key with one meaning, the press that ends a
                # dictation being the same press that begins the next.
                #
                # His reasoning.  The extra press costs one keystroke in a
                # situation that is already rare, and in exchange no dictation
                # can ever begin without the user meaning it to.  The other
                # answer — one key, one meaning — is safe only for as long as
                # the overlay is genuinely visible, and the failure it allows is
                # the one he hit on 2026-08-24: he pressed the key to stop a
                # dictation the screen lock had stranded, got a second dictation
                # nobody told him about, and it recorded ten minutes of the room
                # and pasted it.
                #
                # So: no ``START`` from this branch while something is running,
                # ever.  The dictation is stopped, and its audio goes to the
                # pipeline exactly as a second tap's would — nothing recorded is
                # thrown away (issue #36, acceptance criterion 4).  What it may
                # NOT do is arrive as a paste, because the key that lost its
                # release may still be under a finger; that is what makes this
                # a stop of its own rather than a `STOP_TOGGLE`
                # (:data:`STOP_STRANDED`, GitHub issue #66).
                #
                # The key is marked down and ``_press_started`` is False, so the
                # release that follows is ignored and the *next* press is an
                # ordinary first press.
                self._active = False
                self._press_started = False
                self._pressed_at = now
                return self.STOP_STRANDED
            # Nothing was running, so there is nothing to clear and nothing to
            # protect from a paste — and the decision above has nothing to bite
            # on.  This is an ordinary first press and falls through to be
            # treated as one, which is what keeps the key alive when a second
            # release goes missing (GitHub issue #66, and the docstring above).
        self._pressed_at = now

        if not self._active:
            self._active = True
            self._press_started = True
            self._starts += 1
            return self.START

        # Already dictating: this press is the second tap that ends it, and the
        # release that follows must then do nothing.
        self._active = False
        self._press_started = False
        return self.STOP_TOGGLE

    def released(self, now: float) -> str | None:
        """Register the key coming back up.  *now* is a monotonic timestamp."""
        self._down = False
        if self._swallow_ends_at_release:
            # The cap ended a dictation whose key was down and its release has
            # now come: it was a hold, so nothing is owed to the next press.
            self._swallow_next_press = False
            self._swallow_ends_at_release = False
        started, self._press_started = self._press_started, False

        if not started or not self._active:
            return None

        held_s = now - self._pressed_at
        if held_s < self._hold_threshold_s:
            # A tap: the dictation stays running until the next press.
            logger.debug("hotkey released after %.0f ms — tap, dictation stays open",
                         held_s * 1000.0)
            return None

        logger.debug("hotkey released after %.0f ms — hold", held_s * 1000.0)
        self._last_hold_s = held_s
        self._active = False
        return self.STOP_HOLD


class Shortcut(NamedTuple):
    """One key combination Tersio asks the desktop for.

    *description* is what the user reads next to the key in System Settings —
    the only place a shortcut explains itself, so it says what pressing the key
    does rather than naming the program again.
    """

    id: str
    trigger: str
    description: str
    #: Whether holding the key means something different from tapping it.
    #: True for the three dictation keys, which tap to start and hold to talk.
    #: False for a key whose press is the whole of its meaning — it gets no
    #: gesture machine and its release is ignored (:data:`PRESS`).
    holdable: bool = True


#: The modifier names a trigger may use, as the XDG shortcut spec spells them.
#: ``META``, ``SUPER`` and ``WIN`` are read as ``LOGO``.
_MODIFIER_NAMES = {
    "CTRL": "CTRL", "ALT": "ALT", "SHIFT": "SHIFT",
    "LOGO": "LOGO", "META": "LOGO", "SUPER": "LOGO", "WIN": "LOGO",
}


def modifiers_of(trigger: str) -> frozenset[str]:
    """The modifiers *trigger* names: ``CTRL+ALT+R`` has two, ``F9`` none."""
    names = (part.strip().upper() for part in trigger.split("+"))
    return frozenset(_MODIFIER_NAMES[n] for n in names if n in _MODIFIER_NAMES)


def default_shortcuts(
    cleaned_trigger: str = DEFAULT_TRIGGER,
    raw_trigger: str = DEFAULT_TRIGGER_RAW,
    mark_trigger: str = DEFAULT_TRIGGER_MARK,
    translate_trigger: str = DEFAULT_TRIGGER_TRANSLATE,
    revise_trigger: str = DEFAULT_TRIGGER_REVISE,
) -> tuple[Shortcut, Shortcut, Shortcut, Shortcut, Shortcut]:
    """The five shortcuts Tersio runs on, cleaned first.

    The triggers are arguments so the config can override them, and only the
    ids are fixed — the ids are what the desktop keys its record on, and the
    triggers are a first-registration wish it may or may not grant.

    **The order is the order they are registered in**, and every caller passes
    the whole tuple: a desktop may replace a program's entire set on every
    registration, so a call that names some of these five can delete the rest
    (:mod:`tersio.desktop` has the measurement).
    """
    return (
        Shortcut(SHORTCUT_ID, cleaned_trigger, "Dictate with Tersio"),
        Shortcut(SHORTCUT_ID_RAW, raw_trigger, "Dictate with Tersio, no cleanup"),
        Shortcut(
            SHORTCUT_ID_MARK,
            mark_trigger,
            "Mark the last Tersio dictation as wrong",
            holdable=False,
        ),
        Shortcut(
            SHORTCUT_ID_TRANSLATE,
            translate_trigger,
            "Dictate with Tersio, translated to English",
        ),
        Shortcut(
            SHORTCUT_ID_REVISE,
            revise_trigger,
            "Revise the marked text with Tersio",
        ),
    )


def registered_shortcuts(cfg: "Config") -> tuple[Shortcut, ...]:
    """The shortcuts Tersio registers, with the keys *cfg* asks for.

    The four that dictate and judge, always, and the revision key only when
    ``revision_key`` is on, which it is by default since GitHub issue #640
    released the revision.  Off, the set is the four a machine held before the
    revision existed, so the desktop finds nothing missing and binds nothing.
    On, a machine that held only those four finds the revision key missing,
    and the whole set of five is bound in one call, as every bind is: on a
    desktop that asks the user about new keys, that asks once.

    The one home of that choice: the daemon (``_shortcuts_from``) and the
    desktop layer's bind-line printer both ask it, so the lines printed are
    the keys claimed.
    """
    every = default_shortcuts(
        cfg.hotkey_cleaned,
        cfg.hotkey_raw,
        cfg.hotkey_mark_wrong,
        cfg.hotkey_translate,
        cfg.hotkey_revise,
    )
    if cfg.revision_key:
        return every
    return tuple(s for s in every if s.id != SHORTCUT_ID_REVISE)


__all__ = [
    "DEFAULT_TRIGGER",
    "DEFAULT_TRIGGER_MARK",
    "DEFAULT_TRIGGER_RAW",
    "DEFAULT_TRIGGER_REVISE",
    "DEFAULT_TRIGGER_TRANSLATE",
    "HOLD_SECONDS",
    "HOLD_THRESHOLD_S",
    "PRESS",
    "SILENT_HOLD_LIMIT_S",
    "SHORTCUT_ID",
    "SHORTCUT_ID_MARK",
    "SHORTCUT_ID_RAW",
    "SHORTCUT_ID_REVISE",
    "SHORTCUT_ID_TRANSLATE",
    "FinishedElsewhere",
    "Gesture",
    "HeardNothing",
    "HoldWasATap",
    "Shortcut",
    "default_shortcuts",
    "registered_shortcuts",
]
