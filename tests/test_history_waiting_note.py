"""Ticket #506: the newest pasted dictation can be thumbed down from the History at once.

With ``paste_into_focused_window`` on, a pasted dictation's *never shown* note
waits in the shared :class:`~tersio.verdict.Marker` until the next dictation is
logged (or Tersio quits).  *Wrong* on that dictation's history row files the
waiting note itself (an ordinary line) and then a late ``wrong``
(:meth:`~tersio.verdict.Marker.judge_late`'s line), in one claim under the
marker's lock.  The box road, the key's own road and the late rule are not
changed by it (Nicklas, 2026-12-03).

Nothing here touches the desktop: the clipboard is a stand-in, the record is each
test's own ``tmp_path`` file, the clocks are injected, and the drawing runs
against the hand-written toolkit of ``tests/test_profile_window_drawing_stubbed.py``
in a child process.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from tersio import history_window, mirror
from tersio.emplog import VERDICT_COPIED, VERDICT_NEVER_SHOWN, VERDICT_WRONG
from tersio.verdict import ALREADY, MARKED, NOT_WRITTEN, TOO_OLD
from tests.test_history_judging import (  # noqa: F401 — the fixtures are used by name
    FRESH,
    NOW,
    OLD,
    _dictation_line,
    _stamp,
    _World,
    loop,
    world,
)
from tests.test_history_window import _FAKES
from tests.test_profile_window_drawing_stubbed import (
    MEMORY_CEILING_BYTES,
    ROOT,
    TIMEOUT_SECONDS,
)

#: The dictation that arrives after the pasted one.
NEXT = NOW - timedelta(minutes=1)


def _pasted(world: _World, when=FRESH) -> str:
    """A dictation that was pasted: logged, and its never-shown note waiting."""
    world.listing(_dictation_line(when, "words"))
    stamp = _stamp(when)
    world.marker.remember(stamp)
    world.marker.never_shown(stamp)
    return stamp


def _kinds(world: _World) -> "list[tuple[str, str, bool]]":
    return [
        (line["dictation"], line["verdict"], line.get("late") is True)
        for line in world.lines()
        if line.get("kind") == "verdict"
    ]


# ---------------------------------------------------------------------------
# The press
# ---------------------------------------------------------------------------


def test_wrong_on_the_waiting_row_files_never_shown_then_a_late_wrong(world: _World) -> None:
    """Break: ``thumbs_down`` answering ``NOT_JUDGED_YET`` for the row, as before #506."""
    stamp = _pasted(world)

    said = world.press("thumbs_down", stamp)

    assert said == MARKED
    assert _kinds(world) == [(stamp, VERDICT_NEVER_SHOWN, False), (stamp, VERDICT_WRONG, True)]
    standing = mirror.read_record(world.path).dictations[0]
    assert (standing.verdict, standing.late) == (VERDICT_WRONG, True)
    row = world.row(FRESH)
    assert (row.judgment, row.late) == (VERDICT_WRONG, True)


def test_the_next_dictation_and_the_shutdown_write_nothing_more_for_it(world: _World) -> None:
    """Break: the waiting slot left set after the history filed it, with a newer
    dictation claimed in between (``Marker.claim`` remembers only the newest)."""
    stamp = _pasted(world)
    world.press("thumbs_down", stamp)
    newer = _stamp(NEXT)
    assert world.marker.judge(newer, VERDICT_COPIED), "a box claims the newer dictation"

    world.marker.remember(newer)
    world.marker.settle_at_shutdown()

    assert [kind for kind in _kinds(world) if kind[0] == stamp] == [
        (stamp, VERDICT_NEVER_SHOWN, False),
        (stamp, VERDICT_WRONG, True),
    ]


def test_wrong_in_the_history_then_the_key_writes_once_and_the_key_is_refused(
    world: _World,
) -> None:
    """Break: the history building (or bypassing to) a marker of its own, so the key
    would write a second judgment the shared marker never heard of."""
    stamp = _pasted(world)
    world.press("thumbs_down", stamp)
    before = world.fingerprint()

    refused = world.marker.mark()

    assert (refused.written, refused.message) == (False, ALREADY)
    assert world.fingerprint() == before


