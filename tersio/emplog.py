"""One line per dictation, so the pilot has something to read.

Every dictation appends one JSON object — one line — to
``~/.local/state/tersio/empirics.jsonl``.  That file is the whole evidence base
for the question this project is measured against: does Nicklas stop rereading
his dictations before he uses them?  Counting outcomes by eye across a week is
not a thing anyone does, and a memory of "it seemed fine" is not a measurement.

**Trimmed from Dikta's ``emplog.py``, which this is the idea of rather than a
copy of.**  Dikta writes two files per dictation, a WAV of the audio beside a
JSON of the metadata, because its purpose is a corpus to tune the cleanup
prompt against.  Tersio's purpose was narrower — Phase 6's pilot asked how
often a dictation went wrong and in what way — so one appendable line replaced
the pair of files, and the audio was not kept at all.  What that bought is a
file that ``wc -l`` answers and that never grows a directory of thousands of
entries, and this module still has both.

**The audio came back on 2026-08-23** (GitHub issue #32), because the cost of
not keeping it — a dictation that came back wrong cannot be replayed — is
exactly what the correction loop needs.  It is *not* back inside this file:
:mod:`tersio.audiostore` writes one WAV per dictation into a directory beside
this one, named after the ``timestamp`` of the line written here.  So a line and
its sound are joined the same way a line and its verdict are, and this file
stays as readable by eye as it was.

Where it lives
--------------
``~/.local/state/tersio/empirics.jsonl`` — the XDG state directory, honouring
``$XDG_STATE_HOME``.  State rather than config or cache: it is neither the
user's settings nor something that can be regenerated.  The directory is
created mode 700 and the file mode 600, because **every line holds the text of
something Nicklas said out loud**.  It is not in the repository and there is no
path by which it could be.

**A directory or a file that already exists is tightened rather than trusted.**
``mkdir(mode=0o700)`` sets the mode of a directory that call creates, and the
mode handed to :func:`os.open` applies only to a file that call creates; both
say nothing at all about one that is already there.  Restore
``~/.local/state/`` from a backup, copy it between machines, or unpack it with a
permissive umask, and the directory can arrive at 0755 and the log at 0644 and
stay that way for ever, after which every sentence Nicklas has dictated is
readable by anything running as any user with a path into them.  So group and
other are taken off the directory before anything is written, and the file's
mode is set again on the open handle.  That is :mod:`tersio.audiostore`'s answer
to the same hole (GitHub issue #48), taken here unchanged so the log and the
recordings beside it cannot disagree about who may read them; GitHub issue #53.

**A tightening that cannot happen is announced, and the line is written
anyway.**  Refusing the write protects nothing: the file is already sitting
there with the wrong permissions whether or not this dictation is added to it,
so refusing costs the sentence just spoken and buys no privacy for the sentences
already in the file.  It cost the recording as well, because
:mod:`tersio.audiostore` names each WAV after the timestamp this module returns
and keeps nothing without one.  Losing real dictations to a hole that is latent
on this machine is the wrong trade.  Decided by Nicklas on 2026-08-24; GitHub
issue #64.

Failure semantics
-----------------
:func:`write_entry` **never raises**, and it is always called *after* the text
has been delivered.  A log that cannot be written is not a reason to lose a
dictation.  The first failure in a run is announced through the caller's notify
callback; the rest are logged only, so a full disk does not turn into one card
per sentence.

**A write that fails costs the recording too**, which is why the announcement
is worth its card: :func:`write_entry` returns ``None``, and
:func:`tersio.audiostore.keep` keeps nothing without a timestamp to name the
file after.  A tightening that fails is a separate piece of news on a budget of
its own — there the line and the recording both survive, and what is announced
is that the file could not be locked down.
"""
from __future__ import annotations

import json
import logging
import os
import stat
import threading
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from tersio.exception_text import exception_text

if TYPE_CHECKING:
    from tersio.config import Profile

logger = logging.getLogger(__name__)

class _OncePerRun:
    """One thing to say on screen once per run, however often it happens.

    **The budget counts attempts made with a notifier, not errors seen** (a
    callback that raises has spent it too), and the distinction is
    not pedantry — it was a real defect, found by review on 2026-08-23.
    :func:`write_verdict` supplies no notifier, because the mark's own caller
    tells the user itself.  While a failure with nobody listening still spent
    the budget, one failed mark meant the *next* failed dictation line was
    written off in silence: no card, no warning, and the log quietly stopping.
    A caller with no notifier can consume nothing, so it does not.

    Logging the error is the caller's, every time and before :meth:`notify`.
    :mod:`tersio.audiostore` holds its budgets with this class too, and passes
    its own *log* so a callback that raises is reported under its name.
    """

    def __init__(self, prefix: str, log: logging.Logger = logger) -> None:
        self._prefix = prefix
        self._log = log
        self._lock = threading.Lock()
        self._spent = False

    def notify(self, notify: Callable[[str], None] | None, message: str) -> None:
        """Show *message* through *notify* if this run has not yet.  Never raises.

        The callback runs outside the lock, and one that raises has still spent
        the budget.
        """
        if notify is None:
            return
        with self._lock:
            first = not self._spent
            self._spent = True
        if not first:
            return
        try:
            notify(message)
        except Exception as notify_exc:  # noqa: BLE001
            self._log.error(
                "%s: the notify callback raised: %s",
                self._prefix,
                exception_text(notify_exc),
            )

    def reset(self) -> None:
        """Forget that the card has been shown (test support only)."""
        with self._lock:
            self._spent = False


