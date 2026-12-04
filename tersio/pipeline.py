"""One dictation, start to finish: transcribe, maybe clean, present, record.

Copied in shape and in judgement from Dikta's ``dikta/pipeline.py`` on
2026-08-19 and owned here from now on (``CLAUDE.md`` § The Dikta boundary).
What came over is the part that was paid for by use: the error-tolerance table,
the rule that one dictation makes exactly one statement, the focus guard's
asymmetry, and the outcome vocabulary shared with the log.  What changed is
mechanical — Dikta's ``process`` is a synchronous function calling Win32 paste,
and this one is a coroutine handing the finished text to
:mod:`tersio.present`, because everything Tersio does with the desktop happens
on one asyncio event loop.

Error tolerance
---------------
The governing principle is *save what was captured, then say so quietly*.
Every failure degrades to the best text still available.  No retries, no
blocking waits — the user is standing there waiting for their sentence::

    Whisper fails           →  nothing to present
    Empty transcription     →  nothing presented
    Raw hotkey              →  present the raw text, no network touched
    No cleanup key          →  nothing presented, and why
    No prompt for the language  →  present raw text
    Provider unreachable    →  present raw text
    Cleanup crashes         →  present raw text
    Output guard fires      →  present raw text
    All OK                  →  present the cleaned text
    Focus changed           →  clipboard only, no Ctrl+V
    No box could be drawn   →  clipboard only, and say so
    Presenter fails         →  clipboard only, and say so
    Clipboard written by any of those  →  warn that it replaced a copy
    Empirics log fails      →  dictation unaffected; said once per run
    Audio not kept          →  dictation unaffected; said once per run

The language row is a decision rather than a failure, and it is not this
module's — see "The language" below.

One dictation, one statement
----------------------------
Every branch ends in **at most one** notification, chosen from the same outcome
name the log entry records — :data:`OUTCOME_NOTICE` is the whole vocabulary,
and it is a table so that an outcome nobody wrote a line for fails a test
rather than ending in silence.

**Success says nothing at all.**  Two outcomes are ``None`` in that table for
that reason: the text went exactly where it was asked to go.  The dictation
appearing in the field is the feedback; a card on top of it would be Tersio
congratulating itself once a sentence.  (A third is ``None`` for the opposite
reason — ``no_cleanup_key`` says its own line, because that line names a fix a
static table cannot know.)  That is this plan's
"no visible status beyond failure notifications", and it is also Dikta's
conclusion reached from the other direction — it used to keep up a running
commentary, and one dictation could produce two cards from one call stack.

The clipboard those fallbacks write over
----------------------------------------
Every road above that ends *clipboard only* overwrites whatever the user had
copied, and since GitHub issue #41 that is routinely a sentence they took out
of a box seconds earlier and have not pasted yet.  The write is still
unconditional — it is the last place the dictation can go — and what is paid
for it is one extra sentence on the same card:
:data:`tersio.present.CLIPBOARD_REPLACED`, naming the replacement and which
kind of text landed there.  It is added by
:func:`_warn_if_the_clipboard_was_replaced`, for **every** such write rather
than only for the ones that plausibly cost the user something, because Tersio
records nothing that would tell those apart.  Nicklas decided that on
2026-08-27 (GitHub issue #84); the reasoning is beside
:func:`tersio.present.to_clipboard`.

The number-and-time guard
-------------------------
The cleanup is told in its own prompt not to change numbers, and changes them
anyway: *halv tre* came back as *halv tio*, a fluent sentence with a wrong hour
in it (GitHub issue #24).  So after a cleanup that produced usable text, the
numbers in the raw transcription are compared with the numbers in what came
back — mechanically, by :mod:`tersio.quantities`, because a prompt instruction
is the thing being checked and cannot also be the check.

**It adds no row to the table above.**  The dictation is delivered exactly as
it would have been, by exactly the road it would have taken; what changes is a
caution on the box (:data:`tersio.box.NUMBERS_CHANGED`) and one field on the
log line.  Nicklas decided that on 2026-08-23: refusing would have delivered
nonsense in the founding case, whose raw text was already malformed, and a
cleanup never allowed to be wrong leaves the eval loop nothing to learn from.

**Only the one path runs it** — the cleaned text actually delivered.  Every
other path delivers the raw text unchanged, so there is no second text whose
numbers could have moved, and the log records ``None`` there rather than
``False``: *never compared* and *compared and found nothing* are different
facts, and the second is the one the eval loop counts.

The presenter
-------------
Everything the user sees goes through one collaborator, :mod:`tersio.present`.
This module decides *which text* the dictation ends with and *what the user is
told*; the presenter decides how that text reaches them.  Since GitHub issue
#41 that is a **box** the user copies from, with pasting kept as a setting that
is off by default (:mod:`tersio.box`, :class:`tersio.present.PastingPresenter`).
Neither road is chosen here.  What this module does have to know is which one
was taken, because the log records it — see "Delivery outcomes" below.

Two things stay here rather than moving with it.  The **outcome** is one,
because it is what the log records and the log is about the dictation rather
than about the screen.  The **clipboard fallback** is the other: a presenter
that raises has to leave the user's text somewhere reachable, and a collaborator
that has just fallen over cannot be asked to do it.  That is why ``delivery`` is
still a parameter — for that one road, and nothing else.

The focus guard
---------------
Between the hotkey and the finished text there is a transcription and, in
cleaned mode, a network call.  A user who switches windows during those seconds
would otherwise have their dictation pasted into someone else's document.  The
guard that stops it is :class:`tersio.present.PastingPresenter`'s, along with
the "never guard on a missing fact" asymmetry it runs on; what stays here is
the *target window*, read by the daemon when the dictation started, carried
through to the presenter and recorded in the log.

The language
------------
**This module does not read the language to decide anything.**  It carries what
Whisper reported from the transcription into the log, into the presenter, and
into :meth:`tersio.cleanup.Cleaner.clean` — and looks at it no further.  Which
prompt an English dictation is cleaned by, and what happens to a language that
has no prompt at all, are :mod:`tersio.cleanup`'s to answer, in one place
(``tersio/cleanup.py``, "Two prompts, one decision").

Until GitHub issue #40 landed on 2026-08-24, an English dictation was delivered
raw from here, by a branch of this module's own, because the cleanup was a
Swedish prompt with no English to offer.  It has English now.  What replaced
that branch is not a smaller version of it: **a language the cleanup has no
prompt for raises like any other cleanup failure**, and the raw text is
delivered by the same fallback the provider failures take, carrying
:data:`tersio.cleanup.NO_PROMPT_REASON` so a reading can count them apart.
``None`` is one of those languages — *unknown is not Swedish*, the same
asymmetry the focus guard and :mod:`tersio.route` run on.

**The confidence is still not weighed**, by this module or by the cleanup.  A
threshold needs a measured number to be anything but a guess, and that
measurement is GitHub issue #17; the log carries the confidence so a reading
can find the misses and set one.

**Which languages may reach the user at all is decided before this module sees
the dictation** (``tersio/route.py``, GitHub issue #101).  A dictation heard as
a language the user does not allow has already been heard again as one they do
by the time it arrives here, and what this module carries is one more fact
about it: the guess that was refused and how sure that guess was, into the log
and into the box, looked at no further.  The language and confidence beside them
are the **delivered** language's own, never rescaled — that promise is
``tersio/route.py``'s and is not re-decided here.

The cleanup's own language rule is untouched by it and stays right: a user who
allows a language with no cleanup prompt gets raw text in that language, by the
fallback every other cleanup failure takes.

**The raw hotkey is untouched by any of it.**  Raw mode never cleaned anything,
so a dictation in any language under it is an ordinary raw dictation and says
nothing.

Two models, one log line
------------------------
The *transcriber* handed to :func:`process` is a
:class:`~tersio.route.RoutedTranscriber`: two Whisper models, and a decision
per dictation about which of them produces the delivered text.  None of that is
this module's business — it asks for one transcription and gets one — with a
single exception.  The log entry's ``whisper_model`` names the model that
produced the delivered text rather than anything from the configuration, which
can no longer answer the question.  It is read straight off the transcription;
the routing itself is ``tersio/route.py``'s and is not repeated here.  A
transcription that does not say which model produced it falls back to the model
that hears first **and says so in a warning** — crediting a Swedish dictation to
the model that only detected it would be a false line in the evidence file.

A Swedish dictation is heard twice and logged **once**.  Two lines would make
every Swedish dictation look like two to anything counting them.

Delivery outcomes
-----------------
The path taken is recorded, so a guard-blocked delivery can never be read back
as a successful paste.  A presenter that fell over takes the clipboard names
too — the text ended up on the clipboard, which is what those names say — and
what is different about it is carried by the sentence the user is told::

    shown in the box  →  boxed_raw · boxed_cleaned · boxed_fallback_raw
    Ctrl+V was sent   →  pasted_raw · pasted_cleaned · fallback_raw
    clipboard only    →  clipboard_raw · clipboard_cleaned ·
                         clipboard_fallback_raw
    nothing arrived   →  undelivered
    nothing produced  →  empty · transcription_error
    refused           →  no_cleanup_key, or cleanup_server_unreachable

The three roads are asked about in a fixed order at every site — *nowhere*,
then *box*, then *paste*, then *clipboard* — because the last three all claim
the text arrived somewhere and only one of them can be true.  The box is asked
before the paste because a boxed dictation is not pasted and not on the
clipboard: naming it ``clipboard_cleaned`` would tell a later reading the text
was one Ctrl+V away when it was on screen and nowhere else.

``clipboard_fallback_raw`` still carries its ``fallback_reason``: a cleanup
failure and a focus change are independent facts and both are worth keeping.
"""
from __future__ import annotations