def test_the_key_then_wrong_in_the_history_writes_once_and_the_history_is_refused(
    world: _World,
) -> None:
    """Break: the history filing ``never_shown`` over the key's in-the-moment ``wrong``."""
    stamp = _pasted(world)
    assert world.marker.mark().written
    before = world.fingerprint()

    said = world.press("thumbs_down", stamp)
    world.marker.settle_at_shutdown()

    assert said == ALREADY
    assert world.fingerprint() == before
    assert _kinds(world) == [(stamp, VERDICT_WRONG, False)]


def test_the_note_already_filed_by_the_time_of_the_press_takes_the_late_road(
    world: _World,
) -> None:
    """The next dictation arrived while the window was open: the press is the
    existing ``judge_late`` from *never shown*, and files no second note.
    Break: the history filing the note again because the row it drew said so."""
    stamp = _pasted(world)
    assert world.row(FRESH).judgment == VERDICT_NEVER_SHOWN, "drawn as waiting"
    world.marker.remember(_stamp(NEXT))  # files the note

    said = world.press("thumbs_down", stamp)

    assert said == MARKED
    assert _kinds(world) == [(stamp, VERDICT_NEVER_SHOWN, False), (stamp, VERDICT_WRONG, True)]


def test_a_waiting_row_over_an_hour_old_is_refused_and_the_note_still_waits(
    world: _World,
) -> None:
    """The rule decides at the press.  Break: filing the note, or the wrong, for a
    dictation the late rule no longer lets anyone judge."""
    stamp = _pasted(world)
    world.now = FRESH + timedelta(minutes=61)
    before = world.fingerprint()

    said = world.press("thumbs_down", stamp)

    assert said == TOO_OLD
    assert world.fingerprint() == before
    assert world.marker.waiting_never_shown() == stamp


# ---------------------------------------------------------------------------
# Failure is said, and the dictation stays judgeable
# ---------------------------------------------------------------------------


def test_a_note_that_could_not_be_written_is_said_and_the_row_is_judgeable_again(
    world: _World,
) -> None:
    """Break: the claim kept after a failed write, so the second press says
    *already judged* and the note is lost."""
    stamp = _pasted(world)
    original = world.marker._put
    world.marker._put = lambda *a, **k: False  # type: ignore[method-assign]

    assert world.press("thumbs_down", stamp) == NOT_WRITTEN
    assert world.lines() == [json.loads(_dictation_line(FRESH, "words"))]
    assert world.marker.waiting_never_shown() == stamp

    world.marker._put = original  # type: ignore[method-assign]
    assert world.press("thumbs_down", stamp) == MARKED
    assert _kinds(world) == [(stamp, VERDICT_NEVER_SHOWN, False), (stamp, VERDICT_WRONG, True)]


def test_a_wrong_that_could_not_be_written_is_said_and_pressing_again_finishes_it(
    world: _World,
) -> None:
    """The note is on disk and stays filed once.  Break: the failure swallowed, or
    the note filed a second time when the press is repeated."""
    stamp = _pasted(world)
    original = world.marker._put
    calls: "list[str]" = []

    def put(dictation, verdict, *rest):  # noqa: ANN001, ANN002, ANN202
        calls.append(verdict)
        return original(dictation, verdict, *rest) if verdict == VERDICT_NEVER_SHOWN else False

    world.marker._put = put  # type: ignore[method-assign]

    assert world.press("thumbs_down", stamp) == NOT_WRITTEN
    assert _kinds(world) == [(stamp, VERDICT_NEVER_SHOWN, False)]

    world.marker._put = original  # type: ignore[method-assign]
    assert world.press("thumbs_down", stamp) == MARKED
    assert _kinds(world) == [(stamp, VERDICT_NEVER_SHOWN, False), (stamp, VERDICT_WRONG, True)]


# ---------------------------------------------------------------------------
# Racing the next dictation
# ---------------------------------------------------------------------------


def test_the_press_arriving_while_the_flush_is_writing_waits_and_files_one_note(
    world: _World,
) -> None:
    """A real overlap: the flush has taken the note and is inside its write when the
    press lands.  Break: the press, finding no judgment yet, answering *already
    judged* (a press dropped silently), or each of them filing the note."""
    stamp = _pasted(world)
    original = world.marker._put
    inside = threading.Event()
    release = threading.Event()

    def put(dictation, verdict, *rest):  # noqa: ANN001, ANN002, ANN202
        if verdict == VERDICT_NEVER_SHOWN:
            inside.set()
            assert release.wait(5)
        return original(dictation, verdict, *rest)

    world.marker._put = put  # type: ignore[method-assign]
    flusher = threading.Thread(target=world.marker.remember, args=(_stamp(NEXT),))
    flusher.start()
    assert inside.wait(5), "the flush never reached its write"

    world.answered.clear()
    world.part.thumbs_down(stamp)
    assert not world.answered.wait(0.4), "the press must still be waiting on the flush"

    release.set()
    flusher.join(5)
    assert world.answered.wait(5)

    assert world.part.snapshot().notice == MARKED
    assert _kinds(world) == [(stamp, VERDICT_NEVER_SHOWN, False), (stamp, VERDICT_WRONG, True)]


