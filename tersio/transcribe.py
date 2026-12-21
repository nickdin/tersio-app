"""Speech to text, via faster-whisper (CTranslate2).

Copied near-verbatim from Dikta's ``dikta/transcribe.py`` and owned here from
now on (``CLAUDE.md`` § The Dikta boundary: the reuse goes one way, by copy).
Only the wording changed — the model handling, the control-token strip and the
transcription call are Dikta's, unaltered, because they are what two years of
Swedish dictation tuned.

The :class:`Transcriber` loads the model once at construction and keeps it warm
in RAM for as long as the program runs.  Each :meth:`Transcriber.transcribe`
reuses that loaded model, because loading takes seconds and the user is standing
there waiting for their text.

Design notes
------------
* ``compute_type="int8"`` is faster-whisper's recommendation for CPU inference:
  half the memory of float32 and roughly twice the speed on most CPUs, with no
  measurable quality drop for speech.
* ``beam_size=5`` is faster-whisper's default and gives good Swedish quality.
  Drop it to 1 (greedy) only if latency becomes a problem.
* ``vad_filter=True`` trims silence at either end, which speeds up processing
  and cuts hallucinations on near-silent recordings.
* **This module opens no network connection once the model is on disk.**  That
  is what lets raw mode be fully offline (Phase 5).  See below — it took a
  measurement and a change to become true.

Loading offline, and why it is the default
------------------------------------------
faster-whisper hands the model name to huggingface_hub, which by default asks
huggingface.co whether the cached copy is still current — **every start, even
when every file is already in ``~/.cache``**.  Measured 2026-08-19 on this
machine: 0.79 s with ``local_files_only=True`` against 0.72 s without, on a
warm cache and a working connection, so speed is not the argument.

Two things are.  A machine with no network pays whatever the failed lookup
costs before falling back to the cache, at the moment the user is trying to
start dictating.  And "your voice never leaves this machine" is a great deal
easier to defend when nothing reaches out at all.

So :class:`Transcriber` **loads offline first** and only asks the network when
the model is genuinely not on disk — which raises ``LocalEntryNotFoundError``,
a distinct exception rather than a guess at a message.  The retry announces
itself before it starts, because a first run downloads several hundred
megabytes and a silent pause is the worst way to spend it.  This closes what
the since-retired backlog tracked as OQ6.

What a transcription reports, and what ``"auto"`` means
------------------------------------------------------
:meth:`Transcriber.transcribe` returns a :class:`Transcription` — the text plus
the language Whisper says it heard and how sure it was.  Whisper has always
returned that information; this module used to throw it away.

The language setting decides whether the report is a measurement or an echo:

* A **fixed** language (``"sv"``) is a lock.  Whisper skips detection entirely
  and hands the locked code straight back with a confidence of 1.0.  That 1.0
  is not evidence of anything, and :class:`Transcription` records it as
  ``detected=False`` so a later reader cannot mistake it for one.
* ``"auto"`` passes no lock, so Whisper detects the language from the audio and
  the confidence is its own.  Those reports carry ``detected=True``.

Nothing here acts on the language.  This module only stops discarding the fact.
Two other modules read it: :mod:`tersio.route` picks the model that will produce
the delivered text, and :mod:`tersio.pipeline` delivers an English dictation raw
rather than through the Swedish cleanup.

**A detecting call also reports what it scored every other language**
(``Transcription.language_scores``, GitHub issue #101).  Whisper works the whole
list out on the way to picking the winner and has always handed it back; this
module used to keep the winner and throw the rest away.  It is passed on
untidied, because :mod:`tersio.route` reads it to find the best-scoring language
the *user* allows, and the score it finds there is the number the box shows.

**And a call may be locked for that one call**
(``Transcriber.transcribe(audio, language=…)``).  It exists for the re-hearing
that follows: the model is already loaded and being asked the same question with
the language fixed, which is a keyword argument rather than a second gigabyte of
weights.  A locked call reports what a locked Transcriber reports — the setting
back, ``detected=False``, no confidence and no scores.

One :class:`Transcriber`, one model
-----------------------------------
A :class:`Transcriber` wraps exactly one model and every transcription it
returns is stamped with that model's id.  Tersio runs two of them and chooses
between them per dictation; that choice is :mod:`tersio.route`'s and is
deliberately not here, because this class has no business knowing that another
one exists.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import re
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, TextIO

from tersio import road
from tersio.exception_text import exception_text

if TYPE_CHECKING:
    import numpy as np
    from faster_whisper import WhisperModel  # noqa: F401

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Announcing the model download, made without a key press — issue #138
# ---------------------------------------------------------------------------


class FetchReporter(Protocol):
    """Told about a model download while it happens (ADR-0005, issue #138).

    The download is the one outbound connection Tersio makes without a key
    press, so it is never silent: a log line reaches nobody when Tersio was
    started at login.  This is the seam that lets every caller say it in its
    own place — :mod:`tersio.fetchcard` on a card that stays, the install
    script on the terminal (issue #141) — with one place deciding *when* it is
    said: :meth:`Transcriber._load`, and only when the model is not on disk.
    A model already cached never reaches a reporter.

    Three calls, all synchronous, all made from whichever thread is loading the
    model: ``fetching`` before any byte is requested, so the news is out first.
    A reporter should not raise; one that does is logged and ignored, because
    an announcement failing must never cost the model.

    Callable without a notifier or an event loop: an implementation is any
    object with these three methods, and :class:`LogFetchReporter` and
    :class:`TerminalFetchReporter` need nothing else.
    """

    def fetching(self, model_id: str) -> None:
        """The model is not cached and is about to be downloaded."""

    def fetched(self, model_id: str) -> None:
        """The download finished and the model loaded."""

    def failed(self, model_id: str, reason: str) -> None:
        """The download did not finish; *reason* is the error's own words."""


class LogFetchReporter:
    """Says the download in the log, in the words Tersio always used."""

    def fetching(self, model_id: str) -> None:
        logger.warning(
            "the Whisper model %r is not in the local cache — downloading it from "
            "huggingface.co now. This happens once and takes a while (several "
            "hundred megabytes); every start after it is offline.",
            model_id,
        )

    def fetched(self, model_id: str) -> None:
        logger.info("the Whisper model %r is downloaded", model_id)

    def failed(self, model_id: str, reason: str) -> None:
        logger.error(
            "the Whisper model %r could not be downloaded or loaded: %s",
            model_id,
            reason,
        )


class TerminalFetchReporter:
    """Says the download on a terminal, for a script with no notifier.

    The install script (issue #141) uses this.  These lines say which model and
    when; the byte-by-byte bar between them is drawn by ``tersio/install_cli.py``,
    because ``faster_whisper`` hands ``huggingface_hub`` a disabled bar and
    nothing draws one unless the caller switches it back on.
    """

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream

    def _say(self, line: str) -> None:
        print(line, file=self._stream or sys.stderr, flush=True)

    def fetching(self, model_id: str) -> None:
        self._say(
            f"Downloading the speech model {model_id} from huggingface.co "
            "(several hundred megabytes, once)…"
        )

    def fetched(self, model_id: str) -> None:
        self._say(f"The speech model {model_id} is downloaded.")

    def failed(self, model_id: str, reason: str) -> None:
        self._say(f"The speech model {model_id} could not be downloaded: {reason}")


_reporter: contextvars.ContextVar[FetchReporter] = contextvars.ContextVar(
    "tersio_fetch_reporter", default=LogFetchReporter()
)


@contextlib.contextmanager
def fetches_reported_to(reporter: FetchReporter) -> Iterator[None]:
    """For the duration, model downloads on this thread are told to *reporter*.

    A context rather than a constructor argument because a model is built three
    calls down from the caller that has something to say — ``daemon`` →
    :class:`tersio.route.RoutedTranscriber` → :class:`Transcriber` — and every
    layer between would have to carry a parameter it never reads.  It is
    per context (a :mod:`contextvars` value): a thread started afresh has an
    empty one and would miss it, while ``asyncio.to_thread`` copies the
    caller's, so ``daemon`` enters it inside the worker thread that loads.  Outside it the log says it, as
    before.
    """
    token = _reporter.set(reporter)
    try:
        yield
    finally:
        _reporter.reset(token)


def _tell(call: str, model_id: str, *args: str) -> None:
    """Make one call on the current reporter; whatever it raises is logged only."""
    try:
        getattr(_reporter.get(), call)(model_id, *args)
    except Exception as exc:  # noqa: BLE001 — an announcement never costs the model
        logger.error(
            "the fetch reporter failed on %s for %r: %s",
            call,
            model_id,
            exception_text(exc),
        )

#: The model that hears Swedish: a Swedish fine-tune that beats stock ``small``
#: on Swedish speech, and is deaf to every other language.
#:
#: Since 2026-08-23 it is the *second* of Tersio's two models rather than its
#: only one — :mod:`tersio.route` runs it when the first pass reports Swedish.
#: It never detects a language and must never be asked to; see
#: :data:`DEFAULT_DETECTING_MODEL`.
#:
#: **Chosen by Nicklas on 2026-08-19**, from five candidates measured on this
#: machine on six clips of his own voice — the plan's Phase 3, whose table and
#: transcriptions are in ``docs/plans/2026-08-19-tersio-v1-plan.md`` § Build
#: notes.  It arrived here as Dikta's inherited default and stayed, but the
#: reasoning is now this machine's: it returns a ten-second dictation in about
#: 1.5 s where the next size up takes 5 s, and he took the speed knowing it
#: costs two misheard words in six clips.
#:
#: So this is a verdict, not an incumbent — and a reversible one.  What would
#: overturn it is Phase 6's pilot showing those misheard words breaking the
#: sense of real dictation often enough to matter; ``kb-medium`` is the model
#: it would be overturned in favour of, and it made no word errors at all.
DEFAULT_SWEDISH_MODEL = "KBLab/kb-whisper-small"

#: The model that goes first and works out which language was spoken: stock
#: multilingual ``small``, the like-for-like size of :data:`DEFAULT_SWEDISH_MODEL`.
#:
#: **Chosen by the measurement in GitHub issue #17**, 2026-08-23.  What it hears
#: well, what it hears badly, and why the KB fine-tunes cannot do this job at
#: all are in :mod:`tersio.route` — the module the measurement justifies, and
#: the one home for those numbers.
#:
#: This id and :data:`DEFAULT_SWEDISH_MODEL` also appear in
#: ``scripts/bench_candidates.py``, and that is deliberate rather than a
#: duplication to remove.  That list is *what was compared* and only ever grows;
#: these two are *what is shipped* and change whenever a later measurement
#: overturns the verdict.  Different reasons to change, so they stay apart —
#: importing these from the bench roster would mean retiring a candidate
#: silently changed what Tersio ships.  Agreed with the session that split the
#: bench, 2026-08-23; that file carries the other half of this note.
DEFAULT_DETECTING_MODEL = "Systran/faster-whisper-small"

#: Whisper control tokens look like ``<|nospeech|>``, ``<|sv|>``, ``<|0.00|>`` —
#: angle brackets around pipe-delimited content.  They are model bookkeeping,
#: never speech, but faster-whisper occasionally leaks one into a segment's text
#: (seen live in Dikta: a whole dictation transcribed as ``<|nospeech|>``).
_CONTROL_TOKEN_RE = re.compile(r"<\|[^<>]*\|>")


def _strip_control_tokens(text: str) -> str:
    """Remove Whisper control tokens (``<|…|>``) from *text*.

    Runs of whitespace left behind by a removed token collapse to a single
    space, so ``"hej <|nospeech|> då"`` becomes ``"hej då"``.  A token-only
    input collapses to ``""``, which the caller reads as *nothing was heard*.
    Plain angle brackets without pipes (``a < b``) are left alone.
    """
    return " ".join(_CONTROL_TOKEN_RE.sub("", text).split())


#: The language setting that means "let Whisper decide", as opposed to a BCP-47
#: code that locks it.  Whisper's own API spells this as *no language at all*
#: (``language=None``); a config file cannot hold "no value" in a way anyone can
#: read, so the setting spells it out and :func:`_whisper_language` translates.
LANGUAGE_AUTO = "auto"


@dataclass(frozen=True)
class Substitution:
    """The language guess that was refused, and the score it had.

    Written when the detecting model reported a language the user does not
    allow and :mod:`tersio.route` had the dictation heard again as one they do
    (GitHub issue #101).  It is the *refused* guess, never the delivered one:
    the delivered language and its own score stay on
    :class:`Transcription`'s ordinary fields, so nothing has to know about
    substitution to read them correctly.

    Both values are kept because a wrong guess is dangerous in proportion to
    how sure it was (:func:`tersio.route.best_allowed` has the measurement), and
    a substitution recorded without its number could not be told from a
    hesitant one.

    Attributes
    ----------
    language:
        The code the detecting model reported, exactly as it spelled it.
    confidence:
        How sure it was of that, or ``None`` where it did not say.
    """

    language: str
    confidence: float | None = None


@dataclass(frozen=True)
class Transcription:
    """What one recording came back as.

    Attributes
    ----------
    text:
        The words, stripped of Whisper's control tokens and of surrounding
        whitespace.  Empty means nothing was heard — silence, or a key pressed
        by accident.
    language:
        The two-letter code Whisper reports, ``"sv"`` or ``"en"``.  ``None``
        means Whisper was never asked, which happens when there was no audio to
        transcribe.  It never means "Whisper was unsure": an unsure detection is
        still a code, with a low *confidence* beside it.
    confidence:
        How sure Whisper is, 0.0 to 1.0, or ``None`` alongside a ``None``
        language.  **Only meaningful when *detected* is true** — see below.
    detected:
        True when Whisper worked the language out from the audio; false when it
        was handed a locked language and repeated it back.  A locked language
        always arrives with a confidence of 1.0, which is Whisper agreeing with
        the setting rather than agreeing with the speaker, and reading it as a
        measurement would be reading a fabricated fact.
    model:
        Which model produced *text* — the Hugging Face repo id, e.g.
        ``"KBLab/kb-whisper-small"``.  ``None`` means nobody said, which is what
        a hand-built :class:`Transcription` in a test looks like.

        It is here because Tersio runs two models and routes between them
        (:mod:`tersio.route`), so "which model heard this" stopped being
        answerable from the configuration.  The dictation log records it per
        dictation, and a routed transcription names the model whose text was
        **delivered** rather than the one that detected the language — those are
        different models for every Swedish dictation.
    language_scores:
        Every language the model scored for this recording and how it scored
        it, in the model's own order — ``(("de", 0.80), ("sv", 0.15), …)``.
        Whisper works these out on the way to picking *language* and has always
        handed them back (``all_language_probs``); this module used to throw
        them away.

        ``None`` means nobody scored anything, which is a locked pass — Whisper
        skips detection entirely when it is told the language — or a stub in a
        test.  An empty tuple would say "it scored nothing", which is a
        different and impossible thing, so it is never written.

        **They are the raw list, untidied.**  :mod:`tersio.route` reads them to
        find the best-scoring language the user allows (GitHub issue #101), and
        the score it finds there is the one the box shows.  Rescaling them so
        the allowed ones sum to 1 would flatter exactly the dangerous case: a
        confident wrong guess is what destroys a sentence, and it is only
        visible while the delivered language's number is allowed to be small.
    substituted:
        The guess that was refused when the delivered language is not the one
        this recording was first heard as (:class:`Substitution`, GitHub issue
        #101).  ``None`` on every ordinary dictation, which is nearly all of
        them.
    """

    text: str
    language: str | None = None
    confidence: float | None = None
    detected: bool = False
    model: str | None = None
    language_scores: tuple[tuple[str, float], ...] | None = None
    substituted: "Substitution | None" = None


def _whisper_language(language: str) -> str | None:
    """Turn the *language* setting into what Whisper's API wants.

    ``"auto"`` — in any casing, with any surrounding whitespace — becomes
    ``None``, which is how faster-whisper is told to detect the language itself.
    Every other value is passed through untouched, including a code Whisper does
    not know: this is not the place to police language codes, and faster-whisper
    raises on a bad one with a better message than a guess made here.
    """
    return None if language.strip().lower() == LANGUAGE_AUTO else language


# Telling Whisper the words to expect — GitHub issue #1, and what it measured
# -------------------------------------------------------------------------
#
# **Nothing in Tersio passes a word list.**  These two constants and
# :func:`_hint_kwargs` exist so that ``scripts/bench_vocab.py`` can ask the
# question through the shipped code path rather than through a second, similar
# one — a gain measured somewhere else is a gain about somewhere else.
#
# The measurement, 2026-08-27, twelve Swedish clips of Nicklas's voice, 286
# script words, word errors by :mod:`scripts.wordscore`:
#
#   ``kb-small`` — the model Tersio routes Swedish to.  26 errors with no list,
#   22 with the list, and **20 to 23 with a decoy list of nineteen names that
#   appear in none of the clips**.  The decoy beat the real list in one of the
#   two runs that had one.
#
#   ``stock-small`` — the control model.  50, 42, and 44 for the decoy.
#
# So on the model Tersio actually uses, a list of *irrelevant* names buys as
# much as the real one: the reduction is a prompt nudging the decoder's
# register, not the model expecting the words.  The clip holding ``Anthropic,
# Obsidian, KWrite och Konsole`` — the failure this ticket was opened for — got
# **worse** with the list, 3 errors to 4.  On ``stock-small`` the vocabulary does
# work as a vocabulary, visibly, and that is exactly the model whose Swedish
# text Tersio throws away.
#
# **The prompted columns are not repeatable and the unprompted one is.**  Three
# runs of the same script over the same clips gave 26 errors unprompted every
# time, and 20, 22 and 23 for the decoy.  Any future number here needs more than
# one run before it means anything.
#
# **The wiring was therefore declined**: no config field, no word list on a
# dictation.  Issue #1's thread carries the per-clip counts.  Anything reviving
# the idea — issue #2's user-editable vocabulary — re-runs the bench first,
# including the decoy, and beats the decoy before believing a number.

#: Deliver the word list as Whisper's ``initial_prompt`` — text placed in front
#: of the first window, as though the model had already transcribed it.
HINTS_AS_PROMPT = "initial_prompt"

#: Deliver the word list as faster-whisper's ``hotwords`` instead.  Same words,
#: a different place in the decoder's prompt, and the two are mutually
#: exclusive in faster-whisper 1.2.1: an ``initial_prompt`` fills the previous
#: tokens, and ``hotwords`` are only added when there are none
#: (``faster_whisper/transcribe.py``: ``if hotwords and not prefix`` inside the
#: ``if previous_tokens or ...`` branch).  So exactly one of them is ever sent.
HINTS_AS_HOTWORDS = "hotwords"

#: Both deliveries, for a setting to be checked against.
HINT_DELIVERIES = (HINTS_AS_PROMPT, HINTS_AS_HOTWORDS)


class TranscriberError(Exception):
    """The model could not be loaded, or transcription failed."""


class InvalidModelName(TranscriberError):
    """faster-whisper refused a model *size name* as not being one (issue #200).

    Raised by :class:`Transcriber` with only the name it was given.  It cannot
    know which setting held the name; :mod:`tersio.route` does, and turns this
    into a refused setting.
    """

    def __init__(self, name: str, reason: str) -> None:
        super().__init__(f"could not load the Whisper model {name!r}: {reason}")
        self.name = name



def _scores(info: object) -> tuple[tuple[str, float], ...] | None:
    """Read Whisper's per-language scores off *info*, or ``None`` if there are none.

    faster-whisper hands them back as ``all_language_probs``: a list of
    ``(code, probability)`` pairs, its own order, the winner first (verified
    against the installed 1.2.1, ``faster_whisper/transcribe.py`` —
    ``all_language_probs[0]`` is what ``language`` and
    ``language_probability`` are taken from).  It is filled **only** when the
    call passed no language, because a locked call skips detection altogether.

    Read as defensively as the language beside it and for the same reason: a
    stub in a test hands back ``None``, and a version bump that dropped the
    attribute must cost the scores rather than the dictation.  Anything that is
    not a pair of a string and a number is dropped, so one malformed entry
    cannot take the list with it.
    """
    raw = getattr(info, "all_language_probs", None)
    if not raw:
        return None
    try:
        pairs = [
            (str(code), float(probability))
            for code, probability in raw
            if isinstance(code, str) and isinstance(probability, (int, float))
        ]
    except (TypeError, ValueError):
        logger.warning(
            "the model reported language scores in a shape this cannot read "
            "(%r) — the dictation is unaffected, but nothing can be substituted "
            "for it",
            type(raw).__name__,
        )
        return None
    return tuple(pairs) or None


def known_languages() -> frozenset[str] | None:
    """Every language code Whisper can be locked to, or ``None`` if unanswerable.

    What it is for: a language the user configured that the model has never
    heard of must be refused **at startup**, with its own name in the message,
    rather than at the first dictation that needs it (GitHub issue #101).

    ``None`` means the question could not be answered here — faster-whisper is
    not installed, or a version bump moved the list.  That is deliberately not
    an empty set: an empty set says *the model knows no languages*, which would
    refuse every configuration there is.  A caller that gets ``None`` skips the
    check and says so out loud; a check that cannot run must not turn into a
    refusal, and must not turn into silence either.

    **The list is read from a private name**, ``faster_whisper.tokenizer._LANGUAGE_CODES``,
    and that is the right one rather than a shortcut.  It is the exact tuple the
    library validates against — ``Tokenizer.__init__`` raises ``ValueError`` for
    anything outside it — while the public answer,
    ``WhisperModel.supported_languages``, needs a model already loaded, which is
    the ten seconds this check exists to save.  Verified against the installed
    faster-whisper 1.2.1 on 2026-08-27: 100 codes, ``sv`` and ``en`` among them.
    The ``except`` below is what turns a name that moves into a skipped check
    rather than a crash at startup.
    """
    try:
        from faster_whisper.tokenizer import _LANGUAGE_CODES  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "could not read the list of languages Whisper knows (%s) — a "
            "configured language cannot be checked against it, so a code the "
            "model does not know will fail at the dictation that needs it "
            "instead of now",
            exception_text(exc),
        )
        return None
    return frozenset(str(code) for code in _LANGUAGE_CODES)


def _hint_kwargs(vocabulary: "Sequence[str]", hints_as: str) -> dict[str, str]:
    """Turn a word list into the keyword argument that carries it to Whisper.

    An empty list — or one holding nothing but blanks — returns an empty dict,
    so the call made is the call Tersio made before word lists existed rather
    than the same call with a ``None`` bolted on.  That is what keeps "no
    vocabulary configured" indistinguishable from "this feature is not here".

    The words are joined with ``", "`` for both deliveries.  One representation,
    built in one place: the measurement on GitHub issue #1 compared *where* the
    words are put, not how they are punctuated, so a second spelling here would
    be a variant nobody measured.

    Raises
    ------
    TranscriberError
        If *hints_as* is neither of :data:`HINT_DELIVERIES`.  A misspelt setting
        must not turn the vocabulary off in silence — that is exactly the
        degradation nobody would notice, because the dictation still succeeds.
    """
    if hints_as not in HINT_DELIVERIES:
        raise TranscriberError(
            f"{hints_as!r} is not a way to give Whisper a word list. "
            f"Use one of: {', '.join(HINT_DELIVERIES)}."
        )
    words = [word.strip() for word in vocabulary if word and word.strip()]
    if not words:
        return {}
    return {hints_as: ", ".join(words)}


class Transcriber:
    """Wraps a faster-whisper ``WhisperModel`` and keeps it warm.

    Parameters
    ----------
    model_size:
        Either a plain Whisper size (``"small"``, ``"base"``) or a Hugging Face
        repo id.  **Required**: Tersio holds two models with different jobs
        (:mod:`tersio.route`), so there is no longer one of them a default could
        honestly name.  :data:`DEFAULT_DETECTING_MODEL` and
        :data:`DEFAULT_SWEDISH_MODEL` are the two the configuration ships with.
    language:
        BCP-47 language code passed to Whisper, or :data:`LANGUAGE_AUTO`.
        ``"sv"`` locks the model to Swedish; English loanwords still transcribe
        correctly, because the model is multilingual.  ``"auto"`` passes no lock
        and lets Whisper detect the language of each recording — see the module
        docstring for what that changes about the report.  **Required for the
        same reason**: a default of ``"sv"`` is a lock, and a lock applied by
        accident is a model that reports the setting back instead of the
        speaker.
    compute_type:
        CTranslate2 quantisation.  ``"int8"`` is the best speed/accuracy
        trade-off for CPU-only inference, at roughly 450 MB of RAM.
    device:
        ``"cpu"`` or ``"cuda"``.  Tersio runs CPU-only by design: it sits in the
        background all day, so it must not hold the GPU.
    beam_size:
        Beam search width.  5 gives good quality; lower cuts latency.

    Example
    -------
    ::

        t = Transcriber(DEFAULT_SWEDISH_MODEL, "sv")
        audio = np.zeros(16000, dtype=np.float32)  # 1 s of silence
        result = t.transcribe(audio)
        print(result.text, result.language)
    """

    def __init__(
        self,
        model_size: str,
        language: str,
        compute_type: str = "int8",
        device: str = "cpu",
        beam_size: int = 5,
        vocabulary: Sequence[str] = (),
        hints_as: str = HINTS_AS_PROMPT,
    ) -> None:
        # Translated once, here, so that every transcription this Transcriber
        # runs asks Whisper the same question — and so that "auto" appears in
        # exactly one place on the way in.
        self._language = _whisper_language(language)
        self._beam_size = beam_size
        # Stamped onto every Transcription this Transcriber returns, which is
        # how the dictation log says which of Tersio's two models produced the
        # delivered text.  Not exposed as an attribute: nothing needs to ask a
        # loaded model its own name, and a second way to answer the question is
        # a second answer that can disagree.
        self._model_id = model_size
        # Built once, here, for the same reason the language is: every
        # transcription this Transcriber runs must ask Whisper the same
        # question.  An empty vocabulary leaves this an empty dict, so the call
        # below is byte-for-byte the call made before word lists existed.  A
        # misspelt *hints_as* raises now rather than at the first dictation.
        self._hints = _hint_kwargs(vocabulary, hints_as)

        # Late import so this module can be compiled and linted without
        # faster-whisper installed.
        try:
            from faster_whisper import WhisperModel  # noqa: PLC0415
        except ImportError as exc:
            raise TranscriberError(
                f"faster-whisper is not installed. {road.missing_library_remedy()}"
            ) from exc

        logger.info(
            "loading the Whisper model %r from the local cache "
            "(device=%s, compute_type=%s)",
            model_size,
            device,
            compute_type,
        )
        self._model: WhisperModel = self._load(
            WhisperModel, model_size, device, compute_type
        )

        logger.info("Whisper model %r loaded and warm", model_size)

    @staticmethod
    def _load(
        whisper_model: type, model_size: str, device: str, compute_type: str
    ) -> "WhisperModel":
        """Load the model from the local cache, reaching out only if it must.

        See the module docstring, "Loading offline, and why it is the default".
        The distinction that matters is between *the model is not here* — which
        is worth a download — and any other failure, which a download would not
        fix and which is raised as it stands.

        ``LocalEntryNotFoundError`` is imported where it is caught rather than
        at the top of the module: it belongs to huggingface_hub, which arrives
        as faster-whisper's dependency, and this module is meant to import
        without either installed.  An import that fails here means the offline
        attempt failed for a reason that has nothing to do with the cache, so
        it is reported rather than retried.
        """
        try:
            return whisper_model(
                model_size,
                device=device,
                compute_type=compute_type,
                local_files_only=True,
            )
        except Exception as exc:
            try:
                from huggingface_hub.errors import (  # noqa: PLC0415
                    LocalEntryNotFoundError,
                )
            except ImportError:
                LocalEntryNotFoundError = ()  # noqa: N806
            if isinstance(exc, ValueError) and "Invalid model size" in str(exc):
                # faster-whisper's own refusal of a size name it does not
                # have.  Not a cache miss and not a download that failed: the
                # name is wrong, so the caller that knows which setting held
                # it says so (GitHub issue #200).
                raise InvalidModelName(model_size, str(exc)) from exc
            if not isinstance(exc, LocalEntryNotFoundError):
                raise TranscriberError(
                    f"could not load the Whisper model {model_size!r}: {exc}"
                ) from exc

        _tell("fetching", model_size)
        try:
            model = whisper_model(
                model_size,
                device=device,
                compute_type=compute_type,
            )
        except Exception as exc:
            _tell("failed", model_size, str(exc))
            raise TranscriberError(
                f"could not download or load the Whisper model {model_size!r}: {exc}"
            ) from exc
        _tell("fetched", model_size)
        return model

    def transcribe(
        self, audio: np.ndarray | None, *, language: str | None = None
    ) -> Transcription:
        """Turn *audio* into text and a language using the already-loaded model.

        Parameters
        ----------
        audio:
            Float32 NumPy array at 16 kHz, shape ``(N,)``.  ``None`` or an empty
            array returns an empty :class:`Transcription` at once without calling
            the model; what an empty result means is the caller's decision.
        language:
            A language for **this call only**, overriding the one this
            Transcriber was built with.  ``None`` — the ordinary case — uses the
            built-in setting and changes nothing.

            It exists for one caller: :mod:`tersio.route` hearing a dictation
            again as a language the user allows, when the first pass reported
            one they do not (GitHub issue #101).  That is a re-hearing by a
            model that is already loaded, so a per-call override is what it
            costs instead of a second gigabyte of weights.

            A value here is a **lock**, exactly as the constructor's is: Whisper
            skips detection, the report carries ``detected=False`` and no
            confidence, and no scores come back.  Which is right — the number
            worth showing for a substituted dictation was measured by the pass
            that detected, not by this one.

        Returns
        -------
        Transcription
            The text, stripped of surrounding whitespace, plus the language and
            how the language was arrived at.  The text is empty when *audio* is
            ``None``, empty, or only silence.

        Raises
        ------
        TranscriberError
            If *audio* holds integer samples.  See below.

        Notes
        -----
        ``vad_filter=True`` is on, so a recording that is mostly silence (a key
        pressed by accident) comes back empty rather than as a hallucination.
        """
        # Translated here rather than stored, because it belongs to this call.
        # ``None`` means "no override", which is not the same as ``"auto"``:
        # a Transcriber locked to Swedish stays locked unless it is handed a
        # language, and would be unlocked by an override of ``"auto"``.
        locked_to = self._language if language is None else _whisper_language(language)

        if audio is None or len(audio) == 0:
            logger.debug("transcribe() got empty audio — returning nothing")
            return Transcription("", model=self._model_id)

        # Imported when first needed: the config reads two model names from this
        # module, so a module-level import would load numpy for every command
        # that reads the config.
        import numpy as np  # noqa: PLC0415

        # Integer samples are refused rather than converted.  `astype(float32)`
        # on int16 would succeed and leave the samples in the ±32768 range
        # instead of ±1.0 — Whisper then returns confident nonsense with no
        # error anywhere, which is the silent-degradation shape this tree's
        # fail-loud rule exists to prevent.  Tersio's own Recorder always hands
        # over float32; this guard is for the next thing that feeds this method.
        if np.issubdtype(audio.dtype, np.integer):
            raise TranscriberError(
                f"audio arrived as {audio.dtype}, and integer samples cannot be "
                f"converted here without knowing their scale. Divide by the "
                f"format's maximum (32768 for int16) to get float32 in -1.0..1.0 "
                f"before calling transcribe()."
            )

        # CTranslate2 expects float32; float64 converts cleanly.
        if audio.dtype != np.float32:
            audio = audio.astype(np.float32)

        try:
            segments_gen, info = self._model.transcribe(
                audio,
                language=locked_to,
                beam_size=self._beam_size,
                vad_filter=True,
                **self._hints,
            )
            # Consuming the generator is where transcription actually happens.
            segments = list(segments_gen)
        except Exception as exc:
            logger.error("transcription failed: %s", exception_text(exc))
            raise TranscriberError(f"transcription failed: {exc}") from exc

        text = _strip_control_tokens(" ".join(seg.text for seg in segments)).strip()
        result = self._report(text, info, locked_to)
        logger.debug(
            "transcribed %d segment(s), %d characters, language %s (%s)",
            len(segments),
            len(text),
            result.language,
            f"detected, confidence {result.confidence:.2f}"
            if result.detected and result.confidence is not None
            else "locked by the setting",
        )
        return result

    def _report(
        self, text: str, info: object, locked_to: str | None
    ) -> Transcription:
        """Build the :class:`Transcription` from *text* and Whisper's own report.

        *locked_to* is the language this call was actually run with — the
        constructor's setting, or the per-call override.  It is passed in rather
        than read off ``self`` because a re-hearing locks a Transcriber that was
        built to detect, and reading the setting would report that call as a
        detection it was not (GitHub issue #101).

        *info* is faster-whisper's ``TranscriptionInfo``, which always carries
        ``language`` and ``language_probability``.  It is read defensively for
        one reason only: a stubbed model in a test may hand back ``None``, and a
        real-world version bump that drops those attributes must say so in the
        log rather than take the whole dictation down.  The text has already
        been transcribed by this point, and losing it over a missing label would
        be the worse failure.
        """
        language = getattr(info, "language", None)
        confidence = getattr(info, "language_probability", None)
        if language is None:
            logger.warning(
                "the model reported no language for a transcription of %d "
                "characters — the text is delivered, but this dictation's "
                "language is unknown",
                len(text),
            )
            return Transcription(text, model=self._model_id)

        # A locked language is Whisper repeating the setting back, and it always
        # comes with a probability of 1.0 (measured against faster-whisper 1.2.1,
        # `WhisperModel.transcribe`: the `else` branch of "detecting the language
        # if not provided" assigns it unconditionally). Passing that on as a
        # confidence would be inventing a measurement, so it is dropped and the
        # report says plainly that nothing was detected.
        if locked_to is not None:
            return Transcription(text, language=language, model=self._model_id)

        return Transcription(
            text,
            language=language,
            confidence=confidence,
            detected=True,
            model=self._model_id,
            language_scores=_scores(info),
        )


__all__ = [
    "DEFAULT_DETECTING_MODEL",
    "DEFAULT_SWEDISH_MODEL",
    "HINTS_AS_HOTWORDS",
    "HINTS_AS_PROMPT",
    "HINT_DELIVERIES",
    "LANGUAGE_AUTO",
    "FetchReporter",
    "LogFetchReporter",
    "Substitution",
    "TerminalFetchReporter",
    "Transcriber",
    "InvalidModelName",
    "TranscriberError",
    "Transcription",
    "fetches_reported_to",
    "known_languages",
]