#: Announce a failed write once per run rather than once per dictation.
#: Module-level and process-local, so "once per run" means what it says.
_write_failed = _OncePerRun("empirics")

#: The same budget for a permission that could not be tightened, and a
#: **separate** one to hold it: a run can fail to lock the log down and fail
#: to write it at all, and being told about one must not use up the
#: announcement for the other.  :mod:`tersio.audiostore` splits its own
#: budgets for the same reason.
_not_private = _OncePerRun("empirics")


def log_path() -> Path:
    """Where the log lives: ``~/.local/state/tersio/empirics.jsonl``.

    ``$XDG_STATE_HOME`` is honoured when it is set to an absolute path, which
    is what the XDG specification says to do with it; anything else falls back
    to ``~/.local/state``, because a relative value would put the file
    somewhere that depends on the directory the program happened to start in.
    The same rule ``tersio/config.py`` applies to ``$XDG_CONFIG_HOME``.
    """
    xdg = os.environ.get("XDG_STATE_HOME", "")
    base = Path(xdg) if xdg.startswith("/") else Path.home() / ".local" / "state"
    return base / "tersio" / "empirics.jsonl"


def reset_first_error_flag() -> None:
    """Forget that a write, or a tightening, has already failed (test support only)."""
    _write_failed.reset()
    _not_private.reset()