def test_the_press_arriving_between_the_flush_taking_the_note_and_claiming_it_waits(
    world: _World,
) -> None:
    """The narrowest overlap: the flush has emptied the slot but not yet claimed the
    dictation, so nothing at all says the dictation is judged.  Break: the press
    finding nothing and saying *not judged yet* (a press lost), or the key's
    claim being taken by the press instead of the flush's."""
    stamp = _pasted(world)
    original = world.marker.claim
    inside = threading.Event()
    release = threading.Event()

    def claim(dictation):  # noqa: ANN001, ANN202
        if dictation == stamp:
            inside.set()
            assert release.wait(5)
        return original(dictation)

    world.marker.claim = claim  # type: ignore[method-assign]
    flusher = threading.Thread(target=world.marker.remember, args=(_stamp(NEXT),))
    flusher.start()
    assert inside.wait(5), "the flush never reached its claim"

    world.answered.clear()
    world.part.thumbs_down(stamp)
    assert not world.answered.wait(0.4), "the press must still be waiting on the flush"
    release.set()
    flusher.join(5)
    assert world.answered.wait(5)

    assert world.part.snapshot().notice == MARKED
    assert _kinds(world) == [(stamp, VERDICT_NEVER_SHOWN, False), (stamp, VERDICT_WRONG, True)]


def test_judge_late_arriving_while_the_flush_is_writing_waits_for_the_note(
    world: _World,
) -> None:
    """The history's older road (a row drawn after a refresh, with the note already
    on its way to the record) racing the flush.  Break: ``judge_late`` finding no
    judgment while the note is being written and answering *already judged*."""
    stamp = _pasted(world)
    original = world.marker._put
    inside = threading.Event()
    release = threading.Event()

    def put(dictation, verdict, *rest):  # noqa: ANN001, ANN002, ANN202
        if verdict == VERDICT_NEVER_SHOWN:
            inside.set()
            assert release.wait(5)
        return original(dictation, verdict, *rest)

    world.marker._put = put  # type: ignore[method-assign]
    flusher = threading.Thread(target=world.marker.remember, args=(_stamp(NEXT),))
    flusher.start()
    assert inside.wait(5)
    results = []
    presser = threading.Thread(
        target=lambda: results.append(world.marker.judge_late(stamp, VERDICT_WRONG))
    )
    presser.start()
    presser.join(0.4)
    assert presser.is_alive(), "the press must still be waiting on the flush"
    release.set()
    flusher.join(5)
    presser.join(5)

    (result,) = results
    assert (result.written, result.message) == (True, MARKED)
    assert _kinds(world) == [(stamp, VERDICT_NEVER_SHOWN, False), (stamp, VERDICT_WRONG, True)]


def test_the_press_while_the_key_is_writing_files_no_note_over_it(world: _World) -> None:
    """The key has claimed the dictation and is inside its write, so no judgment is
    remembered yet and the note is still in the slot.  Break: the history taking
    the note and filing ``never_shown`` before (or over) the key's ``wrong``."""
    stamp = _pasted(world)
    original = world.marker._put
    inside = threading.Event()
    release = threading.Event()

    def put(dictation, verdict, *rest):  # noqa: ANN001, ANN002, ANN202
        inside.set()
        assert release.wait(5)
        return original(dictation, verdict, *rest)

    world.marker._put = put  # type: ignore[method-assign]
    key = threading.Thread(target=world.marker.mark)
    key.start()
    assert inside.wait(5), "the key never reached its write"

    said = world.press("thumbs_down", stamp)
    release.set()
    key.join(5)
    world.marker.settle_at_shutdown()

    assert said == ALREADY
    assert _kinds(world) == [(stamp, VERDICT_WRONG, False)]


