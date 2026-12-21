"""Tickets #508, #509, #510: three defects in how the history judges a fresh row.

#508: the same edit pressed twice writes one late *edited* line, not two.
#509: an empty edit is refused, says so, and the dictation stays in the history.
#510: a redraw of the history keeps the keyboard focus and the cursor in the
field the user is typing in.

Nothing here touches the desktop: the clipboard is a stand-in, the record is each
test's own ``tmp_path`` file, and the drawing runs against the hand-written
toolkit of ``tests/test_profile_window_drawing_stubbed.py`` in a child process.
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tersio import history_window
from tersio.emplog import VERDICT_EDITED, VERDICT_UNJUDGED, VERDICT_WRONG
from tests.test_history_judging import (  # noqa: F401 — the fixtures are the file's own
    FRESH,
    _World,
    _dictation_line,
    _late_lines,
    _stamp,
    _verdict_line,
    loop,
    world,
)
from tests.test_history_window import _FAKES
from tests.test_profile_window_drawing_stubbed import (
    MEMORY_CEILING_BYTES,
    ROOT,
    TIMEOUT_SECONDS,
)


def _fresh_unjudged(world: _World) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_UNJUDGED))


# ---------------------------------------------------------------------------
# #508: the same edit, pressed again
# ---------------------------------------------------------------------------


def test_the_same_edit_copied_three_times_writes_one_late_edited_line(world: _World) -> None:
    _fresh_unjudged(world)

    said = [world.press("copy", _stamp(FRESH), "better words") for _ in range(3)]

    assert said[0] == history_window.COPIED_AS_EDITED
    assert said[1:] == [history_window.COPIED, history_window.COPIED]
    (late,) = _late_lines(world)
    assert (late["verdict"], late["edited_text"]) == (VERDICT_EDITED, "better words")
    assert world.copied == ["better words"] * 3, "every press still copies"


def test_a_newer_edit_after_an_edit_is_still_written(world: _World) -> None:
    _fresh_unjudged(world)

    world.press("copy", _stamp(FRESH), "better words")
    said = world.press("copy", _stamp(FRESH), "better still")

    assert said == history_window.COPIED_AS_EDITED
    assert [line["edited_text"] for line in _late_lines(world)] == ["better words", "better still"]


def test_the_held_row_follows_a_landed_judgment_without_reading_the_record(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The listing reads the record once; the press and the row check read it never.

    Red under the break ``HistoryPart._judged`` rebuilding the view from a fresh
    ``mirror.read_record`` instead of patching the held row: the late line is
    already on disk, so the row would look the same, but the counter would not.
    """
    _fresh_unjudged(world)
    reads: list[object] = []
    real_read = history_window.mirror.read_record

    def counting(*args: object, **kwargs: object) -> object:
        reads.append(args)
        return real_read(*args, **kwargs)

    monkeypatch.setattr(history_window.mirror, "read_record", counting)

    world.press("copy", _stamp(FRESH), "better words")

    row = world.row(FRESH)
    assert (row.judgment, row.late, row.text) == (VERDICT_EDITED, True, "better words")
    assert reads == []


def test_a_thumbs_down_leaves_the_held_row_thumbed_down_and_no_longer_offered(
    world: _World,
) -> None:
    _fresh_unjudged(world)

    world.press("thumbs_down", _stamp(FRESH))

    row = world.row(FRESH)
    assert (row.judgment, row.late) == (VERDICT_WRONG, True)
    assert row.can_be_thumbed_down is False


# ---------------------------------------------------------------------------
# #509: an empty edit
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("blank", ["", "   ", "\n"])
def test_an_empty_edit_judges_nothing_copies_nothing_and_says_so(
    world: _World, blank: str
) -> None:
    _fresh_unjudged(world)
    before = world.fingerprint()

    said = world.press("copy", _stamp(FRESH), blank)

    assert "empty" in said.lower()
    assert world.copied == [], "an empty text would wipe what the clipboard holds"
    assert world.fingerprint() == before


def test_a_dictation_whose_edit_was_empty_is_still_in_the_history(world: _World) -> None:
    _fresh_unjudged(world)
    world.press("copy", _stamp(FRESH), "")

    world.part.refresh()

    assert world.row(FRESH).text == "words"


# ---------------------------------------------------------------------------
# #510: a redraw keeps the field the user is typing in
# ---------------------------------------------------------------------------