def write_entry(
    *,
    mode: str,
    outcome: str,
    raw_text: str | None,
    cleaned_text: str | None = None,
    profile: "Profile | None" = None,
    cleanup_provider: str | None = None,
    cleanup_model: str | None = None,
    whisper_model: str,
    language: str | None = None,
    confidence: float | None = None,
    detected: bool = False,
    audio_duration_s: float | None = None,
    audio_peak: float | None = None,
    transcribe_s: float | None = None,
    cleanup_s: float | None = None,
    target_window: str | None = None,
    delivered_window: str | None = None,
    fallback_reason: str | None = None,
    numbers_changed: bool | None = None,
    allowed_languages: "list[str] | None" = None,
    substituted_from: str | None = None,
    substituted_from_confidence: float | None = None,
    target_language: str | None = None,
    microphone_lost_after_s: float | None = None,
    notify: Callable[[str], None] | None = None,
    path: Path | None = None,
) -> str | None:
    """Append one line describing this dictation.  Never raises.

    Parameters
    ----------
    mode:
        The delivery mode the dictation ran in: ``"cleaned"``, ``"raw"`` or
        ``"translated"`` (GitHub issue #298).  A hotkey chooses it --
        ``tersio-translate`` chooses translated mode (#299) -- except that a
        command-line run presses none.  The *intended*
        mode — a cleaned dictation that fell back to raw text is still
        ``"cleaned"`` here, and ``outcome`` is what says it fell back.
    outcome:
        One of ``tersio.pipeline.OUTCOMES``.  That module owns the vocabulary,
        and this one stores whatever it is given: a second copy of the list is
        a copy that drifts.
    raw_text:
        What Whisper heard; ``None`` when transcription failed.
    cleaned_text:
        What the cleanup returned; ``None`` in raw mode and whenever cleanup
        did not produce usable text.
    profile:
        The cleanup profile in force; ``None`` in raw mode, which is outside
        the profile system entirely.

        **It says which profile was active, not always which dials shaped the
        text.**  Until GitHub issue #297's English dial sentences reached
        Tersio, an English dictation was cleaned by a fixed prompt the five
        dials did not reach, so a reading that groups older English entries by
        profile is grouping by something that did not act on them.  The line
        does not record which side it falls on.  Since then the dials reach
        both languages (``tersio/cleanup.py``, "Two prompts, one decision").
    cleanup_provider, cleanup_model:
        Who received the text and which model cleaned it; ``None`` in raw mode,
        where nothing was sent anywhere.  The provider is recorded separately
        from the model because an OpenRouter id can name a Claude model, and
        this file is the only per-dictation answer to "who saw this text".

        **They say who the text *would* have gone to, not who saw it.**  Every
        cleaned-hotkey dictation names them, including the ones where the
        cleanup was never called at all — no cleaner was built, or Tersio had
        no usable key.  Counting entries that name a provider therefore
        over-counts.  ``cleanup_s`` is what separates them: ``None`` means the
        cleanup was never called and nothing left this machine, while any
        number means it was called, whether or not it came back.
    whisper_model:
        Which model produced the text that was **delivered**.  Tersio holds two
        and routes each dictation to the one that hears its language
        (``tersio/route.py``), so this is per dictation rather than per
        configuration: a Swedish dictation names the Swedish model, an English
        one names the model that detects.  A dictation whose transcription
        failed outright names the model that hears first, because that is the
        one that tried.

        There is still exactly **one line per dictation**.  A Swedish dictation
        is heard twice and logged once; two lines would make every Swedish
        dictation look like two dictations to anything counting them.
    language, confidence, detected:
        The language Whisper reported for this dictation, how sure it was, and
        whether it worked the language out from the audio at all — straight off
        ``tersio.transcribe.Transcription``, which owns all three names.  They
        are here because a dictation that came back wrong can be wrong in two
        unrelated ways — the words were misheard, or the *language* was — and
        only these fields separate them.

        **``detected`` is what says whether the language was measured**, and it
        is recorded rather than inferred from a missing confidence.  The two
        usually agree, but they are not the same fact: ``tersio.transcribe``
        reads the probability defensively, so a faster-whisper that stopped
        exposing it would produce a detected run with no confidence, and a
        reader deducing "locked by the setting" from the empty confidence would
        be reading the opposite of what happened.  A ``None`` language means
        Whisper was never asked at all, which is what a failed transcription
        looks like.
    audio_duration_s, transcribe_s, cleanup_s:
        Seconds of speech, and how long each step took.  ``None`` for a step
        that did not run.
    audio_peak:
        The loudest sample in the recording, 0.0 to 1.0.  It is here because a
        dictation that came back wrong has two very different explanations —
        the model misheard, or the microphone was too quiet to hear — and
        without this number the log cannot tell them apart.  Phase 6's pilot
        spent a day on the wrong one of the two.  ``None`` when there was no
        audio at all.
    target_window, delivered_window:
        Human-readable names of the window the dictation was spoken into and
        the one focused when it was delivered.  **``delivered_window`` is for
        pasted dictations only** (GitHub issue #85): a box is copied from rather
        than pasted into, so a run showing boxes — the default — turns the focus
        guard off altogether, nothing compares windows and none is recorded at
        the hand-over, and ``delivered_window`` stays ``None``.
        ``target_window`` is filled on every road where the press's window was
        read, the box road included (issue #711); it is ``None`` when the
        reading failed or was not taken (a key pressed while a box stood, where
        a reading would name the box: issues #723, #725).  On a *pasted* dictation both are filled,
        and they differ exactly when the focus guard fired, which is the fact
        worth being able to count.  So a reading that counts fires counts them
        among the lines that carry a ``delivered_window`` at all, never among
        all dictations: a filled ``target_window`` beside an empty
        ``delivered_window`` is not a fire, it is a road that never compared.
    fallback_reason:
        Why cleanup was skipped, when it was.  The ``CleanerError`` messages
        carry distinct markers (``output_guard:``, a timeout, a connection
        failure), so causes stay apart in the log — and a dictation in a
        language the cleanup has no prompt for carries
        ``tersio.cleanup.NO_PROMPT_REASON``, which is a decision rather than a
        failure and is meant to be counted on its own.
    numbers_changed:
        What the number-and-time guard found: the cleanup returned a number,
        time or amount that is not the one Whisper heard (GitHub issue #24).
        ``True`` means it fired, ``False`` means it ran and every value held,
        and ``None`` means **it never ran** — raw mode, a cleanup that failed,
        a dictation that produced no text.

        The three states are kept apart on purpose.  A reading counting how
        often the cleanup invents a number needs the denominator as well as the
        numerator, and a ``None`` folded into ``False`` would put every raw
        dictation into it.

        **Which** values moved is not recorded, because it is derivable: the
        line already holds ``raw_text`` and ``cleaned_text``, and
        :func:`tersio.quantities.compare` is the same function that decided
        this field, told it was judging a translation exactly when
        ``target_language`` is set (issue #332).  A second copy of the answer beside the question is a copy
        that drifts.

        It never affected the dictation.  The guard marks the box and changes
        nothing else — see :data:`tersio.box.NUMBERS_CHANGED`.
    allowed_languages, substituted_from, substituted_from_confidence:
        The language rule and what it did to this dictation (GitHub issue
        #101).  ``allowed_languages`` is the set the router **acted on** when
        this dictation was spoken — the configured list after start-up
        lower-cased and de-duplicated it (``RoutedTranscriber.allowed_languages``,
        GitHub issue #113), in the order first written, so ``["SV", "sv", " en "]``
        is recorded as ``["sv", "en"]``.  Empty means every language was
        allowed, which is the default and what every line written before the
        setting existed means.  Lines written before #113 hold ``config.py``'s list —
        stripped, with blank entries dropped, but not lower-cased or
        de-duplicated — and are not rewritten; they differ from what the
        router acted on only for a configuration with mixed case or
        duplicates.

        ``substituted_from`` is the language this dictation was **first** heard
        as, when that was outside the set and it was heard again as the
        best-scoring language inside it; ``substituted_from_confidence`` is how
        sure the model was of that refused guess.  Both are ``None`` when no
        substitution happened.

        **The three are recorded together because two of them are the
        denominator.**  A ``null`` ``substituted_from`` covers two facts —
        nothing was configured, and the language was allowed — and a reading
        counting how often the rule fires needs to know which, the same lesson
        ``numbers_changed`` learned one field up.  ``allowed_languages`` is what
        separates them, and it is a per-dictation copy of a setting for the same
        reason ``cleanup_provider`` is: this file is the only per-dictation
        answer to what Tersio was configured to do at the time.

        **The refused guess keeps its own score**, because a wrong guess is
        dangerous in proportion to how sure it was.  The ``confidence`` field
        beside it is the **delivered** language's own score, never a rescaled
        one.  Both facts have one home, ``tersio/route.py``'s ``best_allowed``,
        which is where the number is chosen and where the measurement behind
        them is written.
    target_language:
        The language the delivered text is a **translation into**, or ``None``
        (GitHub issue #298).  ``"en"`` on a Swedish dictation spoken on the
        translate key whose translation the cleanup returned (the pipeline sets it
        before delivery, so an ``undelivered`` outcome -- the clipboard refused
        the text -- still records ``"en"`` beside the translation in
        ``cleaned_text``); ``None`` on every other
        line -- raw, cleaned, **English heard on the translate key** (cleaned,
        not translated), a translated-mode dictation whose cleanup failed and
        delivered the raw Swedish, and one that had no key.  It names what the
        delivered text *is*, where ``mode`` names what was asked for, so a
        reading that wants the translations reads this field and a reading that
        wants every translate-key press reads ``mode``.  ``language`` still
        holds the language heard (``"sv"``).
    microphone_lost_after_s:
        The seconds the recorder kept when the microphone went silent
        mid-dictation (GitHub issue #245), or ``None`` when it stayed.
        ``0.0`` is the recorder's word for a microphone that sent only exact
        zeros from its first sample (GitHub issue #398): muted or not linked,
        never a quiet room, and it is written only for that case: a time above
        zero is never rounded down to it (GitHub issue #436).  It is what tells an ``empty`` line of that kind
        from one where nobody spoke, whose ``audio_peak`` and
        ``audio_duration_s`` are ``null`` alike.
    notify:
        Called with one short sentence on the first write failure of the run.
        Optional; must be safe to call from this thread.
    path:
        Override for tests; defaults to :func:`log_path`.
    """
    try:
        target = path if path is not None else log_path()

        stamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
        payload: dict[str, object] = {
            "timestamp": stamp,
            "mode": mode,
            "outcome": outcome,
            "raw_text": raw_text,
            "cleaned_text": cleaned_text,
            "profile": _profile_dict(profile),
            "cleanup_provider": cleanup_provider,
            "cleanup_model": cleanup_model,
            "whisper_model": whisper_model,
            "language": language,
            # Stored exactly as Whisper reported it, unlike the durations
            # beside it.  Detection probabilities crowd against 1.0 — Ticket 3's
            # hand-check came back at 1.00 — so rounding would flatten 0.9994
            # and 0.9999 onto one value, and picking a threshold apart from
            # those is precisely what this number is being collected for.
            "confidence": confidence,
            "detected": detected,
            "audio_duration_s": _rounded(audio_duration_s),
            "audio_peak": None if audio_peak is None else round(audio_peak, 5),
            "transcribe_s": _rounded(transcribe_s),
            "cleanup_s": _rounded(cleanup_s),
            "target_window": target_window,
            "delivered_window": delivered_window,
            "fallback_reason": fallback_reason,
            "numbers_changed": numbers_changed,
            "allowed_languages": allowed_languages,
            "substituted_from": substituted_from,
            # Stored exactly as the model reported it, for the reason
            # ``confidence`` above is.
            "substituted_from_confidence": substituted_from_confidence,
            "target_language": target_language,
            "microphone_lost_after_s": _rounded_lost(microphone_lost_after_s),
        }
        _append_line(target, payload, notify)
        logger.debug("empirics: wrote a %s/%s entry", mode, outcome)
        return stamp
    except Exception as exc:  # noqa: BLE001 — logging must never break dictation
        _handle_write_error(exc, notify)
        # **This costs the recording as well as the line**, and that consequence
        # lives one module away where nobody reading this would look for it:
        # :func:`tersio.audiostore.keep` names each WAV after the timestamp
        # returned here and keeps nothing when there is none, because a
        # recording with no log line is the user's voice on disk with nothing
        # pointing at it.  So anything that turns a write into a ``None`` here
        # is deciding about the sound too.  GitHub issue #64.
        return None


