"""Which words of a revised text differ from the picked-up text.

GitHub issue #634.  The box underlines every new or changed word, counts them and
the removed ones, and on *Show changes* sets the removed words, struck through,
beside the new ones.  All of that is worked out here, in plain Python, from the
two texts.

**Words are what is compared.**  A word is a run of characters without
whitespace, so punctuation belongs to its word (``ten`` and ``ten,`` differ) and
whitespace on its own changes nothing and counts nothing.  A word that moved is
new where it landed and removed where it was.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: The kinds of a :attr:`WordChanges.pieces` entry.  ``SAME`` and ``NEW`` put
#: together are the new text exactly; ``REMOVED`` and the ``GAP`` that keeps a
#: removed word apart from its neighbour belong to the *Show changes* view only.
SAME = "same"
NEW = "new"
REMOVED = "removed"
GAP = "gap"

_WORD = re.compile(r"\S+")


@dataclass(frozen=True)
class WordChanges:
    """The difference between *old*, the picked-up text, and *new*.

    Attributes
    ----------
    spans:
        ``(start, end)`` character offsets into *new*, one per new or changed
        word: what is underlined.
    removed:
        The words of *old* that are not in *new* where they were, in order,
        including those another word replaced.
    removed_count:
        How many words went without a word in their place.  A replaced word is
        counted once, as changed, and not here as well.
    pieces:
        ``(kind, text)`` runs making up the *Show changes* view.
    """

    old: str
    new: str
    spans: tuple[tuple[int, int], ...]
    removed: tuple[str, ...]
    removed_count: int
    pieces: tuple[tuple[str, str], ...]

    @property
    def new_count(self) -> int:
        """How many words are new or changed."""
        return len(self.spans)


def compare(old: str, new: str) -> WordChanges:
    """What changed from *old* to *new*, word by word."""
    old_words = old.split()
    was = list(_WORD.finditer(old))
    found = list(_WORD.finditer(new))
    new_words = [word.group() for word in found]
    spans: list[tuple[int, int]] = []
    removed: list[str] = []
    removed_count = 0
    pieces: list[tuple[str, str]] = []
    done = 0  # How much of *new* is in `pieces`.

    def keep_up_to(position: int) -> None:
        nonlocal done
        if position > done:
            pieces.append((SAME, new[done:position]))
            done = position

    for i1, i2, j1, j2 in _differences(old_words, new_words):
        gone = old_words[i1:i2]
        removed.extend(gone)
        removed_count += max(0, len(gone) - (j2 - j1))
        at_end = j1 == len(found)
        if gone and j1 == j2 and j1 > 0:
            # Nothing took the words' place.  At a line's end they stay on that
            # line: right after the word before, ahead of the line break.
            after = found[j1 - 1].end()
            up_to = len(new) if at_end else found[j1].start()
            if at_end or ("\n" in new[after:up_to] and not _began_a_line(old, was, i1, i2)):
                keep_up_to(after)
                pieces.append((GAP, " "))
                pieces.append((REMOVED, " ".join(gone)))
                continue
        keep_up_to(len(new) if at_end else found[j1].start())
        if gone:
            pieces.append((REMOVED, " ".join(gone)))
            if not at_end:
                pieces.append((GAP, " "))
        for word in found[j1:j2]:
            keep_up_to(word.start())
            pieces.append((NEW, word.group()))
            spans.append(word.span())
            done = word.end()
    keep_up_to(len(new))
    return WordChanges(
        old, new, tuple(spans), tuple(removed), removed_count, tuple(pieces)
    )


def _differences(
    old: "list[str]", new: "list[str]"
) -> "list[tuple[int, int, int, int]]":
    """``(i1, i2, j1, j2)``: where ``old[i1:i2]`` gave way to ``new[j1:j2]``."""
    differences = []
    i = j = 0
    for kept_i, kept_j in [*_common_words(old, new), (len(old), len(new))]:
        if kept_i > i or kept_j > j:
            differences.append((i, kept_i, j, kept_j))
        i, j = kept_i + 1, kept_j + 1
    return differences


def _common_words(old: "list[str]", new: "list[str]") -> "list[tuple[int, int]]":
    """The ``(i, j)`` of a longest common subsequence of words, in order.

    Not :mod:`difflib`: its time grows steeply when the same words come back
    many times, seconds on a table (GitHub issue #653).  This one is
    bit-parallel (Hyyrö): one integer holds a whole row of the table, so the
    time is the two lengths multiplied and divided by the machine's word,
    whatever the words are.
    """
    places: "dict[str, int]" = {}
    for j, word in enumerate(new):
        places[word] = places.get(word, 0) | (1 << j)
    every = (1 << len(new)) - 1
    # Bit j of rows[i] is 0 where new[j] lengthens what old[:i] shares with new.
    rows = [every]
    for word in old:
        row = rows[-1]
        matched = row & places.get(word, 0)
        rows.append(((row + matched) | (row - matched)) & every)
    common = []
    i, j = len(old), len(new)
    while i and j:
        if old[i - 1] == new[j - 1]:
            i, j = i - 1, j - 1
            common.append((i, j))
        elif rows[i] >> (j - 1) & 1:
            j -= 1
        else:
            i -= 1
    common.reverse()
    return common


def _began_a_line(old: str, was: "list[re.Match[str]]", first: int, end: int) -> bool:
    """Whether words *first* to *end* of *old* opened a line and did not close it."""
    if first == 0 or end >= len(was):
        return False
    before = old[was[first - 1].end() : was[first].start()]
    after = old[was[end - 1].end() : was[end].start()]
    return "\n" in before and "\n" not in after


def plain_range(
    pieces: "tuple[tuple[str, str], ...]", start: int, end: int
) -> "tuple[int, int]":
    """Where the *Show changes* view's characters *start* to *end* are in the new text.

    So that a selection made in that view hands over the plain text: a removed
    word has no length in the new text.
    """

    def plain(offset: int) -> int:
        shown = in_new = 0
        for kind, text in pieces:
            kept = kind in (SAME, NEW)
            if offset <= shown + len(text):
                return in_new + (offset - shown if kept else 0)
            shown += len(text)
            in_new += len(text) if kept else 0
        return in_new

    return plain(start), plain(end)