def test_the_flush_arriving_while_the_press_is_writing_files_nothing_more(
    world: _World,
) -> None:
    """The other way round: the press has taken the note and is inside its write when
    ``remember(next)`` flushes.  Break: both taking the note (two ``never_shown`` lines)."""
    stamp = _pasted(world)
    original = world.marker._put
    inside = threading.Event()
    release = threading.Event()

    def put(dictation, verdict, *rest):  # noqa: ANN001, ANN002, ANN202
        if verdict == VERDICT_NEVER_SHOWN:
            inside.set()
            assert release.wait(5)
        return original(dictation, verdict, *rest)

    world.marker._put = put  # type: ignore[method-assign]
    world.answered.clear()
    world.part.thumbs_down(stamp)
    assert inside.wait(5), "the press never reached its write"

    world.marker.remember(_stamp(NEXT))  # the flush finds the note taken
    release.set()
    assert world.answered.wait(5)

    assert world.part.snapshot().notice == MARKED
    assert [kind for kind in _kinds(world) if kind[1] == VERDICT_NEVER_SHOWN] == [
        (stamp, VERDICT_NEVER_SHOWN, False)
    ]


# ---------------------------------------------------------------------------
# What the row offers
# ---------------------------------------------------------------------------


def test_the_waiting_row_offers_wrong_and_no_edit_and_copy_writes_nothing(
    world: _World,
) -> None:
    """Break: ``can_be_thumbed_down`` still false for the row (no judgment line yet),
    or Copy judging the row it copies."""
    stamp = _pasted(world)

    row = world.row(FRESH)
    assert (row.judgment, row.can_be_thumbed_down, row.can_be_edited) == (
        VERDICT_NEVER_SHOWN,
        True,
        False,
    )
    before = world.fingerprint()
    assert world.press("copy", stamp) == history_window.COPIED
    assert world.copied == ["words"]
    assert world.fingerprint() == before
    assert world.marker.waiting_never_shown() == stamp, "copying left the note waiting"


def test_a_row_with_no_line_and_no_waiting_note_offers_no_wrong(world: _World) -> None:
    """Guard: a dictation whose box may still be up has no waiting note and is not
    offered anything (the box road stays as it was)."""
    world.listing(_dictation_line(FRESH, "words"))
    world.marker.remember(_stamp(FRESH))

    row = world.row(FRESH)

    assert (row.judgment, row.can_be_thumbed_down) == (None, False)


def test_a_row_the_marker_has_nothing_to_say_about_is_not_the_markers_to_judge(
    world: _World,
) -> None:
    """A dictation from long ago with no line, or one of another run: no waiting
    note, so nothing is filed.  Break: filing a ``never_shown`` for any row asked."""
    world.listing(_dictation_line(OLD, "words"))
    before = world.fingerprint()

    assert world.press("thumbs_down", _stamp(OLD)) == history_window.NOT_JUDGED_YET
    assert world.fingerprint() == before


_SCENARIO = r'''
import json
from datetime import datetime, timedelta, timezone

from tersio import history_window as HW
from tersio.history_window import HistoryPart
from tersio.verdict import Marker
from tersio.desktop.profile_window_gtk import GtkProfileWindow  # noqa: E402


class SearchEntry(Entry):
    pass


Gtk.SearchEntry = SearchEntry
SelectionMode.NONE = "none"
Stack.get_visible_child_name = lambda self: self.props.get("set_visible_child_name")
Window.get_visible = lambda self: True
Window.get_focus = lambda self: None


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


def find(root, kind):
    return [w for w in walk(root) if isinstance(w, kind)]


ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)
WHEN = NOW - timedelta(minutes=5)
STAMP = WHEN.isoformat(timespec="milliseconds")
from pathlib import Path
record = Path(sys.argv[3])
with open(record, "w") as handle:
    handle.write(json.dumps({
        "timestamp": STAMP, "mode": "cleaned", "outcome": "pasted_cleaned",
        "raw_text": "raw", "cleaned_text": "pasted words", "profile": None,
        "cleanup_model": "m", "whisper_model": "w", "language": "sv", "audio_peak": 0.4,
    }) + "\n")

marker = Marker(record, clock=lambda: NOW)
marker.remember(STAMP)
marker.never_shown(STAMP)


async def copy(text):
    pass


part = HistoryPart(loop=None, copy=copy, record=lambda: record, clock=lambda: NOW, marker=marker)
part.refresh()

editor = FakeEditor()
drawing = GtkProfileWindow(editor)
drawing.attach_history(part)
drawing.show_history(editor.content)
(window,) = [w for w in CREATED if isinstance(w, Window)]
(parts,) = [s for s in find(window, Stack) if [n for n, _ in getattr(s, "names", [])][:1] == ["profiles"]]
history_page = parts.children[1]
(rows,) = find(history_page, ListBox)
(listrow,) = rows.children
print(json.dumps({
    "buttons": [b.text for b in walk(listrow) if isinstance(b, Button)],
    "fields": len([w for w in walk(listrow) if isinstance(w, TextView)]),
}))
'''