import asyncio
import logging
import time
from functools import partial
from typing import TYPE_CHECKING

from tersio.cleanup import (
    KIND_SERVER_UNREACHABLE,
    CleanerError,
    CleanupUnavailable,
    translation_target,
)
from tersio.exception_text import exception_text
from tersio.present import (
    CLIPBOARD_REPLACED,
    CLIPBOARD_UNREACHABLE,
    NUMBERS_CHANGED_NOTICE,
    PASTE_FAILED,
    PASTED_UNCHECKED_NOTICE,
    PRESENTER_FAILED,
    Delivered,
    FinishedDictation,
    to_clipboard,
)
from tersio.quantities import compare as compare_quantities

if TYPE_CHECKING:
    from tersio.audiostore import keep as KeepAudio  # noqa: N812
    from tersio.cleanup import Cleaner
    from tersio.config import Config, Profile
    from tersio.desktop import Delivery
    from tersio.emplog import write_entry as WriteEntry  # noqa: N812
    from tersio.desktop import Window
    from tersio.notify import Notifier
    from tersio.present import Presenter
    from tersio.route import RoutedTranscriber

import numpy as np

logger = logging.getLogger(__name__)

#: The cleaned hotkey's mode: transcribe, send the text to the provider, paste
#: what comes back.
MODE_CLEANED = "cleaned"
#: The raw hotkey's mode: transcribe and paste, with nothing leaving the
#: machine.  ``tests/test_pipeline.py`` pins that no network object is even
#: consulted on this path.
MODE_RAW = "raw"
#: The translate hotkey's mode (GitHub issue #298, ADR-0011): transcribe exactly
#: as for the other two, then send the text to the engine to be rendered in
#: English.  A Swedish dictation becomes English; English is cleaned; any other
#: language is refused and delivered raw.  *Which of those happens* is
#: :func:`tersio.cleanup.translation_target`'s to say, never this module's.
MODE_TRANSLATED = "translated"
#: The modes whose text goes to the engine: they share the cleanup road -- the
#: key check, the sign's *Cleaning*, the guards and the fallbacks -- and differ
#: only in the prompt the engine is given.
CLEANING_MODES = (MODE_CLEANED, MODE_TRANSLATED)

