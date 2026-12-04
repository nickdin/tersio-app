"""How wrong a transcription was, counted in words rather than judged by eye.

:mod:`scripts.bench_report` renders every model's transcription of every clip
side by side, and until 2026-08-22 choosing between them meant reading all of
them.  Five candidates across twenty-five clips is a hundred and twenty-five
comparisons, and the answer changes with how tired the reader is.  This module
turns the same question into a number: how many words did the model get wrong,
out of how many the script had.

**Word errors, not character errors.**  A misheard word costs the same reread
whether it was three letters or twelve, so each one counts once.  A character
distance would let long words dominate the score.

**What it ignores, on purpose.**  Capitals and punctuation.  Whisper decides
both for itself and neither is a hearing — a model that wrote ``commit, and
push!`` heard exactly what was said.

**What it does not ignore, also on purpose: a number written as digits.**  Every
model turned *tjugotvåtusen femhundra* into ``22 500``, which is a correct
hearing written another way, and this scorer calls it wrong.  Teaching it
otherwise means a number-word expander per language — Swedish and English spell
numbers differently, dates differently again — and that expander would be a new
place for a verdict to be wrong, quietly, in the direction of flattering a
model.  So the count is deliberately pessimistic and the report says so.  Every
candidate reads the same scripts, so the ranking survives; the absolute figure
is an upper bound on the errors, not the errors.

**A score with no script is not a perfect score.**  A clip recorded without its
script has no yardstick, so :attr:`Score.rate` is ``None`` rather than 0.0 —
the same rule the detection score follows in :mod:`scripts.bench_report`, and
for the same reason: an invented denominator reads as a measurement.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

#: A word is a run of letters and digits, and may carry an inner hyphen or
#: apostrophe.  ``don't`` and ``twenty-two`` are each one word: splitting them
#: would score a model that heard them perfectly as having produced two words
#: where the script had one.  The class is Unicode-wide rather than ASCII, so
#: å, ä and ö are letters here and are not stripped as punctuation.
_WORD = re.compile(r"[^\W_]+(?:[-'’][^\W_]+)*", re.UNICODE)


def words(text: str) -> list[str]:
    """*text* as the list of words a score is counted over.

    Lower-cased, punctuation dropped, and normalised to Unicode NFC so that an
    ``ä`` typed as one character and an ``ä`` composed of two compare equal.
    Whisper's output and a hand-typed script do not always agree on that.
    """
    return _WORD.findall(unicodedata.normalize("NFC", text).casefold())


@dataclass(frozen=True)
class Score:
    """How many words a model got wrong, out of how many the script had."""

    errors: int
    reference_words: int

    @property
    def rate(self) -> float | None:
        """Errors per script word, or ``None`` when there was no script.

        Above 1.0 is possible and is not a bug: a model that invents a long
        sentence over a two-word command has made more errors than the script
        had words.
        """
        if self.reference_words == 0:
            return None
        return self.errors / self.reference_words


def score(said: str | None, heard: str | None) -> Score:
    """Compare what was read aloud against what a model heard.

    *said* is the stored script — the yardstick written before anyone spoke.
    *heard* is the transcription.  Either may be ``None``, which is treated as
    no words at all: a clip with no script, or a model that returned nothing.
    """
    reference = words(said or "")
    return Score(errors=_distance(reference, words(heard or "")), reference_words=len(reference))


def total(scores: list[Score]) -> Score:
    """Every clip's score added into one, for a candidate's line in the table."""
    return Score(
        errors=sum(s.errors for s in scores),
        reference_words=sum(s.reference_words for s in scores),
    )


def _distance(reference: list[str], heard: list[str]) -> int:
    """Words to change, insert or drop to turn *heard* into *reference*.

    Levenshtein over words, two rows at a time rather than a full matrix — the
    scripts are sentences, but the model is free to answer with a paragraph and
    the matrix is the product of the two lengths.
    """
    if not reference:
        return len(heard)
    previous = list(range(len(reference) + 1))
    for index, word in enumerate(heard, start=1):
        current = [index]
        for position, wanted in enumerate(reference, start=1):
            current.append(
                min(
                    previous[position] + 1,  # drop a word the model invented
                    current[position - 1] + 1,  # the model missed a word
                    previous[position - 1] + (word != wanted),  # heard another word
                )
            )
        previous = current
    return previous[-1]


__all__ = ["Score", "score", "total", "words"]
