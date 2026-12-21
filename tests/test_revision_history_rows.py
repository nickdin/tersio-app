"""Revisions as rows of the History (GitHub issue #638, spec #624 § History).

A revision whose revised text reached the user is a row marked *Revision*; a
refusal, a failure and one that was never shown are not.  The picked-up text is
never in a row.  Every test writes its record into its own ``tmp_path``.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tersio import audiostore, emplog, mirror, revision
from tersio.history import Filter, Period, build
from tersio.history_window import HistoryPart
from tersio.verdict import Marker
from tests.test_history_window import _FAKES
from tests.test_profile_window_drawing_stubbed import (
    MEMORY_CEILING_BYTES,
    ROOT,
    TIMEOUT_SECONDS,
)

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 10, 15, 0, tzinfo=ZONE)


def _stamp(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).isoformat(timespec="milliseconds")


def _revision(minutes_ago: float, **over: object) -> dict:
    line = {
        "timestamp": _stamp(minutes_ago), "kind": "revision", "source": "marked",
        "points_at": None, "text": "PICKED UP TEXT",
        "instruction_heard": "make it shorter", "instruction_sent": "make it shorter",
        "instruction_by": "spoken", "outcome": "revised",
        "revised_text": f"revised {minutes_ago}", "cleanup_model": "m",
    }
    line.update(over)
    return line


def _verdict(line: dict, word: str, **over: object) -> dict:
    verdict = {
        "timestamp": _stamp(0), "kind": "verdict", "dictation": line["timestamp"],
        "verdict": word, "reason": None, "edited_text": None, "took_part": False,
    }
    verdict.update(over)
    return verdict


def _record(directory: Path, *lines: dict) -> mirror.Record:
    path = directory / "empirics.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return mirror.read_record(path)


def test_a_revision_that_reached_the_user_is_a_row_marked_revision(tmp_path: Path) -> None:
    """Breaks if the row is missing, is not marked, shows the picked-up text, or
    lacks the instruction under the revised text."""
    line = _revision(5)
    (row,) = build(_record(tmp_path, line, _verdict(line, "copied")), NOW).rows

    assert (row.stamp, row.text, row.mode, row.language) == (
        line["timestamp"], "revised 5", "Revision", "",
    )
    assert row.under_words == "Instruction: make it shorter"
    assert row.judgment == "copied" and row.fresh
    assert "PICKED UP" not in repr(row)


def test_refusals_failures_and_never_shown_revisions_have_no_row(tmp_path: Path) -> None:
    """Breaks if a refusal, a failure or a dismissed revision gets a row."""
    dismissed = _revision(1)
    stopped = [
        _revision(2 + i, outcome=outcome, revised_text=None)
        for i, outcome in enumerate(
            sorted(set(revision.OUTCOMES) - {revision.REVISED})
        )
    ]
    shown = _revision(40)
    view = build(
        _record(tmp_path, dismissed, _verdict(dismissed, "never_shown"), *stopped, shown),
        NOW,
    )

    assert [row.stamp for row in view.rows] == [shown["timestamp"]]
    assert view.total == 1


def test_a_pasted_revision_is_a_row_and_a_dismissed_one_is_not(tmp_path: Path) -> None:
    """Breaks if a revision pasted over the marking, judged never shown like a
    pasted dictation, gets no row, or if one without ``pasted: true`` on its
    judgment line does."""
    pasted, dismissed, worded = _revision(5), _revision(6), _revision(7)
    view = build(
        _record(
            tmp_path,
            pasted, _verdict(pasted, "never_shown", pasted=True),
            dismissed, _verdict(dismissed, "never_shown"),
            worded, _verdict(worded, "never_shown", pasted="true"),
        ),
        NOW,
    )

    (row,) = view.rows
    assert (row.stamp, row.judgment) == (pasted["timestamp"], "never_shown")
    assert row.can_be_thumbed_down and not row.can_be_edited


def test_a_revision_filed_as_on_the_clipboard_is_a_row(tmp_path: Path) -> None:
    """Breaks if a revised text that went to the clipboard because its box could
    not be drawn gets no row (#664), or if one without ``clipboard: true`` on
    its judgment line does."""
    copied, dismissed, worded = _revision(5), _revision(6), _revision(7)
    view = build(
        _record(
            tmp_path,
            copied, _verdict(copied, "never_shown", clipboard=True),
            dismissed, _verdict(dismissed, "never_shown"),
            worded, _verdict(worded, "never_shown", clipboard="true"),
        ),
        NOW,
    )

    assert [row.stamp for row in view.rows] == [copied["timestamp"]]


def test_the_users_edit_is_the_rows_text(tmp_path: Path) -> None:
    """Breaks if an edited revision's row shows what the engine sent."""
    line = _revision(5)
    record = _record(tmp_path, line, _verdict(line, "edited", edited_text="my own"))

    assert [row.text for row in build(record, NOW).rows] == ["my own"]


def test_rows_of_both_kinds_are_listed_newest_first(tmp_path: Path) -> None:
    """Breaks if revisions are listed apart from the dictations, or a search for
    the instruction's words loses the row that shows them."""
    dictation = {
        "timestamp": _stamp(10), "mode": "raw", "outcome": "boxed_raw",
        "raw_text": "a dictation", "language": "en",
    }
    record = _record(tmp_path, _revision(20), dictation, _revision(5))

    assert [row.text for row in build(record, NOW).rows] == [
        "revised 5", "a dictation", "revised 20",
    ]
    found = build(record, NOW, Filter(words="SHORTER")).rows
    assert [row.text for row in found] == ["revised 5", "revised 20"]
    assert build(record, NOW, Filter(words="picked up")).rows == ()


def test_only_a_spoken_instruction_with_a_kept_recording_can_be_played(
    tmp_path: Path,
) -> None:
    """Breaks if a typed instruction's row offers Play, or a spoken one's does
    not find the recording under the line's stamp."""
    audio = tmp_path / audiostore.AUDIO_DIRNAME
    audio.mkdir()
    spoken = _revision(5)
    typed = _revision(6, instruction_by="typed", instruction_heard=None)
    for line in (spoken, typed):
        name = audiostore.file_name_for_moment(datetime.fromisoformat(line["timestamp"]))
        (audio / name).write_bytes(b"x")

    rows = build(_record(tmp_path, spoken, typed), NOW).rows

    assert [row.recording for row in rows] == [True, False]


def _narrowed(*lines: dict, narrow) -> "list[str]":  # noqa: ANN001
    """The stamps the History's own list holds after *narrow* has been done to
    it: the window narrows what it has read, not through :func:`build`."""
    path = emplog.log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    found: "list[str]" = []

    async def go() -> None:
        async def copy(_text: str) -> None:
            return None

        part = HistoryPart(loop=asyncio.get_running_loop(), copy=copy, marker=Marker())
        part.refresh()
        narrow(part)
        found.extend(row.stamp for row in part.snapshot().view.rows)

    asyncio.run(go())
    return found


def test_the_windows_search_finds_a_revision_by_its_instructions_words() -> None:
    """Breaks if the History window searches a revision's row under what was
    heard instead of under the instruction it shows (#674)."""
    shorter = _revision(5)
    formal = _revision(6, instruction_sent="more formal", instruction_heard="more formal")

    found = _narrowed(shorter, formal, narrow=lambda part: part.set_words("formal"))

    assert found == [formal["timestamp"]]


def test_a_period_leaves_a_revision_outside_it_out(tmp_path: Path) -> None:
    """Breaks if a revision is listed whatever dates were chosen (#674), by the
    window's own narrowing or by :func:`build`'s."""
    inside = _revision(5)
    before = _revision(3 * 24 * 60)

    def narrow(part: HistoryPart) -> None:
        part.set_period(Period.DATES)
        part.set_dates("2026-12-10", "2026-12-10")

    assert _narrowed(inside, before, narrow=narrow) == [inside["timestamp"]]
    chosen = Filter(period=Period.DATES, first=NOW.date(), last=NOW.date())
    built = build(_record(tmp_path, inside, before), NOW, chosen)
    assert [row.stamp for row in built.rows] == [inside["timestamp"]]


def test_a_late_judgment_on_a_revision_row_lands_on_the_revisions_line(
    tmp_path: Path,
) -> None:
    """Breaks if the press writes no judgment for a revision, points it anywhere
    but at the revision's own line, or lands it on the dictation beside it."""
    now = datetime.now().astimezone()
    stamp = (now - timedelta(minutes=5)).isoformat(timespec="milliseconds")
    dictation = {
        "timestamp": (now - timedelta(minutes=6)).isoformat(timespec="milliseconds"),
        "mode": "raw", "outcome": "boxed_raw", "raw_text": "a dictation",
    }
    line = _revision(0, timestamp=stamp)
    path = emplog.log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(
            json.dumps(entry) + "\n"
            for entry in (dictation, line, _verdict(line, "unjudged"))
        ),
        encoding="utf-8",
    )

    async def copy(_text: str) -> None:
        return None

    async def press() -> None:
        part = HistoryPart(
            loop=asyncio.get_running_loop(), copy=copy, marker=Marker()
        )
        part.refresh()
        part.copy(stamp)
        for _ in range(500):
            if part.snapshot().notice is not None:
                return
            await asyncio.sleep(0.01)

    asyncio.run(press())

    last = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert (last["dictation"], last["verdict"], last["late"]) == (stamp, "copied", True)
    record = mirror.read_record(path)
    assert [(r.verdict, r.late) for r in record.revisions] == [("copied", True)]
    assert [d.verdict for d in record.dictations] == [None]


