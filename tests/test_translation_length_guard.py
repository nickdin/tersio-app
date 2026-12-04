"""A translation's length guard gives short input room (issue #319).

English is often longer than Swedish, so a correct rendering of a one- or
two-word utterance (``tja`` -> ``Hi there.``) used to be refused as a length
explosion and the translate key handed back the raw Swedish.  The ratio now
applies to at least a floor of input characters for a translation, while a model
that *answered* a short utterance is still refused and same-language cleanup is
untouched.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tersio.cleanup import CleanerError, _check_output_guards

GOLDEN = Path(__file__).parent / "goldens" / "319-cleanup-length-refusals.txt"

SHORT_PAIRS = [("tja", "Hi there."), ("sjukt", "That is crazy.")]
ANSWER = ("tja", "Hi there! How can I help you today?")


@pytest.mark.parametrize(("raw", "cleaned"), SHORT_PAIRS)
@pytest.mark.parametrize("freedom", [0, 1])
def test_a_correct_english_rendering_of_a_short_phrase_is_not_refused(
    raw: str, cleaned: str, freedom: int
) -> None:
    _check_output_guards(raw, cleaned, freedom, translating=True)


@pytest.mark.parametrize("freedom", [0, 1])
def test_a_model_that_answered_a_short_utterance_is_still_refused(freedom: int) -> None:
    raw, cleaned = ANSWER
    with pytest.raises(CleanerError, match="length_explosion"):
        _check_output_guards(raw, cleaned, freedom, translating=True)


def test_past_the_floor_a_translation_is_still_held_to_the_ratio() -> None:
    raw = "det här är en längre mening"  # 27 characters
    cleaned = "This is a much longer sentence than anyone asked for, " * 2
    with pytest.raises(CleanerError, match="length_explosion"):
        _check_output_guards(raw, cleaned.strip(), 0, translating=True)


def test_the_refusals_for_same_language_cleanup_read_exactly_as_before() -> None:
    expected = GOLDEN.read_text(encoding="utf-8").splitlines()
    got = []
    for raw, cleaned in SHORT_PAIRS:
        with pytest.raises(CleanerError) as caught:
            _check_output_guards(raw, cleaned, 0, translating=False)
        got.append(str(caught.value))
    assert got == expected


@pytest.mark.parametrize(("raw", "cleaned"), [*SHORT_PAIRS, ANSWER])
@pytest.mark.parametrize("freedom", [0, 1, 2, 3])
def test_same_language_cleanup_gets_no_floor_at_any_freedom(
    raw: str, cleaned: str, freedom: int
) -> None:
    # The rule is the plain ratio with no floor: the pairs are 3.0x, 2.8x and
    # 11.7x, so the short ones are refused at freedom 0-1 only (2.5x) and the
    # 35-character answer at every freedom (past even freedom 3's 6.0x).
    ratio = {0: 2.5, 1: 2.5, 2: 4.0, 3: 6.0}[freedom]
    should_refuse = len(cleaned) > len(raw) * ratio
    if should_refuse:
        with pytest.raises(CleanerError, match="length_explosion"):
            _check_output_guards(raw, cleaned, freedom, translating=False)
    else:
        _check_output_guards(raw, cleaned, freedom, translating=False)


CHATTY_ANSWERS = [
    ("hej", "Hello! How can I help?"),
    ("tja", "Hi there! How can I help you today?"),
    ("ja", "Sure! What would you like me to do?"),
    ("tack", "You are welcome! Anything else?"),
]


@pytest.mark.parametrize(("raw", "cleaned"), CHATTY_ANSWERS)
@pytest.mark.parametrize("freedom", [0, 1, 2, 3])
def test_a_chatty_answer_to_a_short_utterance_is_refused_at_every_freedom(
    raw: str, cleaned: str, freedom: int
) -> None:
    with pytest.raises(CleanerError, match="length_explosion"):
        _check_output_guards(raw, cleaned, freedom, translating=True)


@pytest.mark.parametrize(("raw", "cleaned"), SHORT_PAIRS)
@pytest.mark.parametrize("freedom", [0, 1, 2, 3])
def test_a_correct_rendering_passes_at_every_freedom(
    raw: str, cleaned: str, freedom: int
) -> None:
    _check_output_guards(raw, cleaned, freedom, translating=True)


def test_a_refused_translation_names_the_allowance_it_was_held_to() -> None:
    with pytest.raises(CleanerError) as caught:
        _check_output_guards("hej", "Hello! How can I help?", 0, translating=True)
    assert "allowance" in str(caught.value)
