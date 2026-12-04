"""The box: where a finished dictation goes, and what the user copies from.

Until GitHub issue #41 a dictation ended by being pasted into whatever window
had focus.  It ends here now.  The sign (:mod:`tersio.overlay`)
becomes a box holding **one text** — whichever mode was asked for — the
language Whisper heard, how sure it was, and a button that copies.  Press copy
and the box closes, so the ``Ctrl+V`` that follows goes into the window the
user was in all along.

Since GitHub issue #42 the text is **editable** and the copy keys copy it
(``Ctrl+C``, ``Ctrl+Insert``, ``Super+C``, ``Ctrl+KP_Insert`` and the Copy key
— one gesture, ``tersio/desktop/copykeys.py``), and
every dictation leaves the box with one of five judgments recorded against it.
The edit field is the cheapest data the tuning loop will ever get: the user was
going to fix the sentence anyway, and fixing it here instead of in the document
is the only difference between a fix that is kept and one that is not.

**Nothing Tersio produces lands in a window on its own any more.**  That is the
point of the ticket rather than a side effect of it: the whole class of
wrong-window accidents disappears, and the user reads every dictation before it
goes anywhere.  Pasting survives as a setting
(:attr:`tersio.config.Config.paste_into_focused_window`), off by default, and
turning it on puts :class:`tersio.present.PastingPresenter` back in this
object's place — focus guard and all, unchanged.

Why one text and not two
------------------------
Showing the raw and the cleaned side by side was considered and rejected on
2026-08-23.  The log keeps both regardless, so comparing them is a later
reading with fresh eyes rather than a judgment made mid-sentence.  Two texts
would ask the user to weigh two sentences per dictation for information that is
already written down.

Why the language line is there
------------------------------
When the detecting model hears Swedish as English the words are **destroyed**
rather than mislabelled — *"Stäng fönstret"* came back as *"Sting from Stutt"*
(GitHub issue #34).  Without the language on screen that is a mystery; with it,
it is a diagnosis.  The confidence matters as much as the language: that
failure was at 0.79, higher than a harmless mislabel measured at 0.41, so a
confident wrong guess is the dangerous kind and the number is what shows it.

Nothing new is measured for it.  Both values come off the same transcription
the log already records, carried here on
:class:`tersio.present.FinishedDictation`.

Why a dictation can arrive marked
---------------------------------
The cleanup is told not to change numbers and does it anyway: *halv tre* came
back as *halv tio*, a fluent sentence with a wrong hour in it (GitHub issue
#24).  So the numbers in the raw transcription are compared with the numbers in
what came back — mechanically, by :mod:`tersio.quantities` — and a dictation
whose numbers moved arrives here carrying
:attr:`tersio.present.FinishedDictation.numbers_changed`.  The box says
:data:`NUMBERS_CHANGED` and changes **nothing** else: same text, same buttons,
same road out.

That it only marks is Nicklas's decision of 2026-08-23 rather than a limit of
what could be built.  Refusing would have delivered nonsense in the founding
case, whose raw text was already broken, and a cleanup that is never allowed to
be wrong leaves the eval loop nothing to learn from.

**A second mark says the language was substituted** (:data:`SUBSTITUTED`,
GitHub issue #101).  The dictation was first heard as a language the user does
not allow and was heard again as one they do, so the words on screen are a
second hearing rather than the first.

The number on the language line is then the trap, and the answer is the same
one #24 gave: **mark, never decide, and never tidy the evidence.**  It stays the
delivered language's own score — Swedish at 15% where the refused German guess
had 80% — rather than being rescaled to Swedish's 94% share of the allowed set.
**Why rescaling is the defect rather than the tidy-up lives in one place**,
:func:`tersio.route.best_allowed`, which is where the number is chosen.  What
belongs here is what only the box knows: the mark says whose score it is, so a
small number reads as evidence rather than as a broken box.

**A dictation can carry both marks**, and :func:`marks` is the one place they
are put together.

The box holds the keyboard, and gives it back when it goes down
---------------------------------------------------------------
**This reverses the rule that stood here until GitHub issue #42**, and the
reversal is the ticket's, not a shortcut taken while building it.  What stood
here said the box must *never* take the keyboard: copying was a click, the
surface used the sign's own ``KeyboardMode.NONE``, and a box that took focus
would take it from the window the ``Ctrl+V`` is meant for.

That rule was written for a box with a button and no edit field.  This box has
one, typing needs keys, and there is no version of the ticket where the box
takes no keyboard — so the rule is replaced rather than worked around:

    The box holds the keyboard while it is up, and **gives it back when it goes
    down**.  The sign never holds it at all.

Three things follow, and each is a bug if it is undone:

* **The sign keeps** ``KeyboardMode.NONE``.  ``_bottom_window`` in
  ``tersio/desktop/layershell.py`` is one function serving both surfaces, so it still
  sets ``NONE`` for both and only the **box** raises its own mode as it appears.
  A sign that took the keyboard would take it during every dictation, for no
  reason at all.
* **Drop to** ``NONE`` **before closing, then close.**  Destroying a
  keyboard-holding layer surface and dropping its interactivity are both roads
  by which a compositor gives the focus back, and the second is the more
  explicit of the two.  Doing both costs one call.
* **Never** ``EXCLUSIVE`` **on two surfaces at once.**  On at least one
  compositor an exclusive layer surface anywhere on the system blocks focus
  restoration entirely.  The box is the only surface that may ever ask.

**Measured where, and where not** — per compositor, so it is written beside the
drawing, in ``tersio/desktop/layershell.py``'s docstring.  A compositor that misbehaves here is a measurement
to record, not a reason to revert this.

What the copy keys do (``Ctrl+C`` and the others)
-------------------------------------------------
* **Nothing selected** — copies the whole of what is in the field and closes the
  box.  It is a second way to press :data:`COPY`, not a second behaviour: every
  rule the button has applies unchanged, including *a copy that failed never
  closes the box*.
* **Something selected** — copies the selection and **leaves the box open**.
  The user took a piece and is not finished.  That is recorded
  (:meth:`tersio.verdict.Marker.took_part`) and is deliberately **not** one of
  the judgments below.

Five judgments, and every dictation ends in one
-----------------------------------------------
GitHub issue #42, and the reason milestone 1 exists.  :mod:`tersio.verdict`
owns the vocabulary and the rules; what this module owes it is the truth about
what the user did:

* copied unchanged → :data:`~tersio.emplog.VERDICT_COPIED`;
* changed and then copied → :data:`~tersio.emplog.VERDICT_EDITED`, with the
  sentence;
* thumbs-down, from :data:`WRONG` or from ``Ctrl+Alt+B`` →
  :data:`~tersio.emplog.VERDICT_WRONG`;
* replaced by a newer dictation, or thrown away with :data:`DISMISS` →
  :data:`~tersio.emplog.VERDICT_UNJUDGED`;
* never put in a box at all (pasted, or put on the clipboard by another road)
  → :data:`~tersio.emplog.VERDICT_NEVER_SHOWN`, which is not this module's to
  file: :class:`tersio.daemon._DeliveryNotingPresenter` decides it.

**Dismiss is an absence rather than a thumbs-down.**  The user said *throw this
away*; they did not say the dictation was wrong, and recording a bad mark they
never made would teach the eval loop something untrue.

**A judgment needs the log line it points at**, and that line arrives a moment
*after* the box does (:meth:`BoxPresenter.recorded`).  The gap is human-sized —
a notification round trip of up to two seconds, then the log write and the
recording — so a press inside it is a quick user rather than a fault.  The
judgment is **held and written the moment the line exists**
(:meth:`BoxPresenter._write_what_was_waiting`); nothing is guessed, because it
is the box's own dictation either way, and nothing is dropped.

Failure
-------
**Never at the cost of a dictation**, the same rule the overlay runs on and for
the same reason: the box lives inside Tersio rather than beside it.

* A machine that cannot draw one gets a :class:`BoxPresenter` with no drawing
  at all, and every dictation reaches the user by clipboard with the one line
  that says so (:data:`BOX_FAILED`).  :func:`build` never raises.
* A drawing that falls over mid-show degrades to the same road — and the show
  is **confirmed** across the thread boundary (:data:`SHOW_TIMEOUT_S`), so a
  draw that fails on the GTK thread, or a GTK loop that has stopped answering,
  takes it too rather than being logged as a delivered dictation nobody can
  see (GitHub issue #82).
* **A copy that failed never closes the box.**  At that moment the box is the
  only place the text is, so taking it down because a button was pressed —
  when the press achieved nothing — is how the sentence would be lost.  The
  user is told instead (:data:`COPY_FAILED`) and the box stays up to try again.

Three buttons, because one was a trap
-------------------------------------
The rule above has a corner (GitHub issue #86).  A clipboard that is missing
rather than momentarily busy — no ``wl-copy`` on the machine — fails *every*
press, so the box that must not close never closes, and at the time there was
no keyboard on the box to reach it with either.  The box then sat in the corner
for the rest of the session.

So there is a second button, :data:`DISMISS`, and it is the deliberate way out
the rule leaves room for: it says *throw this away*, which a failed copy never
said.  It is the user's own decision rather than a guess made on their behalf,
which is the whole difference.

The third is :data:`WRONG` (GitHub issue #42), and it says something neither of
the others does: this dictation was wrong and I am not going to fix it.  It
takes the box down, because the user has said they do not want the text.

**Dismissal does not go near the event loop.**  Taking a window down is one
call to the drawing, safe from any thread, so :meth:`BoxPresenter._dismiss`
runs on the spot on the drawing's own thread.  That is not a shortcut: it means
the way out still works during shutdown, which is the one moment the copy
button's road back to the loop is gone (GitHub issue #83, below).

How tall it gets
----------------
A ten-minute dictation is thousands of characters, and a wrapping label with no
maximum grows up past the top of the screen, where
an oversized layer surface is at the compositor's mercy.  So the text area is
capped at :data:`MAX_TEXT_HEIGHT_PX` and scrolls beyond it — the whole
dictation is still there, and the box stays a box.

A press that cannot be answered
-------------------------------
The copy button crosses from the drawing's thread back onto Tersio's event loop
(:meth:`BoxPresenter._buttons`), and during Quit that road closes in three
stages.  Only the last of them used to be noticed: a **closed** loop refuses the
crossing and was logged, while a loop that has *stopped but not yet closed*
accepted the work and never ran it, and a copy already in flight was cancelled
without a word.  All three ended the same way for the user — press copy, watch
the box vanish with the process, lose the sentence — and two of the three said
nothing at all (GitHub issue #83, measured on this machine, Python 3.13).

Each of the three now leaves a line: the loop is asked whether it can still take
work *before* a coroutine is made for it, the crossing's ``RuntimeError`` is
still caught, and the future is watched so a cancelled copy is heard from too.
Nothing more than a line is possible — every road to the user runs through the
same loop that has just gone — and the second button above is what the user has
left at that moment.

Why this one speaks for itself
------------------------------
:mod:`tersio.present` states the rule that a presenter reports and the pipeline
speaks, once, for the whole dictation.  :meth:`BoxPresenter.present` keeps it —
it says nothing.  The **copy button** is the exception, and it has to be: the
press happens minutes later, long after that dictation's one statement was
made and its line written.  There is no pipeline left to speak for it.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import threading
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from tersio import road
from tersio.emplog import (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
)
from tersio.exception_text import exception_text
from tersio.present import Delivered, to_clipboard
from tersio.verdict import Marker

if TYPE_CHECKING:
    from collections.abc import Callable
    from concurrent.futures import Future

    from tersio.desktop import Delivery
    from tersio.notify import Notifier
    from tersio.present import FinishedDictation

logger = logging.getLogger(__name__)

#: What the copy button says.
COPY = "Copy"

#: What the second button says.  A word rather than a cross, because the
#: buttons sit side by side and the user is choosing between them: *copy this*,
#: *throw this away*, *this was wrong*.  A bare ✕ beside a worded button reads
#: as decoration until it is pressed once.
DISMISS = "Dismiss"

#: What the thumbs-down button says (GitHub issue #42).  A word for the reason
#: :data:`DISMISS` is one, and this word rather than a thumb: the three buttons
#: are read together and a picture among two words is the one nobody reads.
#: It means *this dictation was wrong and I am not going to fix it*, which is a
#: different sentence from *throw this away*.
WRONG = "Wrong"

#: What the user is told when there is no box and the text went to the
#: clipboard instead.  It names where the text is first, because that is what
#: the user is standing there waiting for; Tersio's own breakage is the second
#: half of the line and is said out loud rather than swallowed.
BOX_FAILED = "Tersio could not show the box — your text is on the clipboard, press Ctrl+V"

#: How long a dictation waits for its box to really be on screen before taking
#: the clipboard road instead.  On a live desktop the confirmation is one idle
#: dispatch — milliseconds; the bound exists for a GTK loop that is wedged or
#: gone, where waiting for ever would be a dictation lost in silence (GitHub
#: issue #82).  A draw already under way when it runs out is waited for once
#: more, so the longest a dictation waits is twice this (:class:`ShowTicket`).
SHOW_TIMEOUT_S = 2.0

#: What the user is told when the copy button reached a clipboard that refused
#: the text.  It says where the text still *is*, because the box is deliberately
#: left on screen — see "Failure" above.  It names the other button too: a
#: clipboard that is missing rather than busy refuses every press, and without
#: that half of the line the user is told to keep trying something that cannot
#: work (GitHub issue #86).
COPY_FAILED = (
    "The clipboard refused the text — it is still in the box, try copy again "
    "or dismiss it"
)

#: What the box says when the number-and-time guard fired: the cleanup returned
#: a number, time or amount that is not the one Whisper heard (GitHub issue
#: #24, :mod:`tersio.quantities`).
#:
#: **It is a caution, not a refusal.**  The text is delivered exactly as it
#: would have been, both buttons work, and the only difference is this line.
#: Nicklas decided that on 2026-08-23: in the founding case the raw text was
#: already broken — *halv trea* is a malformed *halv tre* — so refusing would
#: have delivered nonsense instead of a wrong hour, and a cleanup that is never
#: allowed to be wrong is a cleanup the eval loop can never learn from.
#:
#: It names what to do rather than what happened, because the user is reading it
#: with the sentence right above it: the whole action is to look at the numbers.
NUMBERS_CHANGED = "⚠ The numbers changed — check them against what you said"

#: What the box says when the recording peaked under the pipeline's quiet
#: threshold (:data:`tersio.pipeline.QUIET_PEAK`, GitHub issue #135).  The words
#: may be missing or wrong because the microphone was too quiet, not because of
#: how they were spoken.  It says where the level is raised in words and names
#: no control: Tersio has never seen this user's mixer, and never changes it.
#: A caution, not a refusal, the same shape as :data:`NUMBERS_CHANGED`.
TOO_QUIET = (
    "⚠ The microphone was too quiet — words may be missing. "
    "Raise its level in the system's sound settings"
)

#: What the box says when the microphone disappeared mid-dictation and the
#: recorder kept only what came before (GitHub issue #245).  The text is
#: delivered as before; the note says the end of it was never captured.
MICROPHONE_LOST = (
    "⚠ The microphone disappeared — this dictation is cut short "
    "after {seconds:.1f} s"
)

#: What the box says when this dictation was first heard as a language the user
#: does not allow, and was heard again as one they do (GitHub issue #101,
#: :mod:`tersio.route`).  ``{first}`` is the guess that was refused and
#: ``{delivered}`` is the language the text below it is in, both named the way
#: :func:`mark_language_name` names them (#196).
#:
#: **It is a caution, not a refusal**, the same shape as
#: :data:`NUMBERS_CHANGED`: the text is delivered exactly as it would have been,
#: every button works, and the only difference is this line.
#:
#: It names the score on purpose.  The percentage on the line below is the
#: delivered language's **own** score and is deliberately not rescaled
#: (:func:`tersio.route.best_allowed`), so it is routinely small — 15% where the
#: refused guess had 80% — and a small number with no explanation reads as a
#: broken box rather than as evidence.  Saying whose score it is turns it back
#: into the thing worth reading.
SUBSTITUTED = (
    "⚠ Heard as {first} first, not one of your languages — check the words. "
    "The score below is for {delivered}."
)

#: How tall the box's text may get before it scrolls, in pixels.  Roughly ten
#: lines at the box's own font and width, which is a long dictation rather than
#: a short one; past that the text scrolls and the box stops growing.
#:
#: A cap rather than an ellipsis: the box is the only place the dictation is
#: until it is copied, so hiding the end of it with no way to reach it would be
#: throwing a sentence away to keep a window tidy.  Scrolling reaches the end
#: of it with the pointer alone, which is what a box drawn on a machine with no
#: working keyboard grant still has.
MAX_TEXT_HEIGHT_PX = 200

#: What the language line says when Whisper reported no language at all.
#: ``None`` means *the model said nothing*, never *English* — the same
#: "unknown is not Swedish" asymmetry :mod:`tersio.route` and
#: the focus guard in :mod:`tersio.desktop` runs on.
UNKNOWN_LANGUAGE = "Language unknown"

#: The two languages Tersio has a name for, because they are the two it has
#: cleanup prompts for (``tersio/cleanup.py``).  Whisper reports dozens more,
#: and one of those shows its code instead: a code is worse than a name and far
#: better than nothing, since it still says the dictation was not heard as the
#: language the user spoke.
LANGUAGE_NAMES = {
    "sv": "Swedish",
    "en": "English",
}


#: What :meth:`BoxPresenter.present` calls when the box it is about to show
#: leaves the screen, read from the context the presenter is awaited in.
#:
#: GitHub issue #263.  A cap-ended dictation's key swallows its next press only
#: while that dictation's box is up, so the daemon needs to hear the moment this
#: box is copied, dismissed or replaced — and the box has no other way to know
#: which dictation it is showing, because :class:`~tersio.present.FinishedDictation`
#: is the pipeline's and carries nothing of the daemon's.  A context variable
#: rather than another argument for the reason
#: :data:`tersio.shortcuts.START_GENERATION` is one: the presenter is called
#: from deep inside the pipeline by code that must not learn about the swallow,
#: and a task copies the context it is created in.  ``None`` — every dictation
#: but a cap ending's — means nobody is waiting to hear.
#:
#: The callable runs on whichever thread takes the box down (the event loop, the
#: drawing's GTK thread, the mark key's worker).  On every road that closes a box
#: (:meth:`BoxPresenter._close`) it runs **while the presenter's lock is held**;
#: on the road where a newer box replaces this one, :meth:`BoxPresenter.present`
#: calls it just after releasing the lock.  Either way it must hand the work to
#: the loop and return.
WHEN_THE_BOX_LEAVES: "ContextVar[Callable[[], None] | None]" = ContextVar(
    "tersio_when_the_box_leaves", default=None
)


def _why_the_loop_cannot_take_it(loop: asyncio.AbstractEventLoop) -> str | None:
    """Name the reason Tersio's event loop would not run this, or ``None``.

    Two states, and the second is the one that was invisible until GitHub issue
    #83.  ``run_coroutine_threadsafe`` refuses a **closed** loop loudly, with a
    ``RuntimeError`` — but a loop that has been *stopped* and not yet closed
    accepts the work and simply never runs it.  Measured on this machine on
    Python 3.13: ``accepted, no RuntimeError, done=False``.  During Quit that
    window is where a copy press disappears without a sound.

    Asked from the drawing's thread while the loop runs on another, so the
    answer is a moment old by the time it is used.  That is why the crossing
    below still catches ``RuntimeError`` as well: this narrows the silence, it
    does not close it.
    """
    if loop.is_closed():
        return "Tersio's event loop is closed"
    if not loop.is_running():
        return "Tersio's event loop has stopped"
    return None


class BoxError(RuntimeError):
    """The box cannot be drawn on this desktop.

    Carries the fix in its message, the way :class:`tersio.overlay.OverlayError`
    does: this is the failure a user meets on a machine missing one system
    package, and a stack trace does not tell them which.
    """


def language_name(language: str) -> str:
    """A language code as a word, or the code itself where there is no word.

    The language line uses this one.  The substitution mark names the refused
    language, and the delivered one, through :func:`mark_language_name` instead
    (GitHub issues #109 and #196), which reads the same :data:`LANGUAGE_NAMES`
    table, so a language both name is called *Swedish* in one and never *sv* in
    the other.
    """
    return LANGUAGE_NAMES.get(language.strip().lower(), language)


def mark_language_name(language: str) -> str:
    """A language as the substitution mark's sentence wants it, in either slot.

    The refused language is by definition one the user does not allow, so it is
    rarely one :data:`LANGUAGE_NAMES` holds, and the delivered one can be any
    allowed language, named or not.  Printing a bare code in either slot would
    name one language as a word and the other as a code in one sentence (GitHub
    issues #109 and #196).  So a language with a name is named, and any other
    is called *another language* with the code in brackets, which reads as a
    technical aside.  Nothing is invented: Whisper's hundred names are not in
    the table.  The log keeps the raw code either way.
    """
    name = LANGUAGE_NAMES.get(language.strip().lower())
    return name if name is not None else f"another language ({language})"


def describe_language(
    language: str | None,
    confidence: float | None,
    target_language: str | None = None,
) -> str:
    """The one line under the text: what was heard, and how sure.

    Written for someone reading it at nine in the morning, so ``sv`` becomes
    *Swedish* where there is a name for it.  The confidence is a whole
    percentage — the number is there to separate a confident wrong guess from a
    hesitant one, and two decimal places do not help with that.

    A missing confidence is left out rather than filled in.  The Swedish model
    is locked to its language and reports none, and printing *0% sure* for that
    would read as the opposite of what happened.

    **On a substituted dictation this is still the delivered language and its
    own score** (GitHub issue #101).  It is not rescaled to the allowed set and
    nothing here knows a substitution happened; :data:`SUBSTITUTED` is the
    separate line that says so.

    **A translation names both ends** (GitHub issue #298): given a
    *target_language* the line reads *Swedish → English*, and the score that
    follows is still the language *heard*.  The target is only ever passed for a
    dictation whose delivered text is a translation, so a fallback to the raw
    Swedish says *Swedish* as it always did.
    """
    if language is None:
        return UNKNOWN_LANGUAGE
    name = language_name(language)
    if target_language is not None:
        name = f"{name} → {language_name(target_language)}"
    if confidence is None:
        return name
    return f"{name} · {round(confidence * 100)}% sure"


def marks(dictation: "FinishedDictation") -> str | None:
    """Every caution this dictation has earned, as one block, or ``None``.

    The drawing takes one *mark*, and four things can put a line in it: a
    language that was substituted (GitHub issue #101), the number-and-time guard
    (GitHub issue #24), a recording too quiet to trust (GitHub issue #135) and a
    microphone lost mid-recording (GitHub issue #245).  A dictation can earn
    several — a German guess replaced by Swedish, cleaned by the Swedish prompt,
    whose numbers then moved — so they are joined rather than one of them
    winning.  Which ones apply is decided in :func:`_cautions`.

    **The substitution comes first.**  It is the most fundamental: it says
    these may be the wrong words altogether, where the number guard says two of
    the right words may be wrong.

    ``None`` when there is nothing to say, which is nearly every dictation.  An
    empty string would draw an empty row and make an unmarked box taller than it
    was before marks existed.
    """
    return _mark_of(_cautions(dictation))


def _mark_of(cautions: list[tuple[str, str]]) -> str | None:
    """The box texts of *cautions* as one block, or ``None`` when there are none."""
    return "\n".join(text for _name, text in cautions) or None


def _cautions(dictation: "FinishedDictation") -> list[tuple[str, str]]:
    """Each caution this dictation carries, as ``(log name, box text)``.

    The one place that decides which cautions apply, so the box and the log
    line :meth:`BoxPresenter.present` writes cannot disagree (GitHub issue
    #348: the log once called every caution *the numbers changed*).  The order
    is the box's, and :func:`marks` says why.  ``numbers_changed`` of ``None``
    (the guard never ran) and ``False`` (it ran and found nothing) both mean
    no caution here.
    """
    cautions: list[tuple[str, str]] = []
    if dictation.substituted_from is not None:
        cautions.append((
            "language substituted",
            SUBSTITUTED.format(
                first=mark_language_name(dictation.substituted_from),
                delivered=(
                    UNKNOWN_LANGUAGE
                    if dictation.language is None
                    else mark_language_name(dictation.language)
                ),
            ),
        ))
    if dictation.numbers_changed:
        cautions.append(("numbers changed", NUMBERS_CHANGED))
    if dictation.too_quiet:
        cautions.append(("too quiet", TOO_QUIET))
    if dictation.microphone_lost_after_s is not None:
        cautions.append((
            "microphone lost",
            MICROPHONE_LOST.format(seconds=dictation.microphone_lost_after_s),
        ))
    return cautions


@dataclass(frozen=True)
class Buttons:
    """What each of the box's gestures does, handed to the drawing as one thing.

    The drawing calls one of these from **its own thread** when the user
    presses.  None of them returns anything: everything a press needs was
    decided when the box was shown, except the one thing only the drawing can
    know — what is in the edit field right now.

    One object rather than one argument per button, which is what let GitHub
    issue #42 add a third button and a second copying gesture without every
    drawing in the repository changing shape.

    Attributes
    ----------
    copy:
        Put the box's text on the clipboard, and close the box if it landed.
        Called with **what is in the field now**, which is the whole point of
        the edit field: an unchanged text is a plain copy, and a changed one is
        a correction the log keeps (GitHub issue #42).  A copy key with nothing
        selected calls this, exactly as the button does.
    take_part:
        Put a **selection** on the clipboard and leave the box up.  A copy key
        (``Ctrl+C`` and the others) with something selected, which is what
        everyone's hands already expect.
        Not a judgment: the user took a piece and is not finished.
    wrong:
        Thumbs-down.  This dictation was wrong and the user is not going to fix
        it, so the box goes down.
    dismiss:
        Throw this box away without copying.  See "Three buttons, because one
        was a trap" in the module docstring for why this exists and why it is
        the one press that does not need Tersio's event loop.
    gone:
        Not a press: the drawing's report that **it** took this box down, with
        nobody having pressed anything.  The one road is a restore that failed
        (``GtkBox._standing_restore``, GitHub issues #228 and #281): an abandoned
        show over this box could not put it back, so the window went down with
        the sentence in it.  Without the report the presenter goes on believing
        the box stands, and a cap-ended dictation's key stays swallowed.  Like
        ``dismiss`` it needs no event loop to take effect.  Defaults to doing
        nothing, so a drawing that never takes a box down on its own need not
        know it exists.
    """

    copy: "Callable[[str], None]"
    take_part: "Callable[[str], None]"
    wrong: "Callable[[], None]"
    dismiss: "Callable[[], None]"
    gone: "Callable[[], None]" = lambda: None


class ShowTicket:
    """One show's agreement between the presenter that waits and the drawing.

    GitHub issue #103.  The presenter waits a bounded time for a box to be on
    screen and, when the wait runs out, rolls its box number back and takes the
    clipboard road.  A GTK thread that was merely slow used to draw the box
    anyway: over the box standing on screen, stamped with a number neither
    button accepts, and — since issue #42 — holding the keyboard exclusively,
    so the user could not type into any other window.

    **The decision is made here, where the giving-up and the drawing meet.**
    The drawing must :meth:`claim` the ticket before it touches the window, and
    a show the presenter has given up on is refused.  Nothing is drawn and
    nothing takes the keyboard, so the standing box keeps its sentence and its
    working buttons, and the text the user was told is on the clipboard is not
    also on screen in a box that refuses every press.  Chosen over giving the
    keyboard back after a late draw because that needs a second place that
    drops the keyboard, and the box's keyboard rules (``tests/test_box.py``)
    allow exactly one that asks and one that gives back.

    Claiming, finishing and giving up are all decided under one lock, so every
    draw ends one of two ways.  A draw not yet claimed is refused whole.  A draw
    already claimed when the wait runs out is waited for once more, because it
    is usually on screen within a few GTK calls — but if it is *still*
    unfinished then, the ticket is abandoned all the same, and :meth:`finish`
    tells the drawing so when it eventually ends: **the drawing undoes itself**.
    With no box standing it takes itself down and gives the keyboard back; with
    one standing it puts that box's text, note, mark and buttons back, so the
    sentence the user had not copied is not lost (issue #228).  Either way no
    box is left holding the keyboard under a show the presenter rolled back,
    however slow the GTK thread is.  **The same undo runs when the draw ends
    ``shown=False``** — it raised partway (issue #244) — whether or not the
    presenter gave up.  And a standing box the drawing cannot read is not drawn
    over at all: the ticket is finished ``shown=False`` without a pixel changing
    (issue #259), so the presenter's clipboard road carries the new text.
    Thread-safe: the
    drawing's side runs on the GTK thread and the waiting side off the event
    loop.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._claimed = False
        self._abandoned = False
        self._shown = False

    def claim(self) -> bool:
        """Called on the drawing's thread before it touches the window.

        ``False`` means the presenter gave up on this show: draw nothing.
        """
        with self._lock:
            if self._abandoned:
                return False
            self._claimed = True
            return True

    def finish(self, shown: bool) -> bool:
        """Called on the drawing's thread when the draw ended, either way.

        Answers whether the presenter still wants the box.  ``False`` means it
        gave up while this draw was under way.  The drawing then undoes it — and
        undoes it the same way when *shown* is ``False``: when
        a box was standing it puts that box's text, note, mark and buttons back
        and leaves the window and the keyboard as they were (GitHub issue #228);
        when none was, it takes the box down, which also gives the keyboard back
        (GitHub issue #220).
        """
        with self._lock:
            self._shown = shown
            self._done.set()
            return not self._abandoned

    def confirm(self, timeout: float) -> bool:
        """Wait up to *timeout* seconds and say whether the box came up.

        Gives up on the show if the draw has not ended by the second wait — see
        the class docstring.  Blocks, so it is called off the event loop.
        """
        if not self._done.wait(timeout):
            with self._lock:
                if not self._claimed:
                    self._abandoned = True
                    return False
            self._done.wait(timeout)
        with self._lock:
            if not self._done.is_set():
                self._abandoned = True
                return False
            return self._shown


class Box(Protocol):
    """The drawing, reduced to the two things this module needs.

    Both are synchronous and both must be cheap — they are called from the
    event loop that serves D-Bus, and anything that waits there stops the
    hotkeys answering.  :class:`tersio.desktop.layershell.GtkBox` satisfies that by
    queueing the work for the GTK thread and returning immediately.
    """

    def show(
        self, text: str, note: str, buttons: Buttons, *, mark: str | None = None
    ) -> "Callable[[float], bool]":
        """Put *text* in the corner with *note* under it, replacing any box.

        *text* goes into a field the user may **edit** before copying (GitHub
        issue #42), which is why :attr:`Buttons.copy` is called with a string:
        only the drawing knows what is in that field when the press happens.

        *buttons* is what this box's presses do (:class:`Buttons`), called from
        the drawing's own thread.

        *mark* is a caution about the text itself, or ``None`` for the ordinary
        dictation that needs none — today only :data:`NUMBERS_CHANGED` (GitHub
        issue #24).  It is a separate argument rather than more of *note*
        because the two are drawn differently on purpose: *note* is background
        the user may ignore, and a mark is the one thing on the box they are
        being asked to read.  Keyword-only and defaulted, so a drawing that
        predates the mark is a loud failure at the call rather than a silent
        one at the screen.

        Returns a **confirmation**: a callable that waits up to the given
        number of seconds and answers whether the box really came up.  A drawing
        makes it from a :class:`ShowTicket`, and **a confirmation that times out
        must also see to it that the draw, if it has not begun, never happens**
        — a late box would hold the keyboard with buttons nobody accepts
        (GitHub issue #103).  The
        drawing happens on another thread after ``show`` has returned, and a
        caller that took the queueing for the drawing logged dictations as
        delivered while the screen showed nothing (GitHub issue #82).  The
        confirmation blocks, so it is called off the event loop
        (``asyncio.to_thread``), never on it.
        """
        ...

    def hide(self) -> None:
        """Take the box off screen.  Harmless when there is none.

        Safe from **any** thread, not only the event loop: the dismiss button
        reaches it from the drawing's own thread, which is what lets the way
        out survive a shutdown (GitHub issue #86).
        """
        ...


def _import_box() -> "type[Box]":
    """Import and return the class that actually draws.

    A module-level function on purpose, and in the same shape as
    :func:`tersio.overlay._import_sign` and
    :func:`tersio.audio._import_sounddevice`: the tests replace it, so
    everything below is driven without GTK, without a compositor and without
    anything appearing on anybody's screen.

    **The failure is a missing system package, not a missing Python one.**
    ``gi`` is Debian's ``python3-gi`` and the layer-shell binding is
    ``gir1.2-gtk4layershell-1.0``; neither arrives with ``pip install``.  A
    missing typelib surfaces from ``gi.require_version`` as ``ValueError`` and
    from the import itself as ``ImportError``, and a missing shared library as
    ``OSError`` — all three become one :class:`BoxError` carrying the command
    that fixes it.
    """
    try:
        from tersio.desktop import box_surface  # noqa: PLC0415

        GtkBox = box_surface()
    except (ImportError, OSError, ValueError) as exc:
        raise BoxError(
            f"the box cannot be drawn: {exc}. Tersio needs GTK's Python bindings "
            f"and gtk4-layer-shell from the system, and the virtual environment has "
            f"to be able to see them. {road.cannot_draw_remedy()}"
        ) from exc

    return GtkBox


class BoxPresenter:
    """Shows the finished dictation, and hands it over when the button is pressed.

    It is the presenter Tersio ships by default from GitHub issue #41 onwards,
    and it sits where :class:`tersio.present.PastingPresenter` used to — inside
    :class:`tersio.overlay.OverlayPresenter`, which still owns the sign.

    Parameters
    ----------
    delivery:
        The clipboard (:class:`tersio.desktop.Delivery`).  **Only the
        clipboard**: this presenter never sends a keystroke, and the one method
        of that object it ever calls is ``copy``.
    notifier:
        Where a failed copy is said.  See "Why this one speaks for itself".
    box:
        The drawing, or ``None`` on a machine that could not make one — in
        which case every dictation goes to the clipboard with
        :data:`BOX_FAILED`.
    marker:
        Where a judgment is written and which dictation is being judged
        (:class:`tersio.verdict.Marker`).  **The same object the mark hotkey
        holds**, so ``Ctrl+Alt+B`` and the box's own buttons can never disagree
        about what is under discussion — the divergence GitHub issue #42 was
        chartered to remove.  ``None`` builds one, which is a box whose
        judgments nothing else can see; only a test should ever want that.
    """

    def __init__(
        self,
        *,
        delivery: "Delivery",
        notifier: "Notifier",
        box: Box | None,
        marker: "Marker | None" = None,
    ) -> None:
        self._delivery = delivery
        self._notifier = notifier
        self._box = box
        self._marker = marker if marker is not None else Marker()
        #: Which box is on screen, counted up on every :meth:`present`.  A copy
        #: closes the box **only if it is still the one it belongs to** — see
        #: :meth:`_copy`.
        self._on_screen = 0
        #: Guards :attr:`_on_screen`'s writes, :attr:`_standing`, :attr:`_stamp`,
        #: :attr:`_refused_close` and the marker's registration of this box,
        #: **as one group**; :attr:`_awaiting_stamp` is set with them under it
        #: and cleared by :meth:`recorded`, which runs only on the loop.  :meth:`_close` reaches
        #: them from the event loop, from the GTK thread (dismiss) and from the
        #: mark key's worker thread (through the marker), while :meth:`present`
        #: and :meth:`recorded` write them on the loop (GitHub issue #104).
        #: Reentrant for one reason: :meth:`_dismiss` and :meth:`_roll_back`
        #: hold it across a check-then-close and call :meth:`_close`, which
        #: takes it again (issues #175, #184).  The marker does **not** re-enter
        #: it — ``Marker.mark`` calls the closer outside its own lock.
        #: **Never held across an ``await``**, and the close needs no event
        #: loop, so it still works after the loop has gone (issue #86).  Lock
        #: order: this one, then the marker's own.  Tested by
        #: ``tests/test_box_close_fixes.py`` (issue #183).
        self._lock = threading.RLock()
        #: Whether a confirmed box is standing — set on a confirmed show,
        #: cleared in :meth:`_close`, both under :attr:`_lock`.  One reader,
        #: :meth:`_take_down_what_may_yet_appear`, still reads it without the
        #: lock and tolerates staleness in both directions.
        self._standing = False
        #: The number of an older box whose close arrived after :meth:`present`
        #: had numbered a newer one, and was refused for that reason — or
        #: ``None``.  If the newer show then fails the counter rolls back to
        #: that older box, and the close it was refused must be carried out
        #: then (:meth:`_roll_back`), or a box already judged stays on screen
        #: and registered with the marker (GitHub issue #184).  Under
        #: :attr:`_lock`.
        self._refused_close: int | None = None
        #: The log line the standing box's dictation was written as, or ``None``
        #: while it is not known — which is every moment before
        #: :meth:`recorded` and every moment with no box up.  It is what a
        #: judgment points at, and a press without one records nothing rather
        #: than pointing a judgment at the wrong dictation.
        self._stamp: str | None = None
        #: The judgment a press made before :attr:`_stamp` was known, held until
        #: it is — ``(verdict, edited_text)``, or ``None``.  See
        #: :meth:`_write_what_was_waiting` for why there is at most one.
        #: Whether the ``recorded`` that arrives next belongs to a dictation
        #: **this** presenter put in the box.  ``recorded`` is told every
        #: dictation the pipeline logs, including ones that never came here —
        #: any dictation that took the clipboard road because the box could not
        #: be drawn, which reaches ``recorded`` without ever calling this
        #: class's ``present``.  (A stranded dictation was the routine case
        #: until GitHub issue #152: it now comes here like any other while
        #: pasting is off, and while it is on there is no box at all.)  Guarding
        #: on ``_standing`` alone was not enough, because that says *a* box is
        #: up rather than *this dictation's* box: an earlier box still on screen
        #: made the later dictation steal its stamp, and the user's copy was
        #: then filed against a sentence they never saw.  Found by the review of
        #: ``4c5af35..HEAD``, where #55 turned that from a failure road into the
        #: routine one.
        self._awaiting_stamp = False
        self._pending: tuple[str, str | None] | None = None
        #: What to call when the standing box leaves the screen, taken from
        #: :data:`WHEN_THE_BOX_LEAVES` as that box was shown — or ``None``.
        #: Set with :attr:`_standing` on a confirmed show and emptied with it in
        #: :meth:`_close`, both under :attr:`_lock`; a box that never came up
        #: never touches it (GitHub issue #263).
        self._when_it_leaves: "Callable[[], None] | None" = None
        #: The same wait for a selection taken with ``Ctrl+C``, which is a flag
        #: rather than a judgment because taking a piece is not one.
        self._part_pending = False

    async def listening(self) -> None:
        """Nothing here — the sign is the overlay's."""
        logger.debug("listening")

    async def transcribing(self) -> None:
        """Nothing here, for the same reason as :meth:`listening`."""
        logger.debug("transcribing")

    async def cleaning(self) -> None:
        """Nothing here, for the same reason as :meth:`listening`."""
        logger.debug("cleaning")

    async def present(self, dictation: "FinishedDictation") -> Delivered:
        """Put the finished dictation in the box, and say where it went.

        Nothing is pasted and **nothing is copied yet**.  A box that wrote the
        clipboard on sight would overwrite whatever the user had put there to
        paste next, for a dictation they may never copy at all — which is what
        ``GLOSSARY.md``'s *unjudged* names.

        The loop is captured here rather than at build time because this is the
        only place it is certain to be running, and the button needs a way back
        to it from the GTK thread.

        **The box this one replaces is recorded unjudged**, once the new one is
        really up.  One box at a time is the ticket's own answer: stacking them
        turns the screen into a queue of chores, and refusing a dictation while
        a box is open means Tersio stops working because the user did not tidy
        up.  So the replaced dictation gets the honest absence
        (:data:`~tersio.emplog.VERDICT_UNJUDGED`) rather than nothing at all.

        **Only when the new box really appeared**, because a show that failed
        leaves the old one standing and still judgeable — and only when nothing
        has been judged for it, which is what stops a copy still crossing back
        from the drawing's thread being overwritten by an absence
        (:meth:`tersio.verdict.Marker.claim`).
        """
        text = dictation.text
        if self._box is None:
            # A machine that could not draw one. Said at build time already, so
            # this is quiet — but the user still has to be told where their
            # text is, every time, which is what the failure line does.
            return await to_clipboard(text, self._delivery, failure=BOX_FAILED)

        note = describe_language(
            dictation.language, dictation.confidence, dictation.target_language
        )
        # Every caution's whole effect on the user's dictation, and it stops
        # here: nothing below reads it, so no road out of this method can change
        # because of it (GitHub issues #24 and #101).
        # The log line below names the same cautions, from the same list
        # (GitHub issue #348).
        cautions = _cautions(dictation)
        mark = _mark_of(cautions)
        caution_names = [name for name, _text in cautions]
        when_it_leaves = WHEN_THE_BOX_LEAVES.get()
        loop = asyncio.get_running_loop()
        # `_on_screen` moves **before** the confirmation is awaited and moves
        # **back** if the box never appeared.  Both halves matter (GitHub
        # issue #82).  Forward first: awaiting the confirmation yields the
        # loop, so a stale copy queued against the *previous* box can run
        # inside that window — it must already read as stale, or it would take
        # the incoming box down.  Back on failure: a failed show must not
        # strand the box still on screen with a number its own button can
        # never match.  `present` is serialised by the pipeline lock, so no
        # second dictation can interleave with the rollback itself.
        with self._lock:
            which = self._on_screen + 1
            self._on_screen = which
        # Read before anything moves, and used only if the new box really came
        # up: on every failure road below the old box is still the one on
        # screen, and judging it there would take a sentence out of the record
        # that is still sitting in front of the user.
        replaced = self._stamp if self._standing else None
        try:
            confirm = self._box.show(
                text, note, self._buttons(text, loop, which), mark=mark
            )
            shown = await asyncio.to_thread(confirm, SHOW_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001
            if not self._roll_back(which):
                self._take_down_what_may_yet_appear()
            logger.error(
                "the box could not be shown (%s) — putting the text on the "
                "clipboard instead",
                exception_text(exc),
            )
            return await to_clipboard(text, self._delivery, failure=BOX_FAILED)
        if not shown:
            # The drawing failed on its own thread, or the GTK loop is not
            # answering.  Before the confirmation existed this case was logged
            # as a delivered dictation while the screen showed nothing — the
            # exact silence `reached` exists to prevent (GitHub issue #82).
            if not self._roll_back(which):
                self._take_down_what_may_yet_appear()
            logger.error(
                "the box did not appear within %.0f s — putting the text on "
                "the clipboard instead",
                SHOW_TIMEOUT_S,
            )
            return await to_clipboard(text, self._delivery, failure=BOX_FAILED)
        logger.info(
            "showing %d characters in the box (%s)%s",
            len(text),
            note,
            (
                " — cautions: " + ", ".join(caution_names)
                if caution_names
                else ""
            ),
        )
        with self._lock:
            self._refused_close = None
            self._standing = True
            self._awaiting_stamp = True
            # The new box's own line is not known until :meth:`recorded`, and
            # until then a press on it records nothing rather than pointing a
            # judgment at the dictation it replaced.
            self._stamp = None
            # Not ``showing(None)``: that means *no box*, and would let
            # ``Ctrl+Alt+B`` fall through to the dictation this one just
            # replaced.  There is a box; nobody can name it yet (GitHub issue
            # #42, tightened by the spec review of ``4c5af35..HEAD``).
            self._marker.box_opening()
            # The box this one replaces has left the screen: whoever was waiting
            # to hear it is told, and the new box's waiter takes the slot
            # (GitHub issue #263).  Empty if that box was already closed.
            departed, self._when_it_leaves = self._when_it_leaves, when_it_leaves
        self._tell_it_left(departed)
        if replaced is not None:
            # Off the loop, like every other write to that file: the loop is
            # what serves D-Bus, and a synchronous write on a stalled
            # filesystem would stop both dictation hotkeys answering.
            await asyncio.to_thread(self._marker.judge, replaced, VERDICT_UNJUDGED)
        return Delivered(pasted=False, boxed=True)

    @staticmethod
    def _tell_it_left(when_it_leaves: "Callable[[], None] | None") -> None:
        """Call what was waiting for a box to leave, and never let it raise.

        It runs where a box is being taken down, and a failure there must not
        cost the close or the copy that caused it.  Logged, not swallowed: a
        swallow that is never forgotten is a key that stays dead.
        """
        if when_it_leaves is None:
            return
        try:
            when_it_leaves()
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "could not tell the daemon the box had left: %s",
                exception_text(exc),
            )

    def _roll_back(self, which: int) -> bool:
        """Undo the numbering of box *which*, whose show did not come up.

        Says whether it took the box now on screen down, because a close that
        was refused while *which* was being shown is carried out here: the
        older box was judged and meant to come down, and the refusal was only
        about the newer box that has just failed to appear (GitHub issue #184).
        A close's hide is queued behind any draw still pending, so the caller
        has nothing further to hide when this answers ``True``.
        """
        with self._lock:
            self._on_screen = which - 1
            if self._refused_close != which - 1:
                return False
            self._refused_close = None
            self._close(which - 1)
            return True

    def _take_down_what_may_yet_appear(self) -> None:
        """Hide the box whose draw may still be queued behind a timed-out show.

        A confirmation that timed out proves the box was not up *yet* — not
        that it never will be.  A GTK thread that was merely slow puts it up
        after the rollback, stamped with a number neither button will accept
        any more: copy refuses ("stale"), dismiss refuses ("a newer dictation's
        box"), so the only way out is :data:`DISMISS` — and that box is a box
        the user never asked for.  The box would otherwise sit in the corner
        for the rest of the session: the exact trap the dismiss button was
        added for (GitHub issue #86), reopened one level down.  ``hide()`` is queued on the same GTK thread *behind* the
        pending draw, so it takes down whatever lands; on a drawing that never
        answers it is a no-op by its own contract.  Found by the wave review of
        ``42e7f45..HEAD``, 2026-08-27.

        **Only when no confirmed box is standing.**  A standing box holds a
        sentence nobody has copied, and its buttons work again the moment the
        counter rolls back (GitHub issue #82) — hiding would throw that
        sentence away to clean up after a box that may never come.  That used to
        leave a late draw over a standing box unclosable, and holding the
        keyboard.  Since GitHub issue #103 a late draw that had not begun is
        refused by the drawing itself (:class:`ShowTicket`), so there is nothing
        here to take down and the standing box is untouched.  Since issue #220 a
        draw that had begun and outlasted both waits undoes *itself* when it
        ends (:meth:`ShowTicket.finish` tells it).  With no box standing it
        takes itself down, which gives the keyboard back.  With one standing
        (issue #228) it puts that box's text, note, mark and buttons back over
        what the draw wrote, so the standing box is whole again and nothing is
        lost; the late box's own text is the only thing dropped.
        """
        if self._standing:
            return
        try:
            self._box.hide()
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the late box could not be taken down either (%s)", exception_text(exc)
            )

    async def ended(self) -> None:
        """This dictation produced nothing — and the last box stays where it is.

        Taking it down here would throw away a sentence the user has not copied
        yet because a key was pressed by accident afterwards.  The box is
        replaced by the *next dictation's text*, never by the next dictation's
        failure.
        """
        logger.debug("ended with nothing to show")

    async def recorded(self, stamp: str | None) -> None:
        """Which log line the box on screen belongs to.

        A judgment is a second log line pointing at the first
        (:mod:`tersio.present`, "Why the log timestamp arrives separately"), so
        this is the link every press below needs.  GitHub issue #42 is where it
        acquired a reader.

        **Only when a box is actually standing.**  Every presented dictation is
        told this, the ones that took the clipboard road because no box could be
        drawn included — and telling the marker that a box is showing one of
        those would put ``Ctrl+Alt+B`` onto a dictation with nothing on screen,
        which is the divergence this ticket exists to close rather than a new
        way to reopen it.

        ``None`` means the log write failed.  It is stored as ``None`` rather
        than ignored: a judgment pointing at nothing is worse than none, and
        leaving the previous dictation's stamp in place would point it at the
        wrong line.
        """
        logger.debug("this dictation was recorded as %s", stamp)
        if not self._awaiting_stamp:
            # A dictation that never came through this presenter's ``present``.
            # Everything below belongs to the box's own dictation: the stamp,
            # any judgment held for it, and the note that a piece was taken.
            # Claiming any of it here files the user's next press against a
            # sentence that was never on screen (see :attr:`_awaiting_stamp`).
            logger.debug("%s never reached the box — nothing here is its", stamp)
            return
        self._awaiting_stamp = False
        if self._part_pending:
            # A ``Ctrl+C`` on a selection, taken before the line existed.  It is
            # not a judgment and does not end anything, so it is simply noted
            # now (GitHub issue #42's amendment).
            self._part_pending = False
            self._marker.took_part(stamp)
        await self._write_what_was_waiting(stamp)
        with self._lock:
            if not self._standing:
                return
            self._stamp = stamp
            # The close is bound to *this* box, so one that arrives late from
            # the mark key's thread cannot take down a newer one (issue #104).
            self._marker.showing(
                stamp, close=functools.partial(self._close, self._on_screen)
            )

    # ------------------------------------------------------------------
    # The buttons
    # ------------------------------------------------------------------

    def _buttons(
        self, text: str, loop: asyncio.AbstractEventLoop, which: int
    ) -> Buttons:
        """Make the plain callables the drawing calls from its own thread.

        The drawing knows nothing about coroutines or about Tersio's event
        loop, and it must not: everything it can do is press one of these.

        **Copying has to cross back onto the loop**, because the clipboard is
        reached by a coroutine.  ``run_coroutine_threadsafe`` is the one way to
        do that from another thread, and it is the same crossing
        :func:`tersio.pipeline._sync_notify` makes for the log writer.  During
        shutdown that crossing fails in three different ways and every one of
        them now leaves a line — see "A press that cannot be answered" in the
        module docstring.  Thumbs-down crosses the same way: its judgment is a
        disk write, and a disk write does not belong on the thread that draws.

        **Dismiss does not**, and that is what makes it the way out that still
        works when the loop has gone.  Its own judgment does cross, and is the
        one thing about dismiss that a shutdown can take: the box still comes
        down.

        *text* is what the box was shown with.  A copy is given what is in the
        field **now**, and the two being different is the whole of
        :data:`~tersio.emplog.VERDICT_EDITED`.

        **Each of these reads** :attr:`_stamp` **from the drawing's thread
        without a lock**, exactly as they already read ``_on_screen``: the value
        may be a moment old, and both readers tolerate that.  Too old means the
        judgment is held for the line that is about to exist
        (:meth:`_judge`); it can never name the wrong dictation, because this
        box's stamp is only ever written by its own :meth:`recorded`.
        """

        def copy(current: str) -> None:
            # Claimed here, on the drawing's thread, before the press crosses
            # onto the loop: a dictation finishing inside that crossing would
            # otherwise file this box's judgment as an absence first, and the
            # copy the user really made would arrive to find it already judged
            # (:meth:`tersio.verdict.Marker.claim`).
            stamp = self._stamp
            claimed = self._marker.claim(stamp)
            if not self._cross(
                loop,
                lambda: self._copy(text, current, which, stamp, claimed=claimed),
                what="the copy button",
                advice="dismiss the box or select the text in it",
            ) and claimed:
                self._marker.release(stamp)

        def take_part(selection: str) -> None:
            # No claim and no judgment: taking a piece says the user is not
            # finished, and the box stays up for whatever they do next.
            self._cross(
                loop,
                lambda: self._take_part(selection, self._stamp),
                what="the copy key",
                advice="the box is still up and its text is still in it",
            )

        def wrong() -> None:
            stamp = self._stamp
            claimed = self._marker.claim(stamp)
            if not self._cross(
                loop,
                lambda: self._wrong(which, stamp, claimed=claimed),
                what="the thumbs-down button",
                advice="the box can still be dismissed",
            ) and claimed:
                self._marker.release(stamp)

        def dismiss() -> None:
            self._dismiss(which, loop)

        def gone() -> None:
            self._taken_down_by_the_drawing(which, loop)

        return Buttons(
            copy=copy,
            take_part=take_part,
            wrong=wrong,
            dismiss=dismiss,
            gone=gone,
        )

    def _cross(
        self,
        loop: asyncio.AbstractEventLoop,
        make_work: "Callable[[], object]",
        *,
        what: str,
        advice: str,
    ) -> bool:
        """Hand one press back to Tersio's event loop.  Answers whether it went.

        The one crossing every press but dismiss makes, written once so that
        the three ways it fails during shutdown are answered the same way for
        all of them (GitHub issue #83).  *what* names the press and *advice*
        says what is left to try, because "the copy did not happen" and "there
        is nothing you can do about it" are different pieces of news.
        """
        gone = _why_the_loop_cannot_take_it(loop)
        if gone is not None:
            # Asked *before* the coroutine is made, so there is no unawaited
            # coroutine left to be complained about later by a
            # ``RuntimeWarning`` nobody can trace back to a button.
            logger.error(
                "%s was pressed but %s — nothing happened. Tersio is shutting "
                "down; %s",
                what,
                gone,
                advice,
            )
            return False
        work = make_work()
        try:
            future = asyncio.run_coroutine_threadsafe(work, loop)  # type: ignore[arg-type]
        except RuntimeError as exc:
            # The loop closed between the question above and this line.  Two
            # statements wide, and nothing here can make it narrower.
            work.close()  # type: ignore[attr-defined]
            logger.error(
                "%s was pressed but Tersio's event loop is gone (%s) — nothing "
                "happened",
                what,
                exception_text(exc),
            )
            return False
        future.add_done_callback(self._copy_landed)
        return True

    def _copy_landed(self, future: "Future[None]") -> None:
        """What became of a press that really was handed to the loop.

        Called by the future itself, on whichever thread finished it.  The
        ordinary end is nothing to say: the press's own method has already
        spoken for every outcome it can see.  What none of them can see is
        being **cancelled** — which is what Tersio's own shutdown does to work
        still in flight, and which arrives as ``CancelledError`` rather than as
        an exception their ``except Exception`` would catch (GitHub issue #83).

        One callback for every press rather than one each: what it has to say
        is the same sentence whichever button was pressed, and the press that
        can lose a *sentence* by being cancelled is the copy.
        """
        if future.cancelled():
            logger.error(
                "a press was still being made when Tersio shut down — if it was "
                "a copy, the text was not copied"
            )
            return
        exc = future.exception()
        if exc is not None:
            logger.error("the press could not be finished: %s", exception_text(exc))

    def _dismiss(self, which: int, loop: asyncio.AbstractEventLoop) -> None:
        """The user threw this box away.  Take it down and copy nothing.

        Runs on the drawing's own thread, on the spot — see "Three buttons,
        because one was a trap" in the module docstring.  The **taking down**
        is what has to survive a shutdown and it still does: it is one call to
        the drawing and needs nothing from Tersio's event loop.

        The judgment does need the loop, because it is a disk write.  It is
        attempted after the box is already down, and a loop that has gone costs
        the record rather than the way out.  Recording it as
        :data:`~tersio.emplog.VERDICT_UNJUDGED` rather than as a thumbs-down is
        deliberate: the user said *throw this away*, which is not the same
        sentence as *this was wrong*, and a bad mark they never made would
        teach the eval loop something untrue.

        *which* names the box the press came from, for the reason
        :meth:`_copy` has one: a dictation that finished between the press
        being dispatched and this running has put a **new** text in the box,
        and taking that one down would throw away a sentence nobody asked to
        lose.  The user dismissed the box they were looking at, and that box is
        being replaced regardless.
        """
        # The check and the close are one step, under the lock `present` numbers
        # a new box under: a dictation finishing between the two would have its
        # box hidden by a press meant for the one it replaced (GitHub issues
        # #175 and #184).  `_close(which)` repeats the check, which is what
        # makes it safe to call at all; this one only decides what to log and
        # which stamp to file against.
        with self._lock:
            if which != self._on_screen:
                logger.info(
                    "the dismiss button was pressed on a box a newer dictation "
                    "had already replaced — the newer one stays up"
                )
                return
            stamp = self._stamp
            logger.info("the box was dismissed without being copied")
            self._close(which)
        self._file_unjudged(
            stamp,
            loop,
            what="the dismiss button",
            advice="the box is down and this dictation stays unjudged in the log",
        )

    def _taken_down_by_the_drawing(
        self, which: int, loop: asyncio.AbstractEventLoop
    ) -> None:
        """The drawing took box *which* down itself.  Make the presenter agree.

        GitHub issue #281.  Called from the drawing's thread when an abandoned
        show could not be undone and the window it had been trying to put back
        went down instead.  Nobody pressed anything, so there is no button's
        bookkeeping to lean on: this is the one place that closes the box, tells
        whoever waits for it to leave (a cap-ended dictation's key, issue #263)
        and files the dictation as unjudged, exactly as a dismiss does.

        **It may arrive before or after the presenter has rolled the failed show
        back.**  The draw and the presenter's wait race, and the report is made
        from inside the draw.  Before the rollback, ``_on_screen`` already
        names the failed show, so :meth:`_close` refuses this as stale and
        remembers it (``_refused_close``); :meth:`_roll_back`, which every road
        that reaches this report ends in, then carries the close out.  After the
        rollback it closes the box directly.
        """
        logger.error(
            "the box was taken down by the drawing, not by the user — its "
            "restore after an abandoned show failed"
        )
        with self._lock:
            stamp = self._stamp
            self._close(which)
        self._file_unjudged(
            stamp,
            loop,
            what="the drawing taking the box down",
            advice="the box is down and this dictation stays unjudged in the log",
        )

    def _file_unjudged(
        self,
        stamp: "str | None",
        loop: asyncio.AbstractEventLoop,
        *,
        what: str,
        advice: str,
    ) -> None:
        """Record that a box went down with no judgment on its dictation.

        Held when the dictation's log line does not exist yet, exactly as a copy
        in the same window is — see :meth:`_judge`.  Otherwise it crosses to the
        loop for the disk write, and a loop that has gone costs the record, not
        the box coming down.
        """
        if stamp is None:
            self._pending = (VERDICT_UNJUDGED, None)
            return
        if self._marker.claim(stamp) and not self._cross(
            loop,
            lambda: self._file(stamp, VERDICT_UNJUDGED),
            what=what,
            advice=advice,
        ):
            self._marker.release(stamp)

    async def _copy(
        self,
        text: str,
        current: str,
        which: int,
        stamp: str | None,
        *,
        claimed: bool,
    ) -> None:
        """Put what is in the box on the clipboard, and close it if that landed.

        **The order is the whole of it.**  The clipboard first, the close only
        after — see "Failure" in the module docstring.

        *text* is what the box was shown with and *current* is what is in the
        field now.  **The clipboard gets** *current*: the user pressed copy
        while looking at the sentence they had just edited, and handing over the
        one before it would be the one thing they cannot have meant.  Whether
        the two differ is what separates the two copying judgments, and it is
        an exact comparison — a change of one character is a change.

        *which* names the box the press came from.  Between the press and the
        clipboard answering there is a round trip to ``wl-copy``, and a
        dictation finishing inside it puts a **new** text in the box — closing
        then would take a sentence off screen that nobody has copied.  Narrow,
        and free to rule out.  The copy itself always stands: the press was
        about that text and that text is now on the clipboard.

        **A copy that failed gives its claim back**, so pressing again once the
        clipboard is working records the judgment it was going to.
        """
        try:
            await self._delivery.copy(current)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the clipboard refused the text (%s) — the box is staying open",
                exception_text(exc),
            )
            if claimed:
                self._marker.release(stamp)
            await self._say(COPY_FAILED)
            return
        edited = current != text
        logger.info(
            "%d characters copied from the box%s",
            len(current),
            " after being edited" if edited else "",
        )
        await self._judge(
            stamp,
            VERDICT_EDITED if edited else VERDICT_COPIED,
            edited_text=current if edited else None,
            claimed=claimed,
            what="the copy button",
        )
        if which != self._on_screen:
            logger.info(
                "a newer dictation reached the box while that copy was being "
                "made — the copy stands and the box stays up"
            )
            return
        self._close()

    async def _take_part(self, selection: str, stamp: str | None) -> None:
        """Put a selection on the clipboard, and leave everything else alone.

        ``Ctrl+C`` with something selected.  No judgment and no close: the user
        took a piece and is not finished, which is what everyone's hands already
        expect of the gesture.

        It is still **noted** against the dictation
        (:meth:`tersio.verdict.Marker.took_part`), because a dictation used in
        pieces and then replaced would otherwise be counted a plain
        :data:`~tersio.emplog.VERDICT_UNJUDGED` — which reads as inattention
        when it was nothing of the kind, and the eval loop would be miscounting
        its own denominator.  The note is a flag under a lock, so it is cheap
        enough to make on the loop.
        """
        try:
            await self._delivery.copy(selection)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the clipboard refused the selection (%s) — the box is staying open",
                exception_text(exc),
            )
            await self._say(COPY_FAILED)
            return
        logger.info("%d characters copied from a selection in the box", len(selection))
        if stamp is None:
            self._part_pending = True
            return
        self._marker.took_part(stamp)

    async def _wrong(self, which: int, stamp: str | None, *, claimed: bool) -> None:
        """Thumbs-down from the button: record it, then take the box down.

        The record first and the box after, so a judgment that could not be
        written does not also take the sentence off the screen — the same order
        the mark hotkey runs in (:meth:`tersio.verdict.Marker.mark`).

        The box goes down either way, because the user has said they do not want
        this text.  That is the difference between this press and *Dismiss*: the
        text is thrown away by both, and only this one says why.
        """
        await self._judge(
            stamp, VERDICT_WRONG, claimed=claimed, what="the thumbs-down button"
        )
        if which != self._on_screen:
            logger.info(
                "the thumbs-down was pressed on a box a newer dictation had "
                "already replaced — the newer one stays up"
            )
            return
        self._close()

    async def _judge(
        self,
        stamp: str | None,
        verdict: str,
        *,
        claimed: bool,
        what: str,
        edited_text: str | None = None,
    ) -> None:
        """Write one judgment for the box, off the loop, and never raise.

        **A press can arrive before the dictation has a log line**, and the
        window is human-sized rather than theoretical: between the box going up
        and :meth:`recorded` there is a notification round trip of up to two
        seconds, then the log write and the recording (:mod:`tersio.pipeline`).
        A press in there is an ordinary press by a quick user, not a fault, so
        the judgment is **kept and written the moment the line exists** rather
        than dropped.  Nothing is guessed: it is the box's own dictation either
        way, and the gesture does everything else it would have done.

        A judgment that could not be claimed for any *other* reason has already
        been made for that dictation, which is the copy race
        (:meth:`tersio.verdict.Marker.claim`) and is said out loud.
        """
        if stamp is None:
            self._pending = (verdict, edited_text)
            logger.info(
                "%s was pressed on a dictation whose log line is not written "
                "yet — the judgment is held until it is",
                what,
            )
            return
        if not claimed:
            logger.error(
                "%s was pressed on a dictation that is already judged — the "
                "gesture worked and no second judgment was recorded",
                what,
            )
            return
        await asyncio.to_thread(
            self._marker.write, stamp, verdict, edited_text=edited_text
        )

    async def _file(self, stamp: str | None, verdict: str) -> None:
        """One already-claimed judgment with no gesture of its own to report."""
        await asyncio.to_thread(self._marker.write, stamp, verdict)

    async def _write_what_was_waiting(self, stamp: str | None) -> None:
        """Write the judgment a press made before the log line existed.

        There is at most one: :func:`tersio.pipeline.process` calls
        :meth:`recorded` before the next dictation can reach :meth:`present`,
        so the wait can never outlive the box it belongs to.
        """
        pending = self._pending
        self._pending = None
        if pending is None:
            return
        verdict, edited_text = pending
        if not self._marker.claim(stamp):
            logger.error(
                "the judgment held for %s could not be recorded — that dictation "
                "is already judged",
                stamp,
            )
            return
        await asyncio.to_thread(
            self._marker.write, stamp, verdict, edited_text=edited_text
        )

    def _close(self, which: int | None = None) -> None:
        """Take the box down, and never let that cost the copy.

        **Three threads reach this**: the event loop (a copy), the drawing's
        GTK thread (dismiss, and a copy's press) and the mark key's worker
        thread, through the callback the marker was given.  The last one is
        why the fields are written under :attr:`_lock`, and why that callback
        is bound to the box it belongs to: *which* is that box's number, and a
        close for a box a newer dictation has already replaced does nothing —
        it must neither clear the newer box's standing flag nor hide it
        (GitHub issue #104).  ``None`` means the box on screen now, for callers
        that have checked **under the lock they still hold** — a check made
        before taking it is the gap issue #175 was about.  A close refused for
        being stale is remembered, and :meth:`_roll_back` carries it out if
        the newer box fails to appear (issue #184).  Nothing here touches the event loop, so
        the close works when the loop is stopped or closed (issue #86).

        The text is on the clipboard by the time this runs, so a window that
        will not close is the lesser of the two things — said out loud, and the
        press still counted.

        **The marker is told first**, because it is what a thumbs-down on
        ``Ctrl+Alt+B`` reads to decide whether it is judging a box or the last
        logged dictation.  A box that has gone but is still registered would
        take that key onto a sentence nobody can see.  It is also this method
        that the marker calls back into to take a judged box down, and the call
        is made outside its lock for that reason.
        """
        if self._box is None:
            return
        # The hide is inside the lock: `present` numbers the new box under the
        # same lock before queueing its show, so a close either queues its hide
        # ahead of that show or sees the newer number and does nothing.
        with self._lock:
            if which is not None and which != self._on_screen:
                logger.info(
                    "a close for box %d arrived after box %d replaced it — "
                    "the newer one stays up",
                    which,
                    self._on_screen,
                )
                if which < self._on_screen:
                    self._refused_close = which
                return
            self._standing = False
            self._stamp = None
            self._marker.showing(None)
            try:
                self._box.hide()
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "the box could not be taken off screen: %s", exception_text(exc)
                )
            # Told once, and only for the box that was really up: a stale close
            # returned above, and a second close finds the slot empty.
            departed, self._when_it_leaves = self._when_it_leaves, None
            self._tell_it_left(departed)

    async def _say(self, message: str) -> None:
        """One line to the user, and never at the cost of anything else."""
        try:
            await self._notifier.say(message)
        except Exception as exc:  # noqa: BLE001
            logger.error("could not show %r: %s", message, exception_text(exc))


def build(
    *,
    delivery: "Delivery",
    notifier: "Notifier",
    marker: "Marker | None" = None,
    drawing: Box | None = None,
) -> BoxPresenter:
    """Build the box, or a box presenter that has none.

    The one call :mod:`tersio.daemon` makes, so that "there is no box on this
    machine" is decided in this module rather than in the middle of starting up.
    **It never raises**, for the reason :func:`tersio.overlay.wrap` never does:
    a Tersio that refuses to start because it could not draw is worse than one
    that hands every dictation over by clipboard with a line saying so.

    Built at startup rather than at the first dictation, for the reason the
    keyboard grant is: a failure found now is a line in the log a user can read,
    and a failure found mid-sentence is a sentence.

    *marker* is where this box's judgments go, and it has to be **the same
    object the mark hotkey holds** — see :class:`BoxPresenter`.  ``None`` builds
    one nothing else can see.

    *drawing* is for the tests, which pass one that records instead of drawing.
    """
    if drawing is None:
        try:
            drawing = _import_box()()
        except BoxError as exc:
            logger.error(
                "%s — Tersio is starting without the box, so every dictation will "
                "go to the clipboard instead.",
                exception_text(exc),
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the box could not be built (%s) — Tersio is starting without it, "
                "so every dictation will go to the clipboard instead.",
                exception_text(exc),
            )
    return BoxPresenter(
        delivery=delivery, notifier=notifier, box=drawing, marker=marker
    )


__all__ = [
    "BOX_FAILED",
    "COPY",
    "COPY_FAILED",
    "DISMISS",
    "LANGUAGE_NAMES",
    "MAX_TEXT_HEIGHT_PX",
    "NUMBERS_CHANGED",
    "TOO_QUIET",
    "MICROPHONE_LOST",
    "SUBSTITUTED",
    "UNKNOWN_LANGUAGE",
    "WRONG",
    "Box",
    "BoxError",
    "BoxPresenter",
    "Buttons",
    "ShowTicket",
    "build",
    "describe_language",
    "language_name",
    "marks",
]
