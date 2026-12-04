"""The substitution mark reads as one sentence, named or not (issue #109).

The language the mark says was heard first is, by definition, one the user does
not allow, so it is almost never one Tersio holds a name for.  It must not
appear as a bare two-letter code beside a language named as a word.
"""

from tersio import box
from tersio.present import FinishedDictation


def _mark(substituted_from: str) -> str:
    mark = box.marks(
        FinishedDictation(
            text="Det här är en mening.",
            mode="cleaned",
            language="sv",
            confidence=0.15,
            substituted_from=substituted_from,
        )
    )
    assert mark is not None
    return mark


def test_a_language_with_no_name_is_called_another_language_with_its_code_in_brackets() -> None:
    assert _mark("de") == (
        "⚠ Heard as another language (de) first, not one of your languages — "
        "check the words. The score below is for Swedish."
    )


def test_a_language_with_a_name_is_named() -> None:
    assert _mark("en").startswith("⚠ Heard as English first,")


def test_no_bare_code_stands_where_a_language_word_would() -> None:
    assert "Heard as de first" not in _mark("de")