#: What a verdict line's ``verdict`` field says when the user marked a dictation
#: wrong.  The first of the vocabulary rather than the whole of it, which is why
#: the field was a string from the start (GitHub issue #35).
VERDICT_WRONG = "wrong"

#: The user copied the text out of the box without changing a character.  That
#: one was right, and it needs no interpretation (GitHub issue #42).
VERDICT_COPIED = "copied"

#: The user changed the text in the box and then copied it.  The sentence they
#: copied is on the line as ``edited_text``.
#:
#: **The value says what happened, not that it was right.**  An edit has two
#: causes that look identical here — Tersio misheard, or the user changed their
#: mind — and only the first is something the cleanup could have got right.
#: Naming this ``correction`` in the record would assert the first, which
#: nothing knows.  Telling the two apart is the eval loop's job (milestone 4),
#: by comparing the edited sentence with the raw transcription and the cleaned
#: one that are already on the dictation's own line.  ``GLOSSARY.md``'s
#: *correction* is still the word for the event; this is the field, and the
#: field withholds the verdict — the same shape as ``numbers_changed``, which
#: marks and never decides.  GitHub issue #42's amendment of 2026-08-27.
VERDICT_EDITED = "edited"

#: Nobody said anything about this dictation: a newer one replaced its box, or
#: the user threw it away with *Dismiss*.  An honest absence rather than a bad
#: mark — the eval loop skips it and the review window can offer it back later
#: (``GLOSSARY.md``, *Unjudged*).
VERDICT_UNJUDGED = "unjudged"

