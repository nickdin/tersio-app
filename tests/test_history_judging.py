"""Ticket #476: a row of the history under an hour old is judged like the box's.

Copying an unjudged fresh row is *copied*, editing it first is *edited* with the
edit kept, thumbs-down is *wrong* where the late rule allows it; every one goes
through the one ``Marker`` the box and the thumbs-down key share, and **the rule
decides at the press**, on the dictation's own timestamp and a clock read then,
never when the list was drawn (spec #146, ADR-0014).

Nothing here touches the desktop: the clipboard is a stand-in, the record is each
test's own ``tmp_path`` file, both clocks are injected and the drawing runs
against the hand-written toolkit of ``tests/test_profile_window_drawing_stubbed.py``
in a child process.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tersio import history_window, mirror
from tersio.emplog import (
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_NEVER_SHOWN,
    VERDICT_UNJUDGED,
    VERDICT_WRONG,
)
from tersio.history import HistoryRow
from tersio.history_window import HistoryPart
from tersio.verdict import ALREADY, MARKED, TOO_OLD, Marker
from tests.test_history_window import _FAKES
from tests.test_profile_window_drawing_stubbed import (
    MEMORY_CEILING_BYTES,
    ROOT,
    TIMEOUT_SECONDS,
)

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)
#: Five minutes old at NOW: fresh.
FRESH = NOW - timedelta(minutes=5)
#: Two hours old at NOW: past the hour, so copy-only.
OLD = NOW - timedelta(hours=2)


def _stamp(when: datetime) -> str:
    return when.isoformat(timespec="milliseconds")


def _dictation_line(when: datetime, text: str) -> str:
    return json.dumps(
        {
            "timestamp": _stamp(when),
            "mode": "cleaned",
            "outcome": "boxed_cleaned",
            "raw_text": f"raw {text}",
            "cleaned_text": text,
            "profile": None,
            "cleanup_model": "m",
            "whisper_model": "w",
            "language": "sv",
            "audio_peak": 0.4,
        }
    ) + "\n"


def _verdict_line(when: datetime, verdict: str, *, edited_text: "str | None" = None) -> str:
    entry = {
        "timestamp": _stamp(when + timedelta(seconds=30)),
        "kind": "verdict",
        "dictation": _stamp(when),
        "verdict": verdict,
    }
    if edited_text is not None:
        entry["edited_text"] = edited_text
    return json.dumps(entry) + "\n"


@pytest.fixture
def loop():  # noqa: ANN201
    """A real event loop on a thread of its own: the daemon's, as far as the part
    can tell."""
    made = asyncio.new_event_loop()
    thread = threading.Thread(target=made.run_forever, name="test-loop", daemon=True)
    thread.start()
    yield made
    made.call_soon_threadsafe(made.stop)
    thread.join(5)
    made.close()


class _World:
    """A history part with a real :class:`Marker` over a record of its own.

    Both clocks are one: ``self.now``, which a test moves to let the hour pass.
    """

    def __init__(self, tmp_path: Path, loop: asyncio.AbstractEventLoop) -> None:
        self.path = tmp_path / "empirics.jsonl"
        self.path.touch()
        self.now = NOW
        self.copied: "list[str]" = []
        self.copy_fails: "Exception | None" = None
        self.answered = threading.Event()
        self.loop = loop

        async def copy(text: str) -> None:
            if self.copy_fails is not None:
                raise self.copy_fails
            self.copied.append(text)

        self._copy = copy
        self.marker = Marker(self.path, clock=lambda: self.now)
        self.part = self.part_with(self.marker)

    def part_with(self, marker: "Marker | None") -> HistoryPart:
        part = HistoryPart(
            loop=self.loop,
            copy=self._copy,
            record=lambda: self.path,
            clock=lambda: self.now,
            marker=marker,
        )
        part.watch(self.answered.set)
        return part

    def write(self, *lines: str) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.writelines(lines)

    def lines(self) -> "list[dict]":
        return [json.loads(line) for line in self.path.read_text().splitlines() if line]

    def fingerprint(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def press(self, action: "str", *arguments: object) -> str:
        """Do one press on the part and answer what it said, once it has."""
        self.answered.clear()
        getattr(self.part, action)(*arguments)
        assert self.answered.wait(5), "the part never said anything"
        notice = self.part.snapshot().notice
        assert notice is not None
        return notice

    def row(self, when: datetime, part: "HistoryPart | None" = None) -> HistoryRow:
        (found,) = [r for r in (part or self.part).snapshot().view.rows if r.stamp == _stamp(when)]
        return found

    def listing(self, *lines: str) -> None:
        """Put *lines* in the record and read it, as opening the window does."""
        self.write(*lines)
        self.part.refresh()
        self.answered.clear()


@pytest.fixture
def world(tmp_path: Path, loop: asyncio.AbstractEventLoop) -> _World:
    return _World(tmp_path, loop)


def _late_lines(world: _World) -> "list[dict]":
    return [line for line in world.lines() if line.get("late") is True]


# ---------------------------------------------------------------------------
# Copying a fresh row
# ---------------------------------------------------------------------------


def test_copying_a_fresh_unjudged_row_writes_one_late_copied_line(world: _World) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_UNJUDGED))
    first_bytes = world.path.read_bytes()

    said = world.press("copy", _stamp(FRESH))

    assert said == history_window.COPIED_AS_COPIED
    assert world.copied == ["words"]
    (late,) = _late_lines(world)
    assert (late["dictation"], late["verdict"]) == (_stamp(FRESH), VERDICT_COPIED)
    assert world.path.read_bytes().startswith(first_bytes), "the lines before it are untouched"
    standing = mirror.read_record(world.path).dictations[0]
    assert (standing.verdict, standing.late) == (VERDICT_COPIED, True)


@pytest.mark.parametrize("already", [VERDICT_COPIED, VERDICT_EDITED])
def test_copying_a_fresh_row_already_copied_or_edited_writes_nothing(
    world: _World, already: str
) -> None:
    world.listing(
        _dictation_line(FRESH, "words"),
        _verdict_line(FRESH, already, edited_text="kept edit" if already == VERDICT_EDITED else None),
    )
    before = world.fingerprint()
    shown = world.row(FRESH).text

    said = world.press("copy", _stamp(FRESH))

    assert said == history_window.COPIED
    assert world.copied == [shown]
    assert world.fingerprint() == before


def test_a_never_shown_row_copied_writes_nothing(world: _World) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_NEVER_SHOWN))
    before = world.fingerprint()

    said = world.press("copy", _stamp(FRESH))

    assert said == history_window.COPIED
    assert world.copied == ["words"]
    assert world.fingerprint() == before


def test_a_row_past_the_hour_stays_copy_only(world: _World) -> None:
    world.listing(_dictation_line(OLD, "old words"), _verdict_line(OLD, VERDICT_UNJUDGED))
    before = world.fingerprint()

    said = world.press("copy", _stamp(OLD))

    assert said == history_window.COPIED
    assert world.copied == ["old words"]
    assert world.fingerprint() == before


def test_a_row_no_judgment_line_points_at_is_only_copied(world: _World) -> None:
    """Its box may still be up, so the box's own gesture owns the first judgment."""
    world.listing(_dictation_line(FRESH, "words"))
    before = world.fingerprint()

    said = world.press("copy", _stamp(FRESH))

    assert said == history_window.COPIED
    assert world.fingerprint() == before