#: Every outcome this module can reach.  Listed rather than only described, so
#: :data:`OUTCOME_NOTICE` can be checked for covering all of them: an outcome
#: with no row is a dictation whose failure the user never hears about.
#:
#: Most of these name *where the text went*, and each of those claims it
#: arrived somewhere.  ``undelivered`` is the one that does not — the clipboard
#: refused it and no keystroke was sent, so the user has nothing.  Which mode
#: was intended is a separate field of the log entry, so that one name covers
#: the raw, cleaned and fallback versions of the same failure.
OUTCOMES = (
    # The three Tersio takes by default since GitHub issue #41: the text is in
    # the box, waiting for the user to copy it.  Neither pasted nor on the
    # clipboard — a name that claimed either would be a false line in the
    # evidence file.
    "boxed_cleaned",
    "boxed_raw",
    "boxed_fallback_raw",
    "pasted_cleaned",
    "pasted_raw",
    "clipboard_cleaned",
    "clipboard_raw",
    "fallback_raw",
    "clipboard_fallback_raw",
    "undelivered",
    "empty",
    "transcription_error",
    # The one outcome that is a refusal rather than a failure: cleaned mode was
    # asked for, Tersio has no usable cleanup key, and nothing was delivered on
    # purpose (GitHub issue #59).
    "no_cleanup_key",
    # The same refusal for a different cause: the own server could not be
    # reached.  Nothing was missing a key, so it is a word of its own
    # (GitHub issue #173).
    "cleanup_server_unreachable",
)

#: The outcomes after which nothing reached the user: a shell running one
#: dictation (``tersio.dictate_cli --wav``) reads these as a failure.  Every
#: name is in :data:`OUTCOMES`; a test holds that.  ``empty`` is here because
#: silence delivers nothing, however correct the pipeline was (GitHub issue #325).
FAILED_OUTCOMES = frozenset(
    {
        "empty",
        "transcription_error",
        "undelivered",
        "no_cleanup_key",
        "cleanup_server_unreachable",
    }
)

#: Below this peak sample value, a recording is too quiet to transcribe
#: reliably and the user has to be told — the level, not the words, is what
#: went wrong.
#:
#: **Measured 2026-08-22, and it is the defect that made Phase 6's pilot fail.**
#: The internal microphone's capture gain was found sitting 30 dB below its
#: maximum, and the clips recorded through it peaked at 0.018–0.033 where the
#: same voice in the same room had peaked at 0.29–0.52 three days earlier. At
#: that level Whisper loses the opening words of a sentence and sometimes
#: returns nothing at all for twelve seconds of speech — both symptoms were
#: reproduced by attenuating a good clip in steps: the opening broke up 26 dB
#: down (peak 0.0009) and the whole transcription vanished 32 dB down.
#:
#: 0.05 sits between the two: an order of magnitude above where transcription
#: measurably fails, and roughly a tenth of what ordinary speech into a healthy
#: microphone produces. It is a warning threshold, not a refusal — a quiet
#: dictation is still transcribed and still delivered.
QUIET_PEAK = 0.05

#: What an empty dictation says when it followed a language substitution
#: (GitHub issue #110), in place of the ``"empty"`` line below.  Speech *was*
#: heard — the first pass produced the words that caused the substitution — so
#: the microphone advice would be false, and the user did nothing wrong: the
#: words were heard as a language that is not allowed, and hearing them again
#: as an allowed one produced nothing.  ``tersio/route.py`` logs a different
#: diagnosis, in a WARNING: that the first pass most likely heard near-silence
#: and hallucinated words, which is why it delivers nothing.  It makes no
#: statement to the user; this is the one statement.
EMPTY_AFTER_SUBSTITUTION_NOTICE = (
    "Nothing was delivered — the words were heard as a language that is not "
    "allowed, and hearing them again as an allowed one produced nothing"
)

#: What the user is told, per outcome.  ``None`` means *this table says
#: nothing here*, and there are two reasons an entry carries it.  Two of them
#: are the dictations that did exactly what they were asked to do, where there
#: is nothing to say.  The third, ``no_cleanup_key``, is the opposite: its
#: branch has already said something the table could not hold, because the
#: sentence names a fix that differs by what is wrong with the key.
#:
#: The wording is one short line each, because that is what a desktop
#: notification shows before it truncates, and it says what became of the
#: **text** — the thing the user is waiting for.  Everything on the way there
#: is in the log.
OUTCOME_NOTICE: dict[str, str | None] = {
    # The box is on screen with the text in it, which is the feedback — a card
    # on top of it would be Tersio pointing at its own window.
    "boxed_cleaned": None,
    "boxed_raw": None,
    "boxed_fallback_raw": "Cleanup was skipped — the raw text is in the box",
    "pasted_cleaned": None,
    "pasted_raw": None,
    "clipboard_cleaned": "You changed window — the text is on the clipboard, press Ctrl+V",
    "clipboard_raw": "You changed window — the text is on the clipboard, press Ctrl+V",
    "fallback_raw": "Cleanup was skipped — the raw transcription was delivered",
    "clipboard_fallback_raw": "Cleanup was skipped — the raw text is on the clipboard",
    "undelivered": "The clipboard refused the text — this dictation is lost",
    # Both readings of an empty transcription are live and the log cannot
    # separate them: he pressed the key and said nothing, or he spoke and the
    # microphone was too quiet to hear him. Naming only the first invites him
    # to blame his own speech for a broken input level, which is exactly what
    # happened during Phase 6's pilot. So the line names both.
    "empty": "Nothing was heard — check the microphone level",
    "transcription_error": "Transcription failed — nothing was delivered",
    # Said by its own branch instead, from the reason and remedy the credential
    # error carried — see the note on ``None`` above.
    "no_cleanup_key": None,
    "cleanup_server_unreachable": None,
}

#: The card for an empty dictation whose microphone sent only exact zeros from
#: its first sample (GitHub issue #398).  Real silence is never exact zeros, so
#: this is a muted or not-yet-connected microphone, and "check the microphone
#: level" would send the user to the wrong dial.  It replaces the ``"empty"``
#: line above for that case only.
MICROPHONE_SENT_NO_SOUND_NOTICE = (
    "The microphone sent no sound at all — it may be muted or not connected. "
    "Nothing was recorded"
)

#: What kind of text a fallback clipboard write puts on the clipboard, per
#: outcome.  Only the clipboard-only outcomes are here, because only they are
#: reached by :func:`tersio.present.to_clipboard` — the box keeps its text on
#: screen and the paste sends a keystroke after writing.
#:
#: The kind is not the *mode*: a cleaned dictation whose cleanup failed ends
#: with the raw text, and telling the user it was the cleaned text would be a
#: sentence the log itself contradicts.  ``clipboard_fallback_raw`` is that
#: case and it says ``raw``.
#:
#: The warning it feeds is :data:`tersio.present.CLIPBOARD_REPLACED`, whose
#: reason is written beside :func:`tersio.present.to_clipboard`.
CLIPBOARD_TEXT_KIND: dict[str, str] = {
    "clipboard_cleaned": "cleaned",
    "clipboard_raw": "raw",
    "clipboard_fallback_raw": "raw",
}

