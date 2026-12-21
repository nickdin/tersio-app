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
button's road back to the loop is gone (GitHub issue #83, below).  **Over a
revision's box standing on the box's own text it does go to the loop**: *Dismiss*
and Escape draw that text back, and that draw is the loop's (GitHub issue #636).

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
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Protocol

from tersio import road
from tersio.emplog import (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
)
from tersio.exception_text import exception_text
from tersio.loop_crossing import why_the_loop_cannot_take_it
from tersio.present import Delivered, to_clipboard
from tersio.verdict import Marker
from tersio.word_changes import WordChanges

if TYPE_CHECKING:
    from tersio.microphone_level import MicrophoneLevel
    from collections.abc import Awaitable, Callable
    from concurrent.futures import Future

    from tersio.desktop import Delivery, Window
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


@dataclass(frozen=True)
class Layout:
    """How one box is laid out, for a box that is not a dictation's.

    GitHub issue #629.  A dictation's box is drawn exactly as it always was,
    and :class:`BoxPresenter` passes no layout for one; a revision's box asks
    for a different arrangement of the same parts, and this says which.  The
    drawing decides nothing from it but what to show.

    Attributes
    ----------
    editable:
        Whether the text can be typed in.  The picked-up text at a revision's
        press cannot; a revised text can, as a dictation's can.
    wrong:
        Whether :data:`WRONG` is on the row.
    copy:
        Whether :data:`COPY` is on the row.
    field:
        The instruction field's words, under the text, or ``None`` for no
        field (spec #624 § The box).
    escape_dismisses:
        Whether Escape is handed on as :attr:`Buttons.dismiss`.  A revision's
        box, and the box of a dictation or a revised text brought back from
        under one (GitHub issue #636): a dictation's own box has never
        answered Escape, and the revision does not change dictation.
    """

    editable: bool = True
    wrong: bool = True
    copy: bool = True
    #: A revision's result only (GitHub issue #634): what differs from the
    #: picked-up text, and the instruction as heard or typed.
    changes: "WordChanges | None" = None
    instruction: str | None = None
    field: str | None = None
    escape_dismisses: bool = False
    #: **The box's one message place** (GitHub issue #635, spec #624 § The
    #: box): Tersio's own words under the text, where a revised text would have
    #: come, or ``None``.  Today refusals and failures use it.
    message: str | None = None
    #: The instruction kept in the field after a message, ``None`` for a box
    #: that keeps none.
    kept_line: str | None = None


#: The instruction field's words while the instruction is heard (spec #624
#: § The box).  The field takes typing too (GitHub issue #632).
INSTRUCTION_FIELD = "Listening. Or type the instruction"
#: A revision's stages that the field shows a moving graphic for (GitHub issue
#: #633), and the word that goes with each.  *Listening*'s is the field's
#: placeholder.
PROGRESS_LISTENING = "listening"
PROGRESS_TRANSCRIBING = "transcribing"
PROGRESS_REVISING = "revising"
PROGRESS_WORDS = {
    PROGRESS_LISTENING: INSTRUCTION_FIELD,
    PROGRESS_TRANSCRIBING: "Transcribing",
    PROGRESS_REVISING: "Revising",
}
#: Shown in the field from the first typed character (spec #624 story 21).
TYPED_INSTRUCTION_HINT = "Enter sends"
#: The note under the picked-up text at a revision's press (spec #624 story 4).
MARKED_TEXT_NOTE = "Marked text · {count} words"
#: A revision's box at the press: the picked-up text, not editable, *Dismiss*
#: only, and the instruction field.
REVISION_OPENING = Layout(
    editable=False,
    wrong=False,
    copy=False,
    field=INSTRUCTION_FIELD,
    escape_dismisses=True,
)
#: A revision's result: the revised text, editable, *Dismiss* and *Copy*
#: (spec #624 § The box: the row is the note, *Show changes*, *Dismiss*,
#: *Copy*).  :meth:`BoxPresenter.present_revision` adds what changed and the
#: instruction, which bring *Show changes* with them.
REVISION_RESULT = Layout(wrong=False, escape_dismisses=True)
#: The result's note and button (spec #624 § The box): fixed words.
CHANGES_NOTE = "{new} new or changed · {removed} removed"
SHOW_CHANGES = "Show changes"
HIDE_CHANGES = "Hide changes"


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
    #: The instruction field's three (GitHub issue #632), on a revision's box
    #: at the press only.  ``may_type`` answers on the drawing's thread whether
    #: the field takes a character now; ``typed`` is the first character
    #: accepted, with the function the flow calls from any thread when it does
    #: not take it after all; ``entered`` is Enter, with the line in the field.
    may_type: "Callable[..., bool]" = lambda _modifiers=None, paste=False: True
    typed: "Callable[..., None]" = lambda _refused=None: None
    entered: "Callable[[str], None]" = lambda _line: None
    #: A copy key with a selection in the field (GitHub issue #648).
    copy_typed: "Callable[[str], None]" = lambda _selection: None
    #: The field's line after a change the field accepted (GitHub issue #666).
    changed: "Callable[[str], None]" = lambda _line: None