#: This dictation was never put in front of the user to judge: it was pasted
#: rather than boxed, or it was stranded by a lost release with pasting on and
#: went to the clipboard.  **The word is about the judgment surface, not about
#: delivery** — the user got their text either way, and was shown no box to say
#: anything about it.  A fifth word of its own rather than a widened
#: :data:`VERDICT_UNJUDGED`, because that one means *the user was shown a box and
#: said nothing*, and records written before and after would otherwise mean two
#: things under one name (GitHub issue #102, decided 2026-08-29).
VERDICT_NEVER_SHOWN = "never_shown"

#: The whole vocabulary, and it is deliberately closed.  Every dictation ends in
#: exactly one of these five (GitHub issues #42 and #102).  There is no
#: thumbs-up: copying an unedited sentence already says it was right, and a
#: second way to say the same thing costs a decision every single time.
JUDGMENTS = (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_WRONG,
    VERDICT_UNJUDGED,
    VERDICT_NEVER_SHOWN,
)


def write_verdict(
    *,
    dictation: str | None,
    verdict: str = VERDICT_WRONG,
    reason: str | None = None,
    edited_text: str | None = None,
    took_part: bool = False,
    late: bool = False,
    pasted: bool = False,
    clipboard: bool = False,
    notify: Callable[[str], None] | None = None,
    path: Path | None = None,
) -> bool:
    """Record what the user made of a dictation, as a new line linked to it.

    The feedback signal ``/evals`` step 9 asks for: without it a failure that
    happened in real use is in the log and indistinguishable from a success, so
    the corpus only grows when somebody remembers to type a case in.  GitHub
    issue #35.

    **Every dictation ends in one of five judgments** (:data:`JUDGMENTS`),
    rather than in a mark that most dictations never got.  Four came with GitHub
    issue #42; the fifth, :data:`VERDICT_NEVER_SHOWN`, is #102's, for every
    road that reaches the user with no box to judge — a paste, and any road to
    the clipboard: a stranded dictation with pasting on, a box that could not
    be drawn, the pipeline's own rescue after a presenter raised (#155).  They are written by :mod:`tersio.verdict`, which is where the
    vocabulary and the rules about it live; this function only puts them on
    disk.  A dictation with no verdict line is therefore a dictation whose
    judgment failed to be recorded — or one from before the fifth existed, or
    the newest of a run that was killed rather than quit — **or one that
    never reached the user at all**: an empty dictation, a transcription
    error, a cleaned dictation with no key.  Those end with no judgment on
    purpose, because there was nothing to judge.

    **A new line, never an edit of the old one.**  Adding a field to the
    dictation's own line means reading the whole file, changing one line and
    writing it all back — putting every line Nicklas has ever dictated at risk
    of a torn write, to record one word.  The file is opened ``O_APPEND`` for
    exactly this reason (see :func:`write_entry`), and a verdict is small
    enough to live on a line of its own.

    **How the two lines are joined.**  *dictation* is the timestamp
    :func:`write_entry` returned for the line being marked, which is unique per
    line — the log is append-only and written by one process.  A reader pairs
    them on that value.

    Parameters
    ----------
    dictation:
        The marked dictation's ``timestamp``.  ``None`` means the caller has no
        dictation to mark — nothing is written and the return value says so,
        because a verdict pointing at nothing is worse than no verdict.
    verdict:
        Which of :data:`JUDGMENTS` it was.  Stored as it is given, the way
        ``outcome`` is on a dictation line: this module writes the vocabulary
        down and :mod:`tersio.verdict` owns it.
    reason:
        Free text, and **always optional**.  Issue #26's rule, kept here:
        asking a user to explain at the moment something annoyed them is what
        makes people stop signalling at all.  An unexplained mark is worth
        having.
    edited_text:
        The sentence the user copied after changing it, on a
        :data:`VERDICT_EDITED` line; ``None`` on every other judgment.  It is
        stored beside — never instead of — what Whisper heard and what the
        cleanup made of it, which are on the dictation's own line, and beside
        the recording, which is named after that line's timestamp
        (:mod:`tersio.audiostore`).  All four together are what let the eval
        loop tell a cleanup failure from a change of mind; a stored edit on its
        own would not.
    took_part:
        The user copied a **selection** out of this dictation's box at some
        point, with ``Ctrl+C`` (GitHub issue #42's amendment, 2026-08-27).

        **It is not a judgment and there are still exactly five.**  Taking a
        piece means the user is not finished, which says nothing about whether
        the dictation was right.  What it does say is that the dictation was
        *used* — so a dictation Nicklas took two sentences out of and then let
        a newer one replace would otherwise be counted a plain
        :data:`VERDICT_UNJUDGED`, which reads as inattention when it was
        nothing of the kind, and the loop would be miscounting its own
        denominator.

        **It rides on the judgment's line rather than on the dictation's**,
        which is not where the amendment put it.  The dictation's line is
        written the moment the text is handed over, and the ``Ctrl+C`` that
        earns this field happens minutes later — so putting it there means
        reading the whole file back and rewriting one line of it, which is the
        one thing this function exists to avoid (see below, and
        ``CLAUDE.md``).  A dictation's first judgment is exactly one line (a
        later, ``late`` judgment is a further line, never a second first one),
        so there is always one line to carry it, and a reader joins it to the
        dictation on ``dictation`` the same way it joins the verdict itself.
    late:
        This judgment came after the one the dictation already had, within the
        hour (GitHub issue #474, ADR-0014): a second verdict line beside the
        first, never an edit of it.  **The field is written only when it is
        true**, so every line written before it existed, and every in-the-moment
        judgment since, reads as not late with no migration.
    pasted:
        This :data:`VERDICT_NEVER_SHOWN` line is a revision's that was pasted
        over the marking: it reached the user, which a never-shown revision
        otherwise did not.  **Written only when true**, as *late* is.
    clipboard:
        This :data:`VERDICT_NEVER_SHOWN` line is a revision's whose box could
        not be drawn and whose text the clipboard took, so it reached the user
        too.  Written only when true.
    notify:
        Called with one short sentence on the first write failure of the run —
        the very once-per-run budget :func:`write_entry` uses, so a full disk
        costs one card between them rather than two.
    path:
        Override for tests; defaults to :func:`log_path`.

    Returns
    -------
    bool
        Whether a line was written.  The caller needs this to tell the user
        whether the mark landed; unlike a dictation, a mark that vanished
        silently teaches the user the gesture does nothing.
    """
    if dictation is None:
        logger.warning("empirics: asked to mark a dictation, but none was named")
        return False

    try:
        target = path if path is not None else log_path()

        payload = {
            "timestamp": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            # Absent on a dictation line, and deliberately so: 59 lines were
            # written before verdicts existed and none of them can grow the
            # field.  So a reader takes a missing ``kind`` to mean dictation
            # rather than treating the old lines as damaged.
            "kind": "verdict",
            "dictation": dictation,
            "verdict": verdict,
            "reason": reason,
            # Absent on the verdict lines written before GitHub issue #42, so a
            # reader takes a missing field the way it takes a missing ``kind``:
            # nothing was edited and nothing was taken in pieces, rather than
            # the line being damaged.
            "edited_text": edited_text,
            "took_part": took_part,
        }
        if late:
            payload["late"] = True
        if pasted:
            payload["pasted"] = True
        if clipboard:
            payload["clipboard"] = True
        _append_line(target, payload, notify)
        logger.info("empirics: %s was judged %r", dictation, verdict)
        return True
    except Exception as exc:  # noqa: BLE001 — the log never breaks the program
        _handle_write_error(exc, notify)
        return False