#: What the warning calls the text when the table above has no row for the
#: outcome.  That is a gap in this module rather than something the user did,
#: and it is logged as one — but the warning is still raised, because a
#: clipboard that was replaced was replaced whether or not Tersio can name what
#: with (``CLAUDE.md`` § Traps: never guard on a missing fact).
UNKNOWN_TEXT_KIND = "dictated"

#: What is put between the road's own sentence and the warning, when the road's
#: sentence does not end in punctuation of its own.  None of them does today;
#: the check is here so that one which does never reads as two sentences run
#: together.
_SENTENCE_ENDS = ".!?"


def _warn_if_the_clipboard_was_replaced(
    outcome: str, delivered: "Delivered | None", notice: str | None
) -> str | None:
    """Add :data:`tersio.present.CLIPBOARD_REPLACED` when a fallback wrote it.

    The seam GitHub issue #84 is closed at, and the only place that can be:
    which road the text took is :class:`~tersio.present.Delivered`'s to say,
    and which kind of text took it is the *outcome*'s — and ``finish`` is where
    the two meet.

    A fallback clipboard write is exactly *reached, not boxed, not pasted*.
    All three facts are ones Tersio recorded about this dictation moments ago,
    so nothing here guards on something nobody measured.  Four roads produce
    it, and every one of them goes through
    :func:`tersio.present.to_clipboard` — the focus guard, a box that would not
    draw, a presenter that fell over, and a stranded dictation whose key
    release was lost.  The reason the write is allowed to destroy what the user had
    copied is written beside that function.

    The warning is appended rather than raised as a second card: a dictation
    makes one statement ("One dictation, one statement" above), and the desktop
    would replace the first card with the second anyway.
    """
    if delivered is None or delivered.pasted or delivered.boxed:
        return notice
    if not delivered.reached:
        # Nothing was written, so nothing was replaced.  The user's own copy is
        # still there and the news is that the dictation is not.
        return notice
    kind = CLIPBOARD_TEXT_KIND.get(outcome)
    if kind is None:
        # A clipboard road this module can reach but did not name.  Fail loud
        # and warn anyway — the clipboard was replaced either way, and staying
        # quiet because Tersio cannot name the text would be the missing-fact
        # guard ``CLAUDE.md`` forbids.
        logger.error(
            "the outcome %r wrote the clipboard but is not in CLIPBOARD_TEXT_KIND "
            "— the user is warned without being told which text landed there",
            outcome,
        )
        kind = UNKNOWN_TEXT_KIND
    warning = CLIPBOARD_REPLACED.format(kind=kind)
    if not notice:
        return warning
    separator = " " if notice[-1] in _SENTENCE_ENDS else ". "
    return f"{notice}{separator}{warning}"


def _caution_if_the_numbers_moved(
    numbers_changed: "bool | None", delivered: "Delivered | None", notice: str | None
) -> str | None:
    """Add :data:`tersio.present.NUMBERS_CHANGED_NOTICE` where no box will.

    The box carries the guard's amber mark, so a boxed dictation needs no
    sentence here.  The clipboard fallbacks showed nothing at all: the mark
    was computed, logged, and displayed nowhere (wave review of
    c021483..HEAD, 2026-08-27).  Appended to the road's own statement for the
    same one-statement reason as the clipboard warning above.

    **The pasting road gets the caution too — Nicklas's decision, 2026-08-27
    (GitHub issue #93).**  Pasting is the one road where the wrong number
    lands straight in the document with nobody rereading it in a box — the
    exact silent-corruption shape #24 was filed about — so a marked pasted
    dictation makes this one statement where an unmarked one still makes
    none.  That narrows the marks-change-nothing rule of #24 to what it
    always meant: the *text and its road* never change, and what Tersio says
    about them may.
    """
    if not numbers_changed or delivered is None or delivered.boxed:
        return notice
    if not notice:
        return NUMBERS_CHANGED_NOTICE
    separator = " " if notice[-1] in _SENTENCE_ENDS else ". "
    return f"{notice}{separator}{NUMBERS_CHANGED_NOTICE}"


def _note_if_pasted_unchecked(
    delivered: "Delivered | None", notice: str | None
) -> str | None:
    """Add :data:`tersio.present.PASTED_UNCHECKED_NOTICE` to a paste nobody checked.

    GitHub issue #247.  The pasting road alone can produce
    :attr:`~tersio.present.Delivered.unchecked`: the focus guard was off or
    could not read the window for this delivery, and the text went into
    whichever window had focus.  **The paste is not withheld** — unknown is not
    changed — so the only thing left to do is say so.  Joined to the road's own
    statement for the same one-statement reason as the warnings above.
    """
    if delivered is None or not delivered.unchecked:
        return notice
    if not notice:
        return PASTED_UNCHECKED_NOTICE
    separator = " " if notice[-1] in _SENTENCE_ENDS else ". "
    return f"{notice}{separator}{PASTED_UNCHECKED_NOTICE}"