# ---------------------------------------------------------------------------
# The drawing, against the stand-in toolkit
# ---------------------------------------------------------------------------

_SCENARIO = r'''
import json
from datetime import datetime, timedelta, timezone


from tersio import history as H
from tersio import history_window as HW
from tersio import mirror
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
Window.get_focus = lambda self: None


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


def find(root, kind):
    return [w for w in walk(root) if isinstance(w, kind)]


ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 10, 15, 0, tzinfo=ZONE)

def revision(n, by, audio_path):
    return mirror.Revision(
        stamp="stamp-%d" % n, when=NOW - timedelta(hours=2 + n), outcome="revised",
        instruction_by=by, text="PICKED UP TEXT", instruction="make it shorter",
        revised_text="the revised text", model="m", source="marked", points_at=None,
        audio_path=audio_path, verdict="copied",
    )


record = mirror.Record(revisions=[
    revision(1, "spoken", "/nowhere/1.wav"), revision(2, "typed", ""),
])


class FakePart:
    def watch(self, listener):
        pass

    def snapshot(self):
        view = H.build(record, NOW)
        return HW.HistorySnapshot(
            view=view, filter=H.Filter(), notice=None, problem=None, judging=True,
        )

    def showing(self, flag):
        pass


editor = FakeEditor()
drawing = GtkProfileWindow(editor)
drawing.attach_history(FakePart())
drawing.show_history(editor.content)
(window,) = [w for w in CREATED if isinstance(w, Window)]
(parts,) = [s for s in find(window, Stack) if [n for n, _ in getattr(s, "names", [])][:1] == ["profiles"]]
(rows,) = find(parts.children[1], ListBox)
print(json.dumps([
    [w.text for w in walk(listrow) if isinstance(w, Label) and not isinstance(w, Button)]
    for listrow in rows.children
]))
'''


@pytest.fixture(scope="module")
def drawn() -> list:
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


def test_the_real_row_shows_the_text_the_instruction_and_the_mark(drawn: list) -> None:
    """Breaks if the drawing leaves out the instruction line or the *Revision*
    mark, draws an empty language tag, or shows the picked-up text."""
    spoken, typed = drawn
    assert spoken[:4] == [
        "the revised text", "Instruction: make it shorter", "2026-12-10 12:00", "Revision",
    ]
    assert "PICKED UP TEXT" not in spoken + typed


def test_a_typed_revisions_row_does_not_say_a_recording_is_gone(drawn: list) -> None:
    """Breaks if a row whose instruction was typed claims a recording it never
    had is gone, or a spoken one whose recording is gone says nothing."""
    spoken, typed = drawn
    assert "The recording is gone" in spoken
    assert "The recording is gone" not in typed
