"""The models the benchmark compares, and what counts as a first load.

**Its own module because both halves of the benchmark need it.**
:mod:`scripts.bench_models` runs the measurements and
:mod:`scripts.bench_report` renders what a person reads; the line-up is the one
fact they share.  The report orders its rows by :data:`CANDIDATES` and names the
ones that produced nothing, the runner spawns a process per candidate, and both
mark a load over :data:`FIRST_LOAD_S` as a download rather than a startup cost.
Left in either half, the other would have to import it back and the two would
form an import cycle (GitHub issue #22).
"""

from __future__ import annotations

from dataclasses import dataclass

#: A load slower than this did not come from the cache — it downloaded the model
#: first.  Measured 2026-08-19 on this machine: a cached load is 1–3 s and the
#: largest candidate's first load was 273 s, so anything in between is still
#: unambiguous.  The number it produces is a download speed, not a startup cost,
#: and saying so is the difference between a caveat and a wrong table.
FIRST_LOAD_S = 30.0


@dataclass(frozen=True)
class Candidate:
    """One model in the comparison, and why it is in it."""

    key: str
    model_id: str
    why: str
    #: Whether Tersio runs this model detecting the language, so its real
    #: transcription is the model bench's ``auto`` run.  False for the Swedish
    #: fine-tunes: Tersio loads its Swedish model locked to Swedish
    #: (``RoutedTranscriber`` builds it with ``SWEDISH``), so theirs is the
    #: ``sv`` run.  **The one home of which is which** (GitHub issue #303);
    #: :mod:`scripts.bench_cases` turns it into the setting a cleanup case is
    #: taken from, and nothing else may match on a candidate's name.
    detects_language: bool = False


#: The models measured, in the order they run — smallest first, so a run that
#: is interrupted has still produced the cheap answers.
#:
#: KB-Whisper is the Swedish fine-tune Dikta settled on; its four sizes are the
#: obvious ladder.  ``turbo`` is a recent multilingual model, in because it can
#: beat an older specialised one and because leaving it out would make "the
#: Swedish model won" unfalsifiable.  All eight are CTranslate2 builds that
#: :mod:`faster_whisper` loads directly.
#:
#: The three ``stock-*`` entries joined on 2026-08-22 for the English
#: measurement (GitHub issue #17), and they are the control the other three
#: could not be.  Each is plain multilingual Whisper at **exactly** one
#: KB-Whisper size, so the difference between a pair of lines is the Swedish
#: fine-tuning and nothing else — which is the question English asks: did tuning
#: a model for Swedish cost it the other language?  ``turbo`` cannot answer
#: that, being a different size and a different generation.
#:
#: ``stock-base`` and ``stock-small`` were added after the first English run,
#: which found that every model able to hear English took four to five times
#: longer per dictation than ``kb-small``, then the only model Tersio shipped.
#: Every one of them was also **larger** than it, so that run could not tell
#: "hearing English costs this much" from "the models that happen to hear
#: English are big".  ``stock-small`` is the like-for-like swap for ``kb-small``
#: and is the entry that separates the two.
#:
#: **That comparison has since been decided, and this list is not where the
#: decision lives.**  GitHub issue #23 shipped ``stock-small`` and ``kb-small``
#: as a routed pair on 2026-08-23 — the first hears every dictation and works
#: out the language, the second hears it again when the first says Swedish.
#: The two ids therefore appear both here and as
#: :data:`tersio.transcribe.DEFAULT_DETECTING_MODEL` and
#: :data:`tersio.transcribe.DEFAULT_SWEDISH_MODEL`, and that is deliberate
#: rather than a duplication to remove: this list is *what was compared* and
#: only ever grows, those two are *what is shipped* and change whenever a later
#: measurement overturns the verdict.  They change for different reasons, so
#: they stay apart — but a session changing either should know the other exists.
CANDIDATES: list[Candidate] = [
    Candidate("kb-base", "KBLab/kb-whisper-base", "Swedish fine-tune, the speed floor"),
    Candidate(
        "kb-small",
        "KBLab/kb-whisper-small",
        "Swedish fine-tune — the Swedish half of the shipped pair",
    ),
    Candidate("kb-medium", "KBLab/kb-whisper-medium", "Swedish fine-tune, one size up"),
    Candidate("kb-large", "KBLab/kb-whisper-large", "Swedish fine-tune, the largest"),
    Candidate(
        "stock-base",
        "Systran/faster-whisper-base",
        "stock multilingual, the same size as kb-base — the speed floor that can hear English",
        detects_language=True,
    ),
    Candidate(
        "stock-small",
        "Systran/faster-whisper-small",
        "stock multilingual, the same size as kb-small — the detecting half of the shipped pair",
        detects_language=True,
    ),
    Candidate(
        "stock-medium",
        "Systran/faster-whisper-medium",
        "stock multilingual, the same size as kb-medium — isolates the fine-tune",
        detects_language=True,
    ),
    Candidate(
        "turbo",
        # The organisation was renamed to ``dropbox-dash``. This old id still
        # resolves (Hugging Face redirects it), so it is kept: changing the id
        # changes what the bench downloads.
        "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        "multilingual large-v3-turbo — the non-Swedish control",
        detects_language=True,
    ),
]

BY_KEY = {c.key: c for c in CANDIDATES}