# ---------------------------------------------------------------------------
# Editing, then copying
# ---------------------------------------------------------------------------


def test_editing_a_fresh_row_and_copying_writes_one_late_edited_line_with_the_text(
    world: _World,
) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_UNJUDGED))

    said = world.press("copy", _stamp(FRESH), "better words")

    assert said == history_window.COPIED_AS_EDITED
    assert world.copied == ["better words"], "the clipboard gets the edit, not the delivered text"
    (late,) = _late_lines(world)
    assert (late["verdict"], late["edited_text"]) == (VERDICT_EDITED, "better words")
    standing = mirror.read_record(world.path).dictations[0]
    assert (standing.verdict, standing.edited_text, standing.late) == (
        VERDICT_EDITED, "better words", True,
    )


def test_a_newer_edit_of_an_already_edited_row_is_written_and_replaces_the_older_one(
    world: _World,
) -> None:
    world.listing(
        _dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_EDITED, edited_text="first edit")
    )

    said = world.press("copy", _stamp(FRESH), "second edit")

    assert said == history_window.COPIED_AS_EDITED
    (late,) = _late_lines(world)
    assert late["edited_text"] == "second edit"
    standing = mirror.read_record(world.path).dictations[0]
    assert standing.edited_text == "second edit"
    assert len(world.lines()) == 3, "the older edit stays in the record"


