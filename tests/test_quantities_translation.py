"""A correct English rendering of a Swedish number is not a changed number (issues #306, #311).

The number-and-time guard runs on translations (#298), so the table must read
the English spellings of what the translation prompt asks for: Swedish *halv
fyra* is 3:30, and the Swedish article beside a unit (*en timme*) is English
*an hour*.  A rendering that really moves a number is still marked.
"""

from __future__ import annotations

import pytest

from tersio.quantities import compare

from test_translated_pipeline import TranslatingCleaner, _translate


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("vi ses halv fyra", "see you at 3:30"),
        ("vi ses halv fyra", "see you at half past three"),
        ("vi ses halv ett", "see you at 12:30"),
        ("det tar en timme", "It takes an hour."),
        ("vi ses om en vecka", "See you in a week."),
        ("ett år sedan", "a year ago"),
    ],
)
def test_a_correct_rendering_of_a_swedish_number_is_unchanged(raw: str, cleaned: str) -> None:
    assert compare(raw, cleaned).changed == 0


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("vi ses halv fyra", "see you at 4:30"),
        ("vi ses halv fyra", "see you at half past four"),
        ("det tar en timme", "It takes two hours."),
        ("vi ses om en vecka", "See you in two weeks."),
    ],
)
def test_a_rendering_that_really_moved_a_number_is_still_marked(raw: str, cleaned: str) -> None:
    assert compare(raw, cleaned).changed >= 1


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("vi ses halv fyra", "See you at 3:30."),
        ("det tar en timme", "It takes an hour."),
    ],
)
def test_a_translated_dictation_with_a_correct_rendering_is_not_marked(raw: str, cleaned: str) -> None:
    _, _, written, presenter, _ = _translate(text=raw, cleaner=TranslatingCleaner(text=cleaned))

    assert written[0]["numbers_changed"] is False
    assert presenter.shown[0].numbers_changed is False
