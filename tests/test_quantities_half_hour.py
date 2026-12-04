"""A correct 'half three' or '15:30' for Swedish 'halv fyra' is not a changed number (issue #320).

Swedish *halv fyra* is half *to* four: 3:30.  British English says *half three*
for the same moment, and a 24-hour clock says 15:30.  A wrong hour is still a
change.  *half an hour* and *half the team* are not times.

The 24-hour freedom is a translation's alone (issue #332), so every comparison
here that relies on it says it is judging a translation — as each cleaned text
in this file is.  The Swedish road is ``tests/test_quantities_afternoon_half.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tersio.quantities import Difference, _as_translated, compare

GOLDENS = Path(__file__).parent / "goldens"


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("vi ses halv fyra", "See you at half three."),
        ("vi ses halv fyra", "See you at 3:30."),
        ("vi ses halv fyra", "See you at 03:30."),
        ("vi ses halv fyra", "See you at half past three."),
        ("vi ses halv ett", "See you at half twelve."),
        ("vi ses halv ett", "See you at 12:30."),
        ("vi ses halv tre", "See you at half 2."),
        ("halva teamet kommer halv fyra", "Half the team comes at half three."),
    ],
)
def test_a_correct_half_hour_in_english_or_24_hour_form_is_unchanged(raw: str, cleaned: str) -> None:
    assert compare(raw, cleaned) == Difference()


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("vi ses halv fyra", "See you at 15:30."),
        ("vi ses halv tolv", "See you at 23:30."),
    ],
)
def test_a_correct_afternoon_half_hour_is_unchanged_in_a_translation(raw: str, cleaned: str) -> None:
    assert compare(raw, cleaned, translation=True) == Difference()


@pytest.mark.parametrize(
    "cleaned",
    [
        "See you at half four.",
        "See you at half past four.",
        "See you at 16:30.",
        "See you at 4:30.",
        "See you at half two.",
    ],
)
def test_a_wrong_hour_for_halv_fyra_is_still_a_change(cleaned: str) -> None:
    assert compare("vi ses halv fyra", cleaned).changed == 1


def test_a_24_hour_time_only_matches_a_swedish_half_hour() -> None:
    """15:30 equals 3:30 because *halv fyra* names either; a typed 3:30 has no such freedom."""
    assert compare("vi ses 3:30", "See you at 15:30.", translation=True).changed == 1


def test_a_24_hour_time_matches_only_one_half_hour_each() -> None:
    cleaned = "We meet at 15:30 and 15:30."
    assert compare("vi ses halv fyra", cleaned, translation=True).changed == 1


def test_half_n_reads_as_n_thirty_and_half_past_n_still_does() -> None:
    assert _as_translated("at half three", swedish=False) == "at 3:30"
    assert _as_translated("at half past three", swedish=False) == "at 3:30"
    assert _as_translated("at half 12", swedish=False) == "at 12:30"


@pytest.mark.parametrize(
    "text",
    ["It takes half an hour.", "Half the team came.", "half thirteen", "half a dozen", "half zero"],
)
def test_half_before_a_word_that_is_not_an_hour_is_not_a_time(text: str) -> None:
    assert _as_translated(text, swedish=False) == text


def test_half_an_hour_is_unchanged_by_the_ticket() -> None:
    result = compare("det tar en halvtimme", "It takes half an hour.")
    assert repr(result) + "\n" == (GOLDENS / "320-halvtimme.txt").read_text(encoding="utf-8")