def test_copying_an_edited_row_unchanged_judges_nothing(world: _World) -> None:
    world.listing(
        _dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_EDITED, edited_text="my edit")
    )
    before = world.fingerprint()

    # The drawing hands back the row's own text when the field was not touched.
    world.press("copy", _stamp(FRESH), "my edit")

    assert world.copied == ["my edit"]
    assert world.fingerprint() == before


# ---------------------------------------------------------------------------
# Thumbs-down
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "before", [VERDICT_UNJUDGED, VERDICT_COPIED, VERDICT_EDITED, VERDICT_NEVER_SHOWN]
)
def test_thumbs_down_on_a_fresh_row_writes_one_late_wrong_line(world: _World, before: str) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, before))

    said = world.press("thumbs_down", _stamp(FRESH))

    assert said == MARKED
    (late,) = _late_lines(world)
    assert (late["dictation"], late["verdict"]) == (_stamp(FRESH), VERDICT_WRONG)
    standing = mirror.read_record(world.path).dictations[0]
    assert (standing.verdict, standing.late) == (VERDICT_WRONG, True)


def test_thumbs_down_on_a_row_thumbed_down_answers_already_judged_and_writes_nothing(
    world: _World,
) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_WRONG))
    before = world.fingerprint()

    said = world.press("thumbs_down", _stamp(FRESH))

    assert said == ALREADY
    assert world.fingerprint() == before


def test_a_second_thumbs_down_on_the_same_row_writes_nothing(world: _World) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_COPIED))
    world.press("thumbs_down", _stamp(FRESH))
    once = world.fingerprint()

    said = world.press("thumbs_down", _stamp(FRESH))

    assert said == ALREADY
    assert world.fingerprint() == once


def test_thumbs_down_on_a_row_with_no_judgment_line_says_it_is_not_judged_yet(
    world: _World,
) -> None:
    world.listing(_dictation_line(FRESH, "words"))
    before = world.fingerprint()

    assert world.press("thumbs_down", _stamp(FRESH)) == history_window.NOT_JUDGED_YET
    assert world.fingerprint() == before


# ---------------------------------------------------------------------------
# The rule decides at the press
# ---------------------------------------------------------------------------


def test_a_row_that_passed_the_hour_while_the_window_was_open_copies_without_judging_and_says_so(
    world: _World,
) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_UNJUDGED))
    assert world.row(FRESH).fresh is True, "drawn fresh"
    before = world.fingerprint()

    world.now = FRESH + timedelta(minutes=61)
    said = world.press("copy", _stamp(FRESH))

    assert said == history_window.COPIED_TOO_OLD
    assert world.copied == ["words"], "it still copies"
    assert world.fingerprint() == before
    assert world.row(FRESH).fresh is False, "and the list stops offering to judge it"


def test_a_thumbs_down_on_a_row_that_passed_the_hour_says_so_and_writes_nothing(
    world: _World,
) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_COPIED))
    before = world.fingerprint()

    world.now = FRESH + timedelta(minutes=61)
    said = world.press("thumbs_down", _stamp(FRESH))

    assert said == TOO_OLD
    assert world.fingerprint() == before