async def process(
    audio: "np.ndarray | None",
    mode: str,
    *,
    cfg: "Config",
    profile: "Profile",
    transcriber: "RoutedTranscriber",
    cleaner: "Cleaner | CleanupUnavailable | None",
    presenter: "Presenter",
    delivery: "Delivery",
    notifier: "Notifier",
    target_window: "Window | None" = None,
    write_entry: "WriteEntry | None" = None,
    keep_audio: "KeepAudio | None" = None,
    microphone_lost_after_s: float | None = None,
) -> str:
    """Run one dictation to its end and return the outcome name.

    Parameters
    ----------
    audio:
        Float32 samples at ``cfg.sample_rate`` from :class:`tersio.audio.Recorder`.
        ``None`` or empty takes the "nothing was heard" path without calling
        Whisper.
    mode:
        :data:`MODE_CLEANED`, :data:`MODE_RAW` or :data:`MODE_TRANSLATED` —
        which hotkey was pressed.
        This is the **whole** cleanup decision: Tersio has no cleanup setting to
        combine it with, which is the plan's replacement for Dikta's
        default-plus-modifier arrangement.
    cfg:
        The configuration, read for the models and the sample rate.  Never
        written here.
    profile:
        The cleanup profile, snapshotted when the dictation stopped rather than
        resolved now, so a profile changed while this was cleaning cannot
        change what cleaned it.
    transcriber:
        A :class:`~tersio.route.RoutedTranscriber` with both models already
        warm.  Loading is never done here — the user is waiting and a load takes
        seconds.  Which of its two models produced the text is the
        transcription's to say, and this module only copies it into the log.
    cleaner:
        A built :class:`~tersio.cleanup.Cleaner`, a
        :class:`~tersio.cleanup.CleanupUnavailable`, or ``None``.
        ``CleanupUnavailable`` is a Tersio started without a usable cleanup key
        — since GitHub issue #59 the daemon starts anyway, and a cleaned
        dictation that meets it delivers **nothing** and says why.  ``None`` in
        raw mode is normal; ``None`` in cleaned mode can only be reached by a
        caller that built one wrong, and it takes the raw-text fallback rather
        than raising into a dictation.
    presenter:
        Everything the user sees (:mod:`tersio.present`).  The finished text is
        handed to it, and what it reports back is what the outcome is read
        from.
    delivery:
        The clipboard, and **only** for the road taken when the presenter
        itself raises (:class:`~tersio.desktop.Delivery`).  Nothing on the
        ordinary path touches it; the presenter is what pastes.
    notifier:
        Where this dictation's one statement goes.
    target_window:
        The window that had focus when the dictation started, or ``None`` if
        that was not known.  Passed to the presenter, which is where the focus
        guard lives, and recorded in the log beside the window the text
        actually reached.
    write_entry:
        The log writer; defaults to :func:`tersio.emplog.write_entry`.  Injected
        so a test can watch what was recorded without writing to the real file.
    microphone_lost_after_s:
        Seconds the recorder kept when the microphone disappeared
        mid-dictation, or ``None`` when the device stayed (GitHub issue #245).
        Carried to the presenter's note and to the record line.  ``0.0`` is a
        microphone that sent only exact zeros from its first sample (GitHub
        issue #398): an empty dictation then raises
        :data:`MICROPHONE_SENT_NO_SOUND_NOTICE` instead of the level card.
        Nothing else here changes with it.
    keep_audio:
        The audio writer; defaults to :func:`tersio.audiostore.keep`.  Injected
        for the same reason and with the same force: a test that let this fall
        through to the default would write into the directory holding recordings
        of Nicklas's voice.

    Returns
    -------
    str
        The outcome name, one of :data:`OUTCOMES`.  Returned for the caller's
        logging and for tests; the user has already been told whatever there
        was to tell.

    Notes
    -----
    **This coroutine never raises.**  Every failure in transcription, cleanup
    and delivery is turned into an outcome, a statement and a log entry here.
    """
    if write_entry is None:
        from tersio.emplog import write_entry as write_entry_impl  # noqa: PLC0415

        write_entry = write_entry_impl
    if keep_audio is None:
        from tersio.audiostore import keep as keep_audio_impl  # noqa: PLC0415

        keep_audio = keep_audio_impl

    should_clean = mode in CLEANING_MODES
    translate = mode == MODE_TRANSLATED
    duration_s = (
        len(audio) / cfg.sample_rate if audio is not None and len(audio) else None
    )
    # The loudest sample in the recording, which is what says whether the
    # microphone was working at a usable level. Cheap next to transcription,
    # and it is the one number that separates "he said nothing" from "nothing
    # was recorded loudly enough to hear".
    peak = (
        float(np.abs(audio).max()) if audio is not None and len(audio) else None
    )
    quiet = peak is not None and peak < QUIET_PEAK
    transcribe_s: float | None = None
    cleanup_s: float | None = None
    delivered_window: "Window | None" = None
    # What Whisper said about the language, filled in once it has said it.  All
    # three keep their "nothing was reported" values when the transcription
    # failed, so the entry says "never asked" rather than guessing at a language
    # nothing reported.
    language: str | None = None
    confidence: float | None = None
    detected: bool = False
    # Which of Tersio's two models produced the text that was delivered — the
    # detecting one for English, the Swedish one for Swedish (tersio/route.py).
    # It starts as the model that hears every dictation first, because that is
    # the honest answer for a dictation whose transcription failed before any
    # model reported anything.
    whisper_model: str = transcriber.first_pass_model
    # What the number-and-time guard found, or ``None`` where it never ran —
    # which is every path except the one that delivers a cleaned text (GitHub
    # issue #24).  ``None`` rather than ``False`` because *not compared* is not
    # *compared and unchanged*, and the eval loop counts the second.
    numbers_changed: bool | None = None
    # What the language rule did to this dictation (GitHub issue #101).  ``None``
    # is the ordinary case and covers two facts — no set was configured, or the
    # language was in it — which is why the entry records the configured set
    # beside these two rather than leaving the denominator to be guessed at.
    substituted_from: str | None = None
    substituted_from_confidence: float | None = None
    # The language the text that is delivered is a translation into, or ``None``
    # (GitHub issue #298).  Set once, below, only when a translation really
    # came back -- never from the mode alone, so a translated-mode dictation
    # that fell back to the raw Swedish is not recorded or shown as translated.
    target_language: str | None = None

    async def finish(
        outcome: str,
        delivered: "Delivered | None" = None,
        **entry: object,
    ) -> str:
        """End this dictation: say the one thing, then write the one line.

        The statement comes first and the log second, for the same reason
        delivery comes before logging: the user is waiting, and disk I/O is not
        their problem.

        A failed delivery speaks for itself and replaces the outcome's line —
        "your text is on the clipboard" and "the clipboard would not take it"
        cannot both be the news.  An outcome with neither is a table with a
        missing row, which is an error in this module rather than something the
        user can act on: it is logged loudly and the entry is still written,
        because a dictation must not lose its record over a missing string.

        The audio is kept next, and after the line rather than before it,
        because the line's timestamp is the name the file takes
        (:mod:`tersio.audiostore`).  It happens on **every** branch, including
        the two that produced no text at all: a dictation that came back empty
        or failed to transcribe is the one most worth listening to later, and it
        is the one the log can say least about.  A dictation whose line could
        not be written keeps no audio, because there would be nothing to join it
        to; a failure to keep it never costs the text, which is already with the
        user by now.

        **Keeping the audio also sweeps the whole directory**, and that sweep
        stays here rather than being moved off this path: measured at 5–35 ms
        for a directory at its full 1 GiB bound, against a threshold a person
        cannot notice, and the only thing waiting behind it is the line below
        (GitHub issue #51; :func:`tersio.audiostore.prune`, "What it costs where
        it is called from", has the numbers and the shape of the growth).

        The presenter is told which line this dictation became, last of all,
        because that is the earliest it can be: the line carries the outcome,
        and the outcome is not known until the presenter has already been given
        the text (:mod:`tersio.present`, "Why the log timestamp arrives
        separately").  Only a dictation that reached the presenter is worth
        stamping — nothing was shown for the ones that failed before it.
        """
        if delivered is None:
            # This dictation is ending with nothing to show — a transcription
            # that failed, or one that came back empty.  The presenter has to
            # hear it, and hear it before the sentence below and the log write
            # after it: whatever is on screen is claiming Tersio is still
            # working, and that is the thing to stop saying first.  A presenter
            # that falls over here costs a sign and nothing else (GitHub issue
            # #33; ``tersio/present.py``, "Why there is a state for a dictation
            # that produced nothing").
            try:
                await presenter.ended()
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "the presenter could not be told the dictation ended: %s",
                    exception_text(exc),
                )

        notice = (
            delivered.failure
            if delivered is not None and delivered.failure is not None
            else OUTCOME_NOTICE.get(outcome, _MISSING)
        )
        if outcome == "empty" and substituted_from is not None:
            notice = EMPTY_AFTER_SUBSTITUTION_NOTICE
        if outcome == "empty" and microphone_lost_after_s == 0.0:
            # Zero seconds kept is the recorder's word for a microphone that
            # sent exact zeros from the first sample (GitHub issue #398); a
            # recording that had sound keeps more than zero, even a few
            # samples too short to convert (GitHub issue #435).
            notice = MICROPHONE_SENT_NO_SOUND_NOTICE
        if notice is _MISSING:
            logger.error(
                "no statement is written for the outcome %r — this dictation ends "
                "without telling the user anything",
                outcome,
            )
        else:
            # The warning and the caution go on here rather than in the table,
            # because both depend on the road as well as the outcome (GitHub
            # issues #84 and #24).
            notice = _warn_if_the_clipboard_was_replaced(outcome, delivered, notice)
            notice = _caution_if_the_numbers_moved(numbers_changed, delivered, notice)
            notice = _note_if_pasted_unchecked(delivered, notice)
            if notice is not None:
                await notifier.say(notice)

        # One route back to the user for both writers below.  They keep separate
        # once-per-run budgets, because a missing log line and a missing
        # recording are different news.
        say = _sync_notify(notifier)
        stamp = await asyncio.to_thread(
            write_entry,
            mode=mode,
            outcome=outcome,
            profile=profile if should_clean else None,
            cleanup_provider=cfg.cleanup_provider if should_clean else None,
            cleanup_model=cfg.cleanup_model if should_clean else None,
            whisper_model=whisper_model,
            language=language,
            confidence=confidence,
            detected=detected,
            audio_duration_s=duration_s,
            audio_peak=peak,
            transcribe_s=transcribe_s,
            cleanup_s=cleanup_s,
            target_window=target_window.describe() if target_window else None,
            delivered_window=delivered_window.describe() if delivered_window else None,
            numbers_changed=numbers_changed,
            allowed_languages=list(cfg.allowed_languages),
            substituted_from=substituted_from,
            substituted_from_confidence=substituted_from_confidence,
            target_language=target_language,
            microphone_lost_after_s=microphone_lost_after_s,
            notify=say,
            **entry,  # type: ignore[arg-type]
        )
        await asyncio.to_thread(
            keep_audio, audio, stamp, sample_rate=cfg.sample_rate, notify=say
        )
        if delivered is not None:
            try:
                await presenter.recorded(stamp)
            except Exception as exc:  # noqa: BLE001
                # The text is already with the user; all that is lost is the
                # link a later judgment would have used.
                logger.error(
                    "the presenter could not be told the log line: %s",
                    exception_text(exc),
                )
        return outcome

    async def show(text: str) -> "Delivered":
        """Give the user their finished text, and note where it ended up.

        The one place this module reaches the screen.  Every branch below ends
        here, with whichever text that branch decided the dictation is — and
        none of them knows or cares whether the user is about to see a paste or
        a box.

        **A presenter that raises costs the paste, never the text.**  The
        clipboard is the fallback, the user is told so, and the dictation
        carries on to its outcome and its log line like any other.  Without this
        row a crash while drawing would lose a sentence, which is the price of
        the box living inside Tersio rather than beside it (GitHub issue #41).
        """
        nonlocal delivered_window
        finished = FinishedDictation(
            text=text,
            mode=mode,
            language=language,
            confidence=confidence,
            target_window=target_window,
            # ``None`` — nobody compared — reaches the screen as *no mark*.
            # The box only ever adds a caution, so the absence of a comparison
            # has to read as nothing to say (``CLAUDE.md`` § Traps: never guard
            # on a missing fact).  The log keeps the three states apart.
            numbers_changed=bool(numbers_changed),
            # The box's second caution (GitHub issue #101).  ``None`` — nothing
            # was substituted — reaches the screen as *no mark*, exactly as a
            # comparison nobody made does.
            substituted_from=substituted_from,
            # The box's third caution (GitHub issue #135): the level, decided
            # once above, is handed over rather than re-derived.
            too_quiet=quiet,
            # The recorder's own report that the microphone disappeared
            # mid-dictation (GitHub issue #245), handed over, not re-derived.
            microphone_lost_after_s=microphone_lost_after_s,
            # The box says *Swedish → English* from this (GitHub issue #298).
            target_language=target_language,
        )
        try:
            delivered = await presenter.present(finished)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the presenter failed (%s) — putting the text on the clipboard instead",
                exception_text(exc),
            )
            delivered = await to_clipboard(text, delivery, failure=PRESENTER_FAILED)
        delivered_window = delivered.window
        return delivered

    # ------------------------------------------------------------------
    # Step 1 — transcribe.  Whisper is seconds of CPU, so it runs in a thread:
    # the event loop has to stay free to serve D-Bus, or the hotkey stops
    # responding for the length of every dictation.
    # ------------------------------------------------------------------
    started = time.monotonic()
    try:
        transcription = await asyncio.to_thread(transcriber.transcribe, audio)
    except Exception as exc:  # noqa: BLE001
        transcribe_s = time.monotonic() - started
        logger.error(
            "transcription failed — nothing to deliver: %s", exception_text(exc)
        )
        return await finish("transcription_error", raw_text=None)
    transcribe_s = time.monotonic() - started
    raw_text = transcription.text
    # Recorded on every entry from here on, and handed to the cleanup, which is
    # what decides which prompt it selects.  Nothing here branches on it.  The
    # confidence is meaningful only when
    # Whisper detected the language rather than being locked to it, which is why
    # ``detected`` is carried alongside instead of being deduced from a missing
    # confidence: the two normally agree, and the entry must not claim they did
    # on a run where they did not (``tersio/transcribe.py``, ``tersio/emplog.py``).
    language = transcription.language
    confidence = transcription.confidence
    detected = transcription.detected
    # What the language rule did, carried the same way and read no further.  The
    # confidence above is already the DELIVERED language's own score and is
    # never rescaled, which is ``tersio/route.py``'s promise and the one thing
    # GitHub issue #101 is most likely to be got wrong on.
    if transcription.substituted is not None:
        substituted_from = transcription.substituted.language
        substituted_from_confidence = transcription.substituted.confidence
    # Which model actually produced these words.  A Transcription that does not
    # say is not supposed to happen — every real Transcriber stamps it — so the
    # field keeps the first-pass name and the substitution ANNOUNCES ITSELF:
    # the entry would otherwise credit a Swedish dictation to the model that
    # only detected it, and the dictation log is the evidence file this project
    # is measured on.  Fail loud, per the tree's rule.
    if transcription.model is None:
        logger.warning(
            "the transcription named no model, so this dictation is logged "
            "against %r — the model that heard it first. That is a guess: for a "
            "Swedish dictation the delivered words come from the second model "
            "instead. Something handed the pipeline a transcription that is not "
            "a Transcriber's.",
            whisper_model,
        )
    else:
        whisper_model = transcription.model

    if not raw_text.strip():
        logger.info("the transcription is empty — nothing to deliver")
        return await finish("empty", raw_text=raw_text)

    # Checked here rather than before transcribing, and the order is the whole
    # point: a recording with no speech in it is quiet for the innocent reason
    # too, so warning about the microphone before knowing whether anything was
    # heard would fire every time the key was pressed by accident. Text plus a
    # level this low is unambiguous — he spoke, and part of what he said was
    # below what the model can hear.
    if quiet:
        logger.warning(
            "the recording peaked at %.4f, below %.2f — words will be lost to "
            "the input level rather than to the model. The box says so "
            "(GitHub issue #135).",
            peak,
            QUIET_PEAK,
        )

    logger.info(
        "transcribed %.1f s of speech into %d characters in %.1f s (%s mode)",
        duration_s or 0.0,
        len(raw_text),
        transcribe_s,
        mode,
    )

    # ------------------------------------------------------------------
    # Step 2 — raw mode goes to the user straight away.  Nothing below this
    # point on this path touches the network, which is what AC12 is about.
    # ------------------------------------------------------------------
    if not should_clean:
        delivered = await show(raw_text)
        # The four outcome names are spelled out at each site rather than
        # computed by a helper, so that the coverage test can read them off
        # this source.  "Nowhere" is asked first, because the other three names
        # all claim the text arrived somewhere; the box is asked next, because
        # it is the only one of those three that is not a clipboard.
        return await finish(
            "undelivered" if not delivered.reached
            else "boxed_raw" if delivered.boxed
            else "pasted_raw" if delivered.pasted
            else "clipboard_raw",
            delivered,
            raw_text=raw_text,
        )

    # ------------------------------------------------------------------
    # Showing the raw text after all, which is where every way of not cleaning
    # ends up — no cleaner built, no prompt for the language, a provider that
    # would not answer, a guard that fired.  Defined before any of them asks
    # for it, so the steps below read in the order they run.
    # ------------------------------------------------------------------
    async def deliver_raw_instead(
        reason: str, *, boxed: str, pasted: str, clipboard: str
    ) -> str:
        """Show the raw text when the cleanup did not run, and say so once.

        The paths that end here differ only in why the cleanup did not run;
        what happens to the user's text is identical, and writing that out
        several times is how Dikta's two copies drifted apart.  Cleanup skipped
        *and* focus moved is one sentence about where the text is, not two.

        The three outcome names are passed in rather than chosen here, so that
        each caller still spells out the outcomes it can produce — the same
        reason the sites below do.
        """
        fallback = await show(raw_text)
        return await finish(
            "undelivered" if not fallback.reached
            else boxed if fallback.boxed
            else pasted if fallback.pasted
            else clipboard,
            fallback,
            raw_text=raw_text,
            fallback_reason=reason,
        )

    async def deliver_fallback(reason: str) -> str:
        """Show the raw text after the cleanup failed."""
        return await deliver_raw_instead(
            reason,
            boxed="boxed_fallback_raw",
            pasted="fallback_raw",
            clipboard="clipboard_fallback_raw",
        )

    # ------------------------------------------------------------------
    # Step 3 — cleanup.  A blocking HTTP call, so it too runs in a thread.
    # ------------------------------------------------------------------
    if isinstance(cleaner, CleanupUnavailable):
        # Tersio started without a usable cleanup key.  **Nothing is delivered**
        # — this is the one cleanup failure that does not fall back to the raw
        # text, because raw text handed over by the key that was asked to clean
        # it is the silent failure the whole credential arrangement exists to
        # prevent (``tersio/cleanup.py``, "Credentials"; GitHub issue #59).
        #
        # The line is said here rather than through ``OUTCOME_NOTICE`` because
        # it names a fix that differs by what is wrong with the key, and a
        # static table cannot hold that.  The table's row is ``None`` and says
        # so.
        if cleaner.kind == KIND_SERVER_UNREACHABLE:
            logger.error(
                "cleaned mode with the own server unreachable — nothing "
                "delivered: %s",
                cleaner.reason,
            )
            await notifier.say(cleaner.dictation_notice)
            return await finish(
                "cleanup_server_unreachable",
                raw_text=raw_text,
                fallback_reason=cleaner.reason,
            )
        logger.error(
            "cleaned mode with no usable cleanup key — nothing delivered: %s",
            cleaner.reason,
        )
        await notifier.say(cleaner.dictation_notice)
        return await finish(
            "no_cleanup_key", raw_text=raw_text, fallback_reason=cleaner.reason
        )

    if cleaner is None:
        # A caller that built one wrong — the daemon passes either a Cleaner or
        # a CleanupUnavailable.  Kept because "cleaned mode with no cleaner"
        # must degrade like every other cleanup failure rather than raise into
        # a dictation.
        logger.error("cleaned mode with no cleaner built — delivering the raw text")
        return await deliver_fallback("no cleaner was built")

    logger.info(
        "cleaning %s with profile %r (polish=%d, written=%d, freedom=%d, "
        "structure=%d, emoji=%d) via %s",
        language,
        profile.name,
        profile.polish,
        profile.written_language,
        profile.freedom,
        profile.structure,
        profile.emoji,
        cfg.cleanup_provider,
    )
    # The sign's third word, *Cleaning* (GitHub issue #293): said here and
    # nowhere else, so only a dictation that really reaches the cleanup says
    # it — raw, no-key, empty and failed transcriptions have all returned
    # above.  A presenter that falls over here costs a sign and nothing else,
    # the same rule as ``ended()`` and ``recorded()``: the cleanup still runs
    # and the outcome is what it would have been.
    try:
        await presenter.cleaning()
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "the presenter could not be told the cleanup started: %s",
            exception_text(exc),
        )
    started = time.monotonic()
    try:
        # The language goes with the text: the cleanup selects its prompt from
        # it, and refuses a language it has no prompt for by raising
        # ``CleanerError`` like any other cleanup failure — which the next two
        # lines already handle (``tersio/cleanup.py``, "Two prompts, one
        # decision"; GitHub issue #40).
        # ``translate`` is always passed, so the cleaned road and the
        # translated road are one call shape (GitHub issue #327).
        cleaned_text = await asyncio.to_thread(
            partial(
                cleaner.clean,
                raw_text,
                profile,
                language=language,
                translate=translate,
            )
        )
    except CleanerError as exc:
        cleanup_s = time.monotonic() - started
        logger.warning(
            "cleanup failed (%s) — falling back to the raw text", exception_text(exc)
        )
        return await deliver_fallback(str(exc))
    except Exception as exc:  # noqa: BLE001
        cleanup_s = time.monotonic() - started
        logger.error(
            "unexpected cleanup error (%s) — falling back to the raw text",
            exception_text(exc),
        )
        return await deliver_fallback(str(exc))
    cleanup_s = time.monotonic() - started

    if not cleaned_text.strip():
        # The guards in cleanup.py catch pathological output, not an empty
        # reply; delivering nothing would look identical to a lost dictation.
        logger.warning("cleanup returned nothing — falling back to the raw text")
        return await deliver_fallback("the cleanup returned an empty result")

    logger.info(
        "cleaned %d characters into %d in %.1f s", len(raw_text), len(cleaned_text), cleanup_s
    )

    # ------------------------------------------------------------------
    # Step 4 — the number-and-time guard.  Two strings and no collaborator:
    # nothing is asked, nothing is refused, and the finding rides along with
    # the text ("The number-and-time guard" above).
    # ------------------------------------------------------------------
    # The text that is about to be delivered is a translation exactly when the
    # cleanup asked for one and the language was one it translates -- the
    # cleanup module's answer, not a language test here (GitHub issue #298).
    target_language = translation_target(language, translate=translate)
    moved = compare_quantities(
        raw_text, cleaned_text, translation=target_language is not None
    )
    numbers_changed = moved.differ
    if numbers_changed:
        # Only the count: the numbers themselves are words the user said, and
        # no log line carries dictation text (GitHub issue #362).
        logger.warning(
            "the cleanup changed %d number(s) or time(s). The text is being "
            "delivered anyway, marked — this is GitHub issue #24's defect and "
            "the log line records it so the eval loop can count it.",
            moved.changed,
        )

    # ------------------------------------------------------------------
    # Step 5 — give the user the cleaned text.
    # ------------------------------------------------------------------
    delivered = await show(cleaned_text)
    return await finish(
        "undelivered" if not delivered.reached
        else "boxed_cleaned" if delivered.boxed
        else "pasted_cleaned" if delivered.pasted
        else "clipboard_cleaned",
        delivered,
        raw_text=raw_text,
        cleaned_text=cleaned_text,
    )