_SCENARIO = r'''
import dataclasses, json
from datetime import datetime, timedelta, timezone

from tersio import history as H
from tersio import history_window as HW
from tersio.desktop.profile_window_gtk import GtkProfileWindow  # noqa: E402


class SearchEntry(Entry):
    pass


class Frame(Widget):
    pass


Gtk.SearchEntry = SearchEntry
Gtk.Frame = Frame
SelectionMode.NONE = "none"
Stack.get_visible_child_name = lambda self: self.props.get("set_visible_child_name")
Window.get_visible = lambda self: True

# The focus the real toolkit keeps and the stand-in does not: which widget of a
# window holds the keyboard, and where a buffer's cursor stands.
FOCUS = {"widget": None}
Window.get_focus = lambda self: FOCUS["widget"]
TextView.grab_focus = lambda self: FOCUS.__setitem__("widget", self)
TextBuffer.cursor = 0
TextBuffer.place_cursor = lambda self, where: setattr(self, "cursor", where)
TextBuffer.get_property = lambda self, name: self.cursor if name == "cursor-position" else None


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


def find(root, kind):
    return [w for w in walk(root) if isinstance(w, kind)]


ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)


def row(n, judgment="unjudged"):
    return H.HistoryRow(
        stamp="stamp-%d" % n, when=NOW - timedelta(minutes=n), text="text %d" % n,
        language="sv", mode="cleaned", judgment=judgment, fresh=True, late=False,
        audio_path="/nowhere/%d.wav" % n, recording=False, heard=None,
    )


class FakePart:
    def __init__(self):
        self.rows = ()

    def watch(self, listener):
        pass

    def snapshot(self):
        return HW.HistorySnapshot(
            view=H.HistoryView(rows=tuple(self.rows), total=len(self.rows)),
            filter=H.Filter(), notice=None, problem=None, judging=True,
        )

    def showing(self, flag):
        pass


editor = FakeEditor()
part = FakePart()
part.rows = [row(1), row(2)]
drawing = GtkProfileWindow(editor)
drawing.attach_history(part)
drawing.show_history(editor.content)
(window,) = [w for w in CREATED if isinstance(w, Window)]
(parts,) = [s for s in find(window, Stack) if [n for n, _ in getattr(s, "names", [])][:1] == ["profiles"]]
history_page = parts.children[1]
facts = {}


def fields():
    (rows,) = find(history_page, ListBox)
    return [f for r in rows.children for f in find(r, TextView)]


first, second = fields()
facts["nothing_focused_at_first"] = FOCUS["widget"] is None

# ---- the user types in the second row's field, cursor mid-word
second.buffer.set_text("text 2 and mo")
second.buffer.place_cursor(7)
second.grab_focus()
# The focused row itself changes, so its field is built again (#581 keeps an
# unchanged one).
part.rows = [row(1), row(2, judgment="copied")]
drawing._history_redraw()
again = fields()
facts["focus_on_second_after_redraw"] = FOCUS["widget"] is again[1]
facts["focus_is_a_new_widget"] = again[1] is not second
facts["cursor_kept"] = again[1].buffer.cursor
facts["words_kept"] = again[1].buffer.text

# ---- no field focused: a redraw gives the keyboard to nobody
FOCUS["widget"] = None
drawing._history_redraw()
facts["nobody_focused_stays_nobody"] = FOCUS["widget"] is None

# ---- the focused dictation's row went away: nothing to give back, no failure
again = fields()
again[0].grab_focus()
part.rows = [row(2)]
drawing._history_redraw()
facts["row_gone_is_not_a_failure"] = FOCUS["widget"] not in fields()

# ---- focus on something that is not a history field (the filter box) is left alone
part.rows = [row(1), row(2)]
drawing._history_redraw()
elsewhere = Entry()
FOCUS["widget"] = elsewhere
drawing._history_redraw()
facts["other_focus_untouched"] = FOCUS["widget"] is elsewhere
print(json.dumps(facts))
'''


@pytest.fixture(scope="module")
def drawn() -> dict:
    done = subprocess.run(
        [sys.executable, "-I", "-c", _FAKES + _SCENARIO, str(ROOT), str(MEMORY_CEILING_BYTES)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert done.returncode == 0, (
        f"the stubbed history drawing failed ({done.returncode}):\n{done.stderr[-3000:]}"
    )
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_a_redraw_gives_the_focus_back_to_the_field_being_typed_in(drawn: dict) -> None:
    assert drawn["nothing_focused_at_first"] is True
    assert drawn["focus_is_a_new_widget"] is True, "the redraw built the field again"
    assert drawn["focus_on_second_after_redraw"] is True


def test_a_redraw_keeps_the_cursor_and_the_words(drawn: dict) -> None:
    assert drawn["cursor_kept"] == 7
    assert drawn["words_kept"] == "text 2 and mo"


def test_a_redraw_gives_the_keyboard_to_nobody_who_did_not_have_it(drawn: dict) -> None:
    assert drawn["nobody_focused_stays_nobody"] is True
    assert drawn["other_focus_untouched"] is True


def test_a_redraw_after_the_focused_row_went_away_is_not_a_failure(drawn: dict) -> None:
    assert drawn["row_gone_is_not_a_failure"] is True
