"""Scoring a transcription against the script it was read from.

The module under test decides what counts as a misheard word, so these tests
are mostly about what it deliberately ignores — punctuation, capitals — and the
one thing it deliberately does not ignore, a number written as digits.
"""

from __future__ import annotations

from scripts import wordscore


# ----------------------------------------------------------------------
# Normalising
# ----------------------------------------------------------------------


def test_words_are_lowercased_and_stripped_of_punctuation() -> None:
    assert wordscore.words("Hi! Can you check, please?") == [
        "hi",
        "can",
        "you",
        "check",
        "please",
    ]


def test_swedish_vowels_survive_normalising() -> None:
    """Stripping punctuation must not strip the letters the language needs."""
    assert wordscore.words("På lördag äter vi räksmörgås.") == [
        "på",
        "lördag",
        "äter",
        "vi",
        "räksmörgås",
    ]


def test_an_inner_hyphen_or_apostrophe_stays_part_of_the_word() -> None:
    """``don't`` is one word and ``twenty-two`` is one word.

    Splitting them would score a model that heard them perfectly as having got
    two words where the script had one.
    """
    assert wordscore.words("Don't say twenty-two.") == ["don't", "say", "twenty-two"]


def test_empty_text_has_no_words() -> None:
    assert wordscore.words("") == []
    assert wordscore.words("  ...  ") == []


# ----------------------------------------------------------------------
# Scoring
# ----------------------------------------------------------------------


def test_a_perfect_transcription_scores_no_errors() -> None:
    score = wordscore.score("Open the terminal.", "Open the terminal")

    assert score.errors == 0
    assert score.reference_words == 3


def test_punctuation_and_capitals_are_not_errors() -> None:
    score = wordscore.score(
        "Commit and push.", "commit, and push!"
    )

    assert score.errors == 0


def test_a_substituted_word_is_one_error() -> None:
    score = wordscore.score("add a flag called dry run", "add a flag called try run")

    assert score.errors == 1
    assert score.reference_words == 6


def test_a_dropped_word_is_one_error() -> None:
    score = wordscore.score("på lördag åker vi", "lördag åker vi")

    assert score.errors == 1


def test_an_invented_word_is_one_error() -> None:
    score = wordscore.score("vi tar det", "vi tar det nu")

    assert score.errors == 1


def test_hearing_nothing_costs_every_word() -> None:
    score = wordscore.score("open the terminal", "")

    assert score.errors == 3
    assert score.reference_words == 3


def test_a_number_written_as_digits_counts_as_an_error() -> None:
    """Deliberate, and the report says so rather than the reader guessing.

    ``22 500`` for *tjugotvåtusen femhundra* is a correct hearing written a
    different way, and this scorer calls it wrong.  Teaching it otherwise means
    a number-word expander per language, which is its own source of wrong
    verdicts — see the module docstring.
    """
    score = wordscore.score("tjugotvåtusen femhundra kronor", "22 500 kronor")

    assert score.errors > 0


def test_the_rate_is_errors_over_the_script_length() -> None:
    score = wordscore.score("one two three four", "one two three five")

    assert score.rate == 0.25


def test_a_rate_needs_a_script_to_divide_by() -> None:
    """No script stored with a clip means no yardstick, not a perfect score."""
    score = wordscore.score("", "whatever it heard")

    assert score.reference_words == 0
    assert score.rate is None


# ----------------------------------------------------------------------
# Adding scores up
# ----------------------------------------------------------------------


def test_scores_add_up_across_clips() -> None:
    total = wordscore.total(
        [
            wordscore.score("one two three four", "one two three five"),
            wordscore.score("five six", "five six"),
        ]
    )

    assert total.errors == 1
    assert total.reference_words == 6


def test_adding_up_nothing_gives_a_score_with_no_yardstick() -> None:
    total = wordscore.total([])

    assert total.errors == 0
    assert total.reference_words == 0
    assert total.rate is None
