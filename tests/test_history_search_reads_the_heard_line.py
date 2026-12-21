"""Ticket #574: the History search reads a row's heard line on every road.

#573 gave a row a *heard line* (what Whisper heard, when it differs from the
row's text) and taught :func:`tersio.history.build` to search it.  The window
does not call ``build`` while the user types: since #487 it narrows the rows it
already built (:func:`tersio.history_window._narrow`).  That second road kept
its own copy of the rule and read the row's text alone, so a word found only in
the heard line listed nothing.  The rule now has one home,
:func:`tersio.history.row_matches`, which both roads ask.

The part, its loop and its record are those of ``tests/test_history_window.py``;
nothing here touches the desktop, and every record is the test's own
``tmp_path`` file.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from tests.test_history_window import (  # noqa: F401 — the fixtures are used by name
    EARLIER,
    NOW,
    _World,
    _line,
    loop,
    world,
)
from tersio import history, history_window, mirror
from tersio.history import Filter, Period

CLEANED = "Och så gör vi en kort genomgång igen."
HEARD = "Och så gör vi en kort liten igen."


def _heard_as(line: str, heard: str) -> str:
    """*line* with Whisper's text set to *heard*, so the row shows it as its heard line."""
    entry = json.loads(line)
    entry["raw_text"] = heard
    return json.dumps(entry) + "\n"


def _a_row_whose_heard_line_holds_a_word_the_text_lacks(world: _World) -> None:
    """One row: cleaned to :data:`CLEANED`, heard as :data:`HEARD`, so ``liten``
    is on its heard line only and ``genomgång`` on its text only (the texts of
    the dictation #574 was found on)."""
    world.write(_heard_as(_line(EARLIER, CLEANED), HEARD))
    world.part.refresh()
    (row,) = world.part.snapshot().view.rows
    assert row.text == CLEANED
    assert row.heard == HEARD


def test_a_word_only_in_the_heard_line_keeps_the_row_in_the_window(world: _World) -> None:
    """The window's own road: ``HistoryPart.set_words`` narrows the rows it built.

    Break it catches: the window narrowing by ``row.text`` alone (the copy of the
    rule ``_narrow`` kept before #574), so ``liten``, on the heard line only,
    lists nothing and says *No dictation matches.*"""
    _a_row_whose_heard_line_holds_a_word_the_text_lacks(world)

    world.part.set_words("liten")

    snap = world.part.snapshot()
    assert [row.text for row in snap.view.rows] == [CLEANED]
    assert snap.empty_line is None


def test_words_running_across_the_heard_line_keep_the_row_whatever_their_case(
    world: _World,
) -> None:
    """Break it catches: the heard line searched word by word or case by case
    differently from the text, so ``kort liten`` or ``KORT LITEN`` misses."""
    _a_row_whose_heard_line_holds_a_word_the_text_lacks(world)

    for words in ("kort liten", "KORT LITEN", "  liten  "):
        world.part.set_words(words)
        assert [row.text for row in world.part.snapshot().view.rows] == [CLEANED], words


def _rows_with_and_without_heard_lines(world: _World) -> None:
    """Rows the window and ``build`` might part on: a heard line holding a word
    the text lacks, a text holding one the heard line lacks, and a row with no
    heard line at all (Whisper's text and the delivered one alike)."""
    world.write(
        _heard_as(_line(EARLIER - timedelta(days=1), CLEANED), HEARD),
        _heard_as(_line(EARLIER - timedelta(days=2), "Faktura från Telia."), "eh faktura från telia"),
        _heard_as(_line(EARLIER - timedelta(days=3), "Ring Anna i morgon."), "Ring Anna i morgon."),
        _heard_as(
            _line(EARLIER - timedelta(days=9), "Please send me the file again."),
            "skicka mig filen igen",
        ),
    )
    world.part.refresh()


@pytest.mark.parametrize(
    "narrowed",
    [
        Filter(words="liten"),
        Filter(words="genomgång"),
        Filter(words="kort"),
        Filter(words="eh faktura"),
        Filter(words="TELIA"),
        Filter(words="anna"),
        Filter(words="skicka"),
        Filter(words="nowhere at all"),
        Filter(words="   "),
        Filter(Period.LAST_SEVEN_DAYS, words="skicka"),
        Filter(Period.LAST_SEVEN_DAYS, words="liten"),
    ],
    ids=lambda f: f"{f.period.name}-{f.words!r}",
)
def test_the_window_narrows_to_the_rows_a_fresh_build_would_give(
    world: _World, narrowed: Filter
) -> None:
    """The two roads ask one rule: the rows the part narrows to are the rows
    :func:`tersio.history.build` gives for the same filter.

    Break it catches: either road keeping a rule of its own, as ``_narrow``
    did before #574 (narrowing by ``row.text`` alone, so ``liten``,
    ``eh faktura`` and ``skicka``, each on a heard line only, part the two
    roads)."""
    _rows_with_and_without_heard_lines(world)
    world.part.set_period(narrowed.period)
    world.part.set_words(narrowed.words)

    expected = history_window.build(mirror.read_record(world.path), NOW, narrowed)

    assert world.part.snapshot().view == expected


@pytest.mark.parametrize(
    ("text", "heard", "words", "kept"),
    [
        (CLEANED, HEARD, "", True),
        (CLEANED, HEARD, "  ", True),
        ("Ring Anna.", None, "", True),
        (CLEANED, HEARD, "genomgång", True),
        (CLEANED, HEARD, "liten", True),
        (CLEANED, HEARD, " KORT LITEN ", True),
        (CLEANED, HEARD, "kort genomgång", True),
        (CLEANED, HEARD, "faktura", False),
        ("Ring Anna.", None, "anna", True),
        ("Ring Anna.", None, "liten", False),
        # Words that run from the end of the text into the heard line are on
        # no one line the row shows.
        (CLEANED, HEARD, "igen. och", False),
    ],
)
def test_the_rule_reads_the_text_and_the_heard_line_and_nothing_else(
    text: str, heard: "str | None", words: str, kept: bool
) -> None:
    """Break it catches: empty or blank words narrowing at all, the heard line
    left unread, a missing heard line taken as a match or a crash, case or
    the spaces round the words counting, or the two lines searched joined."""
    assert history.row_matches(text, heard, words) is kept


def test_a_word_on_neither_line_lists_nothing_and_says_so(world: _World) -> None:
    """Break it catches: a rule that keeps every row whatever the words, and the
    window saying nothing in place of *No dictation matches.*  (A missing heard
    line and the two lines searched joined are caught by the rule's own table
    below this file's part tests.)"""
    _a_row_whose_heard_line_holds_a_word_the_text_lacks(world)

    world.part.set_words("faktura")

    snap = world.part.snapshot()
    assert snap.view.rows == ()
    assert snap.empty_line == history_window.NOTHING_MATCHES