#: Distinguishes "the table says say nothing" from "the table has no row".
#: A plain ``.get(outcome)`` cannot tell those apart, and they are opposite
#: kinds of thing: one is the design, the other is a bug.
_MISSING = object()


def _sync_notify(notifier: "Notifier"):
    """Wrap the async notifier for :mod:`tersio.emplog`, which is not async.

    The log writer runs in a worker thread and can only be handed a plain
    callable.  It fires at most once per run — on the first failed write — so
    scheduling one coroutine back onto the loop from that thread is the whole
    of what this needs to do.  A loop that has already stopped means Tersio is
    shutting down, and a notification about a log entry is not worth reviving
    it for.
    """
    loop = asyncio.get_running_loop()

    def say(message: str) -> None:
        try:
            asyncio.run_coroutine_threadsafe(notifier.say(message), loop)
        except RuntimeError as exc:
            logger.warning(
                "could not show %r: the event loop is gone (%s)",
                message,
                exception_text(exc),
            )

    return say


#: Re-exported rather than redefined.  They moved to :mod:`tersio.present` with
#: the code that discovers them, and ``pipeline.Delivered`` still names the same
#: type it always did — the result describes what became of the text, which is
#: this module's subject whoever produces it.
__all__ = [
    "CLIPBOARD_REPLACED",
    "CLIPBOARD_TEXT_KIND",
    "CLIPBOARD_UNREACHABLE",
    "CLEANING_MODES",
    "MODE_CLEANED",
    "MODE_RAW",
    "MODE_TRANSLATED",
    "FAILED_OUTCOMES",
    "OUTCOMES",
    "OUTCOME_NOTICE",
    "PASTE_FAILED",
    "PRESENTER_FAILED",
    "Delivered",
    "FinishedDictation",
    "process",
]
