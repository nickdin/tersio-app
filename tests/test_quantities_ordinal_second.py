"""English *a second <noun>* is an ordinal, not the quantity 1 (issue #321)."""

from __future__ import annotations

import pytest

from tersio.quantities import Difference, compare, quantities

ORDINAL = [
    (
        "vi ses halv fyra och ett andra möte",
        "See you at half past three and a second meeting.",
    ),
    (
        "vi ses halv fyra och en andra gång",
        "See you at half past three and a second time.",
    ),
]


@pytest.mark.parametrize(("raw", "cleaned"), ORDINAL)
def test_a_second_before_a_noun_is_not_a_changed_number(
    raw: str, cleaned: str,
) -> None:
    assert compare(raw, cleaned) == Difference()


def test_a_second_meeting_is_not_a_quantity() -> None:
    assert quantities("A second meeting.", english_articles=True) == []


DURATION = [
    ("vänta en sekund", "Wait a second."),
    ("det tog en sekund", "It took a second."),
    ("vi ses halv fyra, vänta en sekund", "See you at half past three, wait a second."),
]


@pytest.mark.parametrize(("raw", "cleaned"), DURATION)
def test_a_second_as_a_duration_still_matches_swedish_en_sekund(
    raw: str, cleaned: str,
) -> None:
    assert compare(raw, cleaned) == Difference()


@pytest.mark.parametrize("cleaned", [
    "Wait a second, please.",
    "It came a second later.",
    "A second ago it worked.",
    "Wait a second or two.",
    "Hold on a second\nplease",
    "Wait a second, meeting starts.",
    "Wait a second. Meeting starts.",
])
def test_a_second_as_a_duration_is_still_the_quantity_1(cleaned: str) -> None:
    assert quantities(cleaned, english_articles=True).count("1") == 1


UNLISTED_OR_PUNCTUATED = [
    ("vänta en sekund Nicklas", "wait a second Nicklas."),
    ("vänta en sekund", "hold on a second guys."),
    ("vänta bara en sekund nu", "wait just a second now."),
    (
        "see you at half past three wait a second let me check",
        "See you at half past three. Wait a second, let me check.",
    ),
    ("Vänta en sekund, låt mig kolla.", "Wait a second let me check."),
    ("Vänta en sekund nu.", "Hold on a second now."),
    (
        "vi ses halv fyra och ett andra och tredje möte",
        "See you at half past three and a second and third meeting.",
    ),
]


@pytest.mark.parametrize(("raw", "cleaned"), UNLISTED_OR_PUNCTUATED)
def test_a_second_the_reading_cannot_place_gives_no_caution(raw: str, cleaned: str) -> None:
    assert compare(raw, cleaned) == Difference()


def test_a_second_does_not_hide_a_real_lost_one() -> None:
    assert compare("vänta en sekund", "Wait.").lost == ["1"]


def test_a_second_does_not_forgive_a_changed_number() -> None:
    assert compare("vänta en sekund och tre minuter", "Wait a second and four minutes.").differ


def test_a_second_in_the_raw_text_matches_a_cleaned_1() -> None:
    assert compare("wait a second let me check", "Wait 1 second, let me check.") == Difference()
