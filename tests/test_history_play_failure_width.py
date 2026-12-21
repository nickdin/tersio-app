"""Ticket #607: a failed *Play*'s words never move the row's buttons.

The stand-in toolkit the other drawing tests use has no layout, so it cannot
show this.  Here the real ``_RowActions`` is measured and allocated by the real
GTK 4, in a **subprocess**: the system's Python (only a venv ``./install.sh``
made can see ``gi``) under ``xvfb-run``, a display of its own that shows on nobody's screen.  No window is
made, and the child's environment is written from nothing, so it knows neither
the user's Wayland display nor the session bus.

Where the machine has no ``xvfb-run``, no GTK 4 or no matching system Python the
tests are skipped, and the reason names what is missing.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SYSTEM_PYTHON = "/usr/bin/python3"
TIMEOUT_SECONDS = 60

#: What the child's modules need of the system, asked without a display.
_PROBE = """
import ctypes, sys
print("%d.%d" % sys.version_info[:2])
ctypes.CDLL("libgtk4-layer-shell.so.0")
import cairo, gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
"""

_CHILD = r'''
import json
import signal
import sys

# Ends this process, and with it xvfb-run and its display, if GTK ever hangs.
signal.alarm(40)
sys.path[:0] = [sys.argv[1], sys.argv[2]]

from tersio.desktop import history_page_gtk as page
from gi.repository import Gtk

if not Gtk.init_check():
    raise SystemExit("GTK found no display under xvfb-run")

ACROSS, DOWN = Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL
WORDS = {
    "short": "The recording could not be played — it could not be read (Permission denied)",
    "gone": "The recording could not be played — the recording is no longer there",
    "long word": "It said /home/somebody/.local/state/tersio/audio/20261202T145500.000+0200.wav",
}
HEIGHTS = (-1, 60, 80, 100, 120, 200, 400)


def column(words, in_a_line=True):
    made = page._RowActions()
    made.add_item(Gtk.Button(label="Copy"))
    made.add_item(Gtk.Button(label="Play"))
    made.lay_out(in_a_line)
    if words is not None:
        made.say_failure(words)
    return made


def widths(widget):
    """The least and the natural width, measured for each of ``HEIGHTS``; a height
    under the least the widget can have becomes that one, as GTK makes it, with
    a warning."""
    least = widget.measure(DOWN, -1)[0]
    return [
        list(widget.measure(ACROSS, height if height < 0 else max(height, least))[:2])
        for height in HEIGHTS
    ]


def children(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        child = child.get_next_sibling()


def drawn(width):
    """One list *width* wide, with a row for each of the words and one that has
    none; how each row's buttons and words stand in it."""
    rows = Gtk.ListBox()
    made = {}
    for name, words in {"none": None, **WORDS}.items():
        row = Gtk.Box(orientation=ACROSS, spacing=page.SPACING_PX)
        text = page._label("a dictation of some length " * 4)
        text.set_hexpand(True)
        row.append(text)
        row.append(column(words))
        rows.append(row)
        made[name] = row
    rows.measure(ACROSS, -1)
    rows.allocate(width, rows.measure(DOWN, width)[0], -1, None)
    return {name: standing(row) for name, row in made.items()}


def standing(row):
    def place(widget):
        _known, at = widget.compute_bounds(row)
        return [at.get_x(), at.get_y(), at.get_width(), at.get_height()]

    _text, side = children(row)
    buttons, *said = children(side)
    answer = {
        "row": [row.get_width(), row.get_height()],
        "buttons": [place(each) for each in children(buttons)],
    }
    if said:
        (label,) = said
        answer["words"] = place(label)
        answer["words_need"] = list(label.get_layout().get_pixel_size())
        answer["cut_off"] = label.get_layout().is_ellipsized()
        answer["xalign"] = label.get_xalign()
        answer["lines_stand"] = label.get_layout().get_alignment().value_nick
    return answer


# The stack as it was before #607: a plain vertical box holding plain labels.
plain = Gtk.Box(orientation=DOWN, spacing=page.BUTTON_GAP_PX)
plain_buttons = Gtk.Box(orientation=DOWN, spacing=page.BUTTON_GAP_PX)
for name in ("Copy", "Play"):
    plain_buttons.append(Gtk.Button(label=name))
plain.append(plain_buttons)
plain.append(page._label(WORDS["long word"], css="dim-label"))

turned = column(WORDS["long word"], in_a_line=False)
stack_first = widths(turned)
turned.lay_out(True)
then_line = widths(turned)
turned.lay_out(False)
stack_again = widths(turned)

