"""The substitution mark's delivered-language slot never prints a bare code (issue #196).

Issue #109 fixed the refused slot; the delivered slot printed "de's own" for a
language Tersio holds no name for, a word beside a bare code.  Both slots now
read the one naming table.  The closing sentence is grammatical for every
named or unnamed code ("for another language (de)."); the one exception is a
dictation whose language is unknown, which prints "for Language unknown." with
a capital mid-sentence — the label is shared with the language line, and
the test below pins what it does say.
"""

from tersio import box
from tersio.present import FinishedDictation


def _mark(language: str | None, substituted_from: str = "fr") -> str:
    mark = box.marks(
        FinishedDictation(
            text="A sentence.",
            mode="cleaned",
            language=language,
            confidence=0.15,
            substituted_from=substituted_from,
        )
    )
    assert mark is not None
    return mark


def test_a_delivered_language_with_no_name_is_called_another_language() -> None:
    assert _mark("de").endswith("The score below is for another language (de).")


def test_a_delivered_language_with_a_name_is_named() -> None:
    assert _mark("en").endswith("The score below is for English.")


def test_no_language_at_all_still_reads_language_unknown() -> None:
    assert _mark(None).endswith("The score below is for Language unknown.")


def test_the_old_possessive_form_is_gone() -> None:
    assert "'s own" not in _mark("de")
