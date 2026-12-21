"""Whether a History row's buttons stand in one line or in a stack (#572).

In a narrow window a row's buttons (*Copy*, *Wrong*, *Play*) stand one under
the other, to the right of its text.  In a wide window they stand side by side
in one line, and the text column beside them gets narrower.  The line is chosen
whenever the text column would still keep room for about
:data:`TEXT_ROOM_CHARS` average characters of the body font: measured from the
font, never a fixed window width, so a large font asks for a wider window
(decided by Nicklas 2026-12-04, design card ``docs/design/components/HistoryList``).
The column must also hold the widest facts line in one line (#575), so a fresh
row's longer facts line stacks the buttons before it wraps beside them.

Pure arithmetic on widths in pixels, with no toolkit, so the choice is tested
without one; :mod:`tersio.desktop.history_page_gtk` measures the widths and
applies the answer.
"""

from __future__ import annotations

from collections.abc import Iterable

#: How many average characters of the body font the text column must keep
#: beside the line for the buttons to stand in one.  Tuned by hand on the
#: laptop's screen.
TEXT_ROOM_CHARS = 40


def text_room(char_width: float) -> int:
    """The pixels the text column must keep: :data:`TEXT_ROOM_CHARS` characters
    of *char_width* pixels each, the font's approximate character width."""
    return round(TEXT_ROOM_CHARS * char_width)


def line_width(item_widths: Iterable[int], spacing: int) -> int:
    """The width of the items side by side, *spacing* pixels between each pair."""
    widths = list(item_widths)
    if not widths:
        return 0
    return sum(widths) + spacing * (len(widths) - 1)


def buttons_in_a_line(
    *, row_width: int, widest_line: int, spacing: int, room: int, widest_facts: int
) -> bool:
    """Whether the buttons stand in one line on a row *row_width* pixels wide.

    *widest_line* is the widest button line of any row in the list, so every row
    makes the same choice; *spacing* is the gap between the text and the
    buttons; *room* is :func:`text_room`.  *widest_facts* is the widest facts
    line of any row laid out in one line (its items' natural widths and the
    gaps between them, :func:`line_width`): a fresh row's date, two tags and
    ``Can be changed until HH:MM`` need more than forty characters, and the
    buttons stand in a line only when that line fits beside them unwrapped
    (#575).  The text column keeps whichever of *room* and *widest_facts* is
    the wider.  A row not yet given a width (``row_width`` 0 or less) stays a
    stack, as it is first drawn.
    """
    if row_width <= 0:
        return False
    return row_width - spacing - widest_line >= max(room, widest_facts)
