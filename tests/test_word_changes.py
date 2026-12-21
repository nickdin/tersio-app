"""Which words changed between two texts (GitHub issue #634).

Every expected span and count is written by hand: :func:`underlined` only cuts
the new text at the offsets the function answers with.
"""

from __future__ import annotations

import re
import time

import pytest

from tersio.word_changes import compare, plain_range


def underlined(old: str, new: str) -> list[str]:
    return [new[start:end] for start, end in compare(old, new).spans]


@pytest.mark.parametrize(
    ("old", "new", "words", "new_count", "removed", "removed_count"),
    [
        pytest.param(
            "see you on Tuesday", "see you on Friday",
            ["Friday"], 1, ("Tuesday",), 0, id="changed",
        ),
        pytest.param(
            "bring the report", "bring the final report",
            ["final"], 1, (), 0, id="added",
        ),
        pytest.param(
            "bring the final report", "bring the report",
            [], 0, ("final",), 1, id="removed",
        ),
        pytest.param(
            "red green blue", "blue red green",
            ["blue"], 1, ("blue",), 1, id="reordered",
        ),
        pytest.param(
            "Hello, world", "Hello world.",
            ["Hello", "world."], 2, ("Hello,", "world"), 0, id="punctuation",
        ),
        pytest.param(
            "come at half past two today", "come at three today",
            ["three"], 1, ("half", "past", "two"), 2, id="three-words-for-one",
        ),
        pytest.param(
            "send it now please", "send it",
            [], 0, ("now", "please"), 2, id="removed-at-the-end",
        ),
    ],
)
def test_the_difference(old, new, words, new_count, removed, removed_count) -> None:
    """Breaks if a moved word counts as nothing, a replaced word is counted as
    removed too, punctuation is ignored, or an unchanged word is underlined."""
    changes = compare(old, new)

    assert underlined(old, new) == words
    assert changes.new_count == new_count
    assert changes.removed == removed
    assert changes.removed_count == removed_count


def test_a_text_that_differs_only_in_whitespace_has_no_changes() -> None:
    """Breaks if whitespace is compared: a re-wrapped text would be underlined."""
    changes = compare("one two  three\nfour", "one  two\nthree four ")

    assert (changes.spans, changes.removed, changes.removed_count) == ((), (), 0)


def test_the_offsets_are_where_the_words_stand_in_the_new_text() -> None:
    """Breaks if the offsets count words, or are taken from the old text."""
    assert compare("a very old cat", "a  new cat").spans == ((3, 6),)


@pytest.mark.parametrize(
    ("old", "new", "shown"),
    [
        pytest.param(
            "on Tuesday at ten", "on Friday at ten",
            [("same", "on "), ("removed", "Tuesday"), ("gap", " "),
             ("new", "Friday"), ("same", " at ten")],
            id="middle",
        ),
        pytest.param(
            "send it now", "send it",
            [("same", "send it"), ("gap", " "), ("removed", "now")],
            id="end",
        ),
    ],
)
def test_the_show_changes_view_sets_the_removed_words_before_the_new(
    old, new, shown
) -> None:
    """Breaks if a removed word is lost from the view, lands out of place, or is
    glued to its neighbour; the view without it must be the new text."""
    pieces = compare(old, new).pieces

    assert list(pieces) == shown
    assert "".join(text for kind, text in pieces if kind in ("same", "new")) == new


@pytest.mark.parametrize(
    ("old", "new", "shown"),
    [
        pytest.param(
            "a b\n", "a\n",
            [("same", "a"), ("gap", " "), ("removed", "b"), ("same", "\n")],
            id="last-line",
        ),
        pytest.param(
            "one two\nthree", "one\nthree",
            [("same", "one"), ("gap", " "), ("removed", "two"), ("same", "\nthree")],
            id="end-of-a-line",
        ),
        pytest.param(
            "one\ntwo three", "one\nthree",
            [("same", "one\n"), ("removed", "two"), ("gap", " "), ("same", "three")],
            id="start-of-a-line-stays-there",
        ),
    ],
)
def test_a_removed_word_stays_on_the_line_it_was_taken_from(old, new, shown) -> None:
    """Breaks if a word removed from the end of a line is shown at the start of
    the next one, or one removed from the start of a line at the end of the one
    before it."""
    assert list(compare(old, new).pieces) == shown


def _table(rows: int, columns: int, cell: str) -> "tuple[str, str]":
    """A table of repeating cells, and the same with one cell of each row changed."""
    old = ["  ".join(f"{cell}{column}" for column in range(columns)) for _ in range(rows)]
    new = [line.replace(f"{cell}1", "x") for line in old]
    return "\n".join(old), "\n".join(new)


def _one_word_repeated(times: int) -> "tuple[str, str]":
    return (
        " ".join(["a"] * times),
        " ".join("b" if place % 2 else "a" for place in range(times)),
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        pytest.param(*_table(40, 3, "ja "), id="table-40-rows"),
        pytest.param(*_table(80, 3, "ja "), id="table-80-rows"),
        pytest.param(*_table(160, 5, "c"), id="table-160-rows"),
        pytest.param(*_one_word_repeated(500), id="one-word-500-times"),
        pytest.param(*_one_word_repeated(2000), id="one-word-to-the-limit"),
    ],
)
def test_a_repetitive_text_is_compared_quickly(old, new) -> None:
    """Breaks if the time grows with how often the same words come back (the
    box then answers no key for seconds), or if the bounded road drops a
    differing word or loses a piece of either text."""
    assert max(len(old), len(new)) <= 4000
    began = time.perf_counter()
    changes = compare(old, new)
    assert time.perf_counter() - began < 1.0

    assert "".join(t for kind, t in changes.pieces if kind in ("same", "new")) == new
    # Every word of both texts is either kept in place, underlined or struck.
    kept_of_new = len(new.split()) - changes.new_count
    struck = sum(len(t.split()) for kind, t in changes.pieces if kind == "removed")
    assert kept_of_new + struck == len(old.split())
    # And what is kept is no more than the two texts share, in order.
    underlined_at = {start for start, _end in changes.spans}
    kept = [m.group() for m in re.finditer(r"\S+", new) if m.start() not in underlined_at]
    rest = iter(old.split())
    assert all(word in rest for word in kept)


def test_a_range_of_the_view_is_the_same_words_of_the_new_text() -> None:
    """Breaks if a removed word's length moves the selection: selecting
    ``Friday at`` in the view must not take other characters."""
    # The view reads "on Tuesday Friday at ten"; "Friday at" is 11 to 20.
    pieces = compare("on Tuesday at ten", "on Friday at ten").pieces

    start, end = plain_range(pieces, 11, 20)

    assert "on Friday at ten"[start:end] == "Friday at"
