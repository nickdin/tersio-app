"""Whether a History row's buttons stand in one line or in a stack (#572).

The decision is a pure function of widths, so it is tested here without GTK.
The drawing that measures the widths and applies the answer is in
:mod:`tersio.desktop.history_page_gtk`; ``tests/test_history_window.py``
drives it against a stand-in toolkit, and what only a real one shows (an
editable row's height through a switch) is checked by hand on the laptop.
"""

from __future__ import annotations

from tersio.desktop.history_row_layout import (
    TEXT_ROOM_CHARS,
    buttons_in_a_line,
    line_width,
    text_room,
)


def test_a_row_whose_text_column_keeps_its_room_goes_into_a_line() -> None:
    """The break this catches: a row that stays stacked in a wide window.

    A 900 px row with a 220 px line and 12 px between text and buttons leaves
    668 px for the text, well over the 320 px asked for; a decision that answers
    *stack* here (always stacking, or comparing the wrong way round) turns it red.
    """
    assert buttons_in_a_line(row_width=900, widest_line=220, spacing=12, room=320, widest_facts=0) is True


def test_a_row_whose_text_column_would_be_cramped_stays_stacked() -> None:
    """The break this catches: a row that goes into a line when its text has no room.

    A 500 px row with a 220 px line leaves 268 px for the text, under the 320 px
    asked for; a decision that answers *line* here (always lining up, or forgetting
    the line's own width) turns it red.
    """
    assert buttons_in_a_line(row_width=500, widest_line=220, spacing=12, room=320, widest_facts=0) is False


def test_the_threshold_is_the_text_room_exactly() -> None:
    """The break this catches: an off-by-one at the threshold, or the spacing
    between text and buttons left out of the sum.

    552 = 220 + 12 + 320: exactly the room asked for is a line; one pixel less
    is a stack.  Leaving the spacing out would put 540 in a line.
    """
    assert buttons_in_a_line(row_width=552, widest_line=220, spacing=12, room=320, widest_facts=0) is True
    assert buttons_in_a_line(row_width=551, widest_line=220, spacing=12, room=320, widest_facts=0) is False
    assert buttons_in_a_line(row_width=540, widest_line=220, spacing=12, room=320, widest_facts=0) is False


def test_a_row_whose_facts_line_cannot_fit_beside_the_line_stays_stacked() -> None:
    """The break this catches (#575): deciding from the text's forty characters
    alone, which put a fresh row's buttons in a line while its facts line
    (date, two tags, ``Can be changed until HH:MM``) wrapped beside them.

    A 650 px row with a 220 px line leaves 418 px for the text column: more than
    the 320 px of forty characters, so the room alone answers *line*.  But the
    widest facts line laid out in one line is 460 px, which 418 px cannot hold,
    so the row stays a stack.
    """
    assert buttons_in_a_line(row_width=650, widest_line=220, spacing=12, room=320, widest_facts=460) is False


def test_the_threshold_is_the_facts_line_exactly_when_it_is_wider_than_the_room() -> None:
    """The break this catches: the facts line compared with an off-by-one, or
    added to the room instead of standing in for it when it is the wider.

    692 = 220 + 12 + 460: exactly the facts line is a line; one pixel less is a
    stack.  Adding facts to room (780 px wanted) would stack 692.
    """
    assert buttons_in_a_line(row_width=692, widest_line=220, spacing=12, room=320, widest_facts=460) is True
    assert buttons_in_a_line(row_width=691, widest_line=220, spacing=12, room=320, widest_facts=460) is False


def test_a_facts_line_narrower_than_the_room_changes_nothing() -> None:
    """The break this catches: the facts line taken in place of the room even when
    it is the narrower, which would put an old row's buttons in a line with
    less than forty characters beside them.

    552 px is the threshold of the room alone (220 + 12 + 320); a 266 px facts
    line does not lower it.
    """
    assert buttons_in_a_line(row_width=552, widest_line=220, spacing=12, room=320, widest_facts=266) is True
    assert buttons_in_a_line(row_width=551, widest_line=220, spacing=12, room=320, widest_facts=266) is False


def test_a_row_not_yet_laid_out_stays_as_it_is_drawn() -> None:
    """The break this catches: a row with no width yet (0 px, before GTK has
    allocated it) being put into a line.

    With nothing to fit and no room asked for, the sum alone (0 - 0 - 0 >= 0)
    would answer *line*; only the check for a row with no width keeps it a stack.
    """
    assert buttons_in_a_line(row_width=0, widest_line=0, spacing=0, room=0, widest_facts=0) is False


def test_the_line_is_its_items_side_by_side_with_the_gap_between_each_pair() -> None:
    """The break this catches: the gap counted once per item instead of once
    between each pair, or the widest item taken for the whole line.

    Copy 60, Wrong 70, Play 55 with 4 px gaps: 60 + 4 + 70 + 4 + 55 = 193.
    """
    assert line_width([60, 70, 55], spacing=4) == 193
    assert line_width([60], spacing=4) == 60
    assert line_width([], spacing=4) == 0


def test_the_room_is_forty_average_characters_of_the_font() -> None:
    """The break this catches: a room fixed in pixels, which a large font would
    cramp.  Forty characters at 8 px each is 320 px; at 12 px, 480 px."""
    assert TEXT_ROOM_CHARS == 40
    assert text_room(8.0) == 320
    assert text_room(12.0) == 480
    assert text_room(7.6) == 304
