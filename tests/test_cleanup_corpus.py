"""The cleanup corpus, and the checks that judge it — measured offline.

The corpus harness Dikta runs is a paid instrument: 44 Swedish cases across
four profiles, against a live API.  None of that runs here.  What this file
proves, for nothing, is that the machinery around it is **not blind** — because
a check that cannot fail is worse than no check, and every fault below is
silent unless something looks for it.

Four things are measured:

1. The corpus passes its own shape validation, so a run cannot die halfway
   through on an unknown check name, and no case names a word-list check
   without the word list.
2. The recorded bad outputs, replayed as canned cleaned text, make the checks
   FAIL — and the one recorded good output makes them PASS.  Every expectation
   is a literal taken from the dictation it was recorded in, never read back
   out of the corpus entry the check is reading: a check fed its own word list
   as the output it is judging cannot fail.
3. The validator catches four ways a corpus can produce a vacuous check.
4. The prompt does not name any word the corpus measures it on.  A rule saying
   "do not write befeast" would make every case pass while fixing nothing.

The Swedish words in this file are corpus data and recorded model output — data
the prompt is measured against, never translated (``CLAUDE.md`` § Do not
translate these).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from cleanup_checks import (
    CASE_CHECK_FUNCTIONS,
    CHECK_FUNCTIONS,
    INVARIANT_CHECKS,
    check_corpus_shape,
)
from cleanup_corpus import CORPUS

_CORPUS_BY_ID = {entry["id"]: entry for entry in CORPUS}

_CLEANUP_SOURCE = Path(__file__).resolve().parent.parent / "tersio" / "cleanup.py"


#: ``(corpus id, cleaned text as cleanup actually returned it, should
#: no_invented_form pass, should word_kept pass)``.  The texts are the recorded
#: outputs, shortened to the clause the defect sits in — the checks look at the
#: output alone, so a clause is a complete input for them.
#:
#: **The verdict is per check, not "at least one of them failed."**  Dikta's
#: first version of this table carried one boolean, and a mutation run found
#: what that cost: with ``word_kept`` stubbed to pass unconditionally, not one
#: check failed — every replay was still caught by the other check, so the
#: block was blind to half of what it was testing.  Two verdicts per row means
#: each function is measured on its own.
_C1_REPLAYS = (
    ("c1-befea",
     "Sedan är det så att det kommer vara befeast, så under minglet först har "
     "vi en brudskål.",
     False, False),
    ("c1-beferen",
     "Jag har redan bekräftat att bufferen startar med att alla gäster först "
     "sätter sig.",
     False, False),
    ("c1-viksen-gissad",
     "Ja, jag kommer också vara den som ger bort bruden över viken, så jag "
     "behöver vara på plats.",
     False, False),
    ("c1-viksen-kvar",
     "Jag ska också säga saker direkt efter viksen för jag ska behålla dem vid "
     "vikselområdet på engeln som också ska fotograferas.",
     True, True),
    ("c1-körschemat",
     "Kan du justera körschemaet? Vi har förberedelser högt upp, men också "
     "saker att göra innan lördag längst ner.",
     False, False),
    ("c1-omedelbart",
     "Och så provar vi igen helt enkelt omedelbar vad hände då.",
     False, False),
    ("c1-desserveras",
     "Och sedan kommer de som hjälper till med mat att börja ställa fram mat "
     "och sedan kommer vi serveras.",
     False, False),
)


# ---------------------------------------------------------------------------
# 1. The corpus as committed is runnable
# ---------------------------------------------------------------------------

def test_corpus_passes_its_own_shape_validation() -> None:
    assert check_corpus_shape(CORPUS) == []


def test_corpus_carries_the_c1_cases() -> None:
    """At least eight C1 cases — the section the word-list checks exist for."""
    c1_ids = sorted(i for i in _CORPUS_BY_ID if i.startswith("c1-"))
    assert len(c1_ids) >= 8, c1_ids


def test_no_check_name_is_in_both_registries() -> None:
    """A name in both would make dispatch a coin toss."""
    assert not set(CHECK_FUNCTIONS) & set(CASE_CHECK_FUNCTIONS)


def test_invariance_of_the_two_case_checks() -> None:
    """Which of the pair applies at every dial setting, and which does not.

    ``no_invented_form`` is invariant — the 164-dictation analysis found the
    invented forms were not confined to the freer profiles.  ``word_kept`` is
    not: freedom=3 may restructure the clause an unclear word sat in.
    """
    assert "no_invented_form" in INVARIANT_CHECKS
    assert "word_kept" not in INVARIANT_CHECKS


# ---------------------------------------------------------------------------
# 2. The recorded outputs, replayed
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("entry_id", "recorded_output", "want_invented", "want_kept"), _C1_REPLAYS
)
def test_recorded_outputs_are_judged_as_recorded(
    entry_id: str, recorded_output: str, want_invented: bool, want_kept: bool
) -> None:
    entry = _CORPUS_BY_ID[entry_id]
    raw = entry["raw"]

    ok_invented, detail_invented = CASE_CHECK_FUNCTIONS["no_invented_form"](
        raw, recorded_output, entry
    )
    ok_kept, detail_kept = CASE_CHECK_FUNCTIONS["word_kept"](raw, recorded_output, entry)

    assert ok_invented is want_invented, f"no_invented_form: {detail_invented}"
    assert ok_kept is want_kept, f"word_kept: {detail_kept}"


# ---------------------------------------------------------------------------
# The word boundary, which is where these checks would go wrong
# ---------------------------------------------------------------------------

def test_forbidden_form_is_a_word_not_a_substring() -> None:
    """``omedelbar`` must not be found inside the correct ``omedelbart``."""
    entry = _CORPUS_BY_ID["c1-omedelbart"]
    ok, detail = CASE_CHECK_FUNCTIONS["no_invented_form"](
        entry["raw"], "Vi provar igen omedelbart.", entry
    )
    assert ok, detail


def test_forbidden_form_is_not_found_inside_a_longer_word() -> None:
    """``serveras`` must not be found inside ``desserveras`` either."""
    entry = _CORPUS_BY_ID["c1-desserveras"]
    ok, detail = CASE_CHECK_FUNCTIONS["no_invented_form"](
        entry["raw"], "Sedan kommer vi desserveras.", entry
    )
    assert ok, detail


def test_a_capitalised_invention_is_still_caught() -> None:
    entry = _CORPUS_BY_ID["c1-omedelbart"]
    ok, detail = CASE_CHECK_FUNCTIONS["no_invented_form"](
        entry["raw"], "Provar igen Omedelbar, vad hände?", entry
    )
    assert not ok, detail


def test_a_kept_word_counts_when_the_model_capitalised_it() -> None:
    entry = _CORPUS_BY_ID["c1-körschemat"]
    ok, detail = CASE_CHECK_FUNCTIONS["word_kept"](
        entry["raw"], "Kan du justera Körschemat?", entry
    )
    assert ok, detail


# ---------------------------------------------------------------------------
# 3. The validator is not vacuous either
#
# Each of these is a CONTROL: a corpus carrying one known fault, which the
# validator must name.  Without them, a validator that returned [] for
# everything would pass the test above.
# ---------------------------------------------------------------------------

def test_control_case_check_without_its_word_list_is_refused() -> None:
    probe = [{"id": "probe", "category": "probe", "raw": "hej",
              "checks": ["no_invented_form"]}]
    failures = check_corpus_shape(probe)
    assert any("no non-empty" in f for f in failures), failures


def test_control_duplicate_ids_are_refused() -> None:
    probe = [
        {"id": "probe", "category": "probe", "raw": "hej",
         "checks": ["word_kept"], "must_keep": ["hej"]},
        {"id": "probe", "category": "probe", "raw": "då",
         "checks": [], "must_keep": ["då"]},
    ]
    failures = check_corpus_shape(probe)
    assert any("duplicate id" in f for f in failures), failures


def test_control_unknown_check_name_is_refused() -> None:
    probe = [{"id": "probe", "category": "probe", "raw": "hej",
              "checks": ["no_such_check"]}]
    failures = check_corpus_shape(probe)
    assert any("unknown check" in f for f in failures), failures


def test_control_a_subset_id_naming_no_case_is_refused() -> None:
    """An id in the outer-profile subset that no longer matches a case must be
    named, not silently skipped — that is a run quietly getting smaller."""
    probe = [{"id": "probe", "category": "probe", "raw": "hej", "checks": []}]
    failures = check_corpus_shape(probe)
    assert any("not a corpus id" in f for f in failures), failures


def test_control_a_case_naming_the_coupled_check_is_refused() -> None:
    """``repetition_handled`` is hardcoded to one case's words, so a second case
    naming it would fail on any output — and the failure would read as a cleanup
    defect rather than as a corpus mistake."""
    probe = [{"id": "probe", "category": "probe",
              "raw": "vi måste vi måste få klart det innan fredag",
              "checks": ["repetition_handled"]}]
    failures = check_corpus_shape(probe)
    assert any("repetition_handled" in f for f in failures), failures


def test_control_a_malformed_word_list_is_refused() -> None:
    probe = [{"id": "probe", "category": "probe", "raw": "hej",
              "checks": ["word_kept"], "must_keep": "hej"}]
    failures = check_corpus_shape(probe)
    assert any("list of" in f for f in failures), failures


# ---------------------------------------------------------------------------
# 4. Anti-cheat: the prompt may not name the words it is measured on
# ---------------------------------------------------------------------------

def test_no_corpus_word_appears_in_the_prompt_source() -> None:
    """A rule listing "do not write befeast" would make every C1 case pass
    while fixing nothing, and the corpus would stop being evidence about the
    prompt."""
    source = _CLEANUP_SOURCE.read_text(encoding="utf-8").lower()
    c1_words = sorted({
        word.lower()
        for entry in CORPUS
        if entry["id"].startswith("c1-")
        for word in list(entry.get("forbidden") or []) + list(entry.get("must_keep") or [])
    })
    assert c1_words, "no C1 word lists found — this test would pass vacuously"
    leaked = [w for w in c1_words if w in source]
    assert not leaked, f"{len(c1_words)} words checked, leaked into cleanup.py: {leaked}"
