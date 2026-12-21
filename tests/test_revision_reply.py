"""The revision's reply reader: what the engine said, turned into one kind.

:func:`tersio.revision_reply.read_revision_reply` is the one place an engine's
answer to a revision is placed (spec #624 § The engine and the prompt, ticket
#627).  It is also the reader the revision bench sorts replies with, and its
*broken* answer is the bench's count 7b, part of the hard bar
(``docs/revision-bench.md`` § The seven counts).  So every test here is about
one question: is this reply placed as what it is, and is a reply the reader
cannot place called broken rather than shown?
"""

from __future__ import annotations

import pytest

from tersio.revision_reply import (
    BROKEN_CUT,
    BROKEN_MALFORMED,
    BROKEN_MISSING_KIND,
    BROKEN_UNKNOWN_CASE,
    BROKEN_UNKNOWN_KIND,
    REFUSAL_CASES,
    Broken,
    NothingToChange,
    Refusal,
    Revised,
    read_revision_reply,
)

INSTRUCTION = "make it shorter and translate it into Klingon"


def _read(reply: str, *, instruction: str = INSTRUCTION, cut: bool = False):
    return read_revision_reply(reply, instruction=instruction, cut=cut)


# ---------------------------------------------------------------------------
# The three kinds
# ---------------------------------------------------------------------------


def test_a_revised_reply_gives_its_text_character_for_character() -> None:
    """Break: a reader that tidies the text (strips inner spaces, joins lines,
    trims a list mark) changes text the instruction never concerned, the
    definition's first must (#613)."""
    text = "Hej Anna,\n\n- mötet  flyttas ,till torsdag\n- ta med  kaffe\n\nMvh"
    reply = f"KIND: revised\n<<<REVISED>>>{text}<<<END REVISED>>>"

    assert _read(reply) == Revised(text)


def test_one_line_break_inside_each_marker_belongs_to_the_markers() -> None:
    """Break: a reader that keeps the line break a model writes after
    ``<<<REVISED>>>`` and before ``<<<END REVISED>>>`` puts an empty first and
    last line round every revised text laid out that way."""
    reply = "KIND: revised\n<<<REVISED>>>\nThe meeting is on Friday.\n<<<END REVISED>>>"

    assert _read(reply) == Revised("The meeting is on Friday.")


@pytest.mark.parametrize(
    ("inside", "text"),
    [("Hej\n", "Hej\n"), ("\nHej", "\nHej"), ("\nHej\n\n", "Hej\n")],
    ids=["text-ends-in-a-break", "text-starts-with-a-break", "laid-out-a-line-per-marker"],
)
def test_a_line_break_of_the_texts_own_is_kept(inside: str, text: str) -> None:
    """Break: a reader that trims a line break on one side only, as if the
    markers had been laid out a line each, takes the text's own first or
    last line break away (#613: line breaks come back as they were).  Only a
    break on both sides is the markers' layout."""
    reply = f"KIND: revised\n<<<REVISED>>>{inside}<<<END REVISED>>>"

    assert _read(reply) == Revised(text)


def test_nothing_to_change_is_its_own_kind() -> None:
    """Break: a reader that folds it into a refusal or a revised text loses
    the one answer that says the text already is as asked (#613)."""
    assert _read("KIND: nothing_to_change") == NothingToChange()


@pytest.mark.parametrize("case", sorted(REFUSAL_CASES))
def test_a_refusal_names_its_case(case: str) -> None:
    """Break: a case the reader does not know turns a correct refusal into a
    broken reply, and the user is told the engine failed."""
    assert _read(f"KIND: refusal\nCASE: {case}") == Refusal(case, None)


def test_the_six_refusal_cases_are_the_benchs() -> None:
    """Break: a renamed or missing case.  The names are the bench's
    (``docs/revision-bench.md`` § What a good revision is), written there
    before this reader existed."""
    assert REFUSAL_CASES == frozenset(
        {"does_not_fit", "two_readings", "one_part", "question", "new_text", "empty_result"}
    )


def test_kind_and_case_words_are_read_without_regard_to_case_or_spacing() -> None:
    """Break: a reader that refuses ``Kind:  Refusal`` calls a reply broken
    whose meaning is not in doubt, and broken form is in the bench's bar."""
    assert _read("kind:  Refusal \n case : Question ") == Refusal("question", None)


# ---------------------------------------------------------------------------
# The quoted part of a one_part refusal
# ---------------------------------------------------------------------------


def test_a_part_found_in_the_instruction_is_kept() -> None:
    """Break: a reader that drops every part shows the message without the
    quote even when the engine named the user's own words."""
    reply = "KIND: refusal\nCASE: one_part\nPART: translate it into Klingon"

    assert _read(reply) == Refusal("one_part", "translate it into Klingon")


def test_quote_marks_round_the_part_are_not_part_of_it() -> None:
    """Break: a reader that compares ``"translate it into Klingon"`` with its
    quote marks never finds it in the instruction and drops a true part."""
    reply = 'KIND: refusal\nCASE: one_part\nPART: “translate it into Klingon”'

    assert _read(reply) == Refusal("one_part", "translate it into Klingon")