def test_the_hour_is_measured_at_the_press_not_when_the_list_was_read(world: _World) -> None:
    """Read at 59 minutes, pressed at 59:59, judged; pressed one second later it is not."""
    world.now = FRESH + timedelta(minutes=59)
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_UNJUDGED))

    world.now = FRESH + timedelta(minutes=59, seconds=59)
    assert world.press("copy", _stamp(FRESH)) == history_window.COPIED_AS_COPIED

    world.now = FRESH + timedelta(minutes=60, seconds=1)
    assert world.press("thumbs_down", _stamp(FRESH)) == TOO_OLD
    assert len(_late_lines(world)) == 1


# ---------------------------------------------------------------------------
# One Marker
# ---------------------------------------------------------------------------


def _judged_this_run(world: _World, verdict: str = VERDICT_UNJUDGED) -> str:
    """A dictation written to the record, then judged the way a box does it:
    the marker has seen it and claimed it."""
    world.listing(_dictation_line(FRESH, "words"))
    stamp = _stamp(FRESH)
    world.marker.remember(stamp)
    assert world.marker.judge(stamp, verdict)
    world.part.refresh()
    return stamp


def test_a_thumbs_down_in_the_history_then_the_key_on_the_same_dictation_writes_once(
    world: _World,
) -> None:
    stamp = _judged_this_run(world)

    assert world.press("thumbs_down", stamp) == MARKED
    after_the_history = world.fingerprint()
    pressed = world.marker.mark()

    assert (pressed.written, pressed.message) == (False, ALREADY)
    assert world.fingerprint() == after_the_history


def test_the_key_then_a_thumbs_down_in_the_history_on_the_same_dictation_writes_once(
    world: _World,
) -> None:
    """The part holds a row that still says *unjudged*; the shared marker has seen
    the key's thumbs-down since, and what it remembers wins."""
    stamp = _judged_this_run(world)
    assert world.row(FRESH).judgment == VERDICT_UNJUDGED

    assert world.marker.mark().written is True
    after_the_key = world.fingerprint()

    assert world.press("thumbs_down", stamp) == ALREADY
    assert world.fingerprint() == after_the_key


def test_a_copy_in_the_history_after_the_key_judged_the_dictation_writes_nothing(
    world: _World,
) -> None:
    stamp = _judged_this_run(world)
    assert world.marker.mark().written is True
    after_the_key = world.fingerprint()

    world.press("copy", stamp)

    assert world.copied == ["words"]
    assert world.fingerprint() == after_the_key


# ---------------------------------------------------------------------------
# A failed copy, a restart
# ---------------------------------------------------------------------------


def test_a_failed_copy_from_a_fresh_row_writes_no_judgment(world: _World) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_UNJUDGED))
    before = world.fingerprint()
    world.copy_fails = RuntimeError("the clipboard is closed")

    said = world.press("copy", _stamp(FRESH))
    assert said == history_window.COPY_FAILED
    assert world.fingerprint() == before

    world.press("copy", _stamp(FRESH), "an edit that failed to copy")
    assert world.fingerprint() == before

    # Pressing again once the clipboard works records the judgment it was going to.
    world.copy_fails = None
    assert world.press("copy", _stamp(FRESH)) == history_window.COPIED_AS_COPIED
    assert len(_late_lines(world)) == 1


def test_after_a_restart_a_fresh_row_is_still_judgeable(
    world: _World, loop: asyncio.AbstractEventLoop
) -> None:
    """A new process has a marker that has seen nothing and a part that has read
    the record: freshness and the judgment come from the record."""
    world.write(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_UNJUDGED))
    world.write(_dictation_line(FRESH - timedelta(minutes=1), "second"))
    world.write(_verdict_line(FRESH - timedelta(minutes=1), VERDICT_COPIED))

    restarted = _World(world.path.parent, loop)
    restarted.path = world.path
    restarted.marker = Marker(world.path, clock=lambda: restarted.now)
    restarted.part = restarted.part_with(restarted.marker)
    restarted.part.refresh()
    restarted.answered.clear()
    assert restarted.row(FRESH).fresh is True

    assert restarted.press("copy", _stamp(FRESH)) == history_window.COPIED_AS_COPIED
    assert restarted.press("thumbs_down", _stamp(FRESH - timedelta(minutes=1))) == MARKED
    verdicts = [(line["dictation"], line["verdict"]) for line in _late_lines(restarted)]
    assert verdicts == [
        (_stamp(FRESH), VERDICT_COPIED),
        (_stamp(FRESH - timedelta(minutes=1)), VERDICT_WRONG),
    ]