@dataclass(frozen=True)
class TypedInstructionHooks:
    """What the revision's flow wants to hear from the instruction field.

    GitHub issue #632.  The ones of :class:`Buttons` of the same names, each
    called from the drawing's own thread.
    """

    may_type: "Callable[..., bool]"
    typed: "Callable[..., None]"
    entered: "Callable[[str], None]"
    changed: "Callable[[str], None]" = lambda _line: None


#: How long a revision of the box's text waits for that box's line in the record
#: before it writes its own with no pointer (GitHub issue #636).  The line is
#: written seconds after the box goes up; this is only a bound.
BOX_TEXT_LINE_WAIT_S = 15.0


@dataclass(eq=False)
class BoxTextToRevise:
    """The standing box's text, taken to be revised (GitHub issue #636).

    Read from the drawing at the revision key's press, and kept while the
    revision's box stands over the box it came from, so that Escape can bring
    that box back as it was.  **Nothing about it is judged until it is really
    gone**: replaced by the revised text or by another box, or put away.
    """

    #: What the field holds, the user's own corrections included.
    text: str
    #: Which box it was read from.
    number: int
    #: That box's line in the record, resolved by :meth:`BoxPresenter.recorded`.
    line: "asyncio.Future[str | None]"
    #: What that box was shown with: a copy is compared against this, so a
    #: corrected text brought back is still filed ``edited``.
    shown: str
    note: str
    mark: "str | None"
    layout: "Layout | None"
    #: Set once Escape or *Dismiss* has asked for the box back.
    coming_back: bool = False
    #: The window the box's text was spoken (or revised) into, read at that
    #: press (GitHub issue #711); ``None`` when it could not be read.  A revision
    #: of this text inherits it, and Escape gives it back to the box.
    window: "Window | None" = None

    @property
    def stamp(self) -> "str | None":
        """The box's line, or ``None`` while it is not written."""
        return self.line.result() if self.line.done() else None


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
    """The drawing, reduced to what this module needs: showing a box, reading
    the field's text (GitHub issue #636), and the revision's progress graphic.

    Each is synchronous and each must be cheap — they are called from the
    event loop that serves D-Bus, and anything that waits there stops the
    hotkeys answering.  :class:`tersio.desktop.layershell.GtkBox` satisfies that by
    queueing the work for the GTK thread and returning immediately.
    """

    def show(
        self,
        text: str,
        note: str,
        buttons: Buttons,
        *,
        mark: str | None = None,
        layout: "Layout | None" = None,
    ) -> "Callable[[float], bool]":
        """Put *text* in the corner with *note* under it, replacing any box.

        *layout* is a revision's arrangement of the box (:class:`Layout`,
        GitHub issue #629).  **A dictation's box is shown without one**, so a
        drawing draws it exactly as before; ``None`` means a dictation's box.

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

    def read_box_text(self) -> "Callable[[float], str | None]":
        """What is in the text field now (GitHub issue #636).

        Returns an answer to wait for, bounded, as :meth:`show` returns its
        confirmation: it gives the text, or ``None`` when no box is up or the
        drawing did not answer.  Blocks, so it is called off the event loop.
        """
        ...

    def show_progress(self, stage: "str | None", words: str) -> None:
        """Show *stage*'s moving graphic and *words* in the instruction field,
        or neither for ``None`` (GitHub issue #633).  Any thread; returns at
        once, and takes effect in the order of the calls."""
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


def _brought_back(held: "BoxTextToRevise") -> Layout:
    """The layout of a box text brought back: as it was, except that Escape now
    closes it, the second Escape (spec #624 § The revision's flow)."""
    return replace(held.layout or Layout(), escape_dismisses=True, message=None)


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
        #: The number of the box a revision opened at its press, while that box
        #: is the newest shown, or ``None`` (GitHub issue #629).  Under
        #: :attr:`_lock`.
        self._opening: int | None = None
        #: What the box on screen was shown with, ``None`` for a revision's box
        #: at the press (GitHub issue #636).  Under :attr:`_lock`.
        self._box_text_shown: "tuple[str, str, str | None, Layout | None] | None" = None
        #: The line of the box on screen, resolved by :meth:`recorded`.
        self._box_text_line: "asyncio.Future[str | None] | None" = None
        #: The text a revision's box stands over, until it is brought back or
        #: judged.  Under :attr:`_lock`.
        self._box_text_held: "BoxTextToRevise | None" = None
        #: The window the standing box's text belongs in: read at the press that
        #: began the dictation or revision, carried here with the finished text
        #: (GitHub issue #711).  ``None`` is *unknown*, never *none*.  Nothing
        #: pastes from the box yet; the Paste button reads it through
        #: :meth:`window_carried`.
        self._window_carried: "Window | None" = None
        #: Texts that were let go of before their line in the record was
        #: written: :meth:`recorded` files each ``unjudged`` when its line
        #: arrives, oldest first (GitHub issue #681).  Under :attr:`_lock`.
        self._unlined: "list[BoxTextToRevise]" = []

    def _let_go(self, held: "BoxTextToRevise") -> "str | None":
        """The one place the text under a revision's box is let go of: it is
        really gone now (GitHub issue #681).  Called under :attr:`_lock`.

        Answers the line to file ``unjudged`` now, or ``None``: the line is not
        written yet, and :meth:`recorded` files it when it is, or it never
        will be.  The caller judges **outside the lock**, through
        :meth:`_file_gone`.
        """
        if self._box_text_held is held:
            self._box_text_held = None
        if held.stamp is not None:
            return held.stamp
        if not held.line.done() and held not in self._unlined:
            self._unlined.append(held)
        return None

    def _file_gone_now(self, stamp: "str | None") -> None:
        """File *stamp* ``unjudged``, synchronously (a shutdown, or the
        drawing's thread, which crosses nothing).  Judged once: the marker
        refuses a text that already has a judgment (GitHub issue #678)."""
        if stamp is not None:
            self._marker.judge(stamp, VERDICT_UNJUDGED)

    async def _file_gone(self, stamp: "str | None") -> None:
        """:meth:`_file_gone_now`, off the event loop."""
        if stamp is not None:
            await asyncio.to_thread(self._marker.judge, stamp, VERDICT_UNJUDGED)

    async def listening(self) -> None:
        """Nothing here — the sign is the overlay's."""
        logger.debug("listening")

    async def transcribing(self) -> None:
        """Nothing here, for the same reason as :meth:`listening`."""
        logger.debug("transcribing")

    async def cleaning(self) -> None:
        """Nothing here, for the same reason as :meth:`listening`."""
        logger.debug("cleaning")

    async def translating(self) -> None:
        """Nothing here, for the same reason as :meth:`listening`."""
        logger.debug("translating")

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
        failed = await self._put_up(
            text,
            note,
            mark=mark,
            layout=None,
            buttons_for=self._buttons,
            when_it_leaves=WHEN_THE_BOX_LEAVES.get(),
            caution_names=caution_names,
            # Carried with the text, for the Paste button's ticket (#711).
            window=dictation.target_window,
        )
        if failed is not None:
            logger.error("%s — putting the text on the clipboard instead", failed)
            return await to_clipboard(text, self._delivery, failure=BOX_FAILED)
        return Delivered(pasted=False, boxed=True)

    async def open_revision(
        self,
        text: str,
        when_it_leaves: "Callable[[], None]",
        typing: "TypedInstructionHooks | None" = None,
        *,
        again: bool = False,
        box_text: "BoxTextToRevise | None" = None,
    ) -> bool:
        """Put a revision's picked-up text in the box, at the press.

        *again* is the key pressed after a message (GitHub issue #635): the
        same revision listening once more, so the box it replaces is not told
        it left.

        GitHub issue #629, spec #624 § The box: the picked-up text in full, not
        editable, the note ``Marked text · {n} words``, *Dismiss* only, and the
        instruction field.  Answers whether the box came up.

        **Nothing here is a dictation**: no line exists for this box and none
        will, so it takes no stamp, a dictation logged meanwhile cannot claim it
        (:attr:`_awaiting_stamp` stays false), and its *Dismiss* files no
        judgment.  A box that could not come up puts **nothing** on the
        clipboard: the text came from the user's own window and is still there.
        The text may also be the box's own (GitHub issue #636): then it is drawn
        back, and goes to the clipboard when that fails too (issue #677).

        Over the box's own text (*box_text*, GitHub issue #636) that text is not
        judged either: it is kept, and *Dismiss* and Escape bring its box back.

        *when_it_leaves* is called once, from whichever thread took the box
        down, when this box leaves the screen for any reason: *Dismiss*, Escape,
        a newer box replacing it.  The revision reads it as *the user walked
        away* until the instruction has been sent.
        """
        if self._box is None:
            logger.error("a revision needs the box, and this machine has none")
            return False
        if not again:
            # A new revision's box starts with no earlier one's graphic.
            self.show_revision_progress(None)
        return await self._put_up_opening(
            text, REVISION_OPENING, when_it_leaves, typing, again=again,
            box_text=box_text,
        )

    async def show_revision_message(
        self,
        text: str,
        message: str | None,
        instruction: str,
        when_it_leaves: "Callable[[], None]",
        typing: "TypedInstructionHooks",
    ) -> bool:
        """Say *message* in the revision's box (GitHub issue #635).

        The picked-up *text* stays, *instruction* is in the field and the row
        has *Dismiss* only; ``None`` empties the message place, for a line that
        is being sent again.  Answers whether the box came up.  Like the box at
        the press it files no judgment, and it never touches the clipboard.
        """
        if self._box is None:
            return False
        return await self._put_up_opening(
            text,
            replace(
                REVISION_OPENING, field="", message=message, kept_line=instruction
            ),
            when_it_leaves,
            typing,
            again=True,
        )

    def show_revision_progress(self, stage: "str | None") -> None:
        """Pass a revision's *stage* (:data:`PROGRESS_WORDS`) to the drawing, or
        ``None`` for no graphic.  A drawing that cannot is said in the log; the
        revision goes on."""
        if self._box is None:
            return
        try:
            self._box.show_progress(stage, PROGRESS_WORDS.get(stage, ""))
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the revision's progress could not be shown: %s", exception_text(exc)
            )

    async def _put_up_opening(
        self,
        text: str,
        layout: Layout,
        when_it_leaves: "Callable[[], None]",
        typing: "TypedInstructionHooks | None",
        *,
        again: bool,
        box_text: "BoxTextToRevise | None" = None,
    ) -> bool:
        failed = await self._put_up(
            text,
            MARKED_TEXT_NOTE.format(count=len(text.split())),
            mark=None,
            layout=layout,
            buttons_for=functools.partial(self._opening_buttons, typing=typing),
            when_it_leaves=when_it_leaves,
            opening=True,
            same_revision=again,
            holds=box_text,
        )
        if failed is not None:
            logger.error("%s — the revision's box was not drawn", failed)
            return False
        return True

    async def present_revision(
        self,
        text: str,
        changes: WordChanges,
        instruction: str,
        window: "Window | None" = None,
    ) -> Delivered:
        """Put a revised text in the box, editable, with *Dismiss* and *Copy*.

        GitHub issue #629.  The road a dictation's text takes, with a
        revision's layout (:data:`REVISION_RESULT`): copy, a copy key, dismiss
        and the box being replaced judge it exactly as a dictation, once the
        revision's line is told to :meth:`recorded`.  A box that could not
        come up takes the clipboard road, as a dictation's does.

        GitHub issue #634: the box underlines what *changes*, from the picked-up
        text to *text*, says differs, counts it in the note and shows
        *instruction* under the text.  The caller compares, so that no wait
        stands between its last look for a Dismiss and the box (#653).
        """
        if self._box is None:
            return await to_clipboard(text, self._delivery, failure=BOX_FAILED)
        failed = await self._put_up(
            text,
            CHANGES_NOTE.format(
                new=changes.new_count, removed=changes.removed_count
            ),
            mark=None,
            layout=replace(REVISION_RESULT, changes=changes, instruction=instruction),
            buttons_for=self._buttons,
            when_it_leaves=WHEN_THE_BOX_LEAVES.get(),
            window=window,
        )
        if failed is not None:
            logger.error("%s — putting the revised text on the clipboard instead", failed)
            return await to_clipboard(text, self._delivery, failure=BOX_FAILED)
        return Delivered(pasted=False, boxed=True)

    # --- the box's own text (GitHub issue #636) -----------------------------

    def box_text_up(self) -> bool:
        """Whether the box on screen holds a text the revision key revises: a
        dictation's or a revision's result, never a box at the press."""
        with self._lock:
            return self._standing and self._box_text_shown is not None

    def box_text_held_by_revision(self, box_text: "BoxTextToRevise") -> bool:
        """Whether a revision's box stands over *box_text* and has not been asked
        to give it back (GitHub issue #675)."""
        with self._lock:
            return (
                self._standing
                and self._box_text_held is box_text
                and not box_text.coming_back
            )

    async def wait_for_box_text_back(self) -> None:
        """Wait, bounded, while a box text is on its way back from a revision's
        box, so a press in that moment revises that text (GitHub issue #675).

        Returns at once when none is coming back.  A box that never comes back
        within the bound is the press's to refuse as it would any box.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + SHOW_TIMEOUT_S * 2
        while loop.time() < deadline:
            with self._lock:
                held = self._box_text_held
                if held is None or not held.coming_back:
                    return
            await asyncio.sleep(0.01)
        logger.error("the box's text did not come back in time for the key's press")

    def window_carried(self) -> "Window | None":
        """The window the standing box's text belongs in, or ``None`` when it
        could not be read at the press (GitHub issue #711).  Unknown is not
        changed: a caller never refuses on ``None``."""
        with self._lock:
            return self._window_carried

    async def read_box_text(self) -> "BoxTextToRevise | None":
        """The text of the box on screen, as the field holds it now.

        ``None`` when none is up or the drawing gave no answer: never guessed.
        The wait is bounded and off the loop.
        """
        with self._lock:
            if not self.box_text_up() or self._box_text_line is None:
                return None
            number, line = self._on_screen, self._box_text_line
            shown, note, mark, layout = self._box_text_shown
            window = self._window_carried
        try:
            answer = self._box.read_box_text()
            text = await asyncio.to_thread(answer, SHOW_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001
            logger.error("the box's text could not be read: %s", exception_text(exc))
            return None
        if text is None:
            logger.error("the box did not answer with its text")
            return None
        return BoxTextToRevise(
            text=text, number=number, line=line, shown=shown, note=note,
            mark=mark, layout=layout, window=window,
        )

    def box_text_still_up(self, box_text: "BoxTextToRevise") -> bool:
        """Whether the box *box_text* was read from is still the one on screen."""
        with self._lock:
            return self._standing and self._on_screen == box_text.number

    async def say_on_box_text(self, box_text: "BoxTextToRevise", message: str) -> bool:
        """Say *message* in the message place of the box *box_text* was read from.

        The box stays as it was: the same text, line and presses.  Answers
        whether it was drawn.
        """
        if not self.box_text_still_up(box_text):
            return False
        return await self._redraw_box_text(
            box_text, replace(box_text.layout or Layout(), message=message)
        )

    async def line_of_box_text(self, box_text: "BoxTextToRevise") -> "str | None":
        """The line of *box_text*'s box, waiting for it to be written.

        ``None`` when it could not be written, or did not come in time.
        """
        try:
            return await asyncio.wait_for(
                asyncio.shield(box_text.line), BOX_TEXT_LINE_WAIT_S
            )
        except asyncio.TimeoutError:
            logger.error(
                "the box's text never got its line in the record — the revision's "
                "line points at nothing"
            )
            return None

    def judge_box_text_at_shutdown(self) -> None:
        """A shutdown takes the text a revision's box stands over: file it
        unjudged.  Synchronous, as every shutdown report is."""
        with self._lock:
            held = self._box_text_held
            stamp = None if held is None else self._let_go(held)
        self._file_gone_now(stamp)

    def _bring_box_text_back(self, which: int, loop: asyncio.AbstractEventLoop) -> bool:
        """*Dismiss* or Escape on the revision's box over a box text: bring that
        box back.  Answers ``False`` when there is none to bring, and the press
        closes the box as any other.  The drawing's thread.

        The revision is told it was left **before** the crossing, so it sends
        nothing from this moment on.
        """
        with self._lock:
            held = self._box_text_held
            if held is None or which != self._on_screen:
                return False
            if held.coming_back:
                logger.info("the box's text is already on its way back")
                return True
            if why_the_loop_cannot_take_it(loop) is not None:
                logger.error(
                    "Tersio is shutting down, so the text under the revision's box "
                    "cannot be brought back"
                )
                stamp = self._let_go(held)
                self._file_gone_now(stamp)
                return False
            held.coming_back = True
            departed, self._when_it_leaves = self._when_it_leaves, None
        self._tell_it_left(departed)
        self._cross(
            loop,
            lambda: self._come_back(held, which),
            what="Escape on the revision's box",
            advice="dismiss the box",
        )
        return True

    async def _come_back(self, held: "BoxTextToRevise", over: int) -> None:
        """Draw the text back, unless a newer box than the revision's *over*
        took its place before the loop turned (GitHub issue #676)."""
        if await self._redraw_box_text(held, _brought_back(held), only_over=over):
            return
        # The clipboard keeps the text the user asked to have back.
        await self._lose_box_text(held)

    async def _lose_box_text(
        self, held: "BoxTextToRevise", *, clipboard: bool = True
    ) -> bool:
        """The box could not be drawn with *held* again: take the revision's box
        down, file the text unjudged and put it on the clipboard with the card
        (GitHub issue #677) — the road Escape and every defect share, except
        where *clipboard* is ``False``: a revised text was just put there and
        is not overwritten.  ``False`` when someone else already has."""
        logger.error("the box's text could not be brought back")
        with self._lock:
            if self._box_text_held is not held:
                return False
            stamp = self._let_go(held)
            self._close()
        await self._file_gone(stamp)
        if clipboard:
            delivered = await to_clipboard(
                held.text, self._delivery, failure=BOX_FAILED
            )
            if delivered.failure is not None:
                await self._say(delivered.failure)
        return True

    async def _redraw_box_text(
        self,
        box_text: "BoxTextToRevise",
        layout: "Layout",
        *,
        only_over: "int | None" = None,
    ) -> bool:
        """Draw the box of *box_text* again, the same box in all but its number:
        same text, mark, line and presses.  Nothing is judged.  Answers whether
        it was drawn; a newer box meanwhile counts as drawn, and stays.

        With *only_over*, the box drawn over must still be that one, asked
        **under the lock, in the step that numbers the draw** (GitHub issue
        #676): a newer box takes the place of the old text, which is then gone
        and judged here, once.
        """
        loop = asyncio.get_running_loop()
        with self._lock:
            if only_over is not None and self._on_screen != only_over:
                stale = self._let_go(box_text) if self._box_text_held is box_text else None
            else:
                stale = None
                only_over = None
                which = self._on_screen + 1
                self._on_screen = which
                # The returning box's line is known before its buttons can be
                # pressed (GitHub issue #680): a press during the draw is
                # judged for this text, not held for the next dictation.
                before = (self._stamp, self._awaiting_stamp)
                self._awaiting_stamp = not box_text.line.done()
                self._stamp = box_text.stamp
        if only_over is not None:
            logger.info("a newer box came up first — the box's text stays gone")
            await self._file_gone(stale)
            return True
        # The box's own text has no instruction field, so no graphic either.
        self.show_revision_progress(None)
        try:
            confirm = self._box.show(
                box_text.text, box_text.note,
                self._buttons(box_text.shown, loop, which),
                mark=box_text.mark, layout=layout,
            )
            shown = await asyncio.to_thread(confirm, SHOW_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001
            logger.error("the box could not be shown: %s", exception_text(exc))
            shown = False
        if not shown:
            with self._lock:
                if self._on_screen == which:
                    self._stamp, self._awaiting_stamp = before
            if not self._roll_back(which):
                self._take_down_what_may_yet_appear()
            return False
        departed = None
        gone = None
        stands = False
        with self._lock:
            if which != self._on_screen:
                # A newer box took the place of this one: the text is gone.
                if self._box_text_held is box_text:
                    gone = self._let_go(box_text)
            elif not self._standing:
                # Closed during its own redraw: it does not stand afterwards,
                # and the press that closed it judged the text (GitHub issue
                # #680).
                if self._box_text_held is box_text:
                    self._box_text_held = None
            elif box_text.coming_back and self._box_text_held is not box_text:
                # Put away while it was being drawn, and judged there.
                self._close(which)
            else:
                if box_text.coming_back:
                    departed, self._when_it_leaves = self._when_it_leaves, None
                self._box_text_held = None
                self._refused_close = None
                self._opening = None
                self._box_text_shown = (
                    box_text.shown, box_text.note, box_text.mark,
                    replace(layout, message=None),
                )
                self._box_text_line = box_text.line
                self._window_carried = box_text.window
                if self._awaiting_stamp:
                    self._marker.box_opening()
                else:
                    self._marker.showing(
                        self._stamp, close=functools.partial(self._close, which)
                    )
                stands = True
        await self._file_gone(gone)
        if not stands:
            return True
        self._tell_it_left(departed)
        if box_text.stamp is not None and self._pending is not None:
            await self._write_what_was_waiting(box_text.stamp)
        logger.info("the box is back with its text")
        return True

    async def take_down_revision(self, *, clipboard: bool = True) -> None:
        """Take a revision's box down (GitHub issue #629).  Nothing is judged for
        a text from the user's window; over the box's own text the old box is
        **drawn back**, or the text is judged and put on the clipboard when it
        cannot be (GitHub issues #677, #681).

        For a revised text about to be pasted over the marking (GitHub issue
        #637), a message put away for a dictation that will be pasted, and a
        revision that cannot go on: a defect, or a message the box could not
        draw.  Only the revision's own box, at the press or with a message, is
        taken down, by its number: a box that replaced it meanwhile stays.

        When the box's own text cannot be drawn back, it goes to the clipboard
        with the card (GitHub issue #677) — unless *clipboard* is ``False``,
        for a caller that has just put a revised text there.
        """
        with self._lock:
            which, self._opening = self._opening, None
            if which is None or which != self._on_screen:
                return
            held = self._box_text_held
            if held is None:
                self._close(which)
                return
            if held.coming_back:
                return
            held.coming_back = True
        # The box's own text goes back where it was (GitHub issue #636).
        if not await self._redraw_box_text(held, _brought_back(held)):
            await self._lose_box_text(held, clipboard=clipboard)

    def standing_box_to_put_away(self) -> "Callable[[], Awaitable[None]] | None":
        """How to put the standing box away for a dictation that is pasted, or
        ``None`` when none stands (GitHub issue #667).

        Asked only with pasting on, where the only boxes are a revision's: a
        message, or a revised text.  A revised text put away so is recorded
        unjudged, as one a dictation's box replaces is.  The answer is bound to
        the box standing now: one that replaced it meanwhile stays.
        """
        with self._lock:
            if not self._standing:
                return None
            which = self._on_screen

        async def put_away() -> None:
            with self._lock:
                if which != self._on_screen or not self._standing:
                    return
                stamp = self._stamp
                held = self._box_text_held
                if held is not None:
                    stamp = self._let_go(held)
                self._close(which)
            await self._file_gone(stamp)

        return put_away

    async def _put_up(
        self,
        text: str,
        note: str,
        *,
        mark: "str | None",
        layout: "Layout | None",
        buttons_for: "Callable[[str, asyncio.AbstractEventLoop, int], Buttons]",
        when_it_leaves: "Callable[[], None] | None",
        caution_names: "list[str] | None" = None,
        opening: bool = False,
        same_revision: bool = False,
        holds: "BoxTextToRevise | None" = None,
        window: "Window | None" = None,
    ) -> "str | None":
        """Show one box and settle the presenter's books.  ``None`` when it came up.

        The road :meth:`present`, :meth:`open_revision`,
        :meth:`show_revision_message` and :meth:`present_revision` share.
        *same_revision* is a revision's own box drawn again, whose waiter is
        not told it left.  On failure it answers what went wrong,
        for the caller's own line, and leaves what to do about the text to
        the caller.  *opening* is a revision's box at the press, which no line
        will ever belong to (:meth:`open_revision`).
        """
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
                text, note, buttons_for(text, loop, which), mark=mark, layout=layout
            )
            shown = await asyncio.to_thread(confirm, SHOW_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001
            if not self._roll_back(which):
                self._take_down_what_may_yet_appear()
            return f"the box could not be shown ({exception_text(exc)})"
        if not shown:
            # The drawing failed on its own thread, or the GTK loop is not
            # answering.  Before the confirmation existed this case was logged
            # as a delivered dictation while the screen showed nothing — the
            # exact silence `reached` exists to prevent (GitHub issue #82).
            if not self._roll_back(which):
                self._take_down_what_may_yet_appear()
            return f"the box did not appear within {SHOW_TIMEOUT_S:.0f} s"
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
        dropped = None
        with self._lock:
            self._refused_close = None
            self._standing = True
            # A revision's opening box has no line and never will, so a
            # dictation logged while it stands must not take it for its own.
            self._awaiting_stamp = not opening
            previous = self._opening
            # Which box is a revision's at the press, for
            # :meth:`take_down_revision`; any newer show ends it.
            self._opening = which if opening else None
            if holds is not None:
                # The text under this box is kept, not judged (issue #636).
                self._box_text_held, replaced = holds, None
            elif self._box_text_held is not None and not (
                same_revision and previous == which - 1
            ):
                # The revision's box over a box text is gone, and the text with it.
                dropped = self._box_text_held
                replaced = self._let_go(dropped)
            self._box_text_shown = None if opening else (text, note, mark, layout)
            if not opening:
                # The window this text belongs in, kept beside it (issue #711).
                self._window_carried = window
                self._box_text_line = loop.create_future()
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
            # A revision's own box drawn again has not left the screen.
            if same_revision and previous == which - 1:
                departed = None
        self._tell_it_left(departed)
        if replaced is not None:
            # Off the loop, like every other write to that file: the loop is
            # what serves D-Bus, and a synchronous write on a stalled
            # filesystem would stop both dictation hotkeys answering.
            await asyncio.to_thread(self._marker.judge, replaced, VERDICT_UNJUDGED)
        return None

    def _opening_buttons(
        self,
        _text: str,
        loop: asyncio.AbstractEventLoop,
        which: int,
        *,
        typing: "TypedInstructionHooks | None" = None,
    ) -> Buttons:
        """The presses of a revision's box at the press: *Dismiss*, and the field.

        The row shows *Dismiss* only (:data:`REVISION_OPENING`), and a copy key
        in the read-only text copies nothing: the text is the user's own and
        still marked in their window, or is the box's own text under this box.
        *Dismiss* closes the box and files no judgment, because no line exists
        to judge; over a box text it draws that text back instead (GitHub
        issue #636).  The box's leaving is what tells the revision
        (:meth:`open_revision`).
        """

        def nothing(what: str) -> "Callable[..., None]":
            def ignore(*_args: object) -> None:
                logger.info("%s on a revision's box with no revised text does nothing", what)

            return ignore

        def dismiss() -> None:
            if self._bring_box_text_back(which, loop):
                return
            with self._lock:
                if which != self._on_screen:
                    logger.info(
                        "the dismiss button was pressed on a revision's box a "
                        "newer box had already replaced — the newer one stays up"
                    )
                    return
                logger.info("the revision's box was dismissed")
                self._close(which)

        def gone() -> None:
            # The drawing took the box down itself: nothing to bring back to.
            # Only the text this box really lets go of: a newer draw numbered
            # meanwhile may yet give it back (GitHub issues #678, #681).
            with self._lock:
                held = None
                if which == self._on_screen:
                    held = self._box_text_held
                stamp = None if held is None else self._let_go(held)
            dismiss()
            if stamp is not None:
                self._file_unjudged(
                    stamp, loop, what="the drawing taking the box down",
                    advice="the text under the box stays unjudged in the log",
                )

        def may_type(
            modifiers: "frozenset[str] | None" = None, paste: bool = False
        ) -> bool:
            return (
                typing is not None
                and which == self._on_screen
                and typing.may_type(modifiers, paste=paste)
            )

        def typed(refused: "Callable[[], None]" = lambda: None) -> None:
            if typing is not None and which == self._on_screen:
                typing.typed(refused)

        def entered(line: str) -> None:
            if typing is not None and which == self._on_screen:
                typing.entered(line)

        def changed(line: str) -> None:
            if typing is not None and which == self._on_screen:
                typing.changed(line)

        async def copy_line(selection: str) -> None:
            try:
                await self._delivery.copy(selection)
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "the clipboard refused the selection (%s) — the box is "
                    "staying open",
                    exception_text(exc),
                )
                await self._say(COPY_FAILED)
                return
            logger.info("%d characters copied from the instruction", len(selection))

        def copy_typed(selection: str) -> None:
            self._cross(
                loop,
                lambda: copy_line(selection),
                what="the copy key",
                advice="the box is still up and its text is still in it",
            )

        return Buttons(
            copy_typed=copy_typed,
            copy=nothing("a copy"),
            take_part=nothing("a copy key"),
            wrong=nothing("thumbs-down"),
            dismiss=dismiss,
            gone=gone,
            may_type=may_type,
            typed=typed,
            entered=entered,
            changed=changed,
        )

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
        with self._lock:
            gone = self._unlined.pop(0) if self._unlined else None
        if gone is not None:
            # The line of a text let go of before it was written: filed now
            # (GitHub issue #681).  Lines arrive in the order the boxes did.
            if not gone.line.done():
                gone.line.set_result(stamp)
            await self._file_gone(stamp)
            return
        held = self._box_text_held
        if held is not None and not held.line.done():
            # The line of the text a revision's box stands over (issue #636).
            held.line.set_result(stamp)
            if self._part_pending:
                self._part_pending = False
                self._marker.took_part(stamp)
            return
        if not self._awaiting_stamp:
            # A dictation that never came through this presenter's ``present``.
            # Everything below belongs to the box's own dictation: the stamp,
            # any judgment held for it, and the note that a piece was taken.
            # Claiming any of it here files the user's next press against a
            # sentence that was never on screen (see :attr:`_awaiting_stamp`).
            logger.debug("%s never reached the box — nothing here is its", stamp)
            return
        self._awaiting_stamp = False
        if self._box_text_line is not None and not self._box_text_line.done():
            self._box_text_line.set_result(stamp)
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
        :func:`tersio.notify_from_thread.notify_from_thread` makes for the log writer.  During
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

        The one crossing every press that needs the loop makes (dismiss does
        not; the instruction field's ``typed`` and ``entered`` cross in the
        revision's flow), written once so that
        the three ways it fails during shutdown are answered the same way for
        all of them (GitHub issue #83).  *what* names the press and *advice*
        says what is left to try, because "the copy did not happen" and "there
        is nothing you can do about it" are different pieces of news.
        """
        gone = why_the_loop_cannot_take_it(loop)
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
    level: "MicrophoneLevel | None" = None,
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

    *level* is the recorder's :class:`~tersio.microphone_level.MicrophoneLevel`,
    the one object the sign reads too, which the instruction field's bars follow.

    *drawing* is for the tests, which pass one that records instead of drawing.
    """
    if drawing is None:
        try:
            drawing_class = _import_box()
            drawing = (
                drawing_class() if level is None else drawing_class(level=level)
            )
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
    "BoxTextToRevise",
    "Buttons",
    "ShowTicket",
    "build",
    "describe_language",
    "language_name",
    "marks",
]
