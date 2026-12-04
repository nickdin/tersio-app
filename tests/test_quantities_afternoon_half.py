"""Reading *halv fyra* as 15:30 is a translation's freedom, not the Swedish cleanup's (issue #332).

Swedish *halv fyra* names 03:30 and 15:30 alike.  A translation may say either
(issue #320), but a Swedish cleanup that writes ``15.30`` has chosen the
afternoon on the speaker's behalf — a fact nobody said, which is what the guard
exists to mark (issue #24).  A caller that does not say which road it is on
gets the strict answer: unknown is not a translation.
"""

from __future__ import annotations

import pytest

from tersio.quantities import Difference, compare

_AFTERNOON = ["Vi ses 15.30.", "Vi ses kl. 15:30."]


@pytest.mark.parametrize("cleaned", _AFTERNOON)
def test_a_swedish_cleanup_that_chose_the_afternoon_is_a_change(cleaned: str) -> None:
    assert compare("vi ses halv fyra", cleaned, translation=False).changed == 1


@pytest.mark.parametrize("cleaned", _AFTERNOON)
def test_a_caller_that_does_not_name_its_road_gets_the_strict_answer(cleaned: str) -> None:
    assert compare("vi ses halv fyra", cleaned).changed == 1


@pytest.mark.parametrize("cleaned", _AFTERNOON)
def test_a_translation_may_say_the_afternoon(cleaned: str) -> None:
    assert compare("vi ses halv fyra", cleaned, translation=True) == Difference()


@pytest.mark.parametrize(
    "cleaned",
    ["See you at half three.", "See you at half 3.", "See you at 15:30.", "See you at 03:30."],
)
def test_a_translation_keeps_issue_320s_renderings(cleaned: str) -> None:
    assert compare("vi ses halv fyra", cleaned, translation=True) == Difference()


@pytest.mark.parametrize("translation", [False, True])
@pytest.mark.parametrize(
    "cleaned", ["Vi ses 16.30.", "See you at 16:30.", "See you at half four."]
)
def test_a_wrong_hour_is_a_change_on_both_roads(cleaned: str, translation: bool) -> None:
    assert compare("vi ses halv fyra", cleaned, translation=translation).changed == 1