#: The ``kind`` of a revision's line (GitHub issue #629).  Text and not
#: ``"verdict"``, so :func:`tersio.mirror.read_record` keeps it out of the
#: dictations and counts it apart (GitHub issue #625).
KIND_REVISION = "revision"


def write_revision(
    *,
    source: str,
    text: str,
    instruction_heard: str | None,
    instruction_sent: str | None,
    instruction_by: str,
    outcome: str,
    revised_text: str | None = None,
    refusal_part: str | None = None,
    failure: str | None = None,
    points_at: str | None = None,
    cleanup_provider: str | None = None,
    cleanup_model: str | None = None,
    whisper_model: str | None = None,
    language: str | None = None,
    confidence: float | None = None,
    audio_duration_s: float | None = None,
    notify: Callable[[str], None] | None = None,
    path: Path | None = None,
) -> str | None:
    """Write one revision's line, and return its timestamp.  Never raises.

    GitHub issue #629, spec #624 § The record.  **One line for every revision
    that reached the engine**, a refusal or a failure after sending included;
    a revision stopped before sending writes nothing.  The line holds the
    picked-up text whoever wrote it (ADR-0006: the record stays on the user's
    disk), and its ``timestamp`` is what a judgment points at and what the
    spoken instruction's recording is named after, as a dictation's is.

    Parameters
    ----------
    source:
        Where the text came from: ``"marked"`` (a window) or ``"box"`` (GitHub
        issue #636).
    text:
        The picked-up text, as sent.
    instruction_heard, instruction_sent:
        The instruction as Whisper heard it, and as it was sent.  The two are
        the same today; they are kept apart so a later change to what is sent
        never has to rewrite what was heard.
    instruction_by:
        ``"spoken"`` or ``"typed"`` (GitHub issue #632).
    outcome:
        One of :data:`tersio.revision.OUTCOMES`: ``revised``, a refusal case,
        ``nothing_to_change``, ``engine_unreachable`` or ``unusable_answer``.
    revised_text:
        What came back, for ``revised`` only.
    refusal_part:
        The part a ``one_part`` refusal named, when it was found in the
        instruction.
    failure:
        What went wrong, for a failure: the engine's error, or why a reply was
        unusable.  Never the reply's words.
    points_at:
        The line of the text that was revised, when it came from the box
        (GitHub issue #636); ``None`` for marked text.
    cleanup_provider, cleanup_model:
        The road and the model the revision was sent to.
    whisper_model, language, confidence:
        Which model heard the instruction, and the language it was heard in.
    audio_duration_s:
        How long the spoken instruction was.
    notify, path:
        As :func:`write_entry`'s.
    """
    try:
        target = path if path is not None else log_path()
        stamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
        payload: dict[str, object] = {
            "timestamp": stamp,
            "kind": KIND_REVISION,
            "source": source,
            "points_at": points_at,
            "text": text,
            "instruction_heard": instruction_heard,
            "instruction_sent": instruction_sent,
            "instruction_by": instruction_by,
            "outcome": outcome,
            "revised_text": revised_text,
            "refusal_part": refusal_part,
            "failure": failure,
            "cleanup_provider": cleanup_provider,
            "cleanup_model": cleanup_model,
            "whisper_model": whisper_model,
            "language": language,
            # Stored as Whisper reported it, for the reason write_entry's is.
            "confidence": confidence,
            "audio_duration_s": _rounded(audio_duration_s),
        }
        _append_line(target, payload, notify)
        logger.debug("empirics: wrote a revision entry (%s)", outcome)
        return stamp
    except Exception as exc:  # noqa: BLE001 — the record never breaks the program
        _handle_write_error(exc, notify)
        # As for a dictation, this costs the recording as well: the spoken
        # instruction is kept under this timestamp or not at all.
        return None


