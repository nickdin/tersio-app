"""The number-and-time comparator: what it reads, and what it calls a change.

Driven from the two texts alone — nothing here calls a cleanup, a model or a
desktop.  The pipeline seam that uses it is in ``tests/test_pipeline.py`` and
the box's mark in ``tests/test_box.py``.
"""
from __future__ import annotations

from tersio.quantities import compare, quantities


# ---------------------------------------------------------------------------
# What counts as a quantity
# ---------------------------------------------------------------------------


def test_a_number_word_and_its_digits_are_the_same_quantity() -> None:
    assert quantities("jag är 40 år") == quantities("jag är fyrtio år")


def test_a_thousands_separator_does_not_split_one_number_in_two() -> None:
    assert quantities("det kostar 22 500 kronor") == ["22500"]


def test_a_clock_time_is_one_quantity_rather_than_two_numbers() -> None:
    assert quantities("vi ses 14:30") == ["14:30"]


def test_the_same_time_written_two_ways_is_the_same_quantity() -> None:
    assert quantities("vi ses 14.30") == quantities("vi ses 14:30")


def test_the_indefinite_article_is_not_a_quantity() -> None:
    assert quantities("jag har en fråga om det") == []


def test_the_same_word_beside_a_unit_is_a_quantity() -> None:
    assert quantities("vi ses om en timme") == ["1"]


def test_a_text_with_no_numbers_has_no_quantities() -> None:
    assert quantities("det här är en vanlig mening") == []


# ---------------------------------------------------------------------------
# The comparison
# ---------------------------------------------------------------------------


def test_the_founding_pair_is_a_change() -> None:
    """GitHub issue #24's own case: *halv trea* came back as *halv tio*.

    The raw was already malformed, so the hour it meant is not in the table —
    the change shows up as a quantity the cleaned text has and the raw did not,
    which is the same finding by a different road.
    """
    difference = compare("vi ses halv trea", "Vi ses halv tio.")
    assert difference.differ
    assert difference.gained == ["10"]


def test_a_changed_hour_is_one_change_rather_than_two() -> None:
    """A value replaced is one wrong number, not a loss plus a gain."""
    difference = compare("vi ses klockan tre", "Vi ses klockan fyra.")
    assert difference.lost == ["3"]
    assert difference.gained == ["4"]
    assert difference.changed == 1


def test_identical_numbers_are_not_a_change() -> None:
    assert not compare("vi ses 14:30", "Vi ses 14:30.").differ


def test_spelling_a_number_out_is_not_a_change_of_value() -> None:
    assert not compare("jag är 40 år", "Jag är fyrtio år.").differ


def test_no_numbers_at_all_is_not_a_change() -> None:
    assert not compare("det här är en mening", "Det här är en mening.").differ


def test_a_number_the_cleanup_dropped_is_a_change() -> None:
    difference = compare("vi ses klockan tre", "Vi ses sedan.")
    assert difference.differ
    assert difference.lost == ["3"]
    assert difference.gained == []


def test_a_number_said_twice_and_returned_once_is_a_change() -> None:
    """A list rather than a set, so a repeat that vanished is still a loss."""
    difference = compare("tre och tre", "Tre.")
    assert difference.differ
    assert difference.lost == ["3"]


def test_moving_a_clause_is_not_a_change() -> None:
    """The comparison is by value, not by position — reordering is allowed.

    Each side holds two numbers the table reads, in swapped order, so a
    position-by-position comparison disagrees with itself.  Red under the break
    this test exists for: ``difference`` comparing position by position instead
    of removing matches from a multiset (it would report ``changed=2``).
    """
    raw = "tre äpplen och fem päron"
    cleaned = "Fem päron och tre äpplen."
    # Without this, a later change to the table could make it a one-number test.
    assert quantities(raw) == ["3", "5"]
    assert quantities(cleaned) == ["5", "3"]
    assert not compare(raw, cleaned).differ


def test_english_numbers_are_compared_too() -> None:
    difference = compare("see you at three", "See you at ten.")
    assert difference.differ
    assert difference.lost == ["3"]
    assert difference.gained == ["10"]


def test_a_number_word_the_table_cannot_read_is_invisible_rather_than_wrong() -> None:
    """The table is small on purpose, so the comparison is a lower bound.

    *tvåhundrasjuttiotre* is one word Whisper writes and this table does not
    hold; it produces no quantity at all rather than a wrong one, which is why
    a quiet comparison means *nothing was seen* rather than *nothing happened*.
    """
    assert quantities("tvåhundrasjuttiotre") == []


def test_a_sentence_boundary_never_glues_two_numbers_into_a_clock() -> None:
    """The separator is tight — found by the wave review of c021483..HEAD.

    With whitespace allowed, ``"12. 250"`` read as the clock 12:25 and the
    tail of the second number vanished, so a cleanup that changed 250 to 259
    was invisible to the guard.
    """
    difference = compare("Vi var 12. 250 kronor kvar.", "Vi var 12. 259 kronor kvar.")
    assert difference.differ
    assert difference.lost == ["250"]
    assert difference.gained == ["259"]


def test_the_swedish_decimal_comma_equals_the_english_decimal_point() -> None:
    """``2.5`` and ``2,5`` are one value said two ways, never a changed number."""
    assert not compare("det tog 2.5 timmar", "Det tog 2,5 timmar.").differ


def test_cutting_a_repeated_en_gang_is_not_a_changed_number() -> None:
    """Removing repetition is the cleanup's instructed job, not a moved value.

    ``gång``/``time`` were removed from the neighbour words for exactly this
    (wave review of c021483..HEAD): counting the article beside them marked
    every ordinary repetition removal.  A genuinely changed count still trips —
    every number word above *one* counts wherever it stands.
    """
    assert not compare("jag sa det en gång en gång", "Jag sa det en gång.").differ
    assert compare("jag sa det en gång", "Jag sa det tre gånger.").differ


def test_a_very_long_number_keeps_every_digit() -> None:
    """Exact string arithmetic — no float, so no infinity and no rounding."""
    four_hundred_nines = "9" * 400
    assert quantities(four_hundred_nines) == [four_hundred_nines]
    assert compare("1234567890123456789", "1234567890123456780").differ
