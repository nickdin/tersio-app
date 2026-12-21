"""The one place the pipeline joins a second sentence onto a notice.

A dictation makes one statement, so a warning or a caution is joined to the
road's own sentence rather than raised as a second one.
"""

from __future__ import annotations

import pytest

from tersio import pipeline

EXTRA = "Check the numbers."


@pytest.mark.parametrize("notice", [None, ""])
def test_with_no_notice_the_extra_sentence_stands_alone(notice: str | None) -> None:
    """Breaks if an absent notice is joined: ``None. Check…`` or ``. Check…``."""
    assert pipeline._append_sentence(notice, EXTRA) == "Check the numbers."


def test_a_notice_without_end_punctuation_gets_a_full_stop() -> None:
    """Breaks if the two sentences are joined by a space alone and run together."""
    assert (
        pipeline._append_sentence("Your text is on the clipboard", EXTRA)
        == "Your text is on the clipboard. Check the numbers."
    )


@pytest.mark.parametrize(
    ("notice", "expected"),
    [
        ("It is in the box.", "It is in the box. Check the numbers."),
        ("Nothing was pasted!", "Nothing was pasted! Check the numbers."),
        ("Did you copy it?", "Did you copy it? Check the numbers."),
    ],
)
def test_a_notice_that_ends_its_own_sentence_gets_one_space(
    notice: str, expected: str
) -> None:
    """Breaks if the punctuation check is dropped, giving ``box.. Check…``."""
    assert pipeline._append_sentence(notice, EXTRA) == expected
