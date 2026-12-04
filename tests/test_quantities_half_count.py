"""British *half N* must not read *in half three times* as 3:30 (issue #337)."""

from __future__ import annotations

import pytest

from tersio.quantities import Difference, compare

CASES = [
    ("vik pappret på mitten tre gånger", "Fold the paper in half three times."),
    ("fold the paper in half um three times", "Fold the paper in half three times."),
    ("cut it in half, two times over", "Cut it in half two times over."),
    ("Cut the cake in half. Two people left.", "Cut the cake in half\n\nTwo people left."),
]


@pytest.mark.parametrize(("raw", "cleaned"), CASES)
def test_in_half_before_a_count_is_not_a_clock_time(raw: str, cleaned: str) -> None:
    assert compare(raw, cleaned) == Difference()


def test_in_half_is_not_a_clock_time_even_with_no_counted_noun() -> None:
    # No counted noun after "three" and one line: only the "in" guard helps.
    assert compare("fold it in half, three", "Fold it in half three.") == Difference()


def test_a_count_noun_after_the_number_is_not_a_clock_time() -> None:
    # No "in" before "half", and the comma in the raw text means the raw side
    # has no half phrase: only the noun guard keeps "half two hours" quiet.
    assert compare("we waited half, two hours", "We waited half two hours.") == Difference()


def test_half_at_a_line_end_does_not_reach_the_next_line() -> None:
    # No "in" and no counted noun after "Three": only the line-break guard
    # keeps the paragraph break from joining "half" to "Three".
    assert compare("It is half. Three came.", "It is half\n\nThree came.") == Difference()


def test_a_british_half_hour_is_still_a_time() -> None:
    # A guard of what still holds, red on neither side of the fix.
    assert compare("halv fyra", "half three").differ is False
    assert compare("halv fyra", "half four").differ is True