def test_a_part_with_no_marker_judges_nothing_and_says_so(
    world: _World,
) -> None:
    world.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_UNJUDGED))
    plain = world.part_with(None)
    plain.refresh()
    before = world.fingerprint()
    assert plain.snapshot().judging is False

    plain.thumbs_down(_stamp(FRESH))
    assert plain.snapshot().notice == history_window.CANNOT_JUDGE
    world.answered.clear()
    plain.copy(_stamp(FRESH))
    assert world.answered.wait(5)
    assert world.fingerprint() == before


# ---------------------------------------------------------------------------
# What a row offers
# ---------------------------------------------------------------------------


def _row(judgment: "str | None", fresh: bool = True) -> HistoryRow:
    return HistoryRow(
        stamp="s", when=NOW, text="t", language="sv", mode="cleaned", judgment=judgment,
        fresh=fresh, late=False, audio_path="/nowhere.wav", recording=False, heard=None,
    )


@pytest.mark.parametrize(
    ("judgment", "edit", "wrong"),
    [
        (VERDICT_UNJUDGED, True, True),
        (VERDICT_COPIED, True, True),
        (VERDICT_EDITED, True, True),
        (VERDICT_NEVER_SHOWN, False, True),
        (VERDICT_WRONG, False, False),
        (None, False, False),
    ],
)
def test_a_fresh_row_offers_what_the_late_rule_allows_it(
    judgment: "str | None", edit: bool, wrong: bool
) -> None:
    row = _row(judgment)
    assert (row.can_be_edited, row.can_be_thumbed_down) == (edit, wrong)


def test_a_row_past_the_hour_offers_neither() -> None:
    row = _row(VERDICT_UNJUDGED, fresh=False)
    assert (row.can_be_edited, row.can_be_thumbed_down) == (False, False)


def test_a_part_with_the_marker_says_it_judges(world: _World) -> None:
    assert world.part.snapshot().judging is True


# ---------------------------------------------------------------------------
# The drawing, against the stand-in toolkit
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
# A redraw asks which widget holds the keyboard (#510); in this scenario none does.
Window.get_focus = lambda self: None


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


def find(root, kind):
    return [w for w in walk(root) if isinstance(w, kind)]


ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)


def row(n, judgment, *, fresh=True, recording=False):
    return H.HistoryRow(
        stamp="stamp-%d" % n, when=NOW - timedelta(minutes=n), text="text %d" % n,
        language="sv", mode="cleaned", judgment=judgment, fresh=fresh, late=False,
        audio_path="/nowhere/%d.wav" % n, recording=recording, heard=None,
    )


class FakePart:
    def __init__(self):
        self.calls = []
        self.listeners = []
        self.rows = ()
        self.judging = True

    def watch(self, listener):
        self.listeners.append(listener)

    def snapshot(self):
        return HW.HistorySnapshot(
            view=H.HistoryView(rows=tuple(self.rows), total=len(self.rows)),
            filter=H.Filter(), notice=None, problem=None, judging=self.judging,
        )

    def showing(self, flag):
        pass

    def copy(self, stamp, text=None):
        self.calls.append(("copy", stamp, text))

    def thumbs_down(self, stamp):
        self.calls.append(("thumbs_down", stamp))

    def play(self, stamp):
        self.calls.append(("play", stamp))


editor = FakeEditor()
part = FakePart()
part.rows = [
    row(1, "unjudged", recording=True),
    row(2, "never_shown"),
    row(3, "wrong"),
    row(4, "unjudged", fresh=False),
    row(5, None),
]
drawing = GtkProfileWindow(editor)
drawing.attach_history(part)
drawing.show_history(editor.content)
(window,) = [w for w in CREATED if isinstance(w, Window)]
(parts,) = [s for s in find(window, Stack) if [n for n, _ in getattr(s, "names", [])][:1] == ["profiles"]]
history_page = parts.children[1]
facts = {}


