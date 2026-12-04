"""Numbers, times, dates and amounts in a text, read so two texts can be compared.

**One question, one home.**  This module answers *what numbers does this text
contain* and nothing else, and two very different callers ask it:

* :mod:`tersio.pipeline` compares the raw transcription with what the cleanup
  returned, and marks the box when a value moved (GitHub issue #24).
* :mod:`scripts.cleanup_changes` counts the same thing over a whole bench run,
  as the most dangerous column in the cleanup report (GitHub issue #26).

They were one copy from the start rather than two.  ``CLAUDE.md`` § Segregate's
counterweight — duplication is cheaper than the wrong abstraction — is what
would argue for a copy, and it does not apply: the two callers would change
this table for the **same** reason.  A number word Whisper writes that the table
cannot read makes the guard blind and the bench blind in exactly the same way,
and whoever notices it wants it fixed in both places at once.  So the detector
lives here, on the runtime side, and the bench imports it; the direction is that
way round because the app must never depend on the bench harness, and
:mod:`scripts.cleanup_changes` keeps everything that is only the bench's — the
invented words, the dropped clauses, the per-run totals.

Nothing here imports anything but the standard library, so the bench can import
it without pulling in a sound card, a model or a network client.

Why the comparison is mechanical
--------------------------------
The cleanup is told in its own prompt not to change numbers.  It changes them
anyway: *halv tre* came back as *halv tio*, a fluent sentence with a wrong fact
in it, and a prompt instruction is what the corpus work already found
unreliable here.  So the check is arithmetic on the two strings rather than
another sentence in the prompt.

What it is deliberately not
---------------------------
**A lower bound, never a refusal.**  The table below is small, so a quantity
spelled in a way it does not know is *invisible* rather than wrong — a quiet
comparison means *nothing was seen*, not *nothing happened*.  That direction is
chosen so an unreadable text can never block a dictation (``CLAUDE.md``
§ Traps: never guard on a missing fact), and it is why every caller marks
rather than refuses.

Moved out of ``scripts/cleanup_changes.py`` on 2026-08-27, unchanged in
behaviour; ``docs/cleanup-bench.md`` is still the committed definition of what
the bench counts and this module is still what measures against it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

#: Number words this module can read, in the two languages that have a cleanup
#: prompt.  Deliberately small: it covers the numbers people say out loud in a
#: dictation — clock times, ages, counts, prices — and stops there.  Every word
#: outside it makes a quantity invisible rather than wrong, which is why the
#: comparison is a lower bound and every caller says so.
#:
#: The Swedish half is corpus-shaped data (``CLAUDE.md`` § Do not translate
#: these): these are the words Whisper writes when Nicklas says a number, and
#: translating them would stop the table matching anything.
_NUMBER_WORDS: dict[str, int] = {
    # Swedish
    "noll": 0, "ett": 1, "en": 1, "två": 2, "tre": 3, "fyra": 4, "fem": 5,
    "sex": 6, "sju": 7, "åtta": 8, "nio": 9, "tio": 10, "elva": 11, "tolv": 12,
    "tretton": 13, "fjorton": 14, "femton": 15, "sexton": 16, "sjutton": 17,
    "arton": 18, "nitton": 19, "tjugo": 20, "trettio": 30, "fyrtio": 40,
    "femtio": 50, "sextio": 60, "sjuttio": 70, "åttio": 80, "nittio": 90,
    "hundra": 100, "tusen": 1000, "miljon": 1000000, "miljoner": 1000000,
    # English
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000,
    "million": 1000000,
}

#: ``ett`` and ``en`` are also the Swedish indefinite article, and ``one`` and
#: ``a`` behave the same way in English.  Counting *"en fråga"* as the quantity
#: 1 would report a changed number every time the cleanup rewrote an article,
#: which is the one edit it is explicitly allowed to make.  They are read as
#: quantities only when a digit, a currency word or a clock word stands beside
#: them — see :func:`quantities`.
_ALSO_ARTICLES = frozenset({"ett", "en", "one"})

#: Words that make a neighbouring ``ett``/``en``/``one`` a quantity rather than
#: an article: units and clock words.  Small on purpose — a wrong guess here
#: adds a false alarm to the most alarming column in the bench report, and a
#: mark on a box that did not need one.
#:
#: Both numbers of each noun, because Swedish and English alike take the
#: singular after *one*: it is *en timme* and *one hour* that need reading as
#: quantities, and the plural forms are here for the digits beside them.
_QUANTITY_NEIGHBOURS = frozenset({
    "krona", "kronor", "kr", "procent", "grad", "grader", "år", "månad",
    "månader", "vecka", "veckor", "dag", "dagar", "timme", "timmar", "minut",
    "minuter", "sekund", "sekunder", "halv", "kvart", "över",
    "crown", "crowns", "percent", "degree", "degrees", "year", "years",
    "month", "months", "week", "weeks", "day", "days", "hour", "hours",
    "minute", "minutes", "second", "seconds", "half",
    "quarter", "past", "to",
})
#: ``gång``/``gånger`` and ``time``/``times`` are deliberately **not** in the
#: set.  Cutting a repeated *en gång* is the exact repetition removal the
#: cleanup prompt is instructed to perform, and counting the article beside it
#: as the quantity 1 marked every such cleanup as a changed number (wave review
#: of c021483..HEAD, 2026-08-27).  A genuinely changed count — *en gång* →
#: *tre gånger* — is still caught, because every number word above *one*
#: counts wherever it stands.

#: A clock time (``14:30``, ``14.30``) or a date (``2026-08-27``, ``27/8``).
#: Matched before the bare digit runs so ``14:30`` is one quantity rather than
#: the two numbers 14 and 30 — a cleanup that turned ``14:30`` into ``13:40``
#: must not be able to look like two unrelated changes.
#:
#: **The separator is tight — no whitespace on either side.**  With whitespace
#: allowed, a digit ending one sentence and a digit starting the next read as
#: one clock time, and the tail of the second number vanished from the reading
#: entirely, so a cleanup that changed it was invisible (wave review of
#: c021483..HEAD, 2026-08-27, driven: ``"Vi var 12. 250 kronor"`` read as
#: ``12:25``).
_CLOCK_OR_DATE = re.compile(r"\d{1,4}[:./-]\d{1,2}(?:[:./-]\d{1,4})?")

#: A run of digits, with the space or non-breaking space Swedish uses as a
#: thousands separator absorbed: ``22 500`` is one quantity, not two.
_DIGITS = re.compile(r"\d+(?:[   ]\d{3})*(?:[,.]\d+)?")


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _digit_value(token: str) -> str:
    """A digit run as the value it means, with the separators taken out.

    A two-part number — ``2,5`` or ``2.5`` — canonicalises to the same
    colon-joined parts :func:`_clock_value` produces, so the Swedish decimal
    comma and the English decimal point compare equal, and ``2.5`` read as a
    clock by the pattern above still equals ``2,5`` read as a number here
    (wave review of c021483..HEAD, 2026-08-27).  Exact string arithmetic
    throughout — no ``float()`` — so a four-hundred-digit run stays itself
    instead of collapsing to infinity, and a twenty-digit account number keeps
    its last digits.
    """
    stripped = re.sub(r"[   ]", "", token).rstrip(".,")
    parts = re.split(r"[.,]", stripped)
    if len(parts) > 1:
        return ":".join(part.lstrip("0") or "0" for part in parts)
    return parts[0].lstrip("0") or "0"


def _clock_value(token: str) -> str:
    """A clock time or date reduced to its parts, so spelling does not matter.

    ``14:30`` and ``14.30`` are the same time said two ways, and a cleanup
    that only changes the separator has not changed the value.
    """
    return ":".join(part.lstrip("0") or "0" for part in re.split(r"[:./-]", re.sub(r"\s+", "", token)))


#: English *a*/*an* beside one of these is the quantity 1 (*an hour*, *a week*)
#: — what the translation of Swedish *en timme* looks like (issue #311).  Units
#: only: *a half* and *a quarter* are fractions, not a count of one.  Read only
#: on the second look :func:`compare` takes at a difference.
_ENGLISH_ARTICLE_UNITS = frozenset({
    "crown", "percent", "degree", "year", "month", "week", "day", "hour",
    "minute", "second",
})

#: *a second* is the quantity 1 only as a duration, and the ordinal (*a second
#: meeting*) spells the same.  What follows tells them apart: a duration ends
#: the clause or is followed by one of these (*a second later*, *a second or
#: two*, *a second, please*); any other word after it is a noun the ordinal
#: qualifies (issue #321).  A closed list of the common followers, so a word
#: outside it reads as an ordinal.  That guess alone is wrong for *wait a second
#: Nicklas*, so :func:`compare` does not rely on it: it treats every English *a
#: second* as ambiguous and lets it match a 1 on the other side or none (issue
#: #338).  This list serves :func:`quantities` on its own.
_DURATION_FOLLOWERS = frozenset({
    "later", "ago", "earlier", "before", "after", "or", "and", "but", "of",
    "to", "for", "at", "in", "on", "with", "while", "so", "then", "please",
    "longer", "more", "too", "i", "we", "you", "he", "she", "it", "they",
    "the", "a", "an", "that", "this", "there", "here", "is", "was",
})


def _is_ordinal_second(words: list[str], tokens: list[re.Match[str]], index: int) -> bool:
    """Whether the *second* at ``words[index]`` qualifies a noun (*a second meeting*)."""
    if words[index] != "second" or index + 1 >= len(words):
        return False
    gap = tokens[index].string[tokens[index].end():tokens[index + 1].start()]
    if gap.strip():  # punctuation between: the clause ended
        return False
    return words[index + 1] not in _DURATION_FOLLOWERS


def quantities(
    text: str,
    *,
    english_articles: bool = False,
    ambiguous_seconds: list[int] | None = None,
) -> list[str]:
    """Every number, time, date and amount in *text*, as comparable values.

    Returned as a list rather than a set, so a sentence that said *three*
    twice and came back saying it once is a change rather than a match.  Order
    is the order they appear; the comparison in :func:`compare` is a multiset
    comparison, because a cleanup is free to move a clause and that is not a
    changed value.

    A word from :data:`_NUMBER_WORDS` becomes the digits it means, so ``40``
    and ``fyrtio`` compare equal — the prompt's invariant rules tell the model
    to keep digits as digits, and a model that spelled one out has reworded the
    text without changing what it says.  ``ett``, ``en`` and ``one`` are read
    as quantities only next to a unit or a clock word, because they are also
    articles (:data:`_ALSO_ARTICLES`).

    With *ambiguous_seconds* given, an English *a second* is left out of the
    result and its position appended to that list, whatever follows it: duration
    and ordinal spell the same and only the noun side can tell them apart
    (issue #338).  Without it, :func:`_is_ordinal_second` guesses.
    """
    normalised = _normalise(text)
    found: list[tuple[int, str]] = []
    covered: list[tuple[int, int]] = []
    for match in _CLOCK_OR_DATE.finditer(normalised):
        found.append((match.start(), _clock_value(match.group())))
        covered.append(match.span())
    for match in _DIGITS.finditer(normalised):
        if any(start <= match.start() < end for start, end in covered):
            continue
        found.append((match.start(), _digit_value(match.group())))

    tokens = list(re.finditer(r"[^\W_]+", normalised, re.UNICODE))
    words = [token.group().casefold() for token in tokens]
    for index, word in enumerate(words):
        value = _NUMBER_WORDS.get(word)
        if value is None and english_articles and word in ("a", "an"):
            if words[index + 1:index + 2] and words[index + 1] in _ENGLISH_ARTICLE_UNITS:
                if words[index + 1] == "second" and ambiguous_seconds is not None:
                    ambiguous_seconds.append(tokens[index].start())
                    continue
                if _is_ordinal_second(words, tokens, index + 1):
                    continue
                if not any(start <= tokens[index].start() < end for start, end in covered):
                    found.append((tokens[index].start(), "1"))
            continue
        if value is None:
            continue
        if word in _ALSO_ARTICLES:
            neighbours = words[max(0, index - 1):index] + words[index + 1:index + 2]
            if not any(neighbour in _QUANTITY_NEIGHBOURS for neighbour in neighbours):
                continue
        if any(start <= tokens[index].start() < end for start, end in covered):
            continue
        found.append((tokens[index].start(), str(value)))
    return [value for _position, value in sorted(found)]


def difference(left: list[str], right: list[str]) -> list[str]:
    """Everything in *left* that *right* does not also have, counting repeats."""
    remaining = list(right)
    missing: list[str] = []
    for item in left:
        if item in remaining:
            remaining.remove(item)
        else:
            missing.append(item)
    return missing


@dataclass(frozen=True)
class Difference:
    """How the quantities in one text differ from the quantities in another."""

    #: Values the first text had and the second does not, by value.
    lost: list[str] = field(default_factory=list)
    #: Values the second text has and the first did not, by value.
    gained: list[str] = field(default_factory=list)
    #: How many values **moved**, counted once per value rather than once per
    #: list entry.  A value that was lost *and* a value that was gained is one
    #: change, not two: *halv tre* → *halv tio* is one wrong time, and counting
    #: it twice would exaggerate by a factor of two whenever the cleanup
    #: replaced a number rather than deleting it.
    changed: int = 0

    @property
    def differ(self) -> bool:
        """True when any value appeared, vanished or changed."""
        return bool(self.lost or self.gained)


def _forgive_ones(missing: list[str], ambiguous: int) -> list[str]:
    """*missing* without up to *ambiguous* of its 1s: the other side's *a second* may be them."""
    kept: list[str] = []
    for item in missing:
        if item == "1" and ambiguous > 0:
            ambiguous -= 1
            continue
        kept.append(item)
    return kept


def compare(raw: str, cleaned: str, *, translation: bool = False) -> Difference:
    """What the cleanup did to the numbers, read from the two texts alone.

    *raw* is what Whisper heard and *cleaned* is what came back.  Nothing else
    is consulted — no model, no network, no prompt — which is the whole point:
    the instruction telling the cleanup to leave numbers alone is the thing
    being checked, so it cannot also be the check.

    A comparison that finds nothing means **nothing was seen**.  Every caller
    treats that as *carry on*, and a caller that treated it as proof of a
    faithful cleanup would be reading the table's smallness as a guarantee.

    *translation* says the cleaned text is a translation of the raw one.  Only
    then may a Swedish *halv fyra* come back as ``15:30``: an English
    rendering has to pick a clock (issue #320), but a Swedish cleanup that
    writes the afternoon has chosen a fact the speaker did not say, and that
    is marked (issue #332).  The default is the strict reading, because a
    caller that does not know is not on the translation road.
    """
    lost = difference(quantities(raw), quantities(cleaned))
    gained = difference(quantities(cleaned), quantities(raw))
    half_phrase = (
        _SWEDISH_HALF.search(raw)
        or _ENGLISH_HALF_PAST.search(cleaned)
        or _english_half_hours(cleaned)
    )
    if lost or gained or half_phrase:
        # A correct English rendering of Swedish spells some numbers differently
        # (issues #306, #311).  A second reading is taken only of a difference,
        # and only a second reading that finds none overrides it.  The one
        # exception is a half hour the cleaned text spells the English way: the
        # plain reading makes *halv fyra* and *half past four* both 4, which is
        # a moved time passing as a kept one, so there the second reading is the
        # answer.  A cleaned text that still says *halv N* is Swedish and keeps
        # the plain reading.
        raw_seconds: list[int] = []
        cleaned_seconds: list[int] = []
        raw_q = quantities(
            _as_translated(raw, swedish=True), english_articles=True, ambiguous_seconds=raw_seconds,
        )
        cleaned_q = quantities(
            _as_translated(cleaned, swedish=False), english_articles=True,
            ambiguous_seconds=cleaned_seconds,
        )
        if translation:
            cleaned_q = _afternoon_halves_as_read(_swedish_half_hours(raw), cleaned_q)
        # An English *a second* is a 1 or an ordinal; each one may absorb a
        # missing 1 on the other side and nothing else (issue #338).
        second_lost = _forgive_ones(difference(raw_q, cleaned_q), len(cleaned_seconds))
        second_gained = _forgive_ones(difference(cleaned_q, raw_q), len(raw_seconds))
        if not second_lost and not second_gained:
            return Difference()
        if half_phrase and not _SWEDISH_HALF.search(cleaned):
            return Difference(
                lost=second_lost,
                gained=second_gained,
                changed=max(len(second_lost), len(second_gained)),
            )
    return Difference(lost=lost, gained=gained, changed=max(len(lost), len(gained)))


#: ``halv fyra`` (Swedish: half *to* four) and ``half past three`` (English:
#: half *after* three) name the same 3:30.  Hour 1 wraps to 12.  British
#: ``half three`` is ``half past three`` with *past* left out (issue #320); it
#: counts as a time only when the word after it is an hour 1–12, so *half an
#: hour* and *half the team* stay as they are.
_SWEDISH_HALF = re.compile(r"\bhalv\s+(\w+)", re.IGNORECASE | re.UNICODE)
_ENGLISH_HALF_PAST = re.compile(r"\bhalf\s+past\s+(\w+)", re.IGNORECASE | re.UNICODE)
#: Three things make a British *half N* something else (issue #337): *in half*
#: (halving: *fold it in half three times*), a line break between the two words
#: (a paragraph ending in *half* before one starting with a number), and a
#: counted noun after the number (*half two hours*, *half three times*).
_ENGLISH_HALF = re.compile(
    r"(?<!\bin[^\S\n])\bhalf[^\S\n]+(?!past\b)(\w+)"
    r"(?![^\S\n]+(?:times?|hours?|minutes?|days?|weeks?|people|persons?|years?|of)\b)",
    re.IGNORECASE | re.UNICODE,
)


def _hour_of(word: str) -> int | None:
    if word.isdigit():
        value: int | None = int(word)
    else:
        value = _NUMBER_WORDS.get(word.casefold())
    return value if value is not None and 1 <= value <= 12 else None


def _english_half_hours(text: str) -> list[str]:
    """Every British *half N* in *text* whose N is an hour, as ``N:30``."""
    normalised = _normalise(text)
    hours = (_hour_of(match.group(1)) for match in _ENGLISH_HALF.finditer(normalised))
    return [f"{hour}:30" for hour in hours if hour is not None]


def _swedish_half_hours(text: str) -> list[str]:
    """Every Swedish *halv N* in *text* whose N is an hour, as the 12-hour ``H:30`` it names."""
    normalised = _normalise(text)
    hours = (_hour_of(match.group(1)) for match in _SWEDISH_HALF.finditer(normalised))
    return [f"{(hour - 2) % 12 + 1}:30" for hour in hours if hour is not None]


def _afternoon_halves_as_read(swedish_halves: list[str], cleaned: list[str]) -> list[str]:
    """*cleaned* with each Swedish half hour's 24-hour spelling read as its 12-hour one.

    *halv fyra* names 03:30 and 15:30 alike, so ``15:30`` is a correct rendering
    of it in a translation (issue #320), and only there: no other road calls
    this (issue #332).  Only a time the raw side said as a *halv* gets that
    freedom, and each one frees one value: a typed ``3:30`` stays exact, and a
    second ``15:30`` that nothing in the raw text asked for is still a gain.
    ``12:30`` also names 00:30.
    """
    result = list(cleaned)
    unused = list(cleaned)
    unmatched: list[str] = []
    for half in swedish_halves:
        if half in unused:
            unused.remove(half)
        else:
            unmatched.append(half)
    for half in unmatched:
        other = f"{(int(half.split(':')[0]) + 12) % 24}:30"
        if other in unused:
            unused.remove(other)
            result[result.index(other)] = half
    return result


def _as_translated(text: str, *, swedish: bool) -> str:
    """*text* with half-hour phrases rewritten to the clock time they mean.

    A Swedish *halv N* becomes ``(N-1):30`` when *swedish* is true; an English
    *half past N* and a British *half N* (N an hour, issue #320) become
    ``N:30`` on either side, so the raw side may be English too.  The rewrite
    is text-to-text, so :func:`quantities` reads the result with its ordinary
    clock rule.
    """
    text = _normalise(text)

    def english(match: re.Match[str]) -> str:
        hour = _hour_of(match.group(1))
        return match.group() if hour is None else f"{hour}:30"

    text = _ENGLISH_HALF_PAST.sub(english, text)
    text = _ENGLISH_HALF.sub(english, text)
    if not swedish:
        return text

    def swedish_half(match: re.Match[str]) -> str:
        hour = _hour_of(match.group(1))
        return match.group() if hour is None else f"{(hour - 2) % 12 + 1}:30"

    return _SWEDISH_HALF.sub(swedish_half, text)


__all__ = ["Difference", "compare", "difference", "quantities"]
