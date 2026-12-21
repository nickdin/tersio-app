"""The revision's outcome-to-message table (GitHub issue #629, spec #624).

A revision has its own set of outcomes and its own table of the fixed words
each one shows, guarded as ``OUTCOME_NOTICE`` is: an outcome with no row is a
revision whose ending the user never hears about.  The words are the spec's
own (§ *Every message, fixed*); Nicklas approves any change to them.
"""

from __future__ import annotations

import pytest

from tersio import revision


def test_every_outcome_has_a_row_and_every_row_an_outcome() -> None:
    """Breaks if an outcome is added without its message, or a message outlives its outcome."""
    assert set(revision.OUTCOMES) == set(revision.REVISION_NOTICE)


def test_only_the_outcomes_that_say_nothing_of_their_own_have_no_words() -> None:
    """Breaks if a refusal or failure is given ``None`` and ends in silence.

    Three outcomes carry no fixed words: a revision that came back (the box
    shows it), one the user abandoned (they know), and the missing key, whose
    words are the existing no-key message and name the running road's setup
    command, which a static table cannot hold.
    """
    silent = {o for o, words in revision.REVISION_NOTICE.items() if words is None}

    assert silent == {revision.REVISED, revision.ABANDONED, revision.NO_CLEANUP_KEY}


@pytest.mark.parametrize(
    ("outcome", "values", "words"),
    [
        # Not in the spec's table: added by GitHub issue #642.
        (
            revision.DICTATION_UNDERWAY,
            {},
            "A dictation is still being worked on. Press the key again when it is done.",
        ),
        (
            revision.NOTHING_MARKED,
            {},
            "Nothing is marked. Mark the text to revise, then press the key.",
        ),
        (
            revision.MIDDLE_CLICK_OFF,
            {"setting": "misc:middle_click_paste"},
            "Tersio cannot see marked text while middle-click paste is switched "
            "off. misc:middle_click_paste",
        ),
        (
            revision.UNREADABLE,
            {"reason": "the helper did not answer within 2 s"},
            "Tersio could not read the marked text. the helper did not answer within 2 s",
        ),
        (
            revision.TEXT_TOO_LONG,
            {"count": 5123},
            "The marked text is too long to revise: 5,123 characters, and the "
            "limit is 4,000 (about a page). Mark less and press again.",
        ),
        (
            revision.BOX_TEXT_TOO_LONG,
            {"count": 4001},
            "The text is too long to revise: 4,001 characters, and the limit is "
            "4,000 (about a page).",
        ),
        ("does_not_fit", {}, "The instruction does not fit this text. Nothing was changed."),
        ("two_readings", {}, "The instruction can be read two ways. Say it more exactly."),
        (
            "one_part",
            {"part": "add a joke"},
            'One part could not be done: "add a joke". Nothing was changed.',
        ),
        ("one_part", {"part": None}, "One part could not be done. Nothing was changed."),
        (
            "question",
            {},
            "That is a question. A revision changes the text; it does not answer.",
        ),
        (
            "new_text",
            {},
            "That asks for a new text. A revision only changes the text it is given.",
        ),
        ("empty_result", {}, "That would leave no text. Nothing was changed."),
        (
            revision.NOTHING_TO_CHANGE,
            {},
            "Nothing to change. The text is already as the instruction asks.",
        ),
        (
            revision.ENGINE_UNREACHABLE,
            {},
            "The engine could not be reached. Press Enter to try again.",
        ),
        (
            revision.UNUSABLE_ANSWER,
            {},
            "The engine's answer could not be used. Press Enter to try again.",
        ),
        (
            revision.NO_INSTRUCTION,
            {},
            "No instruction heard. Press the key and speak, or type.",
        ),
        (
            revision.INSTRUCTION_UNHEARD,
            {"reason": "The microphone would not open"},
            "The instruction could not be heard. The microphone would not open",
        ),
        (
            revision.INSTRUCTION_TOO_LONG,
            {"count": 1200},
            "The instruction is too long: 1,200 characters, and the limit is "
            "1,000. Shorten it and send again.",
        ),
    ],
)
def test_each_outcome_says_the_specs_fixed_words(
    outcome: str, values: dict, words: str
) -> None:
    """Breaks if any fixed message drifts from the spec's table by one character."""
    assert revision.notice(outcome, **values) == words


def test_the_six_refusal_cases_are_outcomes_of_their_own() -> None:
    """Breaks if a case the engine can name has no outcome, so no words, in the table."""
    from tersio.revision_reply import REFUSAL_CASES

    assert REFUSAL_CASES <= set(revision.OUTCOMES)
