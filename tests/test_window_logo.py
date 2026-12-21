"""The Tersio logo at the top of the window (GitHub issue #608).

The shape and the colour choice are plain data and arithmetic, called here
directly.  Where the logo stands, and what its draw function paints, come from
the real drawing run in a subprocess over the hand-written GTK fakes of
``tests/test_profile_window_drawing_stubbed.py``.  What none of this shows is
how the logo looks: that is the laptop hand-drive (``docs/acceptance-queue.md``).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from test_profile_window_drawing_stubbed import (
    _CHILD,
    MEMORY_CEILING_BYTES,
    TIMEOUT_SECONDS,
)
from tersio.desktop import logoshape

ROOT = Path(__file__).resolve().parent.parent
LOCKUP = ROOT / "docs" / "design" / "assets" / "logos" / "tersio-lockup.svg"

INK = (0x1D / 255, 0x1D / 255, 0x1B / 255)
WHITE = (1.0, 1.0, 1.0)


def _rgb(colour: str) -> "tuple[float, float, float]":
    return tuple(int(colour[at : at + 2], 16) / 255 for at in (1, 3, 5))


@pytest.mark.parametrize(
    ("text", "logo"),
    [
        pytest.param("#000000", INK, id="black"),
        pytest.param("#2e3436", INK, id="gtk-light"),
        pytest.param("#657b83", INK, id="solarized-light"),
        pytest.param("#ffffff", WHITE, id="white"),
        pytest.param("#eeeeec", WHITE, id="gtk-dark"),
        pytest.param("#839496", WHITE, id="solarized-dark"),
        pytest.param("#ffb000", WHITE, id="amber-on-a-dark-theme"),
    ],
)
def test_the_logo_is_ink_beside_dark_text_and_white_beside_light(
    text: str, logo: "tuple[float, float, float]"
) -> None:
    """Catches the logo taking the theme's own text colour (an amber logo), and
    the two inks swapped (a logo nobody can see)."""
    assert logoshape.colour(*_rgb(text)) == pytest.approx(logo)


def _as_svg() -> str:
    """The module's shape, written out the way the design's file is."""

    def paths(strokes: "tuple[str, ...]") -> str:
        return "".join(f'<path d="{d}"></path>' for d in strokes)

    ink = "#" + "".join(f"{round(part * 255):02x}" for part in logoshape.INK)
    stroke = (
        f'fill="none" stroke="{ink}" stroke-width="{logoshape.STROKE_WIDTH}"'
        ' stroke-linecap="round"'
    )
    width, height = logoshape.WIDTH, logoshape.HEIGHT
    x, y = logoshape.WORD_AT
    ring_x, ring_y, ring_r = logoshape.WORD_RING
    dot_x, dot_y, dot_r = logoshape.WORD_DOT
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}"'
        f' width="{width}" height="{height}"><title>Tersio</title>'
        f"<g {stroke}>{paths(logoshape.MARK)}</g>"
        f'<g transform="translate({x} {y})">'
        f'<g {stroke} stroke-linejoin="round">{paths(logoshape.WORD)}'
        f'<circle cx="{ring_x}" cy="{ring_y}" r="{ring_r}"></circle></g>'
        f'<circle cx="{dot_x}" cy="{dot_y}" r="{dot_r}" fill="{ink}"></circle>'
        "</g></svg>"
    )


def test_the_shape_in_the_code_is_the_design_systems_lockup() -> None:
    """Catches either copy changed alone: the whole file is compared, so a
    moved, added or missing piece on either side is red."""
    assert _as_svg() == LOCKUP.read_text(encoding="utf-8").strip()


# ---------------------------------------------------------------------------
# The real drawing, over the fakes
# ---------------------------------------------------------------------------

_RUN_LINE = re.search(r"\n# -+ the run\n", _CHILD)
assert _RUN_LINE is not None, (
    "tests/test_profile_window_drawing_stubbed.py lost its 'the run' line, where "
    "this file takes its fakes from"
)
_FAKES = _CHILD[: _RUN_LINE.start()]

_SCENARIO = r'''
from tersio import history as H
from tersio import history_window as HW
from tersio.desktop.profile_window_gtk import GtkProfileWindow  # noqa: E402

Gtk.SearchEntry = type("SearchEntry", (Entry,), {})
SelectionMode.NONE = "none"
Stack.get_visible_child_name = lambda self: self.props.get("set_visible_child_name")
Window.get_visible = lambda self: True
Window.get_focus = lambda self: None


class FakePart:
    def watch(self, listener):
        pass

    def snapshot(self):
        return HW.HistorySnapshot(
            view=H.HistoryView(rows=(), total=0), filter=H.Filter(), notice=None,
            problem=None, judging=True, playing=None, play_failure=None,
        )

    def showing(self, flag):
        pass


class Context:
    """The cairo context a draw function is handed: writes down what it is
    asked to paint, in which colour, and (``placed``) where its origin was, how
    much it was scaled and how wide its line, all in pixels."""

    def __init__(self):
        self.colour, self.pending, self.painted = None, [], []
        self.x = self.y = 0.0
        self.scaled, self.line, self.placed = 1.0, 2.0, []

    def scale(self, x, y):
        assert x == y, "the logo would be squeezed"
        self.scaled *= x

    def translate(self, x, y):
        self.x += x * self.scaled
        self.y += y * self.scaled

    def set_line_width(self, width):
        self.line = width

    def set_source_rgb(self, *colour):
        self.colour = colour

    def path(self, text):
        self.pending.append(text)

    def arc(self, x, y, radius, start, end):
        self.pending.append([x, y, radius])

    def _paint(self, how):
        self.painted += [[how, piece, self.colour] for piece in self.pending]
        self.placed += [
            [piece, self.x, self.y, self.scaled, self.line * self.scaled]
            for piece in self.pending
        ]
        self.pending = []

    def stroke(self):
        self._paint("stroke")

    def fill(self):
        self._paint("fill")

    def new_sub_path(self):
        pass

    new_path = new_sub_path

    def set_line_cap(self, *_):
        pass

    set_line_join = set_line_cap


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


editor = FakeEditor()
editor.content = WindowView("cleanup is off", editor.content.profiles)
drawing = GtkProfileWindow(editor)
if WITH_HISTORY:
    drawing.attach_history(FakePart())
drawing.show(editor.content)

(window,) = [w for w in CREATED if isinstance(w, Window)]
drawn = list(walk(window))
(parts,) = [
    s for s in drawn
    if isinstance(s, Stack) and [n for n, _ in getattr(s, "names", [])][:1] == ["profiles"]
]
logos = [w for w in drawn if isinstance(w, DrawingArea)]
kinds = []
for each in drawn:
    if each is parts:
        kinds.append("pages")
        break
    if each in logos:
        kinds.append("logo")
    elif isinstance(each, StackSwitcher):
        kinds.append("switcher")
    elif isinstance(each, Label):
        kinds.append(each.text)

(line,) = [w for w in drawn if any(child in logos for child in w.children)]
facts = {
    "logos": len(logos),
    "down_to_the_pages": kinds,
    "line": [type(w).__name__ for w in line.children],
    "line_runs": line.props.get("orientation"),
    "painted": [],
}
for text_colour in ((0.0, 0.0, 0.0), (1.0, 0.69, 0.0)):
    logos[0].text_colour = text_colour
    context = Context()
    logos[0].props["set_draw_func"](logos[0], context, 124, 32)
    facts["painted"].append(context.painted)
facts["placed"] = context.placed
facts["asks_for"] = [logos[0].props["set_content_width"], logos[0].props["set_content_height"]]

# An older GTK, which has no Gsk.Path: two draws.
import logging

said = []
listener = logging.Handler()
listener.emit = lambda record: said.append([record.levelname, record.getMessage()])
logging.getLogger().addHandler(listener)
del Gsk.Path
for _ in range(2):
    logos[0].props["set_draw_func"](logos[0], Context(), 124, 32)
facts["said_without_gsk_path"] = said
print(json.dumps(facts))
'''


def _run(*, with_history: bool) -> dict:
    code = f"{_FAKES}\nWITH_HISTORY = {with_history}\n{_SCENARIO}"
    done = subprocess.run(
        [sys.executable, "-I", "-c", code, str(ROOT), str(MEMORY_CEILING_BYTES)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert done.returncode == 0, (
        f"the stubbed drawing failed ({done.returncode}):\n{done.stderr[-3000:]}"
    )
    return json.loads(done.stdout)


def test_the_logo_stands_left_of_the_switcher_above_both_pages() -> None:
    """Catches the logo left out, placed inside one page (gone on the other),
    above the warnings, or on a line of its own over the switcher."""
    facts = _run(with_history=True)

    assert facts["logos"] == 1
    assert facts["down_to_the_pages"] == ["cleanup is off", "logo", "switcher", "pages"]
    assert facts["line"] == ["DrawingArea", "StackSwitcher"]
    assert facts["line_runs"] == "horizontal"


def test_the_logo_is_there_in_a_window_without_a_history() -> None:
    """Catches the logo added only where the switcher is, or inside the one
    page such a window has."""
    facts = _run(with_history=False)

    assert facts["logos"] == 1
    assert facts["down_to_the_pages"] == ["cleanup is off", "logo", "pages"]


def test_the_whole_logo_is_painted_in_the_colour_of_the_moment() -> None:
    """Catches a colour chosen once, when the window is built (a theme switched
    later leaves the logo unreadable), the theme's amber painted as it is, and a
    piece of the logo never painted."""
    dark_text, amber_text = _run(with_history=False)["painted"]

    pieces = [
        *(["stroke", path] for path in (*logoshape.MARK, *logoshape.WORD)),
        ["stroke", list(logoshape.WORD_RING)],
        ["fill", list(logoshape.WORD_DOT)],
    ]
    for painted, ink in ((dark_text, INK), (amber_text, WHITE)):
        assert sorted(map(str, ([how, piece] for how, piece, _ in painted))) == sorted(
            map(str, pieces)
        )
        for _, _, colour in painted:
            assert colour == pytest.approx(list(ink))


def test_the_logo_is_painted_at_half_size_with_the_name_beside_the_mark() -> None:
    """Catches the name painted on top of the mark, the logo at its full size
    (cut off by its own 124 by 32 px), and strokes of cairo's own width."""
    facts = _run(with_history=False)

    assert facts["asks_for"] == [124, 32]
    for piece, x, y, scaled, line in facts["placed"]:
        assert (x, y) == ((0, 0) if piece in logoshape.MARK else (42, 2)), piece
        assert (scaled, line) == (0.5, 3), piece


def test_a_logo_that_cannot_be_drawn_says_so_once_in_the_log() -> None:
    """Catches the error left to standard error, which a start from the app
    launcher throws away, and one line for every draw."""
    ((level, words),) = _run(with_history=False)["said_without_gsk_path"]

    assert level == "ERROR"
    assert words.startswith("the window's logo could not be drawn: ")