def _append_line(
    target: Path, payload: dict[str, object], notify: Callable[[str], None] | None
) -> None:
    """Append *payload* to *target* as one JSON line.  Raises on any failure.

    Every kind of line — a dictation's, a judgment's, a revision's — is written
    the same way, so the way is kept here once.  What a failure costs differs by
    kind, so each writer catches it itself.
    """
    line = json.dumps(payload, ensure_ascii=False) + "\n"
    fd = _open_for_append(target, notify)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(line)


def _open_for_append(target: Path, notify: Callable[[str], None] | None) -> int:
    """Open the log for appending, with its directory and itself made private first.

    The one place either file mode is decided, so the two writers cannot drift
    apart on it.  Opened ``O_APPEND`` so two writes can never interleave, and
    created 0600 from the first byte rather than written and then tightened —
    every line holds something the user said out loud.

    **The 0600 handed to :func:`os.open` only covers a file this call creates.**
    A log that was already there keeps whatever mode it had, so the mode is set
    again on the open handle; :mod:`tersio.audiostore` does exactly this to the
    WAV it writes, for exactly this reason (GitHub issue #48).

    **Neither tightening can stop the write.**  A mode that cannot be changed is
    announced through *notify* and the line is appended anyway — see
    :func:`_tighten` for the argument, and the module docstring for what
    refusing used to cost.  What still ends the write is the open itself
    failing; the caller catches that and announces it.

    Returns the open descriptor, which the caller then owns.
    """
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _tighten(target.parent, notify)

    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    _tighten_open_file(fd, target, notify)
    return fd


def _tighten_open_file(
    fd: int, target: Path, notify: Callable[[str], None] | None
) -> None:
    """Set 0600 on the log through the handle it is already open on.

    Through the descriptor rather than the path, so the file whose mode is
    changed is provably the file about to be written to.  A failure here is
    announced and the write continues, exactly as :func:`_tighten`'s is; the
    descriptor stays open and the caller closes it.
    """
    try:
        found = stat.S_IMODE(os.fstat(fd).st_mode)
    except OSError as exc:
        _announce_loose(target, None, exc, notify)
        return
    if not found & 0o077:
        return
    try:
        os.fchmod(fd, 0o600)
    except OSError as exc:
        _announce_loose(target, found, exc, notify)
        return
    logger.warning(
        "empirics: %s was mode %o and holds the text of what the user said "
        "out loud; tightened to 600",
        target,
        found,
    )


def _tighten(directory: Path, notify: Callable[[str], None] | None) -> None:
    """Take group and other off a directory that was already there.

    ``mkdir(mode=0o700)`` sets the mode of a directory that call creates and
    leaves an existing one exactly as it found it, so a state directory restored
    from a backup can sit at 0755 for ever while every dictation writes into it.
    Only the group and other bits are cleared: a directory the owner has
    deliberately made unwritable stays unwritable, and the write then fails and
    announces itself the way any other failure does.

    **Which is why the mask subtracts rather than selects.**  ``mode & ~0o077``
    takes away exactly the nine bits this function is about and leaves every
    other bit of the mode where it was.  ``mode & 0o700`` — what stood here
    until GitHub issue #63 — kept the owner's three bits and silently dropped
    setuid, setgid and sticky along with group and other, which is not what the
    paragraph above promises.  Sticky on a directory *restricts* who may delete
    what is inside it, so clearing it made the directory less safe, not more;
    setgid decides which group new files land in and is nobody's business here.
    Neither of them lets anyone read anything, and this function's whole subject
    is who can read.  Since GitHub issue #72 this is a repo-wide rule for
    directories, not a property of this function — the argument in full is
    ``docs/adr/0001-a-tightening-never-clears-setuid-setgid-or-sticky.md``, and
    the desktop layer's restore-token tightener follows it too.

    **Never raises, and never costs the line.**  A ``chmod`` that cannot run —
    a state directory on a filesystem with no Unix permissions, a log left owned
    by another user after a restore — is announced through *notify* and the
    dictation is written anyway.  Refusing protected nothing: the file is
    already sitting there with the wrong permissions whether or not this
    sentence is added to it.  GitHub issue #64.

    **A second copy of :func:`tersio.audiostore._tighten` rather than a shared
    one.**  That module imports this one — :func:`tersio.audiostore.audio_dir`
    is derived from :func:`log_path` — so this one cannot import it back without
    a cycle, and the two announcements have to name different files anyway.
    Eight lines duplicated is cheaper than a third module to hold them.  GitHub
    issue #53; #48 is where the audio store's copy came from.  Re-affirmed under
    #63, which added the guard that fails if the two ever disagree about which
    bits go: ``test_the_log_and_the_audio_store_tighten_a_directory_identically``
    in ``tests/test_audiostore.py``.
    """
    try:
        mode = stat.S_IMODE(directory.stat().st_mode)
    except OSError as exc:
        _announce_loose(directory, None, exc, notify)
        return
    if not mode & 0o077:
        return
    try:
        directory.chmod(mode & ~0o077)
    except OSError as exc:
        _announce_loose(directory, mode, exc, notify)
        return
    logger.warning(
        "empirics: %s was mode %o and holds the text of what the user said "
        "out loud; tightened to %o",
        directory,
        mode,
        mode & ~0o077,
    )


