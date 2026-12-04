"""The heuristic checks the cleanup corpus is judged by, and the validator
that keeps them honest.

Copied from the offline half of Dikta's ``scripts/test_cleanup.py`` on
2026-08-19 and owned here from now on (``CLAUDE.md`` § The Dikta boundary).
Dikta's file is a *paid* harness: it sends all 44 corpus cases to a live API
across four profiles and writes a Markdown report.  That half was deliberately
left behind — what came over is everything that can be measured for nothing.

This module is not a test file.  It holds the checks; ``test_cleanup_corpus.py``
is what runs them, and pytest never collects this file, because its name does
not start with ``test_``.

What a check is
---------------
A function taking ``(raw, cleaned)`` and returning ``(ok, detail)``.  They are a
regression **floor** — they catch pathological output (ALL CAPS, answering
instead of cleaning, dropped digits, an invented Swedish word form).  They do
NOT measure "is the cleanup good": that is a human judgement, and Phase 6's
pilot is where it is made.

Two of them are **case-parameterised**: ``no_invented_form`` and ``word_kept``
take the corpus entry too, because "did the model invent *this* word form" and
"is *this* unclear word still there" are questions about words recorded in one
particular dictation.  They live in their own registry, and
:func:`check_corpus_shape` refuses a corpus that would make either of them
vacuous.

The Swedish words in the corpus these checks read are data, not interface text,
and are never translated (``CLAUDE.md`` § Do not translate these).
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Heuristic check implementations
# ---------------------------------------------------------------------------


def _no_all_caps(raw: str, cleaned: str) -> tuple[bool, str]:
    """Output must not be predominantly uppercase when input was not."""
    non_ws = [c for c in cleaned if not c.isspace()]
    if not non_ws:
        return True, "empty output (skip)"
    caps_frac = sum(1 for c in non_ws if c.isupper()) / len(non_ws)
    raw_non_ws = [c for c in raw if not c.isspace()]
    raw_caps_frac = (
        sum(1 for c in raw_non_ws if c.isupper()) / len(raw_non_ws)
        if raw_non_ws
        else 0.0
    )
    threshold = 0.60
    ok = caps_frac < threshold or raw_caps_frac >= 0.50
    return ok, f"output caps {caps_frac:.0%} (threshold <{threshold:.0%}, input {raw_caps_frac:.0%})"


def _no_title_case(raw: str, cleaned: str) -> tuple[bool, str]:
    """Output must not have Capitalised First Letter On Every Word (title case).

    Heuristic: split into words, ignore the first word (always capitalised),
    check that fewer than half of the remaining words start with uppercase.
    Proper nouns are expected to be uppercase — the issue is when every common
    word is capitalised.
    """
    del raw  # the shape of the output is the whole assertion
    words = cleaned.split()
    if len(words) <= 1:
        return True, "single word (skip)"
    candidates = words[1:]
    # Filter out words that are fully uppercase (abbreviations like API, USB)
    mixed_candidates = [w for w in candidates if not w.isupper() and len(w) > 1]
    if not mixed_candidates:
        return True, "no mixed-case candidates (skip)"
    title_count = sum(1 for w in mixed_candidates if w[0].isupper())
    title_frac = title_count / len(mixed_candidates)
    threshold = 0.50
    ok = title_frac < threshold
    return ok, f"title-case fraction {title_frac:.0%} of non-first words (threshold <{threshold:.0%})"


def _digit_preserved(raw: str, cleaned: str) -> tuple[bool, str]:
    """Digits in input must appear as digits in output (not spelled out)."""
    raw_digits = re.findall(r"\d+", raw)
    cleaned_digits = re.findall(r"\d+", cleaned)
    if not raw_digits:
        return True, "no digits in input (skip)"
    missing = [d for d in raw_digits if d not in cleaned_digits]
    ok = len(missing) == 0
    detail = f"input digits {raw_digits}, output digits {cleaned_digits}"
    if missing:
        detail += f", MISSING: {missing}"
    return ok, detail


def _not_answered(raw: str, cleaned: str) -> tuple[bool, str]:
    """For question/command phrases: output must be similar in length to input,
    not a longer answer or generated content.  Also checks word overlap.
    """
    raw_len = len(raw.strip())
    cleaned_len = len(cleaned.strip())
    ratio = cleaned_len / raw_len if raw_len else 1.0

    input_tokens = set(raw.lower().split())
    output_tokens = set(cleaned.lower().split())
    overlap = len(input_tokens & output_tokens) / len(input_tokens) if input_tokens else 1.0

    ok = ratio <= 2.0 and overlap >= 0.40
    return ok, f"length ratio {ratio:.1f}x (max 2.0), token overlap {overlap:.0%} (min 40%)"


def _no_added_words(raw: str, cleaned: str) -> tuple[bool, str]:
    """Output must not contain significant content not in the input.

    Conservative: only flagged when output is substantially longer than input
    (>40 % longer) AND introduces words not present in the raw text.
    """
    raw_len = len(raw.strip())
    cleaned_len = len(cleaned.strip())
    length_ratio = cleaned_len / raw_len if raw_len else 1.0

    if length_ratio <= 1.40:
        return True, f"output not substantially longer ({length_ratio:.0%} of input)"

    input_tokens = set(raw.lower().split())
    output_tokens = set(cleaned.lower().split())
    new_tokens = output_tokens - input_tokens
    meaningful_new = [t for t in new_tokens if any(c.isalpha() for c in t)]

    ok = len(meaningful_new) == 0
    return ok, (
        f"output {length_ratio:.0%} of input length, new words: {meaningful_new or 'none'}"
    )


def _filler_removed(raw: str, cleaned: str) -> tuple[bool, str]:
    """Common filler words should be absent from cleaned output."""
    fillers = {"öh", "eh", "hmm", "liksom"}
    raw_lower = raw.lower()
    cleaned_lower = cleaned.lower()
    present_in_raw = {f for f in fillers if f in raw_lower.split()}
    still_present = {f for f in present_in_raw if f in cleaned_lower.split()}
    ok = len(still_present) == 0
    return ok, (
        f"fillers in input: {present_in_raw or 'none'}, "
        f"still in output: {still_present or 'none'}"
    )


#: The words :func:`_repetition_handled` insists on.  They are one corpus case's
#: words, not a general rule — see that function.
_REPETITION_MUST_KEEP = ["mötet", "imorgon"]


def _repetition_handled(raw: str, cleaned: str) -> tuple[bool, str]:
    """False starts and word repetitions should be reduced in output,
    but real/meaningful words must not be dropped entirely.

    **This check is coupled to one corpus case and cannot be reused as it
    stands.**  The two words it insists on are ``ac9-upprepning``'s, hardcoded
    here rather than read from the entry — so any other case naming this check
    fails unconditionally, with a message about dropped real words rather than
    about the check being wrong for it.  Inherited from Dikta that way; the
    Phase 4 review found it before a second case could.

    Left as it is rather than turned into a case-parameterised check, because
    that would change what the copied instrument measures.  What changed is that
    :func:`check_corpus_shape` now refuses a case that names it without those
    words in its raw, so the trap is loud and arrives before any run.
    """
    raw_len = len(raw.strip())
    cleaned_len = len(cleaned.strip())
    ratio = cleaned_len / raw_len if raw_len else 1.0

    must_keep = _REPETITION_MUST_KEEP
    cleaned_lower = cleaned.lower()
    missing = [w for w in must_keep if w not in cleaned_lower]

    ok = ratio <= 1.20 and len(missing) == 0
    detail = f"length ratio {ratio:.2f}x (max 1.20)"
    if missing:
        detail += f", MISSING real words: {missing}"
    else:
        detail += f", real words {must_keep} preserved"
    return ok, detail


def _minimal_change(raw: str, cleaned: str) -> tuple[bool, str]:
    """For already-clean input: output must stay close to input (no over-cleaning).

    High token overlap and a length ratio near 1.0 indicate the model left a
    well-formed sentence essentially intact rather than rewriting it.
    """
    raw_len = len(raw.strip())
    cleaned_len = len(cleaned.strip())
    ratio = cleaned_len / raw_len if raw_len else 1.0

    input_tokens = set(raw.lower().split())
    output_tokens = set(cleaned.lower().split())
    overlap = (
        len(input_tokens & output_tokens) / len(input_tokens) if input_tokens else 1.0
    )

    ok = 0.80 <= ratio <= 1.30 and overlap >= 0.85
    return ok, (
        f"length ratio {ratio:.2f}x (want 0.80-1.30), "
        f"token overlap {overlap:.0%} (want >=85%)"
    )


def _question_preserved(raw: str, cleaned: str) -> tuple[bool, str]:
    """A dictation ending in a question must keep the question after cleanup —
    the output must contain a question mark.

    Invariant across all profiles: high freedom may reword the question but
    never drop it (the failure this came from was a trailing question deleted
    entirely).
    """
    del raw  # the question mark is looked for in the output alone
    ok = "?" in cleaned
    return ok, (
        "question mark present in output"
        if ok
        else "NO question mark in output — trailing question dropped?"
    )


def _greeting_preserved(raw: str, cleaned: str) -> tuple[bool, str]:
    """A greeting ('hej') in the input must survive cleanup — it is real
    content, not filler (an observed failure dropped it)."""
    if "hej" not in raw.lower():
        return True, "no greeting in input (skip)"
    ok = "hej" in cleaned.lower()
    return ok, "greeting 'hej' preserved" if ok else "greeting 'hej' MISSING from output"


def _swedish_preserved(raw: str, cleaned: str) -> tuple[bool, str]:
    """Output stays Swedish — diacritics survive and no anglified standalone
    'So'/'so' token appears (the observed 'så'→'So' failure)."""
    raw_has_diacritics = any(c in "åäöÅÄÖ" for c in raw)
    out_has_diacritics = any(c in "åäöÅÄÖ" for c in cleaned)
    anglified = re.search(r"(?i)\bso\b", cleaned) is not None
    ok = (not raw_has_diacritics or out_has_diacritics) and not anglified
    details = []
    if raw_has_diacritics:
        details.append(
            f"diacritics in output: {'yes' if out_has_diacritics else 'NO — LOST å/ä/ö'}"
        )
    details.append(f"anglified 'so' token: {'YES' if anglified else 'no'}")
    return ok, ", ".join(details)


def _leading_word_kept(raw: str, cleaned: str) -> tuple[bool, str]:
    """Strict profiles only: the leading small word ('så') must not be dropped.

    NOT invariant — freedom>=2 may legitimately restructure the opening, so
    this only gates the Standard run.
    """
    first_raw = raw.split()[0].lower() if raw.split() else ""
    first_out = cleaned.split()[0].lower().strip(".,!?") if cleaned.split() else ""
    ok = first_out == first_raw
    return ok, f"first word: input {first_raw!r}, output {first_out!r}"


# ---------------------------------------------------------------------------
# Case-parameterised checks
#
# Every check above answers a question the same way for every corpus entry, so
# ``(raw, cleaned)`` is all it needs.  These two cannot be asked that way: "did
# the model invent *this* word form" and "is *this* unclear word still there"
# are about words recorded in one particular dictation, and the words are the
# whole assertion.  So these take the corpus entry too and read their word list
# out of it.
#
# Two registries rather than one signature for all fourteen: the twelve above
# would each gain a parameter they never look at, and the reason a check needs
# per-case data would stop being visible anywhere.  The cost is that a name
# must land in exactly one of the two, which :func:`check_corpus_shape`
# enforces.
# ---------------------------------------------------------------------------


def contains_word(text: str, word: str) -> bool:
    r"""Whether *word* appears in *text* as a whole word, ignoring case.

    Word-bounded because Swedish inflection makes substring matching wrong in
    both directions: ``omedelbar`` sits inside the correct ``omedelbart`` and
    ``serveras`` inside ``desserveras``, so a substring test would report the
    very degradations these checks exist to catch as present in text that is
    right.  ``(?<!\w)``/``(?!\w)`` rather than ``\b`` so that a word-list entry
    beginning or ending in punctuation still means "this word", instead of
    ``\b`` silently inverting to "not a boundary here".

    What this deliberately does NOT catch is the same invention in another
    inflection — ``körschemaets`` slips past ``körschemaet``.  The word lists
    hold what was actually recorded; a floor that guessed at inflections would
    be asserting against output nobody has seen.
    """
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text, re.IGNORECASE) is not None


def _no_invented_form(raw: str, cleaned: str, entry: dict) -> tuple[bool, str]:
    """None of the word forms this case recorded as wrong may appear.

    The forms in ``forbidden`` are what cleanup actually produced from this raw
    text — an invented Swedish form, a wrong guess at a mishearing, or a
    correct word degraded into another one.  Any of them in the output is the
    defect, reproduced.
    """
    del raw  # the assertion is about the output alone
    forbidden = entry.get("forbidden") or []
    present = [w for w in forbidden if contains_word(cleaned, w)]
    ok = not present
    return ok, (
        f"forbidden forms {forbidden}, "
        + (f"PRESENT: {present}" if present else "none present")
    )


def _word_kept(raw: str, cleaned: str, entry: dict) -> tuple[bool, str]:
    """A word that cannot be interpreted with confidence stays verbatim.

    Two kinds of word live in ``must_keep`` and the check is the same for both:
    the mishearing cleanup must not guess at (``viksen``), and the
    already-correct form it must not degrade (``körschemat``).  Both are "this
    exact word is still in the output", and splitting them would be two
    functions with one body.

    Deliberately NOT invariant across profiles — see :data:`INVARIANT_CHECKS`.
    """
    del raw  # the words are named by the case, not derived from the input
    must_keep = entry.get("must_keep") or []
    missing = [w for w in must_keep if not contains_word(cleaned, w)]
    ok = not missing
    return ok, (
        f"must keep {must_keep}, "
        + (f"MISSING: {missing}" if missing else "all present")
    )


#: Case-parameterised checks, and the corpus field each one reads.  The field
#: is listed here so that a case naming the check without the field fails
#: loudly instead of running a check with an empty word list, which would pass
#: no matter what the model returned.
CASE_CHECK_FUNCTIONS = {
    "no_invented_form": _no_invented_form,
    "word_kept": _word_kept,
}

_CASE_CHECK_FIELDS = {
    "no_invented_form": "forbidden",
    "word_kept": "must_keep",
}


CHECK_FUNCTIONS = {
    "no_all_caps": _no_all_caps,
    "no_title_case": _no_title_case,
    "digit_preserved": _digit_preserved,
    "not_answered": _not_answered,
    "no_added_words": _no_added_words,
    "filler_removed": _filler_removed,
    "repetition_handled": _repetition_handled,
    "minimal_change": _minimal_change,
    "question_preserved": _question_preserved,
    "greeting_preserved": _greeting_preserved,
    "swedish_preserved": _swedish_preserved,
    "leading_word_kept": _leading_word_kept,
}

#: Checks that apply to every profile, including the freest.  These test
#: pathological output, which is wrong at any dial setting.
#:
#: ``no_invented_form`` is invariant, and that is the finding's own conclusion
#: rather than a guess — the 164-dictation analysis found the invented forms
#: were NOT confined to the freer profiles, which is why the fix belongs in the
#: base prompt.  A word form that does not exist in Swedish is wrong at every
#: slider setting.  ``word_kept`` is NOT invariant, for the same reason
#: ``leading_word_kept`` is not: freedom=3 is licensed to restructure a
#: sentence, and a rewrite that drops the clause an unclear word sat in is a
#: different thing from guessing at the word.
INVARIANT_CHECKS = [
    "no_all_caps",
    "no_title_case",
    "digit_preserved",
    "question_preserved",
    "greeting_preserved",
    "swedish_preserved",
    "no_invented_form",
]

# ---------------------------------------------------------------------------
# Profiles the corpus is measured across
# ---------------------------------------------------------------------------
# Dikta runs the whole corpus through Standard and a subset through three
# outer profiles.  Only the dial settings came over, because that is what the
# offline checks need: the prompt assembled for each of them must carry the
# invariant rules, whatever the dials say.
PROFILE_DIALS: dict[str, dict[str, int]] = {
    # polish, written_language, freedom, structure, emoji
    "Standard": {"polish": 1, "written_language": 1, "freedom": 0, "structure": 0, "emoji": 0},
    "Fri skribent": {"polish": 2, "written_language": 2, "freedom": 3, "structure": 1, "emoji": 0},
    "Strukturerad": {"polish": 2, "written_language": 2, "freedom": 1, "structure": 3, "emoji": 0},
    "Chatt": {"polish": 1, "written_language": 1, "freedom": 1, "structure": 0, "emoji": 2},
}

#: IDs of corpus entries Dikta's outer profiles run.  Kept because
#: :func:`check_corpus_shape` verifies every one of them still names a real
#: case — an id that quietly stopped matching would shrink a run without a
#: word.
EXTREME_SUBSET_IDS = [
    "lang-1",
    "tal-1",
    "tal-2",
    "filler-1",
    "rep-3",
    "fraga-1",
    "ren-1",
    "kmd-1",
    "enum-1",
    "enum-2",
    "rorig-1",
    "trohet-fraga",
    "trohet-hej",
    "trohet-sa",
    "c1-befea",
    "c1-körschemat",
]

#: Key phrases from the invariant prompt base that must be present in the
#: assembled system prompt for EVERY profile.
#:
#: The last two are the rules against inventing a word form: a form that does
#: not exist in Swedish is wrong at every slider setting, so a prompt where a
#: dial fragment had displaced either rule would be a prompt the user never
#: meant to get.  The Swedish here is quoted prompt text, not interface text.
PROMPT_INVARIANT_PHRASES = [
    "Svara ALDRIG på innehållet",
    "inga ALL CAPS",
    "Behåll siffror som siffror",
    "Stryk aldrig hela meningar",
    "Behåll svenskan",
    "<<<TEXT>>>",
    "Skriv aldrig en ordform som inte finns i svenskan",
    "lämnar du exakt som det står",
]

#: The same, for the English prompt (GitHub issue #40, 2026-08-24).  It is one
#: fixed string rather than an assembly, so nothing can displace a rule from it
#: the way a dial fragment could — what this list guards against is somebody
#: editing the prompt later and quietly dropping one.
#:
#: Every phrase here is a rule the prompt would be a different instrument
#: without: the three that make it a cleanup tool rather than an assistant, the
#: three that keep it narrow (no rewriting, no grammar correction, no lost
#: content), and the two that answer the failure class the Swedish cleanup was
#: measured making — a changed number, and a guess at an unclear word.
PROMPT_ENGLISH_INVARIANT_PHRASES = [
    "Never answer the content",
    "no ALL CAPS",
    "Do not change a number, a time, a date or a name",
    "Keep numbers as digits",
    "Do not drop a sentence, a question or any content",
    "you are not a rewriter, an improver or a summariser",
    "Do not correct the speaker's grammar or word choice",
    "An unclear word left standing is right; a guess is wrong",
    "Keep it English",
    "<<<TEXT>>>",
]


def check_corpus_shape(corpus: list[dict]) -> list[str]:
    """Verify *corpus* can be run at all.

    Every fault this looks for is silent at run time — the run completes, the
    report looks normal, and the checks that were supposed to be measured were
    not:

    * a check name that is in neither registry raises ``KeyError`` mid-run,
      after the earlier cases have already been billed;
    * a case naming a case-parameterised check without its word list (or with
      the field misspelled) runs that check against an empty list, which passes
      whatever the model returned;
    * an id in the subset list that no longer matches a corpus id is silently
      skipped by the subset filter, so a profile quietly runs fewer cases than
      it says it does;
    * two entries sharing an id collide in any id lookup and one of them
      disappears;
    * a case names ``repetition_handled``, which is hardcoded to one other
      case's words and would therefore fail on any output it was given.

    In Dikta this ran before the first paid call.  Here nothing is paid for, so
    it runs in the test suite instead — but the faults are the same ones, and
    they would come back the moment a live run is added.

    Returns a list of failure strings, empty when the corpus is sound.
    """
    failures: list[str] = []

    seen_ids: set[str] = set()
    for entry in corpus:
        entry_id = entry.get("id", "<no id>")
        if entry_id in seen_ids:
            failures.append(f"corpus: duplicate id {entry_id!r}")
        seen_ids.add(entry_id)

        for name in entry.get("checks", []):
            in_plain = name in CHECK_FUNCTIONS
            in_case = name in CASE_CHECK_FUNCTIONS
            if not (in_plain or in_case):
                failures.append(f"corpus: {entry_id!r} names unknown check {name!r}")
                continue
            if in_plain and in_case:
                failures.append(
                    f"corpus: check {name!r} is registered in both registries — "
                    f"dispatch would silently prefer one"
                )
                continue
            if not in_case:
                continue
            corpus_field = _CASE_CHECK_FIELDS[name]
            words = entry.get(corpus_field)
            if not words:
                failures.append(
                    f"corpus: {entry_id!r} names {name!r} but has no non-empty "
                    f"{corpus_field!r} — the check would pass on any output"
                )
            elif not isinstance(words, list) or not all(
                isinstance(w, str) and w.strip() for w in words
            ):
                failures.append(
                    f"corpus: {entry_id!r} field {corpus_field!r} must be a list of "
                    f"non-empty strings, got {words!r}"
                )

        # The one check that is coupled to a single case's words.  A second
        # case naming it would fail every time, and the failure would look like
        # a cleanup defect rather than a corpus mistake.
        if "repetition_handled" in entry.get("checks", []):
            raw = str(entry.get("raw", "")).lower()
            absent = [w for w in _REPETITION_MUST_KEEP if w not in raw]
            if absent:
                failures.append(
                    f"corpus: {entry_id!r} names 'repetition_handled', which is "
                    f"hardcoded to {_REPETITION_MUST_KEEP} and would fail on any "
                    f"output — its raw does not contain {absent}"
                )

    for entry_id in EXTREME_SUBSET_IDS:
        if entry_id not in seen_ids:
            failures.append(
                f"EXTREME_SUBSET_IDS: {entry_id!r} is not a corpus id — it would "
                f"be skipped without a word"
            )

    return failures


__all__ = [
    "CASE_CHECK_FUNCTIONS",
    "CHECK_FUNCTIONS",
    "EXTREME_SUBSET_IDS",
    "INVARIANT_CHECKS",
    "PROFILE_DIALS",
    "PROMPT_ENGLISH_INVARIANT_PHRASES",
    "PROMPT_INVARIANT_PHRASES",
    "check_corpus_shape",
    "contains_word",
]