print(json.dumps({
    "line": column(None).line_width(),
    "widths": {name: widths(column(words)) for name, words in WORDS.items()},
    "rows": {width: drawn(width) for width in (747, 1000, 1500)},
    "turned": {
        "plain": widths(plain), "stack_first": stack_first,
        "then_line": then_line, "stack_again": stack_again,
    },
}))
'''


def _what_is_missing() -> "str | None":
    if shutil.which("xvfb-run") is None:
        return "xvfb-run is not installed"
    if not Path(SYSTEM_PYTHON).exists():
        return f"there is no {SYSTEM_PYTHON}"
    asked = subprocess.run(
        [SYSTEM_PYTHON, "-I", "-c", _PROBE],
        capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=False,
    )
    if asked.returncode != 0:
        return f"GTK 4 is not there for {SYSTEM_PYTHON}: {asked.stderr.strip().splitlines()[-1]}"
    ours = "%d.%d" % sys.version_info[:2]
    if asked.stdout.strip() != ours:
        return f"{SYSTEM_PYTHON} is {asked.stdout.strip()} and the venv's packages are for {ours}"
    return None


@pytest.fixture(scope="module")
def measured(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return measured_by_the_real_gtk(_CHILD, str(tmp_path_factory.mktemp("home")))


def measured_by_the_real_gtk(child: str, home: str) -> dict:
    """What *child*, a program run by the system's Python on a display of its
    own, prints as JSON; skips the test where the machine lacks what it needs.
    ``tests/test_history_recording_gone_width.py`` runs its own through it."""
    missing = _what_is_missing()
    if missing is not None:
        pytest.skip(missing)
    done = subprocess.run(
        [
            "xvfb-run", "-a", SYSTEM_PYTHON, "-I", "-c", child,
            str(ROOT), sysconfig.get_path("purelib"),
        ],
        # Written from nothing: no WAYLAND_DISPLAY, no session bus, no theme.
        env={
            "PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8",
            "GDK_BACKEND": "x11", "GSK_RENDERER": "cairo", "GTK_A11Y": "none",
            "GSETTINGS_BACKEND": "memory", "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_SECONDS, check=False,
    )
    assert done.returncode == 0, f"the measuring failed ({done.returncode}):\n{done.stderr[-3000:]}"
    for complaint in ("Gtk-CRITICAL", "Gtk-WARNING", "GLib-GObject-CRITICAL"):
        assert complaint not in done.stderr, done.stderr[-3000:]
    return json.loads(done.stdout)


@pytest.mark.parametrize("words", ["short", "gone", "long word"])
def test_in_a_line_the_column_is_as_wide_as_its_buttons_whatever_height_it_is_measured_for(
    measured: dict, words: str
) -> None:
    """Break it forbids (#607): the words held narrow by ``set_max_width_chars(1)``
    alone.  A wrapping label measured for a height ignores that and answers the
    width its text needs there (518 px for the short reason at 60 px, beside a
    button line of 134), and it breaks only between words, so a file path
    widens the column at any height."""
    line = measured["line"]
    assert line > 0
    assert measured["widths"][words] == [[line, line]] * len(measured["widths"][words])


@pytest.mark.parametrize("width", ["747", "1000", "1500"])
@pytest.mark.parametrize("words", ["short", "gone", "long word"])
def test_a_failed_rows_buttons_stand_where_every_other_rows_do_and_its_words_fit_under_them(
    measured: dict, width: str, words: str
) -> None:
    """Breaks it forbids (#607): the failed row's *Copy* and *Play* drawn to the
    left of the other rows', the words wider than the button line, the wrapped
    lines not right-aligned (``set_justify`` lost), or a row too short for all
    its words, which would cut the last lines off."""
    failed, other = measured["rows"][width][words], measured["rows"][width]["none"]
    assert failed["buttons"] == other["buttons"]

    x, y, wide, tall = failed["words"]
    first, last = failed["buttons"][0], failed["buttons"][-1]
    assert x == first[0]
    row_width, row_height = failed["row"]
    assert x + wide == last[0] + last[2] == row_width, "the line's own right edge"
    assert y >= first[1] + first[3], "under the buttons"
    assert failed["words_need"][0] <= wide
    assert failed["words_need"][1] <= tall
    assert y + tall <= row_height
    assert failed["cut_off"] is False
    assert failed["xalign"] == 1.0
    assert failed["lines_stand"] == "right", "each wrapped line, not only the block of them"


def test_turning_a_failed_row_between_stack_and_line_works_both_ways(measured: dict) -> None:
    """Break it forbids (#607): the line's narrow words kept in the stack, where
    they are as wide as they need, or a row turned into a line keeping the
    stack's width.  *plain* is the stack built from plain GTK boxes."""
    turned = measured["turned"]
    line = measured["line"]
    assert turned["stack_first"] == turned["plain"]
    assert turned["then_line"] == [[line, line]] * len(turned["then_line"])
    assert turned["stack_again"] == turned["plain"]