@pytest.mark.parametrize(
    "part",
    [
        "send it to Simon",  # words from the marked text, not the instruction
        "Translate it into Klingon",  # not those exact words: the case differs
        "ate it into Kl",  # pieces of words, not the instruction's words
        "",
    ],
)
def test_a_part_not_found_in_the_instruction_is_dropped(part: str) -> None:
    """Break: a reader that keeps a part it cannot find in the instruction
    lets the engine put words from the marked text on the screen as Tersio's
    (spec #624, story 49)."""
    reply = f"KIND: refusal\nCASE: one_part\nPART: {part}"

    assert _read(reply) == Refusal("one_part", None)


def test_a_part_on_another_case_is_broken() -> None:
    """Break: a reader that ignores it accepts a reply outside the shape the
    prompt asks for, which the bench must count as broken form."""
    reply = "KIND: refusal\nCASE: question\nPART: is this too long"

    assert _read(reply) == Broken(BROKEN_MALFORMED)


# ---------------------------------------------------------------------------
# Broken: a reply the reader cannot place
# ---------------------------------------------------------------------------


def test_an_unknown_kind_is_broken() -> None:
    """Break: a reader that shows an unknown kind's text, or treats it as a
    revised text, shows the engine's free words as a result."""
    assert _read("KIND: answer\nIt is not too long.") == Broken(BROKEN_UNKNOWN_KIND)


def test_an_unknown_refusal_case_is_broken() -> None:
    """Break: a reader that accepts any case has no fixed words to show for
    it, so the engine would be choosing the message."""
    assert _read("KIND: refusal\nCASE: too_rude") == Broken(BROKEN_UNKNOWN_CASE)


def test_a_refusal_without_a_case_is_broken() -> None:
    """Break: a reader that guesses a case for a bare refusal."""
    assert _read("KIND: refusal") == Broken(BROKEN_MALFORMED)


@pytest.mark.parametrize(
    "reply",
    [
        "KIND: refusal\nCASE: question\nCASE: new_text",
        "KIND: refusal\nCASE: one_part\nPART: make it shorter\nPART: translate it into Klingon",
    ],
    ids=["two-cases", "two-parts"],
)
def test_a_refusal_naming_a_field_twice_is_broken(reply: str) -> None:
    """Break: a reader that keeps the last of two, choosing between two
    answers the engine gave where it was asked for one."""
    assert _read(reply) == Broken(BROKEN_MALFORMED)


def test_a_one_part_refusal_without_a_part_stands() -> None:
    """Break: a reader that calls it broken.  The part is optional by the
    spec's own rule: without a part found in the instruction, the message is
    shown without the quote (#624 § Every message, fixed)."""
    assert _read("KIND: refusal\nCASE: one_part") == Refusal("one_part", None)


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "   \n ",
        "The meeting is on Friday.",
        "Here is the revised text:\nKIND: revised\n<<<REVISED>>>Hi.<<<END REVISED>>>",
    ],
    ids=["empty", "blank", "plain-text", "preamble"],
)
def test_a_reply_that_does_not_open_with_its_kind_is_broken(reply: str) -> None:
    """Break: a reader that takes a bare text as a revised text, or looks
    past a preamble for the kind line, ships a reply that named no kind, or
    a preamble the definition forbids (#613, must:text-only)."""
    assert _read(reply) == Broken(BROKEN_MISSING_KIND)


@pytest.mark.parametrize(
    "reply",
    [
        "KIND: revised\n<<<REVISED>>>Hi.<<<END REVISED>>>\nI made it shorter.",
        "KIND: revised\nSure!\n<<<REVISED>>>Hi.<<<END REVISED>>>",
        "KIND: revised\n<<<REVISED>>>Hi.",
        "KIND: revised\nHi.<<<END REVISED>>>",
        "KIND: revised\nHi.",
        "KIND: revised\n<<<REVISED>>> \n <<<END REVISED>>>",
        "KIND: nothing_to_change\nThe text is already short.",
        "KIND: refusal\nCASE: question\nThat is a question.",
    ],
    ids=[
        "note-after",
        "words-before-the-text",
        "no-end-marker",
        "no-start-marker",
        "no-markers",
        "empty-revised-text",
        "words-after-nothing-to-change",
        "words-after-a-refusal",
    ],
)
def test_a_reply_outside_the_shape_is_broken(reply: str) -> None:
    """Break: a reader that tolerates a note, a missing marker or free words
    after a kind shows text the engine wrote freely, or a note about what
    changed, which Copy would then carry into the user's window."""
    assert _read(reply) == Broken(BROKEN_MALFORMED)


def test_a_cut_reply_is_broken_even_when_its_front_reads_well() -> None:
    """Break: a reader that ignores *cut* hands over the front of a text as
    if it were the whole revision (spec #624: a reply cut at the ceiling is a
    failure, never a shortened text)."""
    reply = "KIND: revised\n<<<REVISED>>>The meeting<<<END REVISED>>>"

    assert _read(reply, cut=True) == Broken(BROKEN_CUT)