def history_rows():
    (rows,) = find(history_page, ListBox)
    return rows.children


def buttons(listrow):
    return [b.text for b in walk(listrow) if isinstance(b, Button)]


def fields(listrow):
    return [w for w in walk(listrow) if isinstance(w, TextView)]


def frames(listrow):
    return [w for w in walk(listrow) if isinstance(w, Frame)]


def deadlines(listrow):
    return [
        w.text for w in walk(listrow)
        if isinstance(w, Label) and not isinstance(w, Button) and w.text.startswith("Can be changed")
    ]


facts["frames"] = [
    [[isinstance(c, TextView) for c in f.children] for f in frames(r)] for r in history_rows()
]
facts["deadlines"] = [deadlines(r) for r in history_rows()]
facts["buttons"] = [buttons(r) for r in history_rows()]


def facts_line(listrow, when_words):
    """The horizontal box whose first child is the label holding the row's time words."""
    return [
        b for b in walk(listrow)
        if isinstance(b, Box) and b.children and isinstance(b.children[0], Label)
        and not isinstance(b.children[0], Button) and b.children[0].text == when_words
    ]


def last_child_text(box):
    last = box.children[-1]
    return last.text if isinstance(last, Label) else None


facts["facts_lines"] = [
    [[last_child_text(b) for b in facts_line(r, row_.when_words)], [len(b.children) for b in facts_line(r, row_.when_words)]]
    for r, row_ in zip(history_rows(), part.rows)
]
facts["deadline_holders"] = [
    [
        len([c for c in b.children if isinstance(c, Label) and c.text.startswith("Can be changed")])
        for b in walk(r) if isinstance(b, Box)
    ]
    for r in history_rows()
]
facts["fields"] = [len(fields(r)) for r in history_rows()]

# ---- a press on Wrong names the dictation
wrong_button = [b for b in walk(history_rows()[0]) if isinstance(b, Button) and b.text == "Wrong"][0]
wrong_button.emit("clicked")
facts["wrong_pressed"] = list(part.calls)
part.calls.clear()

# ---- Copy with the field untouched sends the row's own text; edited, the edit
(field,) = fields(history_rows()[0])
copy_button = [b for b in walk(history_rows()[0]) if isinstance(b, Button) and b.text == "Copy"][0]
copy_button.emit("clicked")
facts["copy_untouched"] = list(part.calls)
part.calls.clear()
field.buffer.set_text("text 1, corrected")
copy_button.emit("clicked")
facts["copy_edited"] = list(part.calls)
part.calls.clear()

# ---- a row with no field copies with no text (the part copies the row's own)
copy_old = [b for b in walk(history_rows()[3]) if isinstance(b, Button) and b.text == "Copy"][0]
copy_old.emit("clicked")
facts["copy_old"] = list(part.calls)
part.calls.clear()

# ---- an edit not yet copied survives a redraw (a notice, a dictation logged)
drawing._history_redraw()
(field_after,) = fields(history_rows()[0])
facts["draft_after_redraw"] = field_after.buffer.text
# ...and once the row's own text is that edit, the draft is let go
part.rows[0] = dataclasses.replace(part.rows[0], text="text 1, corrected")
drawing._history_redraw()
(field_done,) = fields(history_rows()[0])
facts["after_it_is_the_rows_text"] = field_done.buffer.text
part.rows[0] = dataclasses.replace(part.rows[0], text="text 1")
drawing._history_redraw()
(field_back,) = fields(history_rows()[0])
facts["after_it_is_gone"] = field_back.buffer.text