def test_the_drawing_gives_the_waiting_row_wrong_and_no_text_field(tmp_path: Path) -> None:
    """The real part's snapshot, drawn on the stand-in toolkit.  Break: the row drawn
    with Copy only (as a row with no judgment line is), or with an editable field."""
    done = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            _FAKES + _SCENARIO,
            str(ROOT),
            str(MEMORY_CEILING_BYTES),
            str(tmp_path / "empirics.jsonl"),
        ],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert done.returncode == 0, f"the stubbed drawing failed ({done.returncode}):\n{done.stderr[-3000:]}"
    drawn = json.loads(done.stdout.strip().splitlines()[-1])
    assert drawn["buttons"] == ["Copy", "Wrong"]
    assert drawn["fields"] == 0


# ---------------------------------------------------------------------------
# A note write that fails while the next dictation or the shutdown arrives (#541)
# ---------------------------------------------------------------------------


def _fail_first_note_write(world: _World, during) -> str:  # noqa: ANN001
    """Make the marker's first never-shown write run *during()* and then fail."""
    original = world.marker._put
    state = {"first": True}

    def put(dictation, verdict, *rest):  # noqa: ANN001, ANN002, ANN202
        if state["first"] and verdict == VERDICT_NEVER_SHOWN:
            state["first"] = False
            during()
            return False
        return original(dictation, verdict, *rest)

    world.marker._put = put  # type: ignore[method-assign]
    return "ok"


def test_a_failed_note_write_while_the_next_dictation_arrives_still_files_the_note(
    world: _World,
) -> None:
    """Break: the note put back only when the slot is empty (the code before #541), so
    the newer dictation's note in the slot makes the restore drop the older one and
    the dictation ends with no judgment line."""
    stamp = _pasted(world)
    newer = _stamp(NEXT)

    def next_dictation_arrives() -> None:
        world.marker.remember(newer)
        world.marker.never_shown(newer)

    _fail_first_note_write(world, next_dictation_arrives)

    assert world.press("thumbs_down", stamp) == NOT_WRITTEN

    assert (stamp, VERDICT_NEVER_SHOWN, False) in _kinds(world)
    assert world.marker.waiting_never_shown() == newer, "the newer note still waits its turn"
    world.marker.settle_at_shutdown()
    assert [k for k in _kinds(world) if k[0] == newer] == [(newer, VERDICT_NEVER_SHOWN, False)]


def test_a_failed_note_write_while_the_marker_shuts_down_still_files_the_note(
    world: _World,
) -> None:
    """Break: the note put back into a slot no flush will read again after
    ``settle_at_shutdown`` (the code before #541): the dictation ends unjudged."""
    stamp = _pasted(world)
    _fail_first_note_write(world, world.marker.settle_at_shutdown)

    assert world.press("thumbs_down", stamp) == NOT_WRITTEN

    assert _kinds(world) == [(stamp, VERDICT_NEVER_SHOWN, False)]


def test_a_note_that_cannot_be_filed_even_then_is_said_loudly(
    world: _World, caplog: pytest.LogCaptureFixture
) -> None:
    """Break: the second failure swallowed, so a dictation with no judgment leaves no
    trace anywhere."""
    stamp = _pasted(world)
    newer = _stamp(NEXT)

    def next_dictation_arrives() -> None:
        world.marker.remember(newer)
        world.marker.never_shown(newer)

    _fail_first_note_write(world, next_dictation_arrives)
    inner = world.marker._put
    state = {"calls": 0}

    def put(dictation, verdict, *rest):  # noqa: ANN001, ANN002, ANN202
        state["calls"] += 1
        return False if state["calls"] == 2 and dictation == stamp else inner(dictation, verdict, *rest)

    world.marker._put = put  # type: ignore[method-assign]

    with caplog.at_level("ERROR", logger="tersio.verdict"):
        assert world.press("thumbs_down", stamp) == NOT_WRITTEN

    assert any(stamp in record.getMessage() for record in caplog.records)