def _who_can_reach(mode: int | None) -> str:
    """Who, besides this user, the mode lets at the file — in words, not bits.

    A card saying "mode 0755" tells Nicklas nothing he can act on.  Read as
    *reach* rather than *read*: an execute bit on a directory is permission to
    walk into it, and what is inside is the point.  An unreadable mode is
    reported as the wider of the two, because a permission this code could not
    even look at is not one to be reassuring about.

    **Asked only when there is something to report**, which is why there is no
    third answer: both callers have already found a group or other bit set
    before they get here, so "nobody but you" cannot be the truth at this point.

    A second copy of :func:`tersio.audiostore._who_can_reach`, for the reason
    :func:`_tighten` is one.
    """
    if mode is None or mode & 0o007:
        return "anyone with an account on this machine"
    return "anyone in its group"


def _announce_loose(
    path: Path,
    mode: int | None,
    exc: Exception,
    notify: Callable[[str], None] | None,
) -> None:
    """Say that a permission could not be tightened: in the log always, on screen once.

    The only fallback allowed is the one that announces itself (no silent
    fallback), and this is the announcement that makes writing the
    line anyway allowed rather than a silent degradation.  GitHub issue #64.

    The log line every time, because that is where a later reader reconstructs
    what happened and one line per dictation is what it is for.  The card once
    per run, on this module's own budget: the condition lasts the whole run and
    does not change between dictations, so a card per sentence would say the
    same thing forty times.
    """
    logger.error(
        "empirics: %s could not be made private (%s); it is mode %s and holds "
        "the text of what the user said out loud, so %s can reach it",
        path,
        exception_text(exc),
        "unreadable" if mode is None else format(mode, "o"),
        _who_can_reach(mode),
    )
    _not_private.notify(
        notify,
        "Dictation log not locked down — "
        f"{_who_can_reach(mode)} may be able to read what you dictate",
    )


def _rounded(value: float | None) -> float | None:
    """Three decimals is plenty for a duration nobody will subtract."""
    return None if value is None else round(value, 3)


def _rounded_lost(value: float | None) -> float | None:
    """Like :func:`_rounded`, but never turns a time above zero into ``0.0``.

    ``0.0`` is the record's word for a microphone that sent only exact zeros
    (GitHub issue #398); a kept tail under half a millisecond would round to it
    while the user saw the level card (GitHub issue #436), so it is written as
    the smallest time the record can show, ``0.001``.
    """
    rounded = _rounded(value)
    if value is not None and value > 0.0 and rounded == 0.0:
        return 0.001
    return rounded


def _profile_dict(profile: "Profile | None") -> dict[str, object] | None:
    """The profile's name, identity, five dials and both additions, or ``None``
    in raw mode.

    The additions are stored as they were at this dictation (ADR-0010): an
    edited addition changes what the cleanup does, so the record must say which
    text a line was cleaned under.  The identity (#385) is the string, or
    ``None`` — ``null`` in the line — for a profile that has none; it is what
    lets the mirror tell a name used again from the profile that had it before.
    """
    if profile is None:
        return None
    return {
        "name": profile.name,
        "id": profile.id,
        "polish": profile.polish,
        "written_language": profile.written_language,
        "freedom": profile.freedom,
        "structure": profile.structure,
        "emoji": profile.emoji,
        "addition_swedish": profile.addition_swedish,
        "addition_english": profile.addition_english,
    }


def _handle_write_error(exc: Exception, notify: Callable[[str], None] | None) -> None:
    """Log the failure, and say it once per run.

    A caller with no notifier spends nothing: see :class:`_OncePerRun`.
    """
    logger.error("empirics: the entry could not be written: %s", exception_text(exc))
    _write_failed.notify(notify, "Empirics log not written — the dictation was fine")


__all__ = [
    "JUDGMENTS",
    "KIND_REVISION",
    "VERDICT_COPIED",
    "VERDICT_EDITED",
    "VERDICT_NEVER_SHOWN",
    "VERDICT_UNJUDGED",
    "VERDICT_WRONG",
    "log_path",
    "reset_first_error_flag",
    "write_entry",
    "write_revision",
    "write_verdict",
]