# ---- the editable row's facts line, deadline included, and the list's choice (#575)
# Every word is 10 px a character wide and the font's average character 8 px,
# so the room asked for is 320 px.  Row 1 alone: Copy | Wrong | Play is
# 40 + 4 + 50 + 4 + 40 = 138 px; its facts line in one line is
# 2026-12-02 14:59 (160) + 8 + sv (20) + 8 + cleaned (70) + 8 +
# Can be changed until 15:59 (260) = 534 px.  The threshold is
# 138 + 12 + 534 = 684 px.
part.rows = [row(1, "unjudged", recording=True)]
drawing._history_redraw()
(editable_facts,) = [
    w for w in walk(history_rows()[0])
    if isinstance(w, FlowBox) and w.children and getattr(w.children[0], "text", "").startswith("2026-")
]
facts["deadline_fact"] = {
    "text": editable_facts.children[-1].text,
    "wraps": bool(editable_facts.children[-1].props.get("set_wrap")),
    "valign": editable_facts.children[-1].props.get("set_valign"),
    "halign": editable_facts.children[-1].props.get("set_halign"),
}
Label.measure = lambda self, orientation, for_size: (0, 10 * len(self.text), -1, -1)
ROW_WIDTH = [0]
Box.get_width = lambda self: ROW_WIDTH[0]
ListBox.do_size_allocate = lambda self, width, height, baseline: None


class Metrics:
    def get_approximate_char_width(self):
        return 8 * 1024


class PangoContext:
    def get_metrics(self, font, language):
        return Metrics()


ListBox.get_pango_context = lambda self: PangoContext()
(the_list,) = find(history_page, ListBox)


def stands_at(width):
    ROW_WIDTH[0] = width
    the_list.do_size_allocate(width, 400, -1)
    run_idle()
    (copy,) = [b for b in walk(history_rows()[0]) if isinstance(b, Button) and b.text == "Copy"]
    (line,) = [w for w in walk(history_rows()[0]) if copy in w.children]
    return line.props.get("set_orientation", "vertical")


facts["editable_row_stands"] = [[w, stands_at(w)] for w in (684, 683)]

# ---- a part that cannot judge draws copy and play only
part.rows = [
    row(1, "unjudged", recording=True),
    row(2, "never_shown"),
    row(3, "wrong"),
    row(4, "unjudged", fresh=False),
    row(5, None),
]
part.judging = False
drawing._history_redraw()
facts["buttons_without_judging"] = [buttons(r) for r in history_rows()]
facts["fields_without_judging"] = [len(fields(r)) for r in history_rows()]
facts["frames_without_judging"] = [len(frames(r)) for r in history_rows()]
facts["deadlines_without_judging"] = [deadlines(r) for r in history_rows()]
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


def test_each_row_offers_the_buttons_its_judgment_and_age_allow(drawn: dict) -> None:
    # fresh unjudged with a recording, fresh never shown, thumbed down, past the
    # hour, and one no judgment line points at yet
    assert drawn["buttons"] == [
        ["Copy", "Wrong", "Play"],
        ["Copy", "Wrong"],
        ["Copy"],
        ["Copy"],
        ["Copy"],
    ]
    assert drawn["buttons"][0] == ["Copy", "Wrong", "Play"]
    assert drawn["buttons"][1][:2] == ["Copy", "Wrong"]
    assert drawn["buttons"][2:] == [["Copy"], ["Copy"], ["Copy"]]


def test_only_a_row_that_can_be_edited_has_a_field_for_its_text(drawn: dict) -> None:
    assert drawn["fields"] == [1, 0, 0, 0, 0]


def test_only_an_editable_row_carries_the_frame_and_the_deadline_words(drawn: dict) -> None:
    """The frame holds the field and the words give the deadline on the editable
    row only (row 1, dictated 14:59 on a +02:00 clock: 15:59); the never-shown,
    thumbed-down, old and unjudged rows carry neither.  Breaks it catches: the
    frame or the words put on every row, or on none, or a frame that does not
    hold the field."""
    assert drawn["frames"] == [[[True]], [], [], [], []]
    assert drawn["deadlines"] == [["Can be changed until 15:59"], [], [], [], []]


def test_wrong_names_the_dictation_pressed(drawn: dict) -> None:
    assert drawn["wrong_pressed"] == [["thumbs_down", "stamp-1"]]


def test_copy_sends_what_the_field_holds_the_row_own_text_or_the_edit(drawn: dict) -> None:
    assert drawn["copy_untouched"] == [["copy", "stamp-1", "text 1"]]
    assert drawn["copy_edited"] == [["copy", "stamp-1", "text 1, corrected"]]
    assert drawn["copy_old"] == [["copy", "stamp-4", None]]


