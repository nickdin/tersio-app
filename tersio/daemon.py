"""The program that runs all day: five hotkeys, a microphone, and the pipeline.

This is where the halves built separately in Phases 1 to 4 meet.  Phase 1 gave
the hotkey and the delivery, Phase 2 the microphone and Whisper, Phase 4 the
cleanup and its key; none of them could dictate.  This module holds them
together and owns the one thing none of them could: the rule that there is one
microphone, so there is one dictation at a time.

Start it with ``./run.sh``, which finds the virtual environment and runs from
the repository.  Since GitHub issue #95 it carries no secret: the cleanup key
comes from the environment or from the desktop secret store, and is asked for
per dictation (``tersio/cleanup.py``, "Credentials").  The desktop starts
Tersio the same way at login, through
``autostart/io.github.nickdin.Tersio.desktop``.

What starting it does, in this order
------------------------------------
1. **Read the config**, which decides the models and the key combinations to
   ask for.  The profiles and the active one are read again as each dictation
   begins (ADR-0012).
2. **Build the Cleaner** — before anything slow, because building it *is* the
   check on the API key, and a key typo should cost a second rather than the
   ten a model load takes.  A missing or malformed key no longer stops Tersio
   (GitHub issue #59): it is remembered as a
   :class:`~tersio.cleanup.CleanupUnavailable`, said out loud on a notification
   card that never expires once step 3 has built the notifier, shown in the
   panel by the tray icon of step 10 (GitHub issue #43), and answered
   again every time the cleaned hotkey is pressed.  Raw dictation is untouched
   — it needs no key and no network.  What has not changed is that cleaned mode
   never quietly delivers raw text instead.
3. **Reach the desktop's message bus, and turn on the notifier** — subscribing
   to notification-closed events, so more than one message per run can be
   shown.  Both are here rather than further down for one reason: whatever can
   speak has to exist before the first thing that might need to speak (GitHub
   issue #54, whose case was the prune — step 5 now, and step 4 then; the
   refusal above it arrived later and speaks too).  What that ordering costs,
   and what still cannot speak above it, is written where it happens.
4. **Refuse to be a second Tersio** — if another one already holds the bus name
   ``org.tersio.FocusGuard``, say so in the log and on a card that stays, and
   exit (GitHub issue #11).  Above everything that takes anything, so a refusal
   costs the running instance nothing: no microphone, no models, no sweep of
   its kept audio, and above all no ``BindShortcuts``, which would delete the
   running instance's five keys.  ``tersio/single_instance.py`` has the
   measurement behind it.
5. **Prune the kept audio** — before the first hotkey exists, so the 90 days
   ``docs/record.md`` promises hold for a Tersio that is running and not being used,
   rather than only as a side effect of the next dictation.  A prune that fails
   puts one card on screen that stays there, and start-up carries on.
6. **Load Whisper**, which takes about a second from the local cache.
7. **Take the keyboard** through the portal, so a permission dialog nobody
   answers fails now rather than at the first dictation.
8. **Turn on the focus guard**, or say clearly that it is off — and it is off
   by default, because only pasting reads the window a dictation was spoken
   into and the default road is a box (GitHub issue #85,
   :func:`_focus_guard_for`).
9. **Claim the five hotkeys** (three dictation keys, the mark key and the
   revision key, GitHub issue #629).  With
   them claimed Tersio is ready, and when the engine is Anthropic its
   library starts loading in the background (GitHub issue #599).
10. **Put the icon in the panel** (GitHub issue #39) and wait for Quit or for
    an interrupt.  Last, because the icon's whole meaning is "Tersio is here
    and it will answer" — raised any earlier it would be saying that about a
    start-up that had not finished.  A desktop with no tray is a line in the
    log and a Tersio that dictates exactly as it did before.  Since GitHub
    issue #43 the icon has a third picture, which since issue #278 covers
    every warning (no cleanup key, missing hotkeys, a card that could not be
    shown, a missing microphone, pasting with no focus guard); the missing key
    comes from a :class:`tersio.tray.CleanupState` this function seeds at step 2
    and every cleaned dictation writes to afterwards.

One dictation at a time
-----------------------
There is one microphone, so a press on a dictation key while a recording is
running never starts a second one.  A *different* key's press **finishes** the
running recording instead (GitHub issue #279): in the recording's own mode, by
the road any dictation takes to the box, with both keys' gestures reset so
neither key's next press is read as the tap that ends a dictation it never had.
The tray menu's *Finish the dictation* ends it the same way.  The *same* key
reporting a second start — a state its gesture machine cannot produce — is
refused without a reset, so the dictation it already owns keeps its ordinary
ending (GitHub issue #70).

The dictations that follow are serialised too, by a lock around the whole
pipeline.  Nothing forces that mechanically — the recording is over by then —
but two dictations finishing out of order would paste the second sentence
before the first, and there is no way to tell from the screen which happened.

**Nothing recorded is ever thrown away.**  A dictation whose key never reported
being released is ended by the next press on that key, and it is then finished
exactly like any other — transcribed, handed to the presenter, logged
(:meth:`Dictation._stop`, GitHub issues #36 and #56).  Its text goes where every
dictation's does — the box — and when pasting is on it arrives on the clipboard
rather than as a paste, because the key whose release went missing may still be
under a finger (:class:`_ClipboardOnlyPresenter`, GitHub issue #152).  That press starts
nothing; the user presses once more to dictate, which is the whole cost of the
arrangement.

One thing can still lose any dictation: quitting while it is being spoken, or
while it is inside the pipeline.  Quitting is not made to wait for a
transcription, and a stranded dictation's can be minutes of audio.  **What it
can no longer do is lose one in silence** (GitHub issue #69, widened to the
whole road by #77 and #78).  The teardown names every dictation the shutdown is
taking with it — how long the recording was, how far it had got, and whether its
audio reached the disk — and it names them without awaiting anything, so a
report of a loss has no way to turn into a wait.  A shutdown with nothing in
flight says nothing extra.

**And it says so where the user is, not only in the log** (GitHub issue #79).
The same news, counted into one sentence, goes onto a notification card that
does not expire: a Tersio started at login has no terminal, so a report that
went only to the journal was the most valuable thing Tersio ever has to say
being said to nobody.  The card is raised *after* the report, never inside it —
the report stays the step that cannot wait, and the card's waiting is bounded by
the notifier's own short call timeout.  **It waits after the microphone rather
than in front of it** (GitHub issue #91): the card needs the bus, so it has to
precede the disconnect, but nothing about it needs the microphone, the focus
guard or the icon in the panel, and holding those for two seconds against a
notification service that has stopped answering is two seconds of a Tersio the
user has already asked to go away.

**Every way out of ``_serve`` says it, not only the ordinary one** (GitHub issue
#90).  A portal that never answers and a portal that refuses both leave through
the same door as Quit and Ctrl+C — ``_report_and_shut_down`` — because the
hotkeys are claimed by two portal round trips *after* the signal handler is
installed, and a fresh session already receives presses of shortcuts earlier
runs registered.  A dictation caught in that window used to be cleared with
nothing said anywhere.

**A dictation the user already has is never called lost** (GitHub issue #89).
The record comes off the list only when the pipeline returns, and the user has
the text well before that — the notification, the log line and the WAV all
follow it.  So the record is stamped the moment the text reaches the user, and
the teardown words those apart: the text is safe, and what may be missing is
the log line and the recording, which is what its line says and all it says.
They are outside the count, so they never reach the card.

**The road it covers runs from the microphone to the pipeline's answer, and all
three stretches of it are named.**  A recording still running when the shutdown
arrives is announced with how long it has been running, measured from the moment
:meth:`Dictation._begin_locked` had the microphone open; its samples are inside
the :class:`~tersio.audio.Recorder`, which :func:`_shut_down` clears, so that
recording is always gone (GitHub issue #77).  The recorder is asked nothing on
the way out — ``Recorder.stop`` takes a lock a start in progress can hold for
the whole readiness timeout, and a shutdown that waited on it would be the
rescue this is deliberately not.  A dictation is then **in flight** from the
moment the samples leave the recorder rather than from the pipeline door, which
closes the gap :meth:`Dictation._stop` awaits in — on the stranded path, up to
the two seconds a notification card can take to be answered, holding
already-captured speech the whole time (GitHub issue #78).

Where the work runs
-------------------
Everything the desktop needs — D-Bus, the portals, the hotkey signals — lives
on one asyncio event loop, and it must stay free: a loop blocked for the four
seconds of a transcription is a program that ignores the hotkey for four
seconds.  So Whisper, the cleanup call, the microphone open and the log write
all run in worker threads (``asyncio.to_thread``), and only the delivery and
the notifications run on the loop itself.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import time
from dataclasses import dataclass
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from tersio import (
    audiostore,
    box,
    emplog,
    history_window,
    mirror,
    overlay,
    pipeline,
    profile_window,
    revision,
    single_instance,
    tray,
    version,
)
from tersio.audio import CapSignal, MicrophoneNotReady, Recorder, RecorderError
from tersio.card_failure import CardFailure
from tersio.exception_text import exception_text
from tersio.microphone_fallback import MicrophoneFallback
from tersio.microphone_fallback_card import announce_microphone_fallback
from tersio.microphone_level import MicrophoneLevel
from tersio.recording_state import RecordingState
from tersio.playback import Playback
from tersio.sounds import Sounds
from tersio.cleanup import (
    CleanupSource,
    CleanupUnavailable,
    load_anthropic_ahead,
    log_plain_http_warning,
)
from tersio.config import Config
from tersio.bus import CONNECT_TIMEOUT_S, session_bus
from tersio.desktop import (
    Delivery,
    Desktop,
    DesktopError,
    DesktopTimeout,
    Focus,
    Hotkeys,
    NoDesktop,
    Window,
    detect,
)
from tersio.fetchcard import CardFetchReporter
from tersio.lostrelease import LostReleaseWatch
from tersio.notify import CardCloser, Notifier
from tersio.present import (
    Delivered,
    FinishedDictation,
    PastingPresenter,
    Presenter,
    UNGUARDED_PASTE_WORDS,
    to_clipboard,
)
from tersio.route import RoutedTranscriber, SettingRefused
from tersio.shortcuts import (
    HOLD_SECONDS,
    PRESS,
    SHORTCUT_ID,
    SHORTCUT_ID_MARK,
    SHORTCUT_ID_RAW,
    SHORTCUT_ID_REVISE,
    SHORTCUT_ID_TRANSLATE,
    SILENT_HOLD_LIMIT_S,
    START_GENERATION,
    BoxLeft,
    EndedAtCap,
    FinishedElsewhere,
    Gesture,
    HeardNothing,
    HoldWasATap,
    Shortcut,
    default_shortcuts,
    registered_shortcuts,
)
from tersio.silence import audio_has_speech
from tersio.tray import CleanupState, Pause
from tersio.transcribe import TranscriberError, fetches_reported_to
from tersio.verdict import Marker

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    import numpy as np

    from tersio.cleanup import Cleaner
    from tersio.config import Profile
    from tersio.revision import Revisions

logger = logging.getLogger(__name__)

#: The card for a start refused over a setting in ``config.json`` (GitHub issue
#: #108).  ``{reason}`` is the refusal's own message, which names the setting
#: and the value.
SETTING_REFUSED_CARD = "Tersio did not start. {reason}"
#: The card for a ``config.json`` Tersio had to repair or partly ignore before
#: it could start (GitHub issues #197 and #201).  ``{lines}`` is one line per
#: repair: the setting, the value refused and what Tersio used instead.
CONFIG_REPAIRED_CARD = (
    "Tersio started, but changed what your config.json says:\n{lines}\n"
    "Fix config.json to keep your own settings."
)

EXIT_OK = 0
EXIT_FAILURE = 1
#: A permission was asked for and never answered.  Kept distinct from a plain
#: failure so the difference is visible from a shell.
EXIT_PORTAL_TIMEOUT = 2
#: Another Tersio already has the desktop, so this one refused to start
#: (GitHub issue #11).  Kept distinct from a plain failure for the reason above
#: and one more: this is the one exit code that means nothing is wrong.  The
#: user has a working Tersio — they have two copies of the command.
EXIT_ALREADY_RUNNING = 3
# There was an EXIT_NO_CREDENTIAL here until 2026-08-24.  A missing key no
# longer ends the daemon at all — it starts, raw dictation works, and the
# cleaned hotkey explains itself (GitHub issue #59) — so the code was removed
# rather than left as an exit nothing can produce.  ``tersio/cleanup_cli.py``
# keeps its own: `python -m tersio clean` does nothing but clean, was started
# from a terminal, and has no half to go on working.

#: Which hotkey means what.  The only place the three dictation ids are paired
#: with the three modes; everything downstream reads the mode.
#:
#: **Only the keys that can be held are dictation keys.**  The mark key
#: (``holdable=False``) starts no recording and so has no mode — pairing it with
#: one would make an accidental press look like a dictation.  ``strict=True``
#: keeps the two sides honest: a dictation key added or removed without its mode, or a
#: mode without its key, stops Tersio at import rather than silently mapping the wrong key to the wrong mode.
#:
#: **The revision key is held like a dictation key and is not one** (GitHub
#: issue #629, spec #624 § The key and the gesture): it is taken out by name, so
#: the guard keeps watching the three dictation keys and the revision key is
#: never quietly paired with a mode.
MODE_BY_SHORTCUT = dict(
    zip(
        (
            s.id
            for s in default_shortcuts()
            if s.holdable and s.id != SHORTCUT_ID_REVISE
        ),
        (pipeline.MODE_CLEANED, pipeline.MODE_RAW, pipeline.MODE_TRANSLATED),
        strict=True,
    )
)


#: The action :meth:`Dictation._stop` is given when a recording is finished by
#: the other dictation key or the tray menu (GitHub issue #279).  Not one of the
#: gesture machine's: no gesture produced it, and a key's own machine must never
#: be handed a constant that means "somebody else ended this".
STOP_FROM_ELSEWHERE = "stop-from-elsewhere"

#: Put in front of everything the pipeline says about a dictation stranded by a
#: lost release.  One of those shows two cards — one the moment the recording is
#: closed, one seconds later when its text has arrived somewhere — and the
#: desktop keeps a single card per program (``tersio/notify.py``), so the second
#: replaces the first.  Without this prefix the explanation goes with it: what is
#: left on screen is a bare line like "Nothing was heard", and the user is one
#: press away from a *different* dictation it would read as being about.  Found
#: by review 2026-08-23.
RESCUED_PREFIX = "The dictation finished for you: "

#: Where a rescued dictation's text went, said instead of the pipeline's own
#: "You changed window" — which is not what happened here.  The wording is the
#: same news the focus guard's line gives, because it is the same news: the
#: text is one keystroke away.
RESCUED_ON_CLIPBOARD = "the text is on the clipboard, press Ctrl+V"


class _ClipboardOnlyPresenter:
    """Hands the text to the clipboard and never pastes it.

    **A dictation stranded by a lost release must not be pasted, because the key
    may still be held.**  That ending happens exactly when a press arrives on a
    key the desktop still believes is down — and the reason the release never
    arrived is, in the case this was built for, that a finger is on the key
    right now.  Tersio delivers by putting the text on the clipboard and
    sending Ctrl+V (the desktop layer's delivery, ``tersio/desktop/``), and neither dictation key survives
    that while it is held:

    * the cleaned key is ``LOGO+D``, so the desktop is asked for Ctrl+V with
      Meta already down and sees Meta+Ctrl+V — nothing lands in the field while
      the log records a delivery that happened;
    * the raw key is ``CTRL+SPACE``, so Tersio releases Ctrl at the end of its
      own keystroke while the user is still holding it, and what the keyboard
      does afterwards is not something this program decides.

    The two keys traded places on 2026-08-24 (GitHub issue #5) and the argument
    traded with them unchanged, because it never depended on which mode was
    behind which key — only on the modifier each one holds down.

    Neither is measured, and deliberately so: measuring them would only tell us
    how a paste fails, and the safe road is free.  It is the trade
    the focus guard in ``tersio/desktop/`` already makes and
    ``docs/internals/delivery-and-startup.md`` states outright —
    an unnecessary clipboard-only delivery costs one keystroke, and a paste
    that goes somewhere it should not can destroy someone's work.  Added by
    review 2026-08-23.

    Nothing is invented for it.  :func:`tersio.present.to_clipboard` is the
    road the focus guard already takes, and the pipeline gives what comes back
    the outcome names it always gives a clipboard-only delivery —
    ``clipboard_raw``, ``clipboard_cleaned`` and the two fallback spellings.

    **It was expected to be deleted by GitHub issue #41 and was not.**  The
    reasoning written here before that ticket was that the box does not paste,
    so nothing would be left for this to prevent — with one condition attached:
    check that the setting which turns pasting back on cannot turn it on for a
    stranded dictation.  That condition is exactly why this class survives.
    ``paste_into_focused_window`` puts :class:`tersio.present.PastingPresenter`
    back (``tersio/daemon.py``'s ``_what_the_user_sees``), and a stranded
    dictation must not be pasted even then — the modifier may still be
    physically down.  So this wrapper holds the rule, and deleting it would
    quietly re-open the hole for whoever turns pasting on.

    **It is used only when pasting is on** (GitHub issue #152, 2026-09-30).
    The sentence that stood here — "with the box it costs nothing" — was wrong:
    the clipboard costs the box, so a stranded dictation had no copy button, no
    edit field and no thumbs-down and could never be judged.  With pasting off
    there is no paste to prevent, so a stranded dictation is handed to the
    ordinary presenter and lands in the box like any other, and the notice that
    it was finished for the user still says so.  :meth:`Dictation._finish` reads
    the same ``paste_into_focused_window`` that :func:`_what_the_user_sees`
    reads, so the two cannot disagree.

    Parameters
    ----------
    inner:
        The presenter everything else goes through.  Told the same things at
        the same times; only the delivery is taken away from it.
    delivery:
        The clipboard (:class:`tersio.desktop.Delivery`).
    marker:
        Where the dictation is noted as never shown, since it is put on no box
        (GitHub issue #102).  The daemon's own :class:`~tersio.verdict.Marker`.
    """

    def __init__(
        self, inner: Presenter, delivery: Delivery, marker: Marker | None = None
    ) -> None:
        self._inner = inner
        self._delivery = delivery
        self._marker = marker if marker is not None else Marker()

    async def listening(self) -> None:
        await self._inner.listening()

    async def transcribing(self) -> None:
        await self._inner.transcribing()

    async def cleaning(self) -> None:
        await self._inner.cleaning()

    async def translating(self) -> None:
        await self._inner.translating()

    async def present(self, dictation: FinishedDictation) -> Delivered:
        """Put the text on the clipboard, and say that is where it is.

        *inner* is told :meth:`~tersio.present.Presenter.ended` rather than
        nothing, because it is the one that keeps the overlay honest and it has
        to hear that this dictation is over.  Every dictation told *listening*
        owes exactly one ending (:mod:`tersio.present`), and a rescued one is no
        exception — its text simply arrives by a road *inner* does not lay.
        Skipping it would leave the sign counting a dictation that finished
        minutes ago, and the next one would end without the sign coming down.
        """
        delivered = await to_clipboard(
            dictation.text, self._delivery, failure=RESCUED_ON_CLIPBOARD
        )
        await self._inner.ended()
        return delivered

    async def ended(self) -> None:
        await self._inner.ended()

    async def recorded(self, stamp: str | None) -> None:
        # Put on the clipboard and never in a box, so never put in front of the
        # user to judge (GitHub issue #102).
        self._marker.never_shown(stamp)
        await self._inner.recorded(stamp)


class _MakingWayPresenter:
    """Delivers a dictation as usual only once no box of the revision's is in
    the way.

    Whether one is, is asked as the text is ready (GitHub issue #660), not as
    the key is let go: the revision's box can change during the pipeline.  A
    dictation that may not goes the clipboard-only road *aside* lays: with
    pasting on it would land in the revision's box, with pasting off its box
    would replace a line being typed there (GitHub issue #672).
    """

    def __init__(
        self,
        inner: Presenter,
        aside: Presenter,
        may_paste: "Callable[[], Awaitable[bool]]",
    ) -> None:
        self._inner = inner
        self._aside = aside
        self._may_paste = may_paste
        self._chosen = inner

    async def listening(self) -> None:
        await self._inner.listening()

    async def transcribing(self) -> None:
        await self._inner.transcribing()

    async def cleaning(self) -> None:
        await self._inner.cleaning()

    async def translating(self) -> None:
        await self._inner.translating()

    async def present(self, dictation: FinishedDictation) -> Delivered:
        self._chosen = self._inner if await self._may_paste() else self._aside
        return await self._chosen.present(dictation)

    async def ended(self) -> None:
        await self._inner.ended()

    async def recorded(self, stamp: str | None) -> None:
        await self._chosen.recorded(stamp)


class _DeliveryNotingPresenter:
    """The presenter, plus a note saying the user now has the text.

    GitHub issue #89.  A dictation stays on ``_in_flight`` until
    :meth:`Dictation._stop`'s ``finally``, which is after the whole of
    :func:`tersio.pipeline.process` — but the user has the text long before
    that.  ``show()`` returns as soon as the box is up or the paste has landed,
    and the pipeline then says one thing on a notification card (up to two
    seconds if nothing answers), writes the log line in a thread, and writes the
    WAV and sweeps the directory in another.  A Quit landing anywhere in that
    tail used to make the teardown call a **delivered** dictation lost — on a
    card that does not expire, beside the box still holding the text, while the
    log said in the same breath where that dictation's audio was.

    So the record learns the one fact that ends the argument: the text reached
    the user.  It is learned here rather than from the pipeline's answer because
    the pipeline hands back an outcome name and nothing else, and #89 must not
    be paid for by teaching :mod:`tersio.pipeline` about the daemon's
    bookkeeping.  The presenter is the seam that already exists.

    **The stamp goes on only when the delivery**
    :attr:`~tersio.present.Delivered.reached` **the user.**  That flag is
    exactly this question — "did the text end up anywhere the user can get at
    it" — kept apart from which road it took for the reason
    :class:`tersio.present.Delivered` states: a clipboard that refused the text
    is not a delivery, however deliberately it was chosen.

    **One road stays unstamped, and that is deliberate**: a presenter that
    *raises* is caught by :func:`tersio.pipeline.process`, which then puts the
    text on the clipboard itself.  Nothing comes back here to say whether that
    worked, so this wrapper says nothing, and such a dictation is still reported
    as lost.  Claiming a delivery this class did not see would be the guess
    ``CLAUDE.md`` § Traps forbids, and the wrong direction to guess in: an
    over-cautious loss line costs a sentence of log, and a missing one costs the
    user's trust in every line beside it.

    **It answers the whole presenter surface**, for the reason
    :class:`_PrefixedNotifier` does: every caller catches what a presenter
    throws, so a method left out here is one swallowed ``AttributeError`` and a
    sign that silently never comes down.  ``tests/test_present.py`` is where the
    next omission is made to fail.

    Parameters
    ----------
    inner:
        The presenter this dictation would have had — the daemon's own, or the
        clipboard-only wrapper a stranded dictation gets.  Everything is handed
        through untouched; nothing about what the user sees changes here.
    record:
        This dictation's :class:`_InFlight`, the one the teardown reads.
    """

    def __init__(
        self, inner: Presenter, record: _InFlight, marker: Marker | None = None
    ) -> None:
        self._inner = inner
        self._record = record
        self._marker = marker if marker is not None else Marker()
        #: Whether the text reached the user by a road that left no box to
        #: judge.  Starts true and is settled by :meth:`present`: a presenter
        #: that raised never showed anything, and the pipeline's own clipboard
        #: fallback is not a box either (GitHub issue #155).
        self._without_a_box = True

    async def listening(self) -> None:
        await self._inner.listening()

    async def transcribing(self) -> None:
        await self._inner.transcribing()

    async def cleaning(self) -> None:
        await self._inner.cleaning()

    async def translating(self) -> None:
        await self._inner.translating()

    async def present(self, dictation: FinishedDictation) -> Delivered:
        """Hand the text over, and note the moment it arrived."""
        self._without_a_box = True
        delivered = await self._inner.present(dictation)
        self._without_a_box = not delivered.boxed
        if delivered.reached:
            self._record.delivered = time.monotonic()
        return delivered

    async def ended(self) -> None:
        await self._inner.ended()

    async def recorded(self, stamp: str | None) -> None:
        # **The one place a dictation is ruled never shown** (GitHub issue
        # #155): here the delivery is known, whatever road it took — pasted,
        # stranded, a box that could not be drawn, a presenter that raised and
        # the pipeline's own clipboard.  Not a rule each presenter repeats.
        if self._without_a_box:
            self._marker.never_shown(stamp)
        await self._inner.recorded(stamp)


class _PrefixedNotifier:
    """Says which dictation a line is about, in front of the line itself.

    A dictation stranded by a lost release says what became of its text seconds
    after the press that ended it — by which time the user may well have pressed
    again and be speaking a new one.  Unlabelled, that sentence arrives about
    the wrong dictation.  See :data:`RESCUED_PREFIX`, which is the only prefix
    there is.

    It wraps the notifier rather than changing what the pipeline says, because
    the pipeline owns that vocabulary and there is no rescue in it — that is
    the same reason a rescued dictation gets no outcome name of its own.

    **It answers every method** :class:`~tersio.notify.Notifier` **has, and it
    has to.**  Both callers of a notifier catch whatever it throws, so a method
    left out here is not an error anyone sees — it is one swallowed
    ``AttributeError`` and a message that silently never appears (GitHub issue
    #71, which found ``stay`` missing).  The prefix goes on whatever carries a
    message; a method with none is handed straight through.
    ``tests/test_notify.py`` is where the next omission is made to fail.
    """

    def __init__(self, inner: Notifier, prefix: str) -> None:
        self._inner = inner
        self._prefix = prefix

    async def start(self) -> None:
        """Start the notifier underneath.  Nothing here to label."""
        await self._inner.start()

    async def say(self, message: str) -> None:
        await self._inner.say(f"{self._prefix}{message}")

    async def stay(self, message: str) -> int | None:
        """Label a card that never expires — the one that most needs it.

        Such a card is still on screen while the next dictation is spoken,
        which is exactly the confusion :data:`RESCUED_PREFIX` exists to
        prevent.
        """
        return await self._inner.stay(f"{self._prefix}{message}")


@dataclass(eq=False)
class _InFlight:
    """One dictation handed to the pipeline that has not come back.

    Everything the teardown needs to name a dictation the shutdown is taking
    with it, and nothing else (GitHub issue #69).  The recording is already over
    by the time one of these exists — :meth:`Dictation._stop` makes it the
    moment the recorder hands the samples back — so this is about audio that was
    captured and is not yet safe anywhere.

    **It begins at the microphone, not at the pipeline door** (GitHub issue
    #78).  It used to be made inside :meth:`Dictation._run_pipeline`, and
    :meth:`Dictation._stop` awaits things between the two — on the stranded path
    a notification card, which can take two seconds.  A shutdown landing in
    there found an empty list and said nothing, which is the exact silence #69
    exists to end.  A recording that has not been handed over yet is a different
    fact and is announced separately (GitHub issue #77).

    ``eq=False`` because each of these *is* one dictation rather than a
    description of one.  A dataclass compares by value by default, and
    :meth:`Dictation._stop` takes its record off the list with ``list.remove``,
    which removes the first thing that compares equal — so two dictations that
    happened to match would have one of them removed twice and the other left
    behind to be announced at a shutdown it survived.
    """

    #: ``"cleaned"``, ``"raw"`` or ``"translated"``: which hotkey the user pressed.
    mode: str
    #: How many samples the recorder handed over, or ``None`` when it handed
    #: over nothing.  ``None`` is reported as an unknown length rather than as
    #: zero seconds: those are different facts and only one of them is measured.
    samples: int | None
    #: :func:`time.monotonic` when the recorder handed the samples over, which
    #: is the moment this dictation became something a shutdown could lose.
    #: Before it, the speech is still inside the
    #: :class:`~tersio.audio.Recorder` and is GitHub issue #77's case.
    captured: float
    #: :func:`time.monotonic` when the dictation reached the pipeline door, or
    #: ``None`` while it has not got there.  It includes any wait for the
    #: pipeline lock.  It is how far into the pipeline the dictation had got,
    #: and it is the difference between an interrupt that arrived a moment too
    #: early and one that landed mid-transcription — and ``None`` says the
    #: interrupt arrived before even that (GitHub issue #78).
    entered: float | None = None
    #: The timestamp of this dictation's log line, filled in by
    #: :meth:`Dictation._log_dictation` at the moment the pipeline writes it.
    #: That write is the call immediately before the audio is written
    #: (:func:`tersio.pipeline.process`), so ``None`` means the WAV cannot exist
    #: — and a value means the file's *name* is known, so whether it was written
    #: can be looked up instead of guessed.
    stamp: str | None = None
    #: :func:`time.monotonic` when the user got the text, or ``None`` while they
    #: have not (GitHub issue #89).  Stamped by
    #: :class:`_DeliveryNotingPresenter` the moment
    #: :meth:`~tersio.present.Presenter.present` hands back a delivery that
    #: :attr:`~tersio.present.Delivered.reached` the user — a box on screen, a
    #: paste that landed, a clipboard that took the text.  A dictation carries
    #: on for a while after that: a notification round trip of up to two
    #: seconds, then the log line and the WAV, both in threads.  A shutdown
    #: landing in that tail is losing paperwork rather than speech, and
    #: :meth:`Dictation.report_lost_dictations` says so instead of calling a
    #: dictation the user is looking at lost.
    delivered: float | None = None


def _tell(listeners: "list[Callable[[str], None]]", stamp: str, who: str) -> None:
    """Call each of *listeners* with *stamp*.  One that raises is logged, naming
    *who*, and the next is still called: a window's trouble never costs a line
    or a judgment."""
    for listener in list(listeners):
        try:
            listener(stamp)
        except Exception as exc:  # noqa: BLE001 — said in the log, never passed on
            logger.error(
                "%s could not be told of a dictation: %s", who, exception_text(exc)
            )


class _TellingMarker(Marker):
    """The one :class:`~tersio.verdict.Marker`, which also tells :attr:`judged_listeners`
    of every judgment it writes (GitHub issue #493).

    The history lists the text a dictation ended with, and an edit made in the
    box is written as a judgment after the dictation's line, so a history that
    is open has to hear of it.  Every judgment the marker writes goes through
    :meth:`~tersio.verdict.Marker._put`, the one call to the log, so that is
    where it tells; a judgment that was not written tells nobody.  It is told on
    the thread that wrote the line, so a listener must not block.
    """

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        #: Told the stamp of the dictation each judgment was written for.
        self.judged_listeners: "list[Callable[[str], None]]" = []

    def _put(self, dictation: str, *args: object, **kwargs: object) -> bool:
        written = super()._put(dictation, *args, **kwargs)  # type: ignore[arg-type]
        if written:
            _tell(self.judged_listeners, dictation, "a listener to the judgments")
        return written


@dataclass(eq=False)
class _RevisionStart:
    """One press of the revision key whose checks are still running."""

    #: A stop arrived before there was anything to stop (GitHub issue #651).
    stopped: bool = False
    #: The gesture machine's count of starts when this press was reported, which
    #: the undo of a short hold names (GitHub issue #735).
    generation: "int | None" = None
    #: How long the key was held when it was let go while the checks still ran,
    #: if it was and the hold is one the silence check may read as a tap: judged
    #: once the recording opens (GitHub issue #735).  ``None`` for no such release.
    released_after_s: "float | None" = None


@dataclass(eq=False)
class _WindowReading:
    """The window reading a dictation began, still running (GitHub issue #727).

    Held as the dictation's target window and awaited where its text is
    finished, before any box is drawn: one that is slow to answer is *unknown*
    after :data:`tersio.revision.WINDOW_READING_WAIT_S`, and never delays the
    text further.
    """

    task: "asyncio.Future[Window | None]"

    async def result(self) -> "Window | None":
        try:
            return await asyncio.wait_for(
                asyncio.shield(self.task), revision.WINDOW_READING_WAIT_S
            )
        except asyncio.TimeoutError:
            self.task.cancel()
            logger.warning(
                "the window was not read within %.1f s of the press — it is "
                "unknown, and the dictation goes on",
                revision.WINDOW_READING_WAIT_S,
            )
            return None


class Dictation:
    """Turns hotkey gestures into dictations, one at a time.

    Holds the microphone and the fact of whether a recording is running.  Every
    piece it needs is passed in already built and already working, so this
    class is only the sequencing — which is the part that has to be read
    carefully.
    """

    def __init__(
        self,
        *,
        cfg: Config,
        recorder: Recorder,
        transcriber: RoutedTranscriber,
        cleanup: "CleanupSource",
        presenter: Presenter,
        delivery: Delivery,
        notifier: Notifier,
        focus: Focus | None,
        marker: "Marker | None" = None,
        pause: Pause | None = None,
        cleanup_state: CleanupState | None = None,
        watch: "LostReleaseWatch | None" = None,
        cap: "CapSignal | None" = None,
        recording: "RecordingState | None" = None,
        sounds: "Sounds | None" = None,
        playback: "Playback | None" = None,
        revisions: "Revisions | None" = None,
    ) -> None:
        self._cfg = cfg
        # The revision's flow (GitHub issue #629), handed the revision key's
        # instruction when its recording ends.  ``None`` is a Tersio whose
        # revision key answers nothing but a line in the log.
        self._revisions = revisions
        # The abandons a dismissed revision box started, held until they
        # finish: asyncio keeps only a weak reference to a running task.
        self._abandon_tasks: set[asyncio.Task] = set()
        #: The revision key's newest start while its checks run, else ``None``.
        self._revision_start: "_RevisionStart | None" = None
        self._recorder = recorder
        # The start and stop tones (GitHub issue #31).  Built without one, a
        # Dictation dictates in silence, the way it pauses nothing without a
        # ``Pause``; ``run`` builds one from ``cfg.sounds``.
        self._sounds = sounds if sounds is not None else Sounds(enabled=False)
        # The history's player (#514), stopped at a dictation key's press so
        # the microphone never hears a recording.  Built without one, there is
        # nothing to stop.
        self._playback = playback
        self._transcriber = transcriber
        # Asked per dictation rather than held as one answer, because since
        # GitHub issue #95 the key lives in the desktop secret store and can
        # appear while Tersio is running. Holding a Cleaner here would put the
        # morning restart back inside the process: the first cleaned dictation
        # of the day would decide there is no key and every one after it would
        # agree without asking. ``CleanupSource.current`` never raises.
        self._cleanup = cleanup
        self._presenter = presenter
        self._delivery = delivery
        self._notifier = notifier
        self._focus = focus
        #: Public so the mark key's handler and the tests reach the same object.
        self.marker = marker if marker is not None else Marker()
        #: Told the stamp of every dictation whose line is written, in the order
        #: they were added, once the pipeline has ended and the recording is
        #: kept (:meth:`_tell_logged_listeners`): the history's window, so a list
        #: on screen shows a new dictation without being reopened (GitHub issue
        #: #475).  Called on the event loop's thread; a listener must not block.
        self.logged_listeners: "list[Callable[[str], None]]" = []
        # Whether the tray has switched Tersio off. Shared with
        # :class:`tersio.tray.Tray` rather than copied from it, so there is one
        # home for the fact (``tersio/tray.py``, "Where the fact lives"). A
        # Dictation built without one is a Dictation nothing can pause, which is
        # what a run whose tray could not be built gets.
        self._pause = pause if pause is not None else Pause()
        #: Whether cleaned dictation can work.  Public so that the tray and the
        #: dictations reach the same object, the way :attr:`marker` is.
        #:
        #: This is the writing end: every cleaned dictation asks the source for
        #: a key and puts the answer here, and :class:`tersio.tray.Tray` reads
        #: it (GitHub issue #43).  It runs the opposite way round to
        #: :attr:`_pause`, which the tray writes and dictations read — and for
        #: the same reason, which is that one fact with two homes drifts into an
        #: icon that contradicts the hotkeys.  A Dictation built without one
        #: still dictates and simply tells nothing what it found.
        self.cleanup_state = (
            cleanup_state if cleanup_state is not None else CleanupState()
        )
        #: Whether a recording runs.  Public so that the tray and this object
        #: reach the same one, the way :attr:`marker` is (GitHub issue #279):
        #: this is the only writer, and the tray's *Finish the dictation* reads
        #: it.  A Dictation built without one still dictates and tells nobody.
        self.recording = recording if recording is not None else RecordingState()
        # What ends a dictation whose key release the desktop lost, with nobody
        # pressing anything (GitHub issue #55).  ``None`` is a Dictation that
        # can still be ended by the user's own press and by nothing else, which is
        # every Dictation before that ticket.
        self._watch = watch
        self._listener: Hotkeys | None = None
        # Which recording a cap told now would end, as one tuple — the event
        # loop, the key, and ``_recording_since`` — or None when nothing is
        # recording (GitHub issue #241).  One attribute rather than three
        # because :meth:`_reached_the_cap` reads it on the audio thread, and a
        # single attribute read is the one thing that thread can do without a
        # lock and still see the three belonging together.
        self._cap_target: "tuple[asyncio.AbstractEventLoop, str, float] | None" = None
        # The endings a cap started, held until they finish: asyncio keeps only
        # a weak reference to a running task.
        self._cap_tasks: set[asyncio.Task] = set()
        if cap is not None:
            cap.listen(self._reached_the_cap)

        # Which shortcut owns the recording that is running, or None.
        self._recording_for: str | None = None
        # :func:`time.monotonic` when that recording's microphone was open and
        # delivering, or None when nothing is being recorded.  It is what the
        # teardown turns into "how long has this been running" for a recording
        # the shutdown is about to clear (GitHub issue #77).  A clock reading
        # rather than a count of samples, because the samples can only be
        # counted by asking the recorder, and asking it on the way out is a
        # shutdown that can be made to wait.
        self._recording_since: float | None = None
        # The gesture machine's own count of starts (``Gesture.generation``) as
        # it stood when the START that began the running recording was
        # reported, or None when nothing is recording or the START carried none.
        # What a stranded ending's reset hands back to say *which* start it
        # ends (GitHub issues #206, #209).
        self._recording_generation: int | None = None
        # What was known when the recording started, kept until it is used.
        self._target_window = None
        self._profile = None
        # Guards every change to the three fields above.  Being on one event
        # loop is NOT enough, and the Phase 5 review is why this exists: each
        # gesture arrives as its own task, and starting a dictation awaits a
        # microphone open — and, when the focus guard is on, a focus reading
        # before it.  The two together measured about 213 ms on the first
        # dictation of a run; since GitHub issue #85 the reading is only taken
        # when `paste_into_focused_window` is on, so the ordinary run pays the
        # microphone alone and nobody has re-measured that on its own.  A
        # second press inside the window, however wide it is, ran a whole
        # gesture against state the first press had not written yet.
        # The lock is FIFO, so gestures are handled in the order they arrived.
        self._state_lock = asyncio.Lock()
        # Dictations finish in the order they were spoken.  A separate lock,
        # and never held with the one above: the pipeline takes seconds, and
        # the microphone has to be free for the next dictation long before it
        # finishes.
        self._pipeline_lock = asyncio.Lock()
        # Every dictation that has been handed to the pipeline and not come
        # back, in the order they were spoken.  A list rather than one slot
        # because the lock above serialises them: a dictation spoken while the
        # previous one is still transcribing waits its turn, and a shutdown
        # loses it just as completely (GitHub issue #69).  Written and read only
        # on the event loop, so no lock of its own.
        self._in_flight: list[_InFlight] = []
        # There was a set of detached rescue tasks here until 2026-08-25.  It
        # existed because a dictation stranded by a lost release used to be
        # finished *while the next one was starting*, so nobody could await it.
        # Since GitHub issue #56 the press that clears a stranded dictation
        # starts nothing, so that ending is now an ordinary awaited one
        # (:meth:`_stop`) and there is no task for anything to hold onto.

    def _log_dictation(self, record: _InFlight, **fields: object) -> str | None:
        """Write one dictation's log line, and note it as the markable one.

        Handed to :func:`tersio.pipeline.process` through the seam it already
        has for the log writer, so the pipeline stays unaware that anything is
        watching — which dictation was last is the daemon's business, not the
        pipeline's.

        **Runs on the pipeline's worker thread**, because the pipeline writes
        the log through ``asyncio.to_thread`` so a slow disk cannot stall the
        event loop.  Safe: the two assignments inside
        :meth:`~tersio.verdict.Marker.remember` are atomic, and the daemon's
        pipeline lock means two dictations never reach this at once.

        A failed write returns ``None``, and that ``None`` is passed on
        deliberately — see :meth:`~tersio.verdict.Marker.remember`.

        *record* is this dictation's own :class:`_InFlight`, bound in
        :meth:`_run_pipeline` before the pipeline is handed this method.  It is
        bound rather than looked up because the pipeline does not say which
        dictation is calling, and "the oldest one still in flight" is a guess
        that would be wrong the first time anything about the lock changed.  The
        stamp is stored on it so a shutdown can tell a dictation whose audio has
        a name from one whose audio can never have had one (GitHub issue #69).
        """
        stamp = emplog.write_entry(**fields)  # type: ignore[arg-type]
        self.marker.remember(stamp)
        record.stamp = stamp
        return stamp

    def _tell_logged_listeners(self, stamp: "str | None") -> None:
        """Tell :attr:`logged_listeners` of a dictation or revision whose line
        is written.

        The revision's flow calls it once its line and recording are written.
        For a dictation it is called by :meth:`_run_pipeline` when the pipeline has ended, **not** from
        :meth:`_log_dictation`: the pipeline keeps the recording after it writes
        the line, and a listener told at the line reads a recordings folder that
        does not hold it yet, so the history would say the recording is gone
        (GitHub issue #491).  A dictation whose line was not written has no stamp
        and tells nobody.  One listener's trouble is logged and does not keep the
        next from being told.
        """
        if stamp is None:
            return
        _tell(self.logged_listeners, stamp, "a listener to the log")

    def attach(self, listener: Hotkeys) -> None:
        """Tell this object which listener to reset a refused gesture on."""
        self._listener = listener

    @property
    def paused(self) -> bool:
        """Whether the tray has switched Tersio off (GitHub issue #39)."""
        return self._pause.paused

    async def on_gesture(self, shortcut_id: str, action: str) -> None:
        """React to one gesture from one of the five hotkeys.

        A ``START`` also carries the gesture machine's count of starts, in
        :data:`~tersio.shortcuts.START_GENERATION`, set by the listener in the
        step that reported it.

        **A paused Tersio begins nothing** — no microphone, no pipeline, no
        line in ``empirics.jsonl``, and nothing on screen.  The icon in the
        panel is already saying why, and a card per press would turn a
        deliberate pause into a program complaining about being paused.

        Only the *beginnings* are refused.  A dictation already being spoken
        when the pause arrived is ended and finished exactly as it would have
        been: pausing mid-sentence is an ordinary thing to do, and nothing
        recorded is ever thrown away.  So the two actions turned away here are
        the mark key's press and a dictation key's start, and every ending
        falls through to :meth:`_stop` untouched.  **A dictation key's start
        that would finish the other key's running recording is no beginning**
        (GitHub issue #279) and is not turned away either.
        """
        # Finishing is never a beginning (GitHub issue #279): a dictation key
        # pressed while the *other* key's recording runs ends that recording,
        # and a pause never stops a recording already running, so that press is
        # let through to :meth:`_start`, which checks the pause again under its
        # lock in case the recording ended in between.
        finishes_a_recording = (
            action == Gesture.START
            and self._recording_for is not None
            and self._recording_for != shortcut_id
        )
        if (
            action in (PRESS, Gesture.START)
            and self._revisions is not None
            and self._revisions.revising()
        ):
            # While *Revising* shows every key does nothing, thumbs-down
            # included (GitHub issue #635).
            if action == Gesture.START:
                self._reset(shortcut_id)
            logger.debug("a revision is being sent — %s on %s does nothing",
                         action, shortcut_id)
            return
        if (
            self._pause.paused
            and action in (PRESS, Gesture.START)
            and not finishes_a_recording
        ):
            if action == Gesture.START:
                # The same reason a refused start is reset: the gesture machine
                # reported START, so it believes it owns a dictation. Left
                # believing it, the next press after a resume reads as the
                # second tap that ends one, and the key then works every other
                # press.
                self._reset(shortcut_id)
            # Debug rather than info: this happens on every press of a pause
            # somebody meant, and an INFO line per press is a log that says
            # nothing on the day something is actually wrong.
            logger.debug("Tersio is paused — %s on %s begins nothing",
                         action, shortcut_id)
            return
        if action == PRESS:
            # The mark key: it takes no lock and touches no microphone, so it
            # works while a dictation is being spoken or transcribed.  That is
            # the point — the dictation being marked is the previous one.
            await self._mark_wrong()
        elif action == Gesture.START:
            if shortcut_id == SHORTCUT_ID_REVISE and self._recording_for is None:
                # A beginning, not an ending: the revision key with nothing
                # recording (GitHub issue #629).  Pressed while a dictation
                # records, it goes to :meth:`_start` and finishes that one.
                await self._begin_revision(START_GENERATION.get())
            else:
                await self._start(shortcut_id, START_GENERATION.get())
        else:
            # Only a hold is ever looked at (GitHub issue #694); a tap's second
            # press, a lost release and every other ending go straight on.
            if (
                action == Gesture.STOP_HOLD
                and shortcut_id == SHORTCUT_ID_REVISE
                and self._remember_release_before_the_recording()
            ):
                return
            since = self._recording_since
            tap = (
                await self._hold_was_a_tap(shortcut_id)
                if action == Gesture.STOP_HOLD
                else None
            )
            if tap:
                return
            # ``False`` is a hold taken back and then confirmed: the gesture was
            # put back to a tap's state before the check, so ending the recording
            # resets it again, with this start's own generation.  **Only the
            # recording that was looked at is ended** (GitHub issue #732): while
            # the check ran the key may have been pressed twice, the second
            # press beginning a new recording that this late stop must not end.
            await self._stop(
                shortcut_id,
                action,
                reset_gesture=tap is False,
                only_recording_since=since if tap is False else None,
            )

    def _remember_release_before_the_recording(self) -> bool:
        """Keep a short hold of the revision key let go before its recording exists.

        GitHub issue #735.  While the revision key's checks run there is no
        recording to look at, so :meth:`_hold_was_a_tap` has nothing to read; the
        release used to mark the revision start stopped, and the revision never
        began.  A hold under :data:`~tersio.shortcuts.SILENT_HOLD_LIMIT_S` is
        instead remembered on the start and judged by
        :meth:`_judge_the_remembered_release` once the recording opens.  The
        gesture machine is put back where a tap leaves it now, so a press that
        comes before then is the tap's second press, as after any tap (#651).

        Returns whether the release was remembered; ``False`` leaves it to end as
        it always did (a long hold, no start waiting, or a press already reported
        since).
        """
        start = self._revision_start
        hold_s = HOLD_SECONDS.get()
        if (
            start is None
            or start.stopped
            or start.generation is None
            or hold_s is None
            or hold_s >= SILENT_HOLD_LIMIT_S
            or self._recording_for is not None
        ):
            return False
        if self._reset(SHORTCUT_ID_REVISE, HoldWasATap(start.generation)) is False:
            return False
        start.released_after_s = hold_s
        return True

    async def _judge_the_remembered_release(self, start: "_RevisionStart") -> None:
        """Judge, with the recording open, a release :meth:`_remember_release_before_the_recording` kept.

        The same judgment a hold gets once its recording runs: a silent one is a
        tap and the box goes on listening; speech in the audio so far, no audio
        yet or a check that failed ends the recording as a hold.
        """
        hold_s = start.released_after_s
        since = self._recording_since
        tap = await self._hold_was_a_tap(SHORTCUT_ID_REVISE, hold_s)
        if tap:
            return
        await self._stop(
            SHORTCUT_ID_REVISE,
            Gesture.STOP_HOLD,
            reset_gesture=tap is False,
            only_recording_since=since if tap is False else None,
        )

    async def _hold_was_a_tap(
        self, shortcut_id: str, hold_s: "float | None" = None
    ) -> "bool | None":
        """Decide whether a hold that has just ended was really a tap (GitHub issue #694).

        Nicklas, 2026-12-14, Option A.  A key let go after the tap window and
        before :data:`~tersio.shortcuts.SILENT_HOLD_LIMIT_S` whose audio so far
        has no speech in it was meant as a tap: letting go of Super before E
        takes that long.  Read as a hold it ends the recording, Whisper's silence
        filter removes all of it, and the user is told *No instruction heard* (or
        ``empty``) for a press that was not an instruction.

        **The check runs before anything the user can see or hear changes**: the
        field is still open to typing, the revision start is not marked stopped,
        the recorder is not stopped, the sign and the box are not told, no stop
        sound plays.  All of that is :meth:`_stop`'s, and a tap never reaches it.

        Returns ``True`` for a tap: the gesture machine has been put back where a
        tap leaves it, the recording runs on, and nothing more is done.  ``False``
        for a hold that was looked at and ends as a hold — speech in the audio,
        no audio yet, or a check that failed (said loudly, below) — which the
        caller ends with a reset of the gesture, because it was undone first.
        ``None`` for a hold that is not a candidate (no recording of this key,
        no generation to name, or held the limit's own length or more) and for
        one whose undo the gesture machine refused because a later press had
        been reported (GitHub issue #733), which end exactly as they always did.

        **The undo comes first, before any await**, so that a press of the key
        arriving while the check runs is read as a tap's second press (the stop
        it means) and never as a new start behind a recording that is still
        running; the gesture machine has already said ``STOP_HOLD`` and would
        otherwise be idle for exactly that long.
        """
        if hold_s is None:
            hold_s = HOLD_SECONDS.get()
        generation = self._recording_generation
        if (
            hold_s is None
            or hold_s >= SILENT_HOLD_LIMIT_S
            or self._recording_for != shortcut_id
            or generation is None
        ):
            return None
        if self._reset(shortcut_id, HoldWasATap(generation)) is False:
            # A press was reported after the release, before this handler ran
            # (GitHub issue #733): the machine did not take the hold back, and
            # that press is a start waiting behind this stop.  The hold ends as
            # it always did, and the start then begins the next recording.
            return None

        def look() -> "bool | None":
            audio = self._recorder.audio_so_far()
            if audio is None or len(audio) == 0:
                return None
            return bool(audio_has_speech(audio))

        try:
            speech = await asyncio.to_thread(look)
        except Exception as exc:
            logger.error(
                "%s was let go after %.2f s and the silence check failed (%s) — "
                "ending the press as an ordinary hold",
                shortcut_id, hold_s, exception_text(exc), exc_info=exc,
            )
            return False
        if speech is None:
            logger.debug(
                "%s was let go after %.2f s with no audio recorded yet — "
                "ending the press as an ordinary hold", shortcut_id, hold_s,
            )
            return False
        if speech:
            return False
        logger.debug(
            "%s was let go after %.2f s with no speech in it — read as a tap, "
            "the recording goes on", shortcut_id, hold_s,
        )
        return True

    async def _mark_wrong(self) -> None:
        """Thumbs-down, and say what happened.

        **What it judges is the box when there is one** (GitHub issue #42), and
        the last logged dictation only when there is not.  Which of the two is
        :class:`~tersio.verdict.Marker`'s decision, not this class's: the box
        tells the same object what is on screen.

        Off the event loop, like every other write to that file: the loop is
        what serves D-Bus, so a synchronous write on a stalled filesystem would
        stop both dictation hotkeys answering for as long as it took.  Found by
        review 2026-08-23 — :meth:`_log_dictation` already stated the rule and
        this was the one write that did not follow it.
        """
        result = await asyncio.to_thread(self.marker.mark)
        await self._notifier.say(result.message)

    async def _start(
        self, shortcut_id: str, generation: "int | None" = None
    ) -> None:
        """Begin recording; or, when the other key's recording runs, finish it.

        While a revision's instruction is typed a dictation key does neither,
        and nothing is said: its box would replace the revision's and the typed
        line be lost (GitHub issue #646).
        """
        finishes = False
        async with self._state_lock:
            if (
                shortcut_id != SHORTCUT_ID_REVISE
                and self._revisions is not None
                and self._revisions.being_typed()
            ):
                logger.info(
                    "%s begins nothing while a revision's instruction is typed",
                    shortcut_id,
                )
                self._reset(shortcut_id)
                return
            if self._recording_for is not None:
                if self._recording_for == shortcut_id:
                    # **This cannot happen, and it is logged rather than
                    # handled** (GitHub issue #66, 2026-08-25).  A key reporting
                    # a fresh start while it already owns the recording used to
                    # be how a lost release surfaced, and there was a whole
                    # rescue path here to meet it.  Since #56 a lost release
                    # reports :data:`Gesture.STOP_STRANDED` instead, and
                    # ``Gesture`` has no route left to a ``START`` from a key
                    # whose dictation is still running: the only thing that
                    # clears its ``_active`` without a stop reaching this class
                    # is ``Gesture.reset``.  Six :meth:`_reset` calls exist in
                    # this file.  Four are made for a key that never claimed a
                    # recording: the press that finishes the *other* key's
                    # recording (:meth:`_end_from_elsewhere`, GitHub issue
                    # #279), a microphone that would not open, a START
                    # turned away by a pause, and the pause re-check in
                    # :meth:`_start` that turns away a START the pause check
                    # in :meth:`on_gesture` had let through.  The fifth is the
                    # ending in :meth:`_stop`, made for a key whose dictation *did* begin
                    # but is being ended, under the state lock, with the
                    # start's own generation, so it never lands on a later
                    # start (GitHub issues #206, #209).  The sixth is
                    # :meth:`_forget_cap_swallow`'s, made when a cap-ended
                    # dictation's box leaves: it ends a pending swallow and
                    # nothing else (GitHub issue #263).
                    #
                    # **This branch deliberately calls none** (GitHub issue #70,
                    # 2026-08-26).  It shared the refusal's reset until then,
                    # which was itself a ``Gesture.reset`` on a key this daemon
                    # *was* recording for — so the paragraph above disproved
                    # itself four lines further down, and if the branch had ever
                    # been reached the reset would have cleared that key's
                    # ``_active``, made its next press another ``START``, and
                    # brought it back here for the rest of the run.
                    #
                    # If the log line below ever appears, the invariant has
                    # broken.  The dictation already running and the gesture
                    # that owns it are both left exactly as they are, so an
                    # ordinary stop from that key still has a route; the repair
                    # is to give the two sides one ending again, not to grow a
                    # second rescue here.
                    logger.error(
                        "%s reported a fresh start while it already owns the "
                        "recording — Gesture has no route to that, so something "
                        "upstream has lost track of this key. The start is "
                        "refused and the dictation already running is left as "
                        "it is; restarting Tersio is the way back.",
                        shortcut_id,
                    )
                    # The same sentence the log line tells, in the user's terms.
                    # Not an instruction to finish the dictation: the user has no
                    # reliable way to, the program has just said it has lost
                    # track of the key that owns it.
                    await self._notifier.say(
                        "Tersio has lost track of that hotkey — restart Tersio"
                    )
                    return

                # **The other dictation key finishes the recording** (GitHub
                # issue #279, decided by Nicklas on 2026-10-23).  This used to
                # be turned away with a card, which left a recording whose
                # own key had gone silent running to the ten-minute cap.
                # The state lock is let go before the ending, because
                # :meth:`_stop` takes it; what is read here is read again
                # there, by the recording's start time.
                finishes = True
            elif self._pause.paused:
                # The pause check in :meth:`on_gesture` let this press through
                # because a recording was running, and it has ended since.
                # What is left is a beginning, which a pause refuses.
                logger.debug("Tersio is paused — %s begins nothing", shortcut_id)
                self._reset(shortcut_id)
                return
            else:
                await self._begin_locked(shortcut_id, generation)
                return

        if finishes:
            await self._end_from_elsewhere(
                f"{shortcut_id} (the "
                f"{'revision' if shortcut_id == SHORTCUT_ID_REVISE else MODE_BY_SHORTCUT.get(shortcut_id, '?')}"
                " key)",
                pressed=(shortcut_id, generation),
            )

    def _dictation_underway(self) -> bool:
        """Whether a recorded dictation's text has yet to reach the user.

        Not simply whether one is in flight: a dictation stays on that list
        while its line and recording are written, after its box is up, and
        nothing more of it will come to the screen then (GitHub issue #642).
        """
        return any(record.delivered is None for record in self._in_flight)

    async def _begin_revision(self, generation: "int | None") -> None:
        """The revision key, pressed with nothing recording (GitHub issue #629).

        The checks at the press run **before** the state lock (the key's lookup
        can take seconds, and the other keys must keep answering), and are the
        flow's (:meth:`tersio.revision.Revisions.press`).  Under the lock the
        box comes up at once and the instruction's recording begins as a
        dictation's does — readiness gate, start sound — **except that the
        sign is never told** (spec #624 § The box: a revision never raises the
        sign).  A recording that began while the checks ran wins: the revision
        is dropped before anything is shown.

        **A dictation still being transcribed or cleaned refuses the press**
        (GitHub issue #642): its box would replace the revision's and the
        instruction be thrown away.  Asked first, so nothing is read for a
        press that cannot begin, and again under the lock, because a whole
        recording fits inside the checks.
        """
        if self._revisions is None:
            logger.error(
                "the revision key was pressed, but this Tersio was started "
                "without the revision's flow — nothing happens"
            )
            self._reset(SHORTCUT_ID_REVISE)
            return
        if self._dictation_underway():
            self._reset(SHORTCUT_ID_REVISE)
            await self._revisions.refuse_for_a_dictation()
            return
        start = self._revision_start = _RevisionStart(generation=generation)
        try:
            # With a message in the box the key listens again for the same
            # picked-up text, and the desktop is not read (GitHub issue #635).
            session = self._revisions.told_session()
            if session is None:
                session = await self._revisions.press()
            if session is None:
                self._reset(SHORTCUT_ID_REVISE)
                return
            await self._open_revision(session, start, generation)
        finally:
            if self._revision_start is start:
                self._revision_start = None

    async def _open_revision(
        self,
        session: "revision.Session",
        start: _RevisionStart,
        generation: "int | None",
    ) -> None:
        """Bring the checked revision's box up and begin its recording.

        Unless the key was let go, or tapped again, while the checks ran: then
        nothing begins (GitHub issue #651).  The key's gesture already counts
        itself stopped, so it is not reset, which could wipe a newer start.
        """
        loop = asyncio.get_running_loop()
        async with self._state_lock:
            if start.stopped:
                logger.info(
                    "the revision key was let go while its checks ran — "
                    "the revision does not begin"
                )
                return
            # From here a stop finds the recording, waiting for this lock.  The
            # start stays named until the recording is open: a short hold let go
            # meanwhile is remembered on it (GitHub issue #735).
            if self._dictation_underway():
                self._reset(SHORTCUT_ID_REVISE)
                await self._revisions.refuse_for_a_dictation()
                return
            if (
                self._recording_for is not None
                or self._pause.paused
                # Enter sent a typed line while the checks ran.
                or self._revisions.revising()
            ):
                logger.info(
                    "a recording began, or a pause, while the revision key's "
                    "checks ran — the revision does not begin"
                )
                self._reset(SHORTCUT_ID_REVISE)
                return
            session.keys_in_use = self._a_key_or_recording
            session.keys_in_use_typed = self._a_key_or_recording_for_a_typed_line
            if not await self._revisions.open(
                session,
                functools.partial(self._abandon_instruction_soon, loop),
                key_held=self._revision_key_held,
                losing_modifiers=self._revision_key_losing_modifiers,
                hand_over=loop.call_soon_threadsafe,
            ):
                self._reset(SHORTCUT_ID_REVISE)
                return
            unopened = await self._begin_locked(
                SHORTCUT_ID_REVISE, generation, tell_the_sign=False
            )
            began = self._recording_for == SHORTCUT_ID_REVISE
        if not began:
            await self._revisions.not_heard(
                unopened or "The microphone would not open"
            )
        elif start.released_after_s is not None:
            await self._judge_the_remembered_release(start)

    def _a_key_or_recording(self) -> bool:
        """Whether a Tersio key is down, or a recording runs or is opening.

        Either way Ctrl+V would not paste what it was sent for, so the revised
        text stays in the box (GitHub issue #661).
        """
        return self._a_key_or_recording_leaving_out(frozenset())

    def _a_key_or_recording_for_a_typed_line(self) -> bool:
        """:meth:`_a_key_or_recording` without ``tersio-revise``'s own reading.

        For a revision whose instruction was typed (GitHub issue #708): the
        line was entered by hand, so the revision key reading as held is a
        release the desktop lost.  Any other key, and a recording running or
        opening, still count.
        """
        return self._a_key_or_recording_leaving_out(frozenset({SHORTCUT_ID_REVISE}))

    def _a_key_or_recording_leaving_out(self, left_out: frozenset[str]) -> bool:
        if self._recording_for is not None or self._state_lock.locked():
            return True
        return self._listener is not None and any(
            self._listener.held(shortcut.id)
            for shortcut in default_shortcuts()
            if shortcut.id not in left_out
        )

    def _revision_key_held(self) -> bool:
        """Whether ``tersio-revise`` is down: the field takes nothing while it is."""
        return self._listener is not None and self._listener.held(SHORTCUT_ID_REVISE)

    def _revision_key_losing_modifiers(self) -> frozenset[str]:
        """The modifiers whose release first loses ``tersio-revise``'s release."""
        if self._listener is None:
            return frozenset()
        return self._listener.release_loss_modifiers(SHORTCUT_ID_REVISE)

    def _abandon_instruction_soon(self, loop: asyncio.AbstractEventLoop) -> None:
        """The instruction's recording is not wanted.  Any thread.

        The revision's box left while its instruction was heard, or the user
        began typing it (GitHub issue #632).

        The recording is ended and thrown away on the event loop, by the
        ordinary ending (:meth:`_stop`), which hands the samples to the flow;
        the flow throws them away.  A box that left sends nothing; a typed
        line is sent later, at Enter.
        """

        def abandon() -> None:
            task = asyncio.ensure_future(
                self._stop(
                    SHORTCUT_ID_REVISE,
                    STOP_FROM_ELSEWHERE,
                    reset_gesture=True,
                    finished_by="the revision's box going down, or typing",
                    key_may_be_held=False,
                )
            )
            self._abandon_tasks.add(task)
            task.add_done_callback(self._abandon_tasks.discard)

        try:
            loop.call_soon_threadsafe(abandon)
        except RuntimeError as exc:
            # A closed loop: Tersio is shutting down and the recording with it.
            logger.warning(
                "the revision's recording is not wanted but could not be "
                "stopped: %s",
                exception_text(exc),
            )

    async def _begin_locked(
        self,
        shortcut_id: str,
        generation: "int | None" = None,
        *,
        tell_the_sign: bool = True,
    ) -> "str | None":
        """Open the microphone and claim it.  Caller holds the state lock.

        Answers the microphone's own line when it would not open, else ``None``.
        It is said on a card for a dictation; a revision's box is up already
        and says it there (GitHub issue #635).

        **The beginning is announced first and withdrawn on every road out**
        (#550): the History's *Play* is refused from here until the recording
        runs or the start failed, so a recording is never played into the
        microphone while it opens.  Raised before the player is stopped, not
        after, or a *Play* pressed after the stop would get through.  Lowered in
        ``finally``: a failed start, a defect and a cancellation all leave
        *Play* working, and a success has already raised ``running``, which
        keeps the refusal up on its own.
        """
        self.recording.set_beginning(True)
        try:
            mode = MODE_BY_SHORTCUT.get(shortcut_id, pipeline.MODE_RAW)

            # A revision's box would take the paste (GitHub issues #635, #667):
            # it is put away once the recording runs, never before (#671).
            in_flight = put_away = standing = None
            if tell_the_sign and self._revisions is not None:
                if self._cfg.paste_into_focused_window:
                    in_flight = self._revisions.instruction_in_flight()
                    put_away = self._revisions.box_to_put_away()
                else:
                    # Nothing is pasted, but a box that stands has the
                    # keyboard, and a reading taken then names the box
                    # (GitHub issues #723, #725).
                    standing = self._revisions.window_of_a_standing_box()

            # Read the focused window before opening the microphone: this is the
            # window the user is looking at as they press the key, and opening a
            # stream takes long enough for that to stop being true.
            if in_flight is not None:
                # Its box has the keyboard: the window is the one it took it from.
                self._target_window = in_flight.paste_window
            elif not tell_the_sign and not self._cfg.paste_into_focused_window:
                # A revision's instruction being heard, pasting off: the box
                # has the keyboard and the window was read at the revision
                # key's first press (GitHub issue #711).  Reading again would
                # only name the box, and nothing here uses it.
                self._target_window = None
            elif standing is not None:
                # Pasting off, and a box holds the keyboard: carry the window
                # that box carries, or unknown, never a reading of the box.
                self._target_window = standing.window
            elif put_away is None and self._focus is None:
                self._target_window = None
            elif put_away is None and not self._cfg.paste_into_focused_window:
                # Nothing is pasted, so nothing waits for the reading: it is
                # asked for now, at the press and before any box, and runs
                # beside the microphone opening.  It is awaited where the text
                # is finished, before the box is drawn, and a reading that is
                # slow to answer is unknown there (GitHub issue #727).
                self._target_window = _WindowReading(
                    asyncio.ensure_future(self._read_the_window())
                )
            elif put_away is None:
                # Pasting on: the guard's own order, read before the
                # microphone, is unchanged (GitHub issue #727 leaves it).
                self._target_window = await self._focus.current()
            else:
                # Read once the box is gone: until then it is the box that
                # has the focus.
                self._target_window = None
            # The profiles and the active one are read from config.json as each
            # dictation begins (ADR-0012), off the event loop like the rest of the
            # file work here.  A config with no file reads nothing
            # (``Config.reread_profiles`` returns at once).
            await asyncio.to_thread(self._cfg.reread_profiles)
            # Snapshot the profile now, so one changed mid-dictation cannot change
            # what cleans this one.
            self._profile = self._cfg.get_active_profile()

            # A recording the history is playing stops first (#514): before the
            # speaker is woken and before the microphone opens, so the microphone
            # never hears it.  Off the event loop (a stream's stop is the card's);
            # only the dictation keys come this way, the mark key does not.
            if self._playback is not None and self._playback.active:
                await asyncio.to_thread(self._playback.stop)

            # Wake the speaker now, silently, so it is awake when the start sound
            # is due: it takes longer to wake than the microphone takes to open
            # (``tersio/sounds.py`` has the measurement).  Never raises and never
            # waits; a recording that does not begin lets it sleep again below.
            self._sounds.wake()
            began = False
            try:
                await asyncio.to_thread(self._recorder.start)
                began = True
            except RecorderError as exc:
                logger.error("could not start recording: %s", exception_text(exc))
                # A microphone that opened and then delivered nothing carries its own
                # sentence (tersio/audio.py, "The readiness gate"); anything else
                # never opened at all.
                reason = (
                    exc.headline
                    if isinstance(exc, MicrophoneNotReady)
                    else "The microphone would not open"
                )
                if tell_the_sign:
                    await self._notifier.say(reason)
                self._reset(shortcut_id)
                return reason
            finally:
                # No recording, so no stop sound will come to let the speaker
                # sleep — whatever ended the attempt, a refusal or a defect.
                if not began:
                    self._sounds.rest()

            # The start sound, here and nowhere earlier (GitHub issue #31):
            # ``Recorder.start`` has returned, so the microphone has delivered its
            # first block and *listening* is true.  Played on the press it would
            # sound for a microphone that never opened, and silence after a press
            # would no longer tell a dead hotkey from a dead microphone.  Never
            # raises and never waits (``tersio/sounds.py``).
            self._sounds.start()

            if put_away is not None:
                # Beside the open microphone, so the recording starts no later.
                self._target_window = asyncio.ensure_future(
                    self._window_once_the_box_is_gone(put_away)
                )

            self._recording_for = shortcut_id
            self._recording_generation = generation
            # Told after the fields above so a tray repainting for it already sees
            # a recording; cleared where ``_recording_for`` is (GitHub issue #279).
            self.recording.set_running(
                True, instruction=shortcut_id == SHORTCUT_ID_REVISE
            )
            # Here rather than above the open: `Recorder.start` waits for the
            # microphone's first block, so this is the moment audio really began
            # arriving rather than the moment it was asked for.
            self._recording_since = time.monotonic()
            # Armed where the recording becomes real, and never disarmed — the
            # reasons for both are :meth:`tersio.lostrelease.LostReleaseWatch.arm`'s.
            if self._watch is not None:
                self._watch.arm(shortcut_id, self._recording_since)
            self._cap_target = (
                asyncio.get_running_loop(), shortcut_id, self._recording_since
            )
            if not tell_the_sign:
                # The revision's instruction (GitHub issue #629): the box at
                # the press is what the user sees, never the sign.
                logger.info(
                    "the revision's instruction is being heard — release or "
                    "tap again to send it"
                )
                return
            # With pasting on the window is the one the text is checked against
            # and goes into; with pasting off nothing goes into any window, and
            # the one being read is only what the box will carry (#711).
            logger.info(
                "%s dictation started — release or tap again to finish%s",
                mode,
                f" (into {self._target_window.describe()})"
                if isinstance(self._target_window, Window) and put_away is None
                else "",
            )
            # The microphone is open, so *listening* is now true rather than
            # hoped for.  GitHub issue #33 shows it on screen; today's presenter
            # shows nothing, which is why this ticket is invisible.
            await self._tell(self._presenter.listening, "listening")
        finally:
            self.recording.set_beginning(False)

    async def _read_the_window(self) -> "Window | None":
        """The focused window, read at the press and beside the recording.

        A desktop's own failure is already ``None``; anything else is a defect
        and is logged as one, with the window unknown, because the reading runs
        in a task nothing awaits until the text is finished.
        """
        try:
            return await self._focus.current()
        except Exception as exc:  # noqa: BLE001 — logged; the dictation goes on
            logger.error(
                "the window at the press could not be read: %s", exception_text(exc)
            )
            return None

    async def _window_once_the_box_is_gone(
        self, put_away: "Callable[[], Awaitable[None]]"
    ) -> "Window | None":
        """Put the revision's box away, wait out its fade, and read the window
        that has the focus then (GitHub issue #662).  ``None``, an unknown
        window, when any of it fails."""
        try:
            await put_away()
            await asyncio.sleep(revision.PASTE_AFTER_BOX_GONE_S)
            return await self._focus.current() if self._focus else None
        except Exception as exc:  # noqa: BLE001 — logged; the dictation goes on
            logger.error(
                "the revision's box could not be put away, or the window not "
                "read after it: %s",
                exception_text(exc),
            )
            return None

    async def finish_from_tray(self) -> None:
        """Finish the running recording because the tray menu asked (GitHub issue #279).

        The ending is the one the other dictation key makes
        (:meth:`_end_from_elsewhere`) without a key to reset.  **It does
        nothing when no recording runs**: the menu item was drawn a moment ago
        and the recording may have ended since, by its own key or the cap.
        A pause does not stop it — finishing is never a beginning.
        """
        await self._end_from_elsewhere("the tray menu", key_may_be_held=False)

    async def _end_from_elsewhere(
        self,
        by: str,
        *,
        pressed: "tuple[str, int | None] | None" = None,
        key_may_be_held: bool = True,
    ) -> None:
        """End the running recording on behalf of something that is not its key.

        GitHub issue #279, decided by Nicklas on 2026-10-23.  Two callers: the
        other dictation key's press (*pressed* is that key and the start the
        gesture machine reported for it), and the tray menu's *Finish the
        dictation* (*pressed* is ``None``).  Neither is a beginning, so a pause
        refuses neither.

        **The ending is the recording's own, not the caller's**: its mode, the
        road to the box that any dictation takes, nothing thrown away, nothing
        new started.  The log names who finished what.

        *key_may_be_held* is true for the other key's press and false for the
        tray click (GitHub issue #286): only a held key makes a paste unsafe,
        so only that ending is kept off the paste road; a click is delivered
        like a normal stop, behind the focus guard.

        **Both gesture machines are left clean, and neither a standing cap
        swallow nor the user's next press is touched.**  The pressed key's
        machine reported ``START`` for a dictation it never got, so it is reset
        straight away — before the pipeline, whose minutes would otherwise leave
        that key believing in a dictation and its next tap spent clearing it.
        The recording key's machine is reset in :meth:`_stop`, under the state
        lock, with the start the recording belongs to.  Both use
        :class:`~tersio.shortcuts.FinishedElsewhere`, so afterwards the stuck
        key's late release and the pressing key's own release do nothing, and
        the next press of either starts a dictation.
        """
        if pressed is not None:
            key, generation = pressed
            self._reset(
                key,
                FinishedElsewhere(generation) if generation is not None else None,
            )
        recording_for = self._recording_for
        started_at = self._recording_since
        if recording_for is None:
            logger.info(
                "%s asked to finish the dictation, but nothing is recording", by
            )
            return
        logger.info(
            "%s finished the %s recording of %s — the recording's own key "
            "had not ended it",
            by,
            (
                "revision instruction"
                if recording_for == SHORTCUT_ID_REVISE
                else MODE_BY_SHORTCUT.get(recording_for, "?")
            ),
            recording_for,
        )
        await self._stop(
            recording_for,
            STOP_FROM_ELSEWHERE,
            reset_gesture=True,
            only_recording_since=started_at,
            finished_by=by,
            key_may_be_held=key_may_be_held,
        )

    def _reset(self, shortcut_id: str, generation: "int | None" = None) -> "bool | None":
        """Tell the listener a dictation it reported is over.

        Five reasons reach here, and a sixth that keeps the recording: a
        :class:`~tersio.shortcuts.HoldWasATap` puts the key back where a tap
        leaves it, because a short silent hold is read as a tap (GitHub issue
        #694).  Every other reason ends or refuses a dictation, never one this
        caller means to keep (GitHub issue #70).  A start that was not taken up — it finished
        the other key's recording instead (:class:`~tersio.shortcuts.FinishedElsewhere`),
        was turned away by a pause, or the microphone would not open.  A
        stranded or finished-elsewhere ending, whose dictation began but whose
        key never said it had ended.  And a cap-ended dictation's box leaving
        the screen (:class:`~tersio.shortcuts.BoxLeft`), which ends no
        dictation: it only ends the key's pending swallow.  And a cap-ended
        dictation that turned out empty (:class:`~tersio.shortcuts.HeardNothing`,
        GitHub issue #290), which ends that swallow the same way.
        *generation* names the start being reset, and a listener that has
        reported a later one leaves it alone.  Without one the listener resets unconditionally, which is
        what the refusals want: nothing can start a key that is not recording
        until a stop has been heard.

        Returns ``False`` when the listener left the reset undone because a
        later start had been reported (GitHub issue #733), ``True`` when it
        applied.  A listener that answers nothing, or none at all, is ``None``:
        no word that it did not apply.
        """
        if self._listener is None:
            return None
        if generation is None:
            return self._listener.reset(shortcut_id)
        return self._listener.reset(shortcut_id, generation)

    async def end_stranded(
        self,
        cause: str,
        shortcut_id: "str | None" = None,
        started_at: "float | None" = None,
    ) -> None:
        """End the running dictation the way the user's own press would, unasked.

        The other caller of :meth:`_stop`'s stranded ending, and the whole of
        what GitHub issue #55 adds: until this existed, a dictation whose key
        release was lost waited for a press that nobody who did not already
        know would make.  What wakes it is
        :class:`tersio.lostrelease.LostReleaseWatch`, whose own docstring says which
        signals were subscribed to and what each one costs.

        *cause* is for the log — the desktop's reason, in plain words.

        *shortcut_id* and *started_at* narrow it to one particular recording,
        and the timer passes them for a reason worth stating: its callback
        fires ten and a half minutes after the recording it was armed for
        began, and by then the same key may be part-way through a second,
        perfectly healthy dictation.  A signal passes neither, because a screen
        that has just locked is speaking about whatever is recording *now*.

        **Nothing about the ending itself is new**, and that is deliberate: the
        text is never pasted, the card says the
        dictation was finished for the user, and the pipeline's card wears
        :data:`RESCUED_PREFIX` so a card arriving after the screen is unlocked
        cannot be read as a verdict on whatever the user has started since.
        All three come from :meth:`_stop` and :meth:`_finish`, unchanged.
        """
        await self._end_unasked(
            shortcut_id, started_at, at_cap=False, cause=cause
        )

    async def _end_unasked(
        self,
        shortcut_id: "str | None",
        started_at: "float | None",
        *,
        at_cap: bool,
        cause: "str | None" = None,
    ) -> None:
        """End the recording nobody ended, if it is still the one named.

        The one entry of both unasked endings — :meth:`end_stranded` (a lost
        release) and :meth:`end_at_cap` (the ten-minute cap, GitHub issue
        #241) — so the "is it still this recording" guard and the stranded
        ``_stop`` call exist once (GitHub issue #258).  They differ in exactly
        one thing, and it is the *at_cap* argument, which reaches the gesture
        machine as the kind of generation :meth:`_stop` resets it with:

        * **a lost release resets the gesture machine plainly**, so the user's
          next press is an ordinary first press and starts a dictation (GitHub
          issue #56 chose that the press which *finds* a stranded dictation
          starts nothing; once the timer has cleared it, nothing is waiting to
          be found);
        * **the cap's ending makes the next press a swallowed one** when the
          dictation was started by a tap (GitHub issues #243 and #258, decided
          by Nicklas on 2026-10-02).  The user is still talking and does not
          know the dictation ended, so the tap meant as *stop* must not begin
          another.  :class:`~tersio.shortcuts.EndedAtCap` carries the fact, and
          :meth:`~tersio.shortcuts.Gesture.reset` has the rest, including why a
          held key needs nothing.  The alternative, not resetting so the press
          reads as a second tap that :meth:`_stop` ignores, was rejected: it
          leaves the machine believing in a dictation that ended, and a held
          key's release would then arrive as a ``STOP_HOLD`` for nothing, where
          #241 has it meaning nothing at the gesture itself.

        *shortcut_id* and *started_at* narrow it to one particular recording
        (see :meth:`end_stranded`); without them it ends whatever is recording.
        *cause* is for the log, in plain words; the cap says its own.
        """
        recording_for = self._recording_for
        if recording_for is None:
            return
        if shortcut_id is not None and (
            recording_for != shortcut_id or self._recording_since != started_at
        ):
            # A timer or a cap speaking about a recording that is already over,
            # which is what happens after every ordinary dictation.
            return

        if cause is not None:
            logger.warning(
                "%s while %s was recording, so that dictation is being finished "
                "rather than left waiting for a press that may never come",
                cause,
                recording_for,
            )
        # The gesture reset is made inside :meth:`_stop`, not here (GitHub issue
        # #105): ``_stop`` awaits the whole pipeline, and a check made after it
        # read state from before minutes of transcription.  The recording the
        # timer was armed for is checked again there too (GitHub issue #210):
        # the check above is made before ``_stop`` waits for the state lock, and
        # a stop and a fresh start for the same key can be queued ahead of it.
        await self._stop(
            recording_for,
            Gesture.STOP_STRANDED,
            reset_gesture=True,
            only_recording_since=started_at if shortcut_id is not None else None,
            at_cap=at_cap,
        )

    def _reached_the_cap(self) -> None:
        """The recording has reached the ten-minute cap: end its dictation.

        GitHub issue #241, decided by Nicklas on 2026-10-02.  Until then the cap
        stopped the recording growing and the sign went on saying *Listening*
        for as long as the user kept talking — at least thirty seconds, until
        the lost-release timer.  Ending the dictation here means the sign never
        says something untrue, and the box appearing is itself the sign that
        it stopped.

        **Runs on the audio thread**, told by :class:`tersio.audio.CapSignal`,
        so it touches nothing of this object's but one attribute read and hands
        the rest to the event loop.  The recording is named at this moment —
        key and ``_recording_since`` — so a crossing that arrives after the
        recording was ended some other way, and another begun, ends nothing.
        """
        target = self._cap_target
        if target is None:
            logger.debug("a recording reached the cap with no dictation running")
            return
        loop, shortcut_id, started_at = target
        try:
            loop.call_soon_threadsafe(self._end_at_cap_soon, shortcut_id, started_at)
        except RuntimeError as exc:
            # A loop that has closed: Tersio is shutting down, and the shutdown
            # names the recording it is clearing (GitHub issue #77).
            logger.error(
                "the recording reached the cap while Tersio was shutting down, "
                "so its dictation could not be ended there: %s",
                exception_text(exc),
            )

    def _end_at_cap_soon(self, shortcut_id: str, started_at: float) -> None:
        """On the event loop: start the cap's ending as a task of its own.

        A task because the ending takes the whole pipeline, and this is a
        callback the loop expects back at once.
        """
        task = asyncio.get_running_loop().create_task(
            self.end_at_cap(shortcut_id, started_at)
        )
        self._cap_tasks.add(task)
        task.add_done_callback(self._cap_task_done)

    def _cap_task_done(self, task: "asyncio.Task") -> None:
        """Drop a finished ending, and never let one fail quietly."""
        self._cap_tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error(
                "ending a dictation at the cap failed: %s",
                exception_text(exc),
                exc_info=exc,
            )

    async def end_at_cap(self, shortcut_id: str, started_at: float) -> None:
        """End the recording that reached the cap, as a stranded ending.

        **Stranded, because the key may still be held** — a held key at ten
        minutes is under a finger right now — so its text is never pasted.
        With pasting off it goes to the box like any other (GitHub issue #152).

        **A tapped dictation's next press starts nothing** (GitHub issues #243
        and #258), unlike after a lost release's ending: the gesture machine is
        told the cap ended it and swallows that press once.
        :meth:`_end_unasked` has the reasoning.

        **Ended exactly once**, whatever else speaks about it.  The
        lost-release timer is still armed for this recording
        (:data:`tersio.lostrelease.LOST_RELEASE_TIMEOUT_S` says why), and the
        user may release or tap at the same moment.  Every one of them reaches
        :meth:`_stop`, which ends the recording only if it is still the one
        named, under the state lock — the first to arrive ends it and the rest
        find nothing.
        """
        await self._end_unasked(shortcut_id, started_at, at_cap=True)

    async def _tell(self, show: "Callable[[], Awaitable[None]]", state: str) -> None:
        """Tell the presenter what the user should be seeing, never at a cost.

        A sign on screen is worth less than the sentence being dictated, so a
        presenter that raises here loses the sign and nothing else.  It is
        logged rather than swallowed — the tree's fail-loud rule — and the
        dictation carries on.  GitHub issue #33 states it as an acceptance
        criterion: a failure to show the overlay never costs a dictation.
        """
        try:
            await show()
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the presenter could not show %s: %s", state, exception_text(exc)
            )

    async def _stop(
        self,
        shortcut_id: str,
        action: str,
        *,
        reset_gesture: bool = False,
        only_recording_since: "float | None" = None,
        at_cap: bool = False,
        finished_by: "str | None" = None,
        key_may_be_held: bool = True,
    ) -> None:
        """End the recording this shortcut started, then run the pipeline.

        Three endings arrive here and two of them are the same thing: the user
        tapped the key a second time (:data:`~tersio.shortcuts.Gesture.STOP_TOGGLE`)
        or let a held key go (:data:`~tersio.shortcuts.Gesture.STOP_HOLD`).

        **The third is a dictation nobody ended on purpose**
        (:data:`~tersio.shortcuts.Gesture.STOP_STRANDED`, GitHub issue #66).  Its
        key's release never arrived — a screen lock, a suspend, a portal restart
        while the key was down — and the press that reports it is a press on a
        key the desktop still believes is held.  Two things follow, and both are
        what makes this ending worth telling apart:

        * **its text is never pasted**: with pasting off it goes to the box like
          any other, and with pasting on it goes to the clipboard
          (:class:`_ClipboardOnlyPresenter`), because Tersio pastes by sending
          Ctrl+V and a modifier still under a finger turns that into a keystroke
          that lands nowhere — while the log records a delivery that happened
          (GitHub issue #152 made the wrapper depend on the setting);
        * **it says so, twice** — once here, the moment the recording is closed,
          because a dictation the user had given up on is about to produce a
          card of its own; and once seconds later when the pipeline says where
          the text went, wearing :data:`RESCUED_PREFIX` so it cannot be read as
          the verdict on whatever the user has started since.

        Everything else is deliberately identical, down to the pipeline call:
        writing the stranded ending out separately is how the two would start
        disagreeing about what a dictation is.

        *at_cap* is a stranded ending the recorder's cap caused rather than a
        lost release (:meth:`end_at_cap`, GitHub issue #241).  It changes what
        the log and the card say happened, and how the gesture machine is reset
        (:meth:`_end_unasked` says why).

        *finished_by* is the **fourth ending** (GitHub issue #279): somebody
        other than the recording's own key ended it on purpose — the other
        dictation key, or the tray menu — and this names who, for the log.  It
        is not stranded, so an empty recording is still the user finding out
        their microphone heard nothing; but when a key ended it (*key_may_be_held*)
        its text is kept off the paste road like a stranded one's
        (:meth:`_finish`), while the tray's click is delivered like a normal stop
        (GitHub issue #286), and the gesture machine is
        reset with :class:`~tersio.shortcuts.FinishedElsewhere`, which arms and
        ends no cap swallow.
        """
        # Two places read this, and they are deliberately not one lookup
        # (GitHub issue #75, declined 2026-08-27).  The guard below asks
        # whether an empty recording is a loss; :meth:`_finish` asks which
        # presenter and notifier this dictation gets.  Different questions,
        # different methods, and the second is already a single branch that
        # sets both.  Nor does the box retire the distinction: see
        # :class:`_ClipboardOnlyPresenter` on why it outlived issue #41.
        stranded = action == Gesture.STOP_STRANDED
        # Before the lock: a hold released while the microphone still opens
        # must not leave the revision's field open to typing (GitHub #632).
        # Not for a late stop whose recording is no longer the one it was meant
        # for (GitHub issue #732): the revision running by now is not its to end.
        meant = (
            only_recording_since is None
            or self._recording_since == only_recording_since
        )
        if meant and shortcut_id == SHORTCUT_ID_REVISE and self._revisions is not None:
            self._revisions.instruction_recording_ended()
        if (
            meant
            and shortcut_id == SHORTCUT_ID_REVISE
            and self._revision_start is not None
            and action
            in (Gesture.STOP_HOLD, Gesture.STOP_TOGGLE, Gesture.STOP_STRANDED)
        ):
            self._revision_start.stopped = True
        #: The start whose cap ending arms a swallow below, for the box to end
        #: it with (GitHub issue #263).  ``None`` for every other ending.
        capped_start: "int | None" = None
        async with self._state_lock:
            if self._recording_for != shortcut_id:
                # A stop from the key that never started anything.  The gesture
                # machines already filter most of these; this is the last guard.
                logger.debug(
                    "%s reported %s with no recording of its own", shortcut_id, action
                )
                return
            if (
                only_recording_since is not None
                and self._recording_since != only_recording_since
            ):
                # The timer's own recording ended while this waited for the
                # lock, and the key began another one (GitHub issue #210).  The
                # check in :meth:`end_stranded` was made before the wait.
                logger.debug(
                    "the timer for an earlier %s recording fired after it ended",
                    shortcut_id,
                )
                return

            mode = MODE_BY_SHORTCUT.get(shortcut_id, pipeline.MODE_RAW)
            self._recording_for = None
            if reset_gesture:
                # **What is guaranteed, and about which field** (GitHub issues
                # #105, #206, #209).  Under the state lock, and having just
                # checked ``_recording_for`` and cleared it, this is the
                # recording being ended and no other can be opening:
                # ``_begin_locked`` needs this lock from its focus read to the
                # moment it sets ``_recording_for``.  That is a guarantee about
                # the *daemon's* fields, and only those.  It says nothing
                # about ``Gesture._active``: the gesture machine changes it in
                # the step the key event arrives, before any task has waited for
                # this lock, so a stop and a fresh START for the same key can
                # already be queued behind this ending with ``_active`` set for
                # the START.  So the reset names the start it is for
                # (``_recording_generation``, the machine's own count when it
                # reported the START that began this recording), and the
                # listener drops it if a later START has been reported since.
                # A dictation started later, however early in the pipeline's
                # minutes, keeps its own gesture state: #70's rule, held to the
                # gesture machine and not just to ``_recording_for``.  Without
                # the reset the machine still believes in a dictation that
                # ended, and the user's next press is spent clearing it.
                generation = self._recording_generation
                if at_cap and generation is not None:
                    # Tells the machine the cap ended this one, so a tap meant
                    # as *stop* is swallowed (GitHub issues #243 and #258).
                    capped_start = generation
                    generation = EndedAtCap(generation)
                elif finished_by is not None and generation is not None:
                    # Finished on purpose from elsewhere: clear the machine and
                    # touch no swallow, for either key (GitHub issue #279).
                    generation = FinishedElsewhere(generation)
                self._reset(shortcut_id, generation)
            # Cleared with the line above and never apart from it: the two are
            # one fact — whether a recording is running — and a shutdown reading
            # a stale clock would announce a loss that already ended fine.
            self._recording_since = None
            self._recording_generation = None
            # The same fact again, in the form the audio thread reads.
            self._cap_target = None
            # And once more, in the form the tray reads (GitHub issue #279).
            self.recording.set_running(False)
            target_window, self._target_window = self._target_window, None
            profile, self._profile = self._profile, None

            lost: str | None = None
            audio = None
            microphone_lost_after_s: float | None = None
            # A stranded ending whose microphone sent nothing but exact zeros
            # (GitHub issue #438).  It is the one *stranded* recording with no
            # audio that still goes to the pipeline (a key-stopped one with no
            # audio does too): see below.  Named for the fact, not the cause:
            # all-zero audio means muted or not connected yet.
            all_zero_audio = False
            try:
                audio = await asyncio.to_thread(self._recorder.stop)
                # The recorder's report of a mid-dictation dropout (issues #245,
                # #271).  Read with no default: a recorder that cannot say must
                # fail here, not show every dropout as no dropout.
                microphone_lost_after_s = self._recorder.microphone_lost_after_s
            except RecorderError as exc:
                lost = f"the recording could not be closed ({exc})"
            else:
                no_audio = audio is None or len(audio) == 0
                # ``0.0`` and ``None`` are different facts: ``0.0`` is a
                # microphone that never delivered one non-zero sample, ``None``
                # is a recorder that did not say (issues #398, #438).
                all_zero_audio = (
                    stranded and no_audio and microphone_lost_after_s == 0.0
                )
                if stranded and no_audio and not all_zero_audio:
                    # **The case that actually happens**, and the reason the
                    # branch above is not enough on its own: ``Recorder.stop``
                    # does not raise when there is nothing to give back, it
                    # returns ``None`` (``tersio/audio.py``).  Guarding only on
                    # the exception let an empty recording walk into the
                    # pipeline, which reported it as "Nothing was heard — check
                    # the microphone level" — about a dictation the user never
                    # asked to end.  Found by review 2026-08-23.
                    #
                    # Only for the stranded ending.  An ordinary stop with
                    # nothing in it *is* the user finding out their microphone
                    # heard nothing, and that sentence is the right one there.
                    lost = "the microphone had delivered nothing to hand over"
                elif all_zero_audio:
                    # **A muted microphone is not a lost one** (GitHub issue
                    # #438).  The user's own key stopping such a dictation gets
                    # the card that says the microphone sent no sound (#398); a
                    # dictation Tersio ends itself — a lost release, the cap —
                    # gets the same card and the same record line, so it goes
                    # to the pipeline like that one.  Only the ``0.0`` fact
                    # takes this road: a microphone lost after sound, or a
                    # recorder with no reason to give, is still lost, above.
                    logger.warning(
                        "%s: the microphone sent nothing but exact zeros, so "
                        "this dictation Tersio ended itself has no sound in it",
                        shortcut_id,
                    )

            # The stop sound (GitHub issue #31): the recording has ended —
            # whether the recorder handed its samples over or not — and what
            # follows is processing.  Before the lost check on purpose: a
            # dictation about to be reported lost still ended here.
            self._sounds.stop()

            if lost is not None and shortcut_id != SHORTCUT_ID_REVISE:
                logger.error(
                    "%s: %s — this dictation is lost", shortcut_id, lost
                )
                await self._notifier.say(
                    "The microphone failed — this dictation is lost"
                )
                # One of the three endings the presenter used to never hear.
                # Without it the sign stays on *Listening* for a dictation that
                # is already over (GitHub issue #33, tersio/present.py).
                await self._tell(self._presenter.ended, "ended")
                return

        if shortcut_id == SHORTCUT_ID_REVISE:
            # The revision's instruction goes to its own flow, never to the
            # pipeline, and never past the sign (GitHub issue #629).
            await self._instruction_heard(
                audio,
                lost,
                shortcut_id,
                capped_start,
                # A stranded release, or the other key's press: a key may be
                # down, and the revised text is not pasted behind it (#637).
                key_may_be_held=stranded
                or (finished_by is not None and key_may_be_held),
            )
            return

        # **The dictation becomes something a shutdown can lose here**, at the
        # moment the samples stop being the recorder's and start being this
        # method's local (GitHub issue #78).  Everything below this line is an
        # await, and a shutdown landing in any of them used to find nothing on
        # the list — on the stranded path that is the two seconds a notification
        # card can take.  The note is taken off again in the ``finally``, so a
        # dictation that finished, raised or was cancelled leaves nothing behind
        # for a later shutdown to announce.
        record = _InFlight(
            mode=mode,
            samples=len(audio) if audio is not None else None,
            captured=time.monotonic(),
        )
        self._in_flight.append(record)
        # The swallow armed above lasts while this dictation's box stands
        # (GitHub issue #263): the box presenter is told, through the context
        # this task runs the pipeline in, to call back when the box it shows
        # for this dictation leaves the screen.  A dictation that gets no box
        # never calls it, and the swallow stays.
        watch_token = None
        if capped_start is not None:
            watch_token = box.WHEN_THE_BOX_LEAVES.set(
                functools.partial(
                    self._forget_cap_swallow,
                    asyncio.get_running_loop(),
                    shortcut_id,
                    capped_start,
                )
            )
        try:
            if isinstance(target_window, _WindowReading):
                target_window = await target_window.result()
            elif isinstance(target_window, asyncio.Future):
                target_window = await target_window
            outcome = await self._finish(
                audio,
                record,
                shortcut_id=shortcut_id,
                action=action,
                mode=mode,
                target_window=target_window,
                profile=profile,
                # All-zero audio has no recording to hand over, so the seconds
                # card and the clipboard wrapper are skipped for it; the
                # pipeline's card still wears the stranded prefix (#438, #449).
                stranded=stranded,
                all_zero_audio=all_zero_audio,
                at_cap=at_cap,
                finished_by=finished_by,
                key_may_be_held=key_may_be_held,
                microphone_lost_after_s=microphone_lost_after_s,
            )
        finally:
            if watch_token is not None:
                box.WHEN_THE_BOX_LEAVES.reset(watch_token)
            self._in_flight.remove(record)
        if capped_start is not None and outcome == "empty":
            # Nobody was mid-sentence, so the swallow ends (GitHub issue #290;
            # :class:`~tersio.shortcuts.HeardNothing` says why).  The empty after
            # a language substitution has this outcome name too.
            self._reset(shortcut_id, HeardNothing(capped_start))

    async def _instruction_heard(
        self,
        audio: "np.ndarray | None",
        lost: str | None,
        shortcut_id: str,
        capped_start: "int | None",
        *,
        key_may_be_held: bool,
    ) -> None:
        """Hand the revision key's recording to the revision's flow.

        A cap-ended instruction's swallow lasts while the revised text's box
        stands, as a dictation's does, and ends at once when there is none.
        """
        if self._revisions is None:
            logger.error("an instruction was recorded with no revision flow to hear it")
            return
        watch_token = None
        if capped_start is not None:
            watch_token = box.WHEN_THE_BOX_LEAVES.set(
                functools.partial(
                    self._forget_cap_swallow,
                    asyncio.get_running_loop(),
                    shortcut_id,
                    capped_start,
                )
            )
        try:
            outcome = await self._revisions.heard(
                audio,
                lost=lost,
                lock=self._pipeline_lock,
                key_may_be_held=key_may_be_held,
            )
        finally:
            if watch_token is not None:
                box.WHEN_THE_BOX_LEAVES.reset(watch_token)
        if capped_start is not None and outcome != revision.REVISED:
            self._reset(shortcut_id, HeardNothing(capped_start))

    def _forget_cap_swallow(
        self, loop: asyncio.AbstractEventLoop, shortcut_id: str, generation: int
    ) -> None:
        """The box showing a cap-ended dictation left: end its key's swallow.

        GitHub issue #263.  Called by :class:`~tersio.box.BoxPresenter` from
        whichever thread took the box down, so it only hands the reset to the
        event loop, where the gesture machines live.  The reset names the start
        the cap ending belonged to (:class:`~tersio.shortcuts.BoxLeft`); a key
        that has started again since is left alone.
        """
        try:
            loop.call_soon_threadsafe(
                self._reset, shortcut_id, BoxLeft(generation)
            )
        except RuntimeError as exc:
            # A closed loop: Tersio is shutting down and no key will be pressed.
            logger.warning(
                "the box left but %s's swallowed press could not be ended: %s",
                shortcut_id,
                exception_text(exc),
            )

    async def _finish(
        self,
        audio: "np.ndarray | None",
        record: _InFlight,
        *,
        shortcut_id: str,
        action: str,
        mode: str,
        target_window: "Window | None",
        profile: "Profile | None",
        stranded: bool,
        at_cap: bool = False,
        finished_by: "str | None" = None,
        key_may_be_held: bool = True,
        microphone_lost_after_s: float | None = None,
        all_zero_audio: bool = False,
    ) -> str:
        """Say how this dictation ended, then take it through the pipeline.

        Split out of :meth:`_stop` so that the note on ``_in_flight`` and its
        ``finally`` sit around the whole of it rather than around a block with
        four different exits in it (GitHub issue #78).  Nothing about the
        sequence changed when it moved.  Returns the pipeline's outcome, which
        :meth:`_stop` reads for a cap ending (GitHub issue #290).
        """
        presenter: Presenter | None = None
        notifier: Notifier | None = None
        if stranded and all_zero_audio:
            # Nothing was recorded, so no seconds card (it needs the length) and
            # no clipboard wrapper (nothing is delivered); but Tersio did finish
            # this one for the user, so the pipeline's no-sound card wears the
            # prefix like every other card of a stranded dictation (#449).
            notifier = _PrefixedNotifier(self._notifier, RESCUED_PREFIX)
        elif stranded:
            # cfg rather than the recorder, because that is what the pipeline
            # uses for the same arithmetic and the two must not disagree about
            # how long a dictation was.
            seconds = len(audio) / self._cfg.sample_rate
            if at_cap:
                logger.warning(
                    "%s's recording reached the %.0f-minute limit, so its "
                    "dictation ended at the cap. It is being transcribed and "
                    "handed over, and its text is never pasted, because that "
                    "key may still be held. Nothing said after the limit was "
                    "recorded.",
                    shortcut_id,
                    seconds / 60.0,
                )
                await self._notifier.say(
                    f"Your dictation reached the {seconds / 60.0:.0f}-minute "
                    f"limit and was finished for you — nothing said after it "
                    f"was recorded"
                )
            else:
                logger.warning(
                    "%s never reported its release, so a %.0f s recording was "
                    "left running. It is being transcribed and handed over "
                    "rather than discarded, and its text is never pasted, "
                    "because that key may still be held. This happens when a "
                    "key press loses its release — a screen lock, a suspend, or "
                    "the portal restarting mid-press.",
                    shortcut_id,
                    seconds,
                )
                await self._notifier.say(
                    f"A {seconds:.0f} s dictation was finished for you — its key "
                    f"never reported a release"
                )
            # **Only when pasting is on** (GitHub issue #152).  The wrapper
            # exists to keep a stranded dictation from being pasted; with
            # pasting off nothing pastes, and the daemon's own presenter is
            # the box — which is where a dictation must go to be judged.
            # Read from the one setting :func:`_what_the_user_sees` reads.
            if self._cfg.paste_into_focused_window:
                presenter = _ClipboardOnlyPresenter(
                    self._presenter, self._delivery, self.marker
                )
            notifier = _PrefixedNotifier(self._notifier, RESCUED_PREFIX)
        elif finished_by is not None:
            logger.info("dictation finished (%s) by %s", action, finished_by)
            # **Never pasted when a key finished it, for a stranded dictation's
            # reason** (GitHub issue #279): the key that finished it was pressed a moment ago and may
            # still be under a finger, and Tersio pastes by sending Ctrl+V.  Not
            # prefixed and not announced as a rescue — the user ended this one
            # on purpose and knows it.  Only when pasting is on, like the
            # stranded wrapper above.  **Not for the tray's click** (GitHub
            # issue #286): no dictation key is involved, so a click is
            # delivered like a normal stop, behind the focus guard.
            if key_may_be_held and self._cfg.paste_into_focused_window:
                presenter = _ClipboardOnlyPresenter(
                    self._presenter, self._delivery, self.marker
                )
        else:
            logger.info("dictation finished (%s)", action)
        if presenter is None and self._revisions is not None:
            # What may be pasted, or with pasting off may replace the box.
            presenter = _MakingWayPresenter(
                self._presenter,
                _ClipboardOnlyPresenter(self._presenter, self._delivery, self.marker),
                self._revisions.make_way_for_a_paste
                if self._cfg.paste_into_focused_window
                else self._revisions.may_replace_the_box,
            )
        # Said here rather than inside the pipeline lock: the models start
        # working when this dictation's turn comes, but the speech is over now,
        # and a user who has stopped talking wants to see that Tersio noticed.
        await self._tell(self._presenter.transcribing, "transcribing")
        # The state lock is released above, so the microphone is free and a new
        # dictation can be spoken while this one is still being transcribed.
        # Only the order they reach the user in is held back, by the other lock.
        return await self._run_pipeline(
            audio,
            record,
            mode,
            target_window,
            profile,
            presenter=presenter,
            notifier=notifier,
            microphone_lost_after_s=microphone_lost_after_s,
        )

    async def _run_pipeline(
        self,
        audio: "np.ndarray | None",
        record: _InFlight,
        mode: str,
        target_window: "Window | None",
        profile: "Profile | None",
        *,
        presenter: Presenter | None = None,
        notifier: Notifier | None = None,
        microphone_lost_after_s: float | None = None,
    ) -> str:
        """Take one finished recording through the pipeline, in speaking order.

        The tail of every dictation, whichever way it ended — the user letting
        go of the key, tapping it a second time, or pressing it to clear one
        whose release never arrived.  All three hand over the same four things,
        so all three are the same code: writing this out twice is how the
        endings would start disagreeing about what a dictation is.

        **Never called with the state lock held.**  It takes seconds, and the
        microphone has to be free for the next dictation long before it
        returns.  The pipeline lock is what keeps two dictations from reaching
        the user out of order.

        *presenter* and *notifier* stand in for the daemon's own when this
        dictation is not an ordinary one.  A rescue passes both — the clipboard
        instead of a paste, and a line saying which dictation is being talked
        about — and it passes them here rather than anywhere inside
        :mod:`tersio.pipeline`, which knows nothing about rescues and is not to
        be taught.

        *record* is this dictation's :class:`_InFlight`, made by :meth:`_stop`
        at the moment the samples left the recorder.  **It is not made here**,
        and that is GitHub issue #78: made here, it did not exist while
        :meth:`_stop` was awaiting the things it awaits, and a shutdown landing
        in that window announced nothing.  What is stamped on it here is the
        moment the dictation reached this door, and it is stamped before the
        lock rather than inside it: a dictation waiting its turn has already
        been recorded and is lost by a shutdown exactly like the one being
        transcribed (GitHub issue #69).  The note is taken off ``_in_flight``
        by :meth:`_stop`, whose ``finally`` covers this call as well.

        Returns the pipeline's outcome name (GitHub issue #290).
        """
        record.entered = time.monotonic()
        # Outermost, so it sees whichever road this dictation took — the
        # daemon's own presenter or the clipboard-only wrapper a stranded one
        # gets — and sees the delivery each of them hands back (GitHub issue
        # #89).  Wrapping the other way round would put the note behind the
        # rescue's substitution, which is the one dictation most likely to be
        # in flight when a shutdown arrives.
        shown = _DeliveryNotingPresenter(
            presenter if presenter is not None else self._presenter,
            record,
            self.marker,
        )
        # The ask that delivers GitHub issue #95: a key stored after Tersio
        # started reaches this dictation, because the answer is fetched here
        # rather than held from start-up.  **Two things about where it is
        # asked, and each is a defect if undone.**
        #
        # *Only when there is something to clean.*  A raw dictation needs no
        # key and no network (``docs/internals/api-key.md``), and
        # :func:`tersio.pipeline.process` returns before it reads this argument
        # in raw mode.  Asking anyway would put a D-Bus round trip in front of
        # the one hotkey that is meant to work offline.
        #
        # *Off the event loop.*  The lookup ends in
        # ``tersio/secretstore_dbus.py``'s bounded ``thread.join``, which
        # blocks — up to seven seconds when there is nothing to find.  On this
        # loop that is seven seconds of no hotkeys, no notifications and no box
        # confirmations.  It only misses while no key is stored, which is
        # exactly the state this whole arrangement exists for, so the slow case
        # is the common one rather than the rare one.
        #
        # *And the answer is told to the tray.*  It is the same ask, so the
        # icon costs no extra round trip — and this is the moment it is
        # cheapest to learn, because a cleaned dictation is exactly when a
        # missing key matters (GitHub issue #43).  ``record`` redraws only when
        # the answer changed, so a keyless morning is one repaint rather than
        # one per dictation.
        cleaner = None
        if mode in pipeline.CLEANING_MODES:
            ticket = self.cleanup_state.begin()
            cleaner = await asyncio.to_thread(self._cleanup.current)
            await self.cleanup_state.record(cleaner, ticket)
        async with self._pipeline_lock:
            try:
                outcome = await pipeline.process(
                    audio,
                    mode,
                    cfg=self._cfg,
                    profile=profile or self._cfg.get_active_profile(),
                    transcriber=self._transcriber,
                    cleaner=cleaner,
                    presenter=shown,
                    delivery=self._delivery,
                    notifier=notifier if notifier is not None else self._notifier,
                    target_window=target_window,
                    write_entry=functools.partial(self._log_dictation, record),
                    microphone_lost_after_s=microphone_lost_after_s,
                )
            finally:
                # After the recording is kept, and also when the pipeline raised
                # after its line was written: the line is there to be listed
                # (GitHub issue #491).
                self._tell_logged_listeners(record.stamp)
        logger.info("dictation ended: %s", outcome)
        return outcome

    def report_lost_dictations(self) -> str | None:
        """Name every dictation this shutdown is taking with it.

        Called from :func:`_serve`'s teardown (GitHub issue #69).  Before this,
        quitting while a dictation was inside the pipeline lost the text *and*
        the recording — the audio is written after the transcription succeeds
        (:func:`tersio.pipeline.process`) — and said nothing anywhere.  Minutes
        of someone's speech is not a thing Tersio may drop in silence: a failure
        is said out loud, never swallowed.

        **Synchronous on purpose.**  There is nothing here to await, so a report
        of a loss has no way of quietly becoming a rescue: shutdown is never
        made to wait for a transcription, and this method could not make it wait
        even if a later change wanted it to.

        **It returns the short version of the same news, for a screen**, or
        ``None`` when there was no news (GitHub issue #79).  The log is the only
        place this report went until then, and a Tersio started at login has no
        terminal to print one into — so the caller puts the returned sentence on
        a notification card.  It is returned rather than raised on a card here
        because *that* would be the await this method must not have: the count
        is worked out while the list is walked, and the waiting is somebody
        else's, outside.  One walk, one count, so the card and the log lines can
        never disagree about how much was lost.

        **Says nothing at all when nothing is in flight and nothing is being
        recorded**, which is every ordinary shutdown.  A line on every quit is a
        line nobody reads on the one quit where it mattered.

        **It covers the whole road, in three stretches.**  A recording still
        running (GitHub issue #77) is announced first, because it is the one
        stretch where the speech was never even handed over.  Then every
        dictation whose samples have left the recorder, in the order they were
        spoken: the ones still short of the pipeline door (GitHub issue #78) and
        the ones inside it (GitHub issue #69) are told apart in the sentence,
        because "still in the pipeline" about a dictation that never reached it
        would send whoever reads the log looking at a transcription that was
        never started.

        **A dictation the user already has is not one of the three, however
        far from finished it is** (GitHub issue #89).  It stays on the list
        until :meth:`_stop`'s ``finally``, which is behind a notification round
        trip and two thread writes — so an ordinary Quit can easily land there,
        and calling that dictation lost puts a card on screen contradicting the
        box beside it.  Those records go to
        :meth:`_report_delivered_dictation`, which says what may really be
        missing (the log line, the audio) and leaves the count alone.

        What it can see, and what it cannot: for a dictation that was handed
        over, the recording's length, from the samples the recorder handed over
        and the configured sample rate — the same arithmetic :meth:`_stop` and
        the pipeline use, so the three cannot disagree about how long a dictation
        was; and whether the audio reached the disk, by looking for the file this
        dictation's log line names (:mod:`tersio.audiostore`).  A dictation whose
        line was never written has no name for its audio to take, so its
        recording cannot be on disk at all.

        For a recording still running there are no samples to count, and there
        will not be: they can only be counted by asking the
        :class:`~tersio.audio.Recorder`, and ``Recorder.stop`` takes a lock that
        a start in progress holds for the whole readiness timeout.  So the length
        is read off the clock instead — from the moment the microphone was open
        and delivering — and the line says that is what it is.

        **A revision under way is named too, and never counted as a dictation**
        (GitHub issue #643): the revision's flow says whether one is lost, and
        its sentence goes on the same card, after the dictations'.
        """
        count = 1 if self._report_running_recording() else 0
        for lost in self._in_flight:
            if lost.delivered is not None:
                self._report_delivered_dictation(lost)
                continue
            count += 1
            logger.error(
                "a %s dictation %s when Tersio was shut down, and it is lost: "
                "%s of speech, %s. %s Tersio never waits for a transcription on "
                "the way out, and a dictation's audio is written only once one "
                "has succeeded.",
                lost.mode,
                "was still in the pipeline"
                if lost.entered is not None
                else "had left the microphone but had not reached the pipeline",
                f"{lost.samples / self._cfg.sample_rate:.1f} s"
                if lost.samples is not None
                else "an unknown length",
                f"{time.monotonic() - lost.entered:.1f} s after it was handed over"
                if lost.entered is not None
                else f"{time.monotonic() - lost.captured:.1f} s after the "
                f"microphone let go of it",
                self._whereabouts(lost),
            )
        sentences = [_loss_notice(count)] if count else []
        revision_lost = None if self._revisions is None else self._revisions.report_lost()
        if revision_lost is not None:
            sentences.append(revision_lost)
        return " ".join(sentences) or None

    def _report_delivered_dictation(self, done: _InFlight) -> None:
        """Say what a dictation the user already has still lost, if anything.

        GitHub issue #89.  This one is on ``_in_flight`` and is **not** a loss:
        :class:`_DeliveryNotingPresenter` saw the text reach the user, and the
        record only stays on the list until :meth:`_stop`'s ``finally`` — which
        is behind a notification round trip and two thread writes.  Counting it
        would put a sentence on screen saying a dictation was lost while the box
        holding its text is still in the corner, which is a program the user
        stops believing.

        **It is still worth a line, and the line is about the paperwork.**  The
        text is safe; the log entry and the WAV may not be, because both are
        written after the delivery (:func:`tersio.pipeline.process`).  A
        dictation missing from ``empirics.jsonl`` is one the eval loop
        (``docs/cleanup-bench.md``) never sees, so the fact is worth recording
        even though nothing the user said has gone.  :meth:`_whereabouts`
        answers it in the same words it uses for every other record, from the
        same evidence — the log line's timestamp and whether the file it names
        is on disk.

        A warning rather than an error: something did go missing, or may have,
        but no speech did.  It is deliberately outside the count
        :func:`_loss_notice` reads, so this never reaches a card.
        """
        logger.warning(
            "a %s dictation was still finishing when Tersio was shut down, but "
            "the user already had its text %.1f s earlier, so it is not lost: "
            "%s of speech. %s Tersio writes a dictation's log line and its "
            "audio after the text has been handed over, so a shutdown here can "
            "cost the record and never the text.",
            done.mode,
            time.monotonic() - done.delivered,  # type: ignore[operator]
            f"{done.samples / self._cfg.sample_rate:.1f} s"
            if done.samples is not None
            else "an unknown length",
            self._whereabouts(done),
        )

    def _report_running_recording(self) -> bool:
        """Name the recording the shutdown is about to clear (GitHub issue #77).

        Answers whether there was one, so the caller above can count it into the
        card without asking the same question twice (GitHub issue #79).

        Its samples are inside the :class:`~tersio.audio.Recorder`, and
        :func:`_shut_down` clears it a moment later — so unlike every other loss
        this one has no chance at all of having reached the disk, and the line
        says so flatly rather than looking for a file that cannot exist.

        Split out of :meth:`report_lost_dictations` because it is a different
        fact with a different sentence: nothing was ever handed over, so there
        is no sample count, no log line and no pipeline to be anywhere in.
        """
        if self._recording_since is None:
            return False
        if self._recording_for == SHORTCUT_ID_REVISE:
            # A revision's instruction and not a dictation: the revision's flow
            # names it (GitHub issue #643).
            return False
        logger.error(
            "a %s dictation was still being recorded when Tersio was shut down, "
            "and it is lost: %.1f s of speaking so far, timed from when the "
            "microphone was open and delivering. Its audio was never written, so "
            "the recording is gone — a dictation's audio is written only once a "
            "transcription has succeeded, and this one was never transcribed.",
            MODE_BY_SHORTCUT.get(self._recording_for or "", pipeline.MODE_RAW),
            time.monotonic() - self._recording_since,
        )
        return True

    def _whereabouts(self, lost: _InFlight) -> str:
        """One sentence saying where this dictation's recording ended up.

        Split out because it is four answers rather than one, and folding four
        branches into the log call above would hide which of them the reader is
        being told.  It never raises: this runs while Tersio is on its way out,
        and a teardown that fell over here would take the rest of the
        announcement with it.
        """
        if lost.stamp is None:
            return "Its audio was never written, so the recording is gone."
        try:
            path = audiostore.path_for(lost.stamp)
            written = path.exists()
        except Exception as exc:  # noqa: BLE001 — see the docstring
            return (
                f"Its log line is {lost.stamp} and its audio could not be looked "
                f"for ({exc})."
            )
        if written:
            return f"Its audio was written and is at {path}."
        return (
            f"Its log line {lost.stamp} was written but its audio was never "
            f"written to disk, so the recording is gone."
        )


def _loss_notice(count: int) -> str:
    """The one sentence a shutdown that lost speech puts on screen.

    GitHub issue #79.  The log lines :meth:`Dictation.report_lost_dictations`
    writes are the full account — one per dictation, each saying how long it was
    and where its recording ended up.  This is the version for somebody who is
    not reading a log, and a Tersio started at login (GitHub issue #39) has no
    terminal, so without it the most valuable thing Tersio ever has to say is
    said only to a journal.

    **A count and a pointer, and deliberately nothing else.**  The three
    stretches of road a dictation can be lost on measure their lengths in
    different ways — a running recording off the clock, a handed-over one from
    its samples, and either may be unknown — so a total would be a number the
    teardown had invented.  Where each recording ended up varies the same way:
    some are on disk and some never were.  The card says how many and points at
    the lines that say the rest.
    """
    if count == 1:
        return (
            "1 dictation was lost when Tersio shut down. Tersio's log names it "
            "and says where its recording ended up."
        )
    return (
        f"{count} dictations were lost when Tersio shut down. Tersio's log names "
        f"them and says where their recordings ended up."
    )


def _bus_release(bus: object) -> "Callable[[], None]":
    """A disconnect that happens once, however many exits ask for it.

    GitHub issue #80.  Since GitHub issue #54 moved the bus connection above the
    start-up prune there is a long stretch of :func:`run` where the connection
    is open and the teardown that closes it has not been reached — the notifier,
    its cards, the prune, both Whisper models, four constructors.  A
    cancellation is a ``BaseException`` and passes straight through every
    ``except Exception`` on the way out of that stretch, so before this the
    connection simply stayed open until the process died.

    The cure is one release the whole of :func:`run` is wrapped in.  That alone
    would disconnect twice on every ordinary quit, because :func:`_shut_down`
    releases the bus itself and must keep doing so — the tray icon lives on the
    bus and has to come off the panel first.  So the release remembers whether
    it has run.  Whichever exit reaches it first does the work and the rest are
    no-ops, which is why :func:`_shut_down` takes this callable rather than the
    bus.

    It never raises, for the same reason nothing else in the teardown does: this
    runs while Tersio is already on its way out.
    """
    released = False

    def release() -> None:
        nonlocal released
        if released:
            return
        released = True
        try:
            bus.disconnect()  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "could not disconnect from the message bus cleanly: %s",
                exception_text(exc),
            )

    return release


def _shortcuts_from(cfg: Config) -> tuple[Shortcut, ...]:
    """The shortcuts Tersio registers, with the key combinations the config asks for.

    Every registered one, always, in one set: ``BindShortcuts`` replaces this
    component's whole set, so handing the listener some of them would delete
    the rest (``CLAUDE.md`` § Traps).  Which are registered — the revision key
    only when ``revision_key`` is on — is :func:`tersio.shortcuts.registered_shortcuts`'s.
    """
    return registered_shortcuts(cfg)


def _what_the_user_sees(
    cfg: Config,
    *,
    delivery: Delivery,
    notifier: Notifier,
    focus: Focus | None,
    marker: "Marker | None" = None,
    level: MicrophoneLevel | None = None,
    the_box: "box.BoxPresenter | None" = None,
) -> Presenter:
    """Build the screen: the sign, and where the finished text goes.

    Two decisions, in one place so that neither is made in the middle of
    starting up.

    **Where the finished text goes** is the setting GitHub issue #41 added.
    Off — the default, and what a config file written before that ticket says
    by saying nothing — the text appears in a box the user copies from
    (:mod:`tersio.box`) and nothing Tersio produces lands in a window on its
    own.  On, Tersio pastes into the window the dictation was spoken into,
    exactly as it did before, focus guard and all.  It is one or the other:
    a box that then pasted would deliver twice.

    **The sign** goes in front of whichever of those was built, and is the same
    either way (:func:`tersio.overlay.wrap`).

    Neither call raises.  A machine that cannot draw gets the presenter
    undecorated from ``wrap`` and a box presenter with no drawing from
    ``build``, and Tersio dictates.

    *marker* is where the box writes its judgments (GitHub issue #42), and it
    must be **the same** :class:`tersio.verdict.Marker` :class:`Dictation` holds
    — the box and the mark hotkey judging different dictations is the exact
    confusion that ticket removes.  ``None`` lets the box build its own, which
    is only ever right for a test that drives the box alone.

    *level* is the recorder's :class:`~tersio.microphone_level.MicrophoneLevel`
    (GitHub issue #403), the one object, passed on to the sign so Listening's
    bars follow the microphone.

    *the_box* is the one box presenter, built by ``run`` and shared with the
    revision (GitHub issue #629), so there is never a second box surface.
    ``None`` builds one here, for the callers that only want the screen.

    Called in a worker thread (see ``run``), so it must stay synchronous.
    """
    if cfg.paste_into_focused_window:
        # The same question the card and the tray answer (GitHub issue #280):
        # the guard being absent with pasting on is "could not start".
        if unguarded_paste_words(cfg, focus) is None:
            logger.info(
                "paste_into_focused_window is on: finished text is pasted into the "
                "window the dictation was spoken into, with the focus guard, and no "
                "box is shown."
            )
        else:
            logger.warning(
                "paste_into_focused_window is on: finished text is pasted into the "
                "window the dictation was spoken into, the window is not checked "
                "because the focus guard did not start, and no box is shown."
            )
        inner: Presenter = PastingPresenter(
            delivery=delivery, focus=focus, marker=marker
        )
    elif the_box is not None:
        inner = the_box
    else:
        inner = box.build(delivery=delivery, notifier=notifier, marker=marker)
    return overlay.wrap(inner, level=level)


async def _window_reader_for(focus: Focus) -> "Focus | None":
    """Start the desktop's window reading, whatever ``paste_into_focused_window`` says.

    GitHub issue #711: every dictation key and the revision key read the focused
    window at the press, and the finished text carries it to the box, so the
    reading is started at start-up on the box road too.  What it costs: where the
    desktop reads through a script, ``start()`` loads it for one trial reading at
    start-up (about 213 ms measured on the first reading of a run, issue #85) and
    each press then pays one round trip, about 9 ms; where it reads over a
    socket, one request per press.  ``docs/internals/desktop-and-input.md`` has
    each desktop's own figures.

    ``None`` when it could not start — the desktop's own ``start()`` has said why
    in the log — and every caller then carries *unknown*, never a guess, and never
    delays or refuses the dictation (``CLAUDE.md`` § Delivering text).  Never raises.
    """
    return focus if await focus.start() else None


def _focus_guard_for(cfg: Config, reader: "Focus | None") -> "Focus | None":
    """The focus guard: the started reading, but only where something compares it.

    **The same setting as :func:`_what_the_user_sees`, and that is the point**
    (GitHub issue #85).  Exactly one presenter ever *compares* the window a
    dictation was spoken into — :class:`tersio.present.PastingPresenter`, which
    withholds the paste when the window focused when the text is ready differs.
    A box is copied from rather than pasted into, so on the default road nothing
    refuses anything.  Since issue #711 the window is nevertheless *read* at
    every press (:func:`_window_reader_for`) and carried to the box; the guard
    is the part that decides, and it stays off with pasting off.

    The log reads ``target_window`` and ``delivered_window`` as differing exactly
    when the guard fired (``tersio/emplog.py``).  A box fills the first now and
    never the second, so the two fields are no longer both empty on the box
    road: ``delivered_window`` empty is what says nobody compared.

    **The two halves must never disagree**, and
    ``tests/test_what_the_user_sees.py::test_one_setting_decides_both_the_box_and_the_guard``
    is what says so: a paster beside no guard is pasting into whatever window
    happens to have focus when the text is ready.

    *reader* is what :func:`_window_reader_for` answered (``None`` when it could
    not start).  Never raises; ``None`` covers every way the guard can be off.
    """
    if not cfg.paste_into_focused_window:
        logger.info(
            "the focus guard is off because paste_into_focused_window is off: "
            "the finished text goes in a box the user copies from, so nothing "
            "compares windows (the window is still read at each press and "
            "carried to the box)."
        )
        return None
    # A guard that could not be turned on is passed on as None rather than as
    # an object that answers None to everything: the pipeline then skips the
    # reading entirely instead of paying for one per delivery that can never
    # succeed.  `start()` has already said why it is off in the log, and the
    # user is told on a card and in the tray by :func:`unguarded_paste_words`
    # (GitHub issue #247); the risk itself is named in GitHub issue #13.
    return reader


def unguarded_paste_words(cfg: Config, guard: "Focus | None") -> str | None:
    """What to tell the user when text is pasted and nothing checks the window.

    GitHub issue #247.  **Both halves of the condition are the point**:
    ``guard`` is ``None`` for two reasons (:func:`_focus_guard_for`) — pasting is
    off, so nobody asked for one, or it was asked for and could not start.  Only
    the second is news.  With pasting off the text goes in a box and is never
    pasted anywhere, so a missing guard puts nothing at risk and nothing is said.

    The words live in :data:`tersio.present.UNGUARDED_PASTE_WORDS` and are shared
    by the card and the tray, so the two cannot disagree.
    """
    if cfg.paste_into_focused_window and guard is None:
        return UNGUARDED_PASTE_WORDS
    return None


async def run() -> int:
    """Read the config, check the key, get a bus — and never leave it connected.

    The start-up itself is :func:`_serve`.  What stays here is everything that
    happens before there is a connection to lose, and the one guarantee about
    the connection once there is: whatever way :func:`_serve` ends, the bus is
    released (GitHub issue #80).
    """
    cfg = Config.load()
    log_plain_http_warning(cfg)

    # First, because asking is the API-key check and everything below this
    # line is slow: a key typo found after a model load is a key typo found ten
    # seconds too late.
    #
    # **It does not always cost nothing**, and the comment here said it did
    # until the wave review of `929cbd9..HEAD`. With a key in the environment
    # or already cached it is free; with nothing stored — every login until
    # `setup` has been run once, and a machine with no secrets service at all
    # — it is a D-Bus round trip bounded at `CALL_TIMEOUT_S + JOIN_GRACE_S`,
    # seven seconds. On the own-server road the ask also sends a `GET` to the
    # server, bounded at `OWN_SERVER_REACH_TIMEOUT_S`: up to three seconds more.
    # Blocking the loop here starves nothing, because nothing
    # else is on it yet: no bus, no notifier, no hotkeys. That is the whole
    # reason this one call may stay synchronous while the per-dictation one in
    # `Dictation._run_pipeline` may not.
    cleanup = CleanupSource(cfg)
    at_start_up = cleanup.current()
    if isinstance(at_start_up, CleanupUnavailable):
        # Tersio starts anyway: raw dictation needs no key and no network, and
        # a Tersio that refused to start would be absent every morning once it
        # starts at login with no terminal.  The cleaned hotkey answers with
        # the reason and delivers nothing; it never degrades to raw (GitHub
        # issue #59, ``tersio/cleanup.py``).
        #
        # **This answer is only about right now** (GitHub issue #95).  The key
        # lives in the desktop secret store, which answers a running process at
        # any time, so it is the card below that is decided here — not what any
        # later dictation gets.  Each of those asks *cleanup* again.
        logger.error("%s %s", at_start_up.reason, at_start_up.remedy)

    # The bus and the notifier come next, and that is the whole of GitHub issue
    # #54: whatever can speak has to exist before the first thing that might
    # need to speak.  Until 2026-08-26 the prune below ran here with nothing
    # built that could reach the screen, so a directory that refused to be
    # cleared wrote one log line and told the user nothing — a message from a
    # terminal, and silence from a Tersio started at login.
    #
    # **What moving the bus connection up costs**, because it is a real trade
    # and not a free reordering:
    #
    # * A start that cannot reach the bus no longer prunes at all.  The prune
    #   sat ahead of the model load so the age limit was kept by a start that
    #   then failed on a missing model *or* a dead bus; the model half of that
    #   still holds and the bus half is gone.  What is lost is one sweep on a
    #   machine where Tersio exits seconds later and cannot dictate anyway, and
    #   the next start that works sweeps it.  What is bought is that every
    #   prune failure from here on is on screen rather than in a log nobody
    #   reads, which is the failure that lasts.
    # * This is the slowest step above the model load — up to
    #   ``CONNECT_TIMEOUT_S``, though a live desktop answers in
    #   milliseconds — so a start that dies on a missing model now pays for it
    #   first.  That is the right way round: reaching the bus is a hard stop,
    #   and a hard stop found before two model loads is found sooner, which is
    #   the same argument that puts the key check above everything.
    #
    # **What still cannot speak, named here because a later reader will
    # wonder** (issue #54's triage, 2026-08-24).  This bus connection itself:
    # its failure has nowhere to put a card by construction, since with no bus
    # there is no notification service either.  The model load below was the
    # other silent hard stop; since GitHub issue #138 a model that cannot be
    # *downloaded* is carded (``tersio/fetchcard.py``), but one that is on disk
    # and will not load still is not, and the tray icon cannot take it: GitHub
    # issue #43 gave it a third state, but it is built at the *bottom* of
    # start-up (see the comment above ``tray.build``), so both of these fail
    # before there is any icon to say so.
    try:
        bus = await asyncio.wait_for(session_bus(), timeout=CONNECT_TIMEOUT_S)
    except (asyncio.TimeoutError, OSError) as exc:
        logger.error(
            "could not reach the desktop's message bus: %s", exception_text(exc)
        )
        return EXIT_FAILURE

    # From here on the connection is open, so from here on it has an owner.
    # ``_serve`` is where the rest of the start-up lives, and this ``finally``
    # is what says that no way out of it — a return, an exception, or the
    # cancellation ``asyncio.run`` delivers on Ctrl+C — leaves the bus
    # connected (GitHub issue #80).  The release is one-shot, so the teardown
    # inside ``_serve`` still does the disconnecting on every ordinary quit and
    # this line finds nothing left to do.
    release = _bus_release(bus)
    try:
        return await _serve(cfg, cleanup, at_start_up, bus, release)
    finally:
        release()


def _load_the_models(
    cfg: Config,
    notifier: Notifier,
    loop: asyncio.AbstractEventLoop,
    close_card: "Callable[[int], Awaitable[None]]",
) -> RoutedTranscriber:
    """Load both Whisper models, telling the screen about any download.

    Runs in a worker thread (GitHub issue #138); see the call in :func:`_serve`.
    """
    with fetches_reported_to(
        CardFetchReporter(notifier, loop, close_card=close_card)
    ):
        router = RoutedTranscriber(
            detecting_model=cfg.whisper_model_detecting,
            swedish_model=cfg.whisper_model_swedish,
            # GitHub issue #101. Without this the setting is read from the
            # config, checked, logged — and then never handed to the thing
            # that would act on it, which is a setting that does nothing.
            # The ``except TranscriberError`` in ``_serve`` already catches the
            # startup refusal for a language code Whisper does not know.
            allowed_languages=cfg.allowed_languages,
        )
    # GitHub issue #113: the config now says what the router acted on —
    # lower-cased and de-duplicated by its start-up check — because the
    # dictation log copies this field and a later reading divides by it.  The
    # value is the check's own, not a second normalisation.
    cfg.allowed_languages = router.allowed_languages
    return router


async def _serve(
    cfg: Config,
    cleanup: CleanupSource,
    at_start_up: "Cleaner | CleanupUnavailable",
    bus: object,
    release: "Callable[[], None]",
) -> int:
    """Build everything that needs the bus, then listen until interrupted.

    Split out of :func:`run` for GitHub issue #80, which is the whole of why the
    split is here rather than anywhere else: :func:`run` now does one thing —
    get a bus and guarantee it is let go — and everything that could exit while
    holding it is on this side of the line.

    *release* is the one-shot disconnect :func:`run` will call whatever happens.
    It is passed down rather than the caller relying on the teardown, because
    the tray icon lives on the bus and has to come off the panel before the
    connection goes: :func:`_shut_down` is still what releases it on an ordinary
    quit, and it releases it through this same callable so no exit can
    disconnect twice.
    """
    # Whether the last card could not be shown (GitHub issue #246): written by
    # the notifier, read by the tray, the one surface that needs no
    # notification service.
    card_failure = CardFailure()
    notifier = Notifier(bus)
    # Assigned rather than passed: every test that replaces ``daemon.Notifier``
    # builds its fake from the bus alone.
    notifier.card_failure = card_failure
    # Before anything can need to say something: without it the first
    # notification of the run is the only one the user ever sees.
    await notifier.start()

    # **The first thing this run does after it can speak, and the last thing it
    # does at all if another Tersio is already here** (GitHub issue #11).  Two
    # instances hold the same three shortcut ids and both receive every press,
    # so every dictation is recorded twice, transcribed twice and delivered
    # twice — measured 2026-08-23, two hours of it, with neither instance's own
    # log showing anything wrong.  ``tersio/single_instance.py`` has the whole
    # account and the reason the answer is refuse rather than degrade.
    #
    # **Here and not one line earlier or later**, and both bounds are load
    # bearing:
    #
    # * Not earlier, because the refusal has to be visible without a terminal.
    #   The collision this exists for is a hand-started copy beside the one the
    #   desktop started at login (GitHub issue #39), and half of that pair has
    #   no terminal to print into.  The notifier above is what makes a card
    #   possible, so the question cannot be asked before it exists.
    # * Not later, because everything below takes something.  The card for a
    #   missing cleanup key is about a Tersio that is going to run and this one
    #   is not; the sweep *deletes* kept audio, which would take something from
    #   the running instance on the way out; below that are two models, the
    #   microphone, and the portal call that replaces the running instance's
    #   whole shortcut set (``CLAUDE.md`` § Traps).  The refusal never calls
    #   ``BindShortcuts`` because there is no listener yet to call it with.
    #
    # The release is asked for by name rather than left to ``run``'s
    # ``finally``, for the reason the model-load branch below states: it is
    # one-shot, so the second ask costs nothing, and a branch that says out
    # loud what it lets go of can be trusted without going up a level.
    if not await single_instance.claim(bus):
        logger.error("%s", single_instance.ALREADY_RUNNING)
        try:
            # A card that stays, not a six-second one: this process is gone a
            # moment later, and a card that expires while the desktop is busy
            # logging in is a card nobody saw.
            await notifier.stay(single_instance.ALREADY_RUNNING)
        except Exception as exc:  # noqa: BLE001 — the exit is the point
            logger.warning(
                "could not put the refusal on screen: %s", exception_text(exc)
            )
        release()
        return EXIT_ALREADY_RUNNING

    # Where the icon in the panel reads "can cleaned dictation work" from
    # (GitHub issue #43).  Seeded with the start-up answer, so the very first
    # painting is already true, and written again by every cleaned dictation —
    # never held from here, because the key can be stored while Tersio runs.
    cleanup_state = tray.CleanupState()
    await cleanup_state.record(at_start_up)

    # One of the two routes "Tersio has no cleanup key" has to the screen.  The
    # card never expires, so it is still there an hour later when he presses
    # the cleaned hotkey and wonders why nothing arrived; a six-second card
    # would have gone long before the condition did (GitHub issue #59).
    #
    # **The other route is the tray icon above, and this card is kept beside
    # it** (GitHub issue #43).  They are not two ways of saying one thing: the
    # card arrives at login, where the eye already is, and carries the full
    # diagnosis; the icon is what is still there an hour later, once the card
    # has been dismissed, and is all there is on a desktop where the tray
    # failed to build.  The card is also the only one of the two that can speak
    # for a start-up failing above the tray, which is built last.
    if isinstance(at_start_up, CleanupUnavailable):
        await notifier.stay(at_start_up.startup_notice)

    # Before the hotkeys exist, so nothing can be dictated into this directory
    # until its bounds have been enforced once.  Pruning after a write — which
    # is all there was until 2026-08-23 — bounds the audio of somebody who is
    # dictating, and leaves six months of Nicklas's voice on disk for somebody
    # who stopped (``tersio/audiostore.py``, "What bounds the disk").
    #
    # Still ahead of the model load, so the age limit is kept by a start that
    # then fails on a missing model; and in a thread because this loop is the
    # one that will serve D-Bus and it is never taught to block.  A failure
    # here is announced and then let go: pruning is tidying, and tidying must
    # not cost a dictation.
    #
    # The words are collected in the worker thread and said from this loop
    # afterwards, rather than scheduled back across the thread boundary the way
    # ``tersio/pipeline.py`` has to do it: this call is awaited, so there is a
    # simpler moment to speak from and no second way of speaking is introduced.
    # ``prune`` calls back at most once per run — its own budget — and this
    # start-up prune is what spends it, which is why the card has to be one
    # that stays: a six-second card raised while the user is logging in is one
    # nobody is looking at, and every later prune failure in the run is then
    # log-only.
    prune_failures: list[str] = []
    try:
        await asyncio.to_thread(
            audiostore.prune, audiostore.audio_dir(), notify=prune_failures.append
        )
    except Exception as exc:  # noqa: BLE001 — tidying never costs a dictation
        # ``prune`` promises never to raise, so this branch is that promise
        # being broken rather than a directory refusing.  The user's news is
        # the same news either way, so it is said in the same words, from the
        # one home ``tersio/audiostore.py`` keeps them in.
        logger.error("the kept audio could not be pruned: %s", exception_text(exc))
        prune_failures.append(audiostore.PRUNE_FAILED_NOTICE)
    if prune_failures:
        # At most one: ``prune`` reports through the callback once per run, and
        # the branch above is only reached when it did not report at all.
        await notifier.stay(prune_failures[0])

    # Everything ``Config.load`` repaired or ignored, on one card that stays
    # (GitHub issues #197 and #201).  Tersio starts on the repaired values —
    # this says so, it does not refuse — and the WARNING lines are still in
    # the log.  A card that cannot be raised costs a log line and never the
    # start.
    if cfg.repairs:
        try:
            await notifier.stay(CONFIG_REPAIRED_CARD.format(
                lines="\n".join(f"• {r.sentence()}" for r in cfg.repairs)
            ))
        except Exception as card_exc:  # noqa: BLE001 — the start goes on
            logger.warning(
                "could not put the config repairs on screen: %s",
                exception_text(card_exc),
            )

    # Both Whisper models, loaded now rather than at the first dictation: a
    # lazy load puts a one to two second pause into the first Swedish dictation
    # after every start, which is the moment the user decides whether to trust
    # the tool.  Startup roughly doubles for it — two cached loads at about
    # 0.8 s each — and that was accepted when the two-model design was chosen
    # (GitHub issue #23).  A model that will not load stops Tersio and the
    # message names which of the two it was.  A language code Whisper does not
    # know, in ``allowed_languages``, is refused here too — and that one, being
    # a setting the user wrote, also gets a card that stays (GitHub issue #108).
    # The one object that takes a card down by id: the model-download card
    # below and the microphone-fallback card (GitHub issue #253) both use it.
    close_card = CardCloser(bus).close
    try:
        # Off the event loop (GitHub issue #138): a model missing from the
        # cache is downloaded here, and the card announcing it has to be sent
        # by this loop *before* the download starts — which a load that blocks
        # the loop could never do. ``tersio/fetchcard.py`` says the rest.
        transcriber = await asyncio.to_thread(
            _load_the_models,
            cfg,
            notifier,
            asyncio.get_running_loop(),
            close_card,
        )
    except TranscriberError as exc:
        logger.error("%s", exception_text(exc))
        if isinstance(exc, SettingRefused):
            # A setting the user wrote by hand and Tersio cannot honour (GitHub
            # issue #108).  The tray is built last, so nothing in the panel
            # will say this; a card that stays is what a Tersio started at
            # login with no terminal can show.  The log line above is already
            # written, so a card that cannot be raised costs a second line and
            # never the original error.
            try:
                await notifier.stay(SETTING_REFUSED_CARD.format(reason=exc))
            except Exception as card_exc:  # noqa: BLE001 — the exit is the point
                logger.warning(
                    "could not put the refusal on screen: %s", exception_text(card_exc)
                )
        # The bus is connected by the time this branch can be reached — it
        # moved above the prune for GitHub issue #54 — so releasing it belongs
        # here.  Not ``_shut_down``, which wants a microphone and a focus guard
        # and neither of them exists yet.  The call is kept even though
        # :func:`run`'s ``finally`` would now catch this exit anyway (GitHub
        # issue #80): the release is one-shot, so the second ask costs nothing,
        # and a branch that says out loud what it lets go of is a branch a
        # later reader can trust without going up a level to check.
        release()
        return EXIT_FAILURE

    # The recorder notices the ten-minute cap and the dictation ends there
    # (GitHub issue #241); the dictation is built further down, so both are
    # handed this one object now.
    cap = CapSignal()
    # Whether the chosen microphone is missing and the system default is in
    # use (GitHub issue #57): written by the recorder, read by the tray, and
    # said once per problem on a card that stays.
    microphone = MicrophoneFallback()
    _fallback_stop = announce_microphone_fallback(
        microphone, notifier, asyncio.get_running_loop(), close_card
    )
    # How loud the microphone is now (GitHub issue #403): written by the
    # recorder's audio thread, read on the GTK thread by the sign's bars and the box's
    # instruction field, the one object handed to all three.
    level = MicrophoneLevel()
    recorder = Recorder(
        sample_rate=cfg.sample_rate, device_name=cfg.input_device_name,
        on_cap=cap.fire, fallback=microphone, level=level,
    )

    # Which desktop this is, decided from what the machine offers and never
    # from a setting (GitHub issue #98, ADR-0003).  Here, where the three
    # desktop collaborators used to be built one by one, so nothing above this
    # line changes order.  A machine offering no desktop Tersio knows is a hard
    # stop, said in the log and on a card that stays — the same shape as the
    # second-instance refusal above, and for the same reason: a Tersio started
    # at login has no terminal.
    try:
        desktop: Desktop = await detect(bus)
    except NoDesktop as exc:
        logger.error("%s", exception_text(exc))
        try:
            await notifier.stay(str(exc))
        except Exception as card_exc:  # noqa: BLE001 — the exit is the point
            logger.warning(
                "could not put the refusal on screen: %s", exception_text(card_exc)
            )
        release()
        return EXIT_FAILURE
    delivery = desktop.delivery
    focus = desktop.focus

    # Whether the hotkeys answer. Built here so that both the thing that reads
    # it and the thing that writes it are handed the same object rather than a
    # copy — `tersio/tray.py`, "Where the fact lives". It starts off, so a run
    # whose tray never appears is a run nothing can pause, which is the same
    # Tersio as before this ticket.
    pause = tray.Pause()
    # Whether a recording runs: written by the Dictation, read by the tray's
    # *Finish the dictation* (GitHub issue #279).  One object handed to both, for
    # the reason `pause` is.
    recording = RecordingState()
    # The start and stop tones, from the setting (GitHub issue #31).  Built
    # here and handed over, so the setting that was read is the setting that
    # acts — `allowed_languages` once was read, logged and never handed over.
    sounds = Sounds(enabled=cfg.sounds)
    # The history's player (#514): one, handed to the history's part and to the
    # dictation, which stops it at a dictation key's press.
    playback = Playback()
    # Set by Quit on the tray menu, and awaited at the bottom of this function.
    # An event rather than a shutdown of its own: Quit and Ctrl+C then leave by
    # the same door — this function's `finally` — and there is one teardown to
    # keep correct instead of two (GitHub issue #39).
    stop = asyncio.Event()

    # Named before the block that builds it, because the two portal branches
    # below have to be able to ask it what this shutdown is losing and it may
    # not exist yet (GitHub issue #90).  ``None`` is the stretch of start-up
    # above the microphone, where there is nothing to lose.
    dictation: "Dictation | None" = None
    try:
        # Ask for the keyboard now rather than at the first dictation, so an
        # unanswered dialog is found at startup instead of mid-sentence.
        await delivery.start()
        # A saved keyboard permission other accounts can reach and that could not
        # be tightened: one card that stays for each, since a Tersio started at
        # login has no terminal to read the log in (GitHub issue #248).
        for exposure in desktop.grant_exposures():
            await notifier.stay(exposure)
        # On, off, or never asked — the whole decision is one call away, beside
        # the presenter builder that reads the same setting (GitHub issue #85).
        # Started whichever way pasting is set (GitHub issue #711): the window
        # is read at every press.  The guard is the same reading, only when
        # pasting is on.
        reader = await _window_reader_for(focus)
        guard = _focus_guard_for(cfg, reader)
        # Pasting is on and nothing checks which window the text lands in
        # (GitHub issue #247): one card that stays, and the same words in the
        # tray for the rest of the run.  With pasting off there is no guard to
        # miss, and nothing is said.
        paste_guard = unguarded_paste_words(cfg, guard)
        if paste_guard is not None:
            await notifier.stay(paste_guard)
        # One judgment for one dictation, whichever gesture makes it (GitHub
        # issue #42).  The box and the mark hotkey both write through this
        # object, and both read from it which dictation is under discussion —
        # two of them would put `Ctrl+Alt+B` on a dictation that is not the one
        # in the box, which is the confusion that ticket removes.
        marker = _TellingMarker()
        # Everything the user sees, in one place: the sign at the bottom while
        # the dictation is in flight (GitHub issue #33), and the box it becomes
        # when the dictation finishes (GitHub issue #41).  Neither can refuse a
        # startup — a machine that cannot draw gets a Tersio that dictates.
        #
        # In a thread, and it has to stay in one (GitHub issue #62).  The bus
        # above is connected and the portal built, so from here on this loop is
        # the only thing serving D-Bus — and building either surface waits: it
        # starts a GTK thread and then blocks for up to five seconds while the
        # window comes up (`tersio/desktop/layershell.py`).  Called plainly, that is
        # five seconds in which the desktop cannot be answered, on the same
        # loop that later carries every keypress.  The wait is safe to move
        # because the drawing lives on its own thread already.  One thing does
        # change threads: the first call imports `tersio/desktop/layershell.py`, so
        # the GTK C libraries are now loaded on a worker thread rather than the
        # main one — argued safe (dlopen and GLib's type system are
        # thread-safe; `Gtk.init_check` still runs on the drawing's own
        # thread), not measured.
        # The one box (GitHub issue #629): a dictation's when pasting is off,
        # and a revision's whichever way pasting is set, since a revision
        # always shows its text in the box first.  Built once so there is
        # never a second box surface; in a thread for the reason above.
        the_box = await asyncio.to_thread(
            box.build, delivery=delivery, notifier=notifier, marker=marker,
            level=level,
        )
        presenter = await asyncio.to_thread(
            _what_the_user_sees,
            cfg,
            delivery=delivery,
            notifier=notifier,
            focus=guard,
            marker=marker,
            level=level,
            the_box=the_box,
        )
        # The revision's flow (GitHub issue #629), over the same transcriber,
        # cleanup source, marker and tray state a dictation uses.
        revisions = revision.Revisions(
            cfg=cfg,
            transcriber=transcriber,
            cleanup=cleanup,
            box=the_box,
            notifier=notifier,
            read_marked_text=desktop.read_marked_text,
            # The window at the revision key's press, pasting or not (#711).
            window_reader=reader,
            marker=marker,
            cleanup_state=cleanup_state,
            # A revision's line is told as a dictation's is.  ``dictation`` is
            # built below, before any key can be pressed.
            logged=lambda stamp: dictation._tell_logged_listeners(stamp),
            # Pasting on: the revised text is pasted over the marking, behind
            # the dictation's guard (GitHub issue #637).
            paste=(
                PastingPresenter(delivery=delivery, focus=guard, marker=marker)
                if cfg.paste_into_focused_window
                else None
            ),
        )
        watch = LostReleaseWatch(
            desktop.signals, interfaces=desktop.screen_lock_interfaces
        )
        # Assigned to the name declared above the block, so the two portal
        # branches can reach it (GitHub issue #90).
        dictation = Dictation(
            cfg=cfg,
            recorder=recorder,
            transcriber=transcriber,
            cleanup=cleanup,
            presenter=presenter,
            delivery=delivery,
            notifier=notifier,
            # The reading, not the guard: Dictation only reads the window at
            # the press, and compares nothing - ticket #711.
            focus=reader,
            marker=marker,
            pause=pause,
            cleanup_state=cleanup_state,
            watch=watch,
            cap=cap,
            recording=recording,
            sounds=sounds,
            playback=playback,
            revisions=revisions,
        )
        listener = desktop.hotkeys(dictation.on_gesture, _shortcuts_from(cfg))
        dictation.attach(listener)
        # On the portal's own connection, never a second one (GitHub issue #55).
        await watch.start(dictation.end_stranded)
        await listener.start()
    except DesktopTimeout as exc:
        logger.error("%s", exception_text(exc))
        # Through the same door as an ordinary quit, and that is the whole of
        # GitHub issue #90: the hotkeys are claimed by two more portal round
        # trips after the signal handler is installed, and a fresh session
        # already receives presses of shortcuts earlier runs registered — so a
        # dictation can be in flight when this branch is reached, and it used to
        # be cleared with nothing said anywhere.
        await _report_and_shut_down(
            dictation=dictation,
            notifier=notifier,
            release=release,
            recorder=recorder,
            focus=focus,
            fallback_stop=_fallback_stop,
        )
        return EXIT_PORTAL_TIMEOUT
    except DesktopError as exc:
        logger.error("%s", exception_text(exc))
        await _report_and_shut_down(
            dictation=dictation,
            notifier=notifier,
            release=release,
            recorder=recorder,
            focus=focus,
            fallback_stop=_fallback_stop,
        )
        return EXIT_FAILURE

    # Asked once, now that the hotkeys are claimed and the desktop has had its
    # say about which of them carry a key (GitHub issue #136). A card that
    # stays, for the reason the missing-key card does: the log says the same
    # thing to nobody when Tersio was started at login. Unknown is not missing:
    # a desktop that could not be asked answers an unknown result (issue #249),
    # which gets the tray line and no card, because nothing would take the card
    # down when a later check succeeds (issue #266).
    missing_hotkeys = desktop.missing_hotkeys()
    if missing_hotkeys is not None and not missing_hotkeys.unknown:
        await notifier.stay(missing_hotkeys.card_text)

    keys = {s.id: s.trigger for s in _shortcuts_from(cfg)}
    revise = keys.get(SHORTCUT_ID_REVISE)
    logger.info(
        "ready. %s dictates and cleans up; %s dictates exactly what you said. "
        "%s dictates in Swedish and delivers English. "
        "Tap any of them twice, or hold it and let go. %s. %s marks the last "
        "dictation wrong. Ctrl+C to stop. Every dictation is recorded in %s.",
        keys[SHORTCUT_ID],
        keys[SHORTCUT_ID_RAW],
        keys[SHORTCUT_ID_TRANSLATE],
        f"{revise} revises the marked text by a spoken instruction"
        if revise is not None
        else "The revision key is off (revision_key in config.json)",
        keys[SHORTCUT_ID_MARK],
        emplog.log_path(),
    )
    # After the hotkeys and not before, because the icon's whole meaning is
    # "Tersio is here and it will answer". Raised at the top of start-up it
    # would say that about a Tersio still loading two Whisper models, and about
    # one whose hotkeys the portal was about to refuse.
    #
    # **What that costs**, said plainly: a start-up that fails above this line
    # puts nothing in the panel at all, so with no terminal it is invisible.
    # That is the same gap the model load and the bus connection have (see the
    # comment above the bus), and GitHub issue #43 did not close it: that ticket
    # made this icon the place Tersio says it has no cleanup key, and a state
    # the icon reports is a state that needs the icon to exist. What covers the
    # stretch above this line is still the notification card, which is why the
    # card was kept when the icon arrived.
    #
    # `build` never raises: a desktop with no tray is a line in the log and a
    # Tersio that dictates exactly as it did before this ticket.
    #
    # It is built *inside* the block whose ``finally`` owns the teardown,
    # because the build is two real D-Bus round trips: a Ctrl+C or a logout
    # landing in them is a BaseException that `build`'s own catch does not
    # hold, and outside this block it would skip the whole of `_shut_down` —
    # microphone open, focus guard started (wave review 2026-08-27, finding 3).
    tray_icon = None
    try:
        # Ready to take a dictation, so the slow import the first cleanup would
        # otherwise wait for starts now, on a thread of its own (#599).
        load_anthropic_ahead(cfg)
        # The profile window (GitHub issue #352): nothing is drawn until the
        # menu entry is chosen, and it reads the tray's own cleanup state.
        # The history is a second part of the same window (GitHub issue #475).
        # It copies through the desktop's own clipboard on this loop, and is
        # told of every dictation the log takes so a list on screen stays
        # current.  The record it reads is the one the dictations are written to.
        history = history_window.HistoryPart(
            loop=asyncio.get_running_loop(),
            # Only the clipboard call is handed over, not the whole delivery.
            copy=lambda text: delivery.copy(text),
            # The one marker the box and the thumbs-down key use, so a press
            # here and a key press on the same dictation cannot both write.
            marker=marker,
            player=playback,
            # The one state the dictation writes, so Play is refused while a
            # dictation records (#548).
            recording=recording,
        )
        # Told of a dictation when it has ended, and of a judgment (an edit made
        # in the box) when it is written.
        dictation.logged_listeners.append(history.logged)
        marker.judged_listeners.append(history.logged)
        profiles = profile_window.build(
            cleanup=cleanup_state, running=cfg, history=history
        )

        def open_history() -> None:
            # The tray menu's History entry: it opens the profile window on its
            # History page, the same ``history`` part whose ``player=`` and
            # ``recording=`` are handed over above.  A named function rather
            # than a lambda inside the ``tray.build(`` call, so the History
            # entry's one line of work has a name and a place of its own.
            profiles.open_history()

        # The tray's profile list (GitHub issue #353), over the file these
        # settings came from, which is the one the next dictation re-reads.
        profile_list = None if cfg.source is None else tray.ProfileList(cfg.source)
        tray_icon = await tray.build(
            bus,
            pause=pause,
            stop=stop.set,
            cleanup=cleanup_state,
            ask=cleanup.current,
            missing_hotkeys=missing_hotkeys,
            recheck_missing=desktop.recheck_missing_hotkeys,
            open_mirror=mirror.open_mirror,
            open_profiles=profiles.open,
            open_history=open_history,
            ask_to_quit=profiles.ask_to_quit,
            profiles=profile_list,
            microphone=microphone,
            card_failure=card_failure,
            paste_guard=paste_guard,
            recording=recording,
            finish=dictation.finish_from_tray,
            # Whether the words about a missing key name the revision key too
            # (GitHub issue #639): only while it is switched on.
            revision_key=cfg.revision_key,
            # *Set up cleanup…* (GitHub issue #699): the desktop's terminal, and
            # the card that gives the command to copy when none can be opened.
            open_terminal=desktop.open_terminal,
            say=notifier.say,
            # Off the event loop: git can take seconds, and the hotkeys are live.
            version=await asyncio.to_thread(lambda: version.running_version()),
        )
        await stop.wait()  # until Quit, or interrupted
    finally:
        # The whole teardown, in one call, and the same one the two portal
        # branches above take (GitHub issue #90).  It names what this shutdown
        # is losing before it lets anything go — whatever ended the run, Ctrl+C,
        # a cancellation or Quit, a dictation still inside the pipeline is lost
        # and the log is where it is named — and it never waits for that
        # pipeline.  What waits, and where, is :func:`_report_and_shut_down`'s
        # docstring and :func:`_shut_down`'s.
        await _report_and_shut_down(
            dictation=dictation,
            notifier=notifier,
            release=release,
            recorder=recorder,
            focus=focus,
            tray_icon=tray_icon,
            fallback_stop=_fallback_stop,
        )
    return EXIT_OK


async def _report_and_shut_down(
    *,
    dictation: "Dictation | None",
    notifier: Notifier,
    release: "Callable[[], None]",
    recorder: Recorder,
    focus: Focus,
    tray_icon: "tray.Tray | None" = None,
    fallback_stop: "Callable[[], Awaitable[None]] | None" = None,
) -> None:
    """Name what this shutdown is taking with it, then let everything go.

    The one way out of :func:`_serve`, used by all three of its exits (GitHub
    issue #90).  Two of them — a portal that never answered and a portal that
    refused — used to call :func:`_shut_down` and nothing else, so a dictation
    caught by either was cleared with no line in the log and no card on screen:
    exactly the silence GitHub issue #69 exists to end, on a road it had not
    been carried down.

    **A press really can land there.**  The signal handler is installed and the
    portal session set before the two further round trips ``ListShortcuts`` and
    ``BindShortcuts`` make, and a fresh session already receives presses of
    shortcuts earlier runs registered (``CLAUDE.md`` § Traps).  So the window is
    two D-Bus calls wide, and inside it :class:`Dictation` exists, the
    microphone can be open and a dictation can be in flight.

    *dictation* is ``None`` for the part of start-up above where it is built —
    a portal that refused :meth:`tersio.desktop.Delivery.start` gets that far
    and no further.  There is nothing to report then, and nothing that could
    have been recorded.

    The report itself keeps the shape GitHub issue #69 gave it and #79 added to:
    synchronous, so a report of a loss can never quietly become a wait for a
    rescue (``tests/test_shutdown_names_what_it_loses.py``), and its own failure
    never costs the release below it.  The waiting is the card's alone, and it is
    bounded by the notifier's own short call timeout —
    :mod:`tersio.notify`'s ``_CALL_TIMEOUT_S`` — rather than by a second bound
    written here, because one bound in two places is two bounds that drift.

    What is new is only *where* the card waits: it is handed to
    :func:`_shut_down` for its own slot in the order rather than being awaited
    in front of the whole teardown (GitHub issue #91).  GitHub issue #43 gave
    Tersio a surface for saying it is not well and this message did **not**
    move there: the icon is a state that lasts, and a dictation lost by a
    shutdown is news that happens once, to a panel that is going away in the
    same second.
    """
    notice: str | None = None
    if dictation is not None:
        # The teardown's rule — every step announces its own failure and none of
        # them stops the next — held from the outside, because this is the one
        # step that is not inside :func:`_shut_down`.
        try:
            notice = dictation.report_lost_dictations()
        except Exception:
            logger.exception("the loss report itself failed; releasing anyway")
            notice = None
        # The newest dictation of the run has no successor to settle it, so its
        # fifth judgment is filed here (GitHub issue #102).  Off the loop: it is
        # a disk write.  Its failure is announced and costs nothing below.
        try:
            await asyncio.to_thread(dictation.marker.settle_at_shutdown)
        except Exception:
            logger.exception("the last dictation's judgment could not be filed")
    await _shut_down(
        release,
        recorder,
        focus,
        tray_icon,
        fallback_stop=fallback_stop,
        # A card that stays, not a six-second one: Tersio is on its way out, so
        # a card that expires is one the user may never be looking at, and the
        # news outlives the process by as long as it takes to say the sentence
        # again (GitHub issue #79).
        announce=None if notice is None else functools.partial(notifier.stay, notice),
    )


async def _shut_down(
    release: "Callable[[], None]",
    recorder: Recorder,
    focus: Focus,
    tray_icon: "tray.Tray | None" = None,
    announce: "Callable[[], Awaitable[object]] | None" = None,
    fallback_stop: "Callable[[], Awaitable[None]] | None" = None,
) -> None:
    """Release the tray, the focus guard and the microphone, then the bus.

    With one thing to say on the way past, between the last of those and the
    bus: see *announce* below.

    Every step announces its own failure and none of them stops the next: this
    runs while Tersio is already on its way out, and a tidy-up that raises
    would leave the rest of the tidying undone.

    **The order is not a preference.**  The tray icon lives on the bus, so it
    has to come off the panel before the bus is disconnected — otherwise the
    panel is left holding a registration for a name that has gone, which on
    the panel it was measured on is an icon that stays on screen doing nothing
    until the panel notices.

    *release* is :func:`run`'s one-shot bus disconnect rather than the bus
    itself (GitHub issue #80).  This function is still what lets the connection
    go on every path that reaches it, and the order above is why; what the
    one-shot buys is that :func:`run` can also let it go on the paths that never
    get here — a cancellation during the start-up prune, an exception out of one
    of the constructors — without those two releases becoming two disconnects.

    *tray_icon* is ``None`` on the two start-up paths that reach this before the
    tray exists: a portal that refused the keyboard, and a portal that never
    answered.

    *announce* is the shutdown's loss card, and it is awaited **here, in the
    middle of the order** rather than in front of it (GitHub issue #91).  It has
    to precede the release, because the notifier speaks over the bus the release
    disconnects.  It must not precede the microphone: the card is bounded by the
    notifier's own call timeout — up to two seconds against a notification
    service that has stopped answering — and until this ticket that was two
    seconds with the microphone still open, the focus guard still started and the
    icon still in the panel, on a Tersio the user has just asked to go away.
    Nothing about the card changed; only where in the queue it waits.

    It is ``None`` on every shutdown that lost nothing, which is nearly all of
    them.  A card that fails is logged and the release still happens, for the
    same reason no other step here stops the next one.
    """
    # Each step is a thunk, made only inside the loop's own ``try`` — so the
    # promise above holds by structure, not by the accident that today's three
    # calls happen to be async and cannot raise while the tuple is built.
    steps: "tuple[tuple[str, Callable[[], Awaitable[object]] | None], ...]" = (
        ("the microphone fallback card", fallback_stop),
        ("the tray icon", None if tray_icon is None else tray_icon.close),
        ("the focus guard", focus.close),
        ("the microphone", lambda: asyncio.to_thread(recorder.close)),
    )
    for name, shut in steps:
        if shut is None:
            continue
        try:
            await shut()
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "could not release %s cleanly: %s", name, exception_text(exc)
            )
    # ``finally`` rather than plain sequence, so the card can never be the
    # reason the bus is left connected — including when the failure is a second
    # cancellation, which is not an ``Exception`` and walks through the
    # ``except``.  :func:`run`'s own ``finally`` would catch that too; this is
    # the same belt and braces the card had before it moved here.
    try:
        if announce is not None:
            await announce()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "could not put the shutdown's loss on screen: %s", exception_text(exc)
        )
    finally:
        release()


__all__ = [
    "EXIT_ALREADY_RUNNING",
    "EXIT_FAILURE",
    "EXIT_OK",
    "EXIT_PORTAL_TIMEOUT",
    "MODE_BY_SHORTCUT",
    "Dictation",
    "run",
]
