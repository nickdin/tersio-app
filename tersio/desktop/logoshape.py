"""The Tersio logo, mark and name together, as plain data (GitHub issue #608).

No GTK here: ``window_widgets_gtk.py`` strokes what this module holds, and a
test can call it without a screen.  The numbers are those of the design
system's ``docs/design/assets/logos/tersio-lockup.svg``, which is not part of
the program; ``tests/test_window_logo.py`` is red when the two differ.
"""

from __future__ import annotations

#: The drawing's size in its own units.
WIDTH = 248
HEIGHT = 64
#: Every stroke's width, in the same units; ends and joins are round.
STROKE_WIDTH = 6

#: The mark: three falling bars, then the dash (SVG path data).
MARK = ("M7 12V52M17 19V45M27 26V38", "M37 32H57")

#: Where the name's own origin is.  The name's pieces are measured from it.
WORD_AT = (84, 4)
#: The letters t, e, r, s and the stem of the i.
WORD = (
    "M6 8V40A8 8 0 0 0 14 48M1 21H15",
    "M21 34H47A13 13 0 1 0 43 43.5",
    "M57 21V48M57 31A10 10 0 0 1 67 21H70",
    "M96 24.5C92 20 78 19 78 27.5C78 35 97 32.5 97 41C97 50 82 50 77 44.5",
    "M107 21V48",
)
#: The o, stroked, and the dot over the i, filled: centre x, centre y, radius.
WORD_RING = (132, 34.5, 13.5)
WORD_DOT = (107, 8, 4)

#: The only two colours the logo has: ``page-fg`` (#1d1d1b) on a light ground
#: and white on a dark one.
INK = (0x1D / 255, 0x1D / 255, 0x1B / 255)
WHITE = (1.0, 1.0, 1.0)

#: Text at least this light (relative luminance, 0 to 1) is taken to stand on a
#: dark ground.  It lies between the text of Solarized's light theme (0.19) and
#: of its dark one (0.28), two themes whose text is nearly the same grey.
LIGHT_TEXT = 0.22


def colour(red: float, green: float, blue: float) -> "tuple[float, float, float]":
    """The logo's colour beside text of the given colour, each part 0 to 1.

    The text says whether the ground is light or dark, and nothing more: a
    theme may write in amber, and the logo is never amber.
    """

    def linear(part: float) -> float:
        return part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4

    luminance = 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue)
    return WHITE if luminance >= LIGHT_TEXT else INK