def test_an_edit_not_yet_copied_survives_a_redraw_and_is_let_go_when_it_is_the_rows_text(
    drawn: dict,
) -> None:
    assert drawn["draft_after_redraw"] == "text 1, corrected"
    assert drawn["after_it_is_the_rows_text"] == "text 1, corrected"
    assert drawn["after_it_is_gone"] == "text 1"


def test_a_part_that_cannot_judge_is_drawn_with_copy_and_play_only(drawn: dict) -> None:
    assert drawn["fields_without_judging"] == [0, 0, 0, 0, 0]
    assert all("Wrong" not in buttons for buttons in drawn["buttons_without_judging"])


def test_the_deadline_words_end_the_facts_line_and_no_other_box_holds_them(drawn: dict) -> None:
    """The editable row's facts line (the box that starts with the time words) ends with
    `Can be changed until 15:59`, and that is the only box in the row holding it (#567).
    Breaks it catches: the label appended under the actions, above the text, in the
    words box after the facts line, or inserted before the tags."""
    last, sizes = drawn["facts_lines"][0]
    assert last == ["Can be changed until 15:59"]
    assert sizes == [4]
    assert sum(drawn["deadline_holders"][0]) == 1
    # the other rows' facts lines end with their mode tag (`cleaned`), no deadline
    for ended, _ in drawn["facts_lines"][1:]:
        assert ended == ["cleaned"]


def test_the_deadline_is_one_unbreakable_fact_centred_at_the_start_of_its_place(
    drawn: dict,
) -> None:
    """Breaks it catches (#575): the deadline drawn as a wrapping label again,
    which broke `Can be changed until 11:55` over four lines at 564 px; or
    left to fill its place, top to bottom or side to side, instead of standing
    as one piece on the facts line."""
    assert drawn["deadline_fact"] == {
        "text": "Can be changed until 15:59", "wraps": False, "valign": "center", "halign": "start",
    }


def test_an_editable_rows_facts_line_with_its_deadline_decides_the_line(drawn: dict) -> None:
    """Break it catches (#575): the deadline left out of the facts line the list
    measures (appended beside it, or the row tracked with another box), which
    leaves 258 px of facts under the 320 px room and puts the buttons in a line
    at 683 px while `Can be changed until 15:59` wraps beside them.  684 px is
    the threshold the stand-in's widths give for the editable row alone."""
    assert drawn["editable_row_stands"] == [[684, "horizontal"], [683, "vertical"]]


def test_a_fresh_editable_row_in_a_window_with_no_marker_stays_plain(drawn: dict) -> None:
    """Row 1 is fresh, judged-able and has an audio file, yet in a window whose part
    cannot judge (no marker) it has no frame and no deadline words (#568).  Break it
    catches: dropping `judging and` from the editable condition in `_history_row`."""
    assert drawn["frames_without_judging"] == [0, 0, 0, 0, 0]
    assert drawn["deadlines_without_judging"] == [[], [], [], [], []]


# ---------------------------------------------------------------------------
# A loop that would not run the press (#578)
# ---------------------------------------------------------------------------


def test_wrong_pressed_after_the_loop_stopped_says_so(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Break it catches: only *Copy* asking whether the loop runs, so *Wrong* on
    a stopped loop is dropped without a word."""
    stopped = asyncio.new_event_loop()
    try:
        made = _World(tmp_path, stopped)
        made.listing(_dictation_line(FRESH, "words"), _verdict_line(FRESH, VERDICT_COPIED))
        before = made.fingerprint()

        with caplog.at_level(logging.ERROR, logger="tersio.history_window"):
            made.part.thumbs_down(_stamp(FRESH))

        assert made.part.snapshot().notice == history_window.NOT_RUNNING
        (error,) = [r for r in caplog.records if r.levelno == logging.ERROR]
        assert "has stopped" in error.getMessage()
        assert made.fingerprint() == before
    finally:
        stopped.close()
