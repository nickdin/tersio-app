"""Ticket #475: the history in the window — what a press does, the tray's entry,
the window opening at it, and the drawing as far as a stand-in toolkit can say
(spec #146, ADR-0014).

Nothing here touches the desktop: the clipboard and the player are stand-ins,
the record is each test's own ``tmp_path`` file, the clock is injected, and the
drawing runs against the hand-written toolkit of
``tests/test_profile_window_drawing_stubbed.py`` in a child process.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import json
import logging
import re
import subprocess
import sys
import threading
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tersio import audiostore, daemon, emplog, history, history_window, mirror, profile_window, tray
from tersio.emplog import VERDICT_COPIED
from tersio.history import Filter, Period
from tersio.history_window import HistoryPart
from desktops import NoProfileWindow
from test_tray import FakeIcon
from test_tray_in_the_daemon import _FakeStartable, _run_until_the_icon_is_up
from tests.test_profile_window_drawing_stubbed import (
    _CHILD,
    MEMORY_CEILING_BYTES,
    ROOT,
    TIMEOUT_SECONDS,
)

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)


# ---------------------------------------------------------------------------
# A part, a loop that carries its presses, a record of its own
# ---------------------------------------------------------------------------


@pytest.fixture
def loop():  # noqa: ANN201
    """A real event loop on a thread of its own: the daemon's, as far as the
    part can tell."""
    made = asyncio.new_event_loop()
    thread = threading.Thread(target=made.run_forever, name="test-loop", daemon=True)
    thread.start()
    yield made
    made.call_soon_threadsafe(made.stop)
    thread.join(5)
    made.close()


def _line(when: datetime, text: str, *, outcome: str = "boxed_cleaned") -> str:
    return json.dumps(
        {
            "timestamp": when.isoformat(timespec="milliseconds"),
            "mode": "cleaned",
            "outcome": outcome,
            "raw_text": f"raw {text}",
            "cleaned_text": text,
            "profile": None,
            "cleanup_model": "m",
            "whisper_model": "w",
            "language": "sv",
            "audio_peak": 0.4,
        }
    ) + "\n"


class _StandInPlayer:
    """Stands where :class:`tersio.playback.Playback` would be, for the part's own
    tests: it keeps what it was asked and lets a test say how a recording ended.
    The real player over a stand-in sound card is ``tests/test_history_playback.py``."""

    def __init__(self) -> None:
        self.played: "list[tuple[str, Path]]" = []
        self.stops = 0
        self.playing: "str | None" = None
        self._ended: "dict[str, object]" = {}
        self._listeners: "list[object]" = []

    def watch(self, listener: object) -> None:
        self._listeners.append(listener)

    def play(self, stamp: str, path: Path, ended: object) -> None:
        self.played.append((stamp, path))
        self._ended[stamp] = ended
        self.playing = stamp

    def stop(self, *, wait: bool = True) -> None:
        self.stops += 1
        self.playing = None

    def end(self, key: str, words: "str | None" = None) -> None:
        """Say that *key*'s recording ended, or could not be played (*words*)."""
        if self.playing == key:
            self.playing = None
        self._ended[key](key, words)  # type: ignore[operator]


class _World:
    """The part and everything it is handed, with what each one was asked."""

    def __init__(self, tmp_path: Path, loop: asyncio.AbstractEventLoop) -> None:
        self.path = tmp_path / "empirics.jsonl"
        self.audio = tmp_path / audiostore.AUDIO_DIRNAME
        self.audio.mkdir()
        self.copied: "list[str]" = []
        self.copy_fails: "Exception | None" = None
        self.player = _StandInPlayer()
        self.clock = NOW
        self.reads = 0
        self.answered = threading.Event()
        self.changes = 0

        async def copy(text: str) -> None:
            if self.copy_fails is not None:
                raise self.copy_fails
            self.copied.append(text)

        def record() -> Path:
            self.reads += 1
            return self.path

        self.part = HistoryPart(
            loop=loop, copy=copy, record=record, clock=lambda: self.clock, player=self.player
        )
        self.part.watch(self._noticed)

    def _noticed(self) -> None:
        self.changes += 1
        self.answered.set()

    def write(self, *lines: str) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.writelines(lines)

    def keep_recording(self, when: datetime) -> Path:
        path = audiostore.path_for(when.isoformat(timespec="milliseconds"), self.audio)
        path.write_bytes(b"RIFF")
        return path

    def wait_for_an_answer(self) -> None:
        assert self.answered.wait(5), "the part never said anything"
        self.answered.clear()

    def fingerprint(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()


@pytest.fixture
def world(tmp_path: Path, loop: asyncio.AbstractEventLoop) -> _World:
    return _World(tmp_path, loop)


EARLIER = NOW - timedelta(minutes=5)
LATER = NOW - timedelta(minutes=1)


def _stamp(when: datetime) -> str:
    return when.isoformat(timespec="milliseconds")


# ---------------------------------------------------------------------------
# Copying: the clipboard road, and no judgment
# ---------------------------------------------------------------------------


def test_copying_a_row_puts_its_text_on_the_clipboard_and_says_so(world: _World) -> None:
    world.write(_line(EARLIER, "the sentence"))
    world.part.refresh()
    world.answered.clear()

    world.part.copy(_stamp(EARLIER))
    world.wait_for_an_answer()

    assert world.copied == ["the sentence"]
    assert world.part.snapshot().notice == history_window.COPIED


def test_copying_a_row_writes_no_line_to_the_record(world: _World) -> None:
    """Copying judges nothing: a fresh row, an unjudged one, is copied and the
    record is the same bytes afterwards."""
    world.write(_line(EARLIER, "a fresh one"))
    world.part.refresh()
    before = world.fingerprint()
    world.answered.clear()

    world.part.copy(_stamp(EARLIER))
    world.wait_for_an_answer()

    assert world.copied == ["a fresh one"]
    assert world.fingerprint() == before
    assert mirror.read_record(world.path).dictations[0].verdict is None


def test_a_row_the_user_edited_is_copied_as_the_user_ended_it(world: _World) -> None:
    world.write(
        _line(EARLIER, "delivered words"),
        json.dumps(
            {
                "timestamp": _stamp(LATER),
                "kind": "verdict",
                "dictation": _stamp(EARLIER),
                "verdict": "edited",
                "edited_text": "my words",
            }
        )
        + "\n",
    )
    world.part.refresh()
    world.answered.clear()

    world.part.copy(_stamp(EARLIER))
    world.wait_for_an_answer()

    assert world.copied == ["my words"]


def test_a_copy_the_clipboard_refused_says_so_and_changes_nothing(
    world: _World, caplog: pytest.LogCaptureFixture
) -> None:
    world.write(_line(EARLIER, "the sentence"))
    world.part.refresh()
    before, rows_before = world.fingerprint(), world.part.snapshot().view.rows
    world.copy_fails = RuntimeError("wl-copy is not installed")
    world.answered.clear()

    with caplog.at_level(logging.ERROR):
        world.part.copy(_stamp(EARLIER))
        world.wait_for_an_answer()

    assert world.part.snapshot().notice == history_window.COPY_FAILED
    assert world.copied == []
    assert world.fingerprint() == before
    assert world.part.snapshot().view.rows == rows_before
    assert "wl-copy is not installed" in caplog.text


def test_a_press_on_a_row_the_list_no_longer_has_says_so(world: _World) -> None:
    world.part.refresh()
    world.answered.clear()

    world.part.copy("2026-12-02T12:00:00.000+02:00")

    assert world.part.snapshot().notice == history_window.ROW_GONE
    assert world.copied == []


def test_a_press_after_the_loop_has_closed_says_so_and_is_not_waited_on(
    tmp_path: Path,
) -> None:
    closed = asyncio.new_event_loop()
    closed.close()
    made = _World(tmp_path, closed)
    made.write(_line(EARLIER, "the sentence"))
    made.part.refresh()

    made.part.copy(_stamp(EARLIER))

    assert made.part.snapshot().notice == history_window.NOT_RUNNING


# ---------------------------------------------------------------------------
# Playing: handed to the player, and a recording that is gone
# ---------------------------------------------------------------------------


def test_play_hands_the_recording_to_the_player_and_the_snapshot_says_which_plays(
    world: _World,
) -> None:
    world.write(_line(EARLIER, "the sentence"))
    kept = world.keep_recording(EARLIER)
    world.part.refresh()

    world.part.play(_stamp(EARLIER))

    assert world.player.played == [(_stamp(EARLIER), kept)]
    assert world.part.snapshot().playing == _stamp(EARLIER)


def test_play_on_a_recording_pruned_since_the_list_was_drawn_says_it_is_gone(
    world: _World,
) -> None:
    world.write(_line(EARLIER, "the sentence"))
    kept = world.keep_recording(EARLIER)
    world.part.refresh()
    assert world.part.snapshot().view.rows[0].recording is True
    kept.unlink()
    world.answered.clear()

    world.part.play(_stamp(EARLIER))

    assert world.player.played == []
    snap = world.part.snapshot()
    assert snap.notice == history_window.RECORDING_GONE
    assert snap.view.rows[0].recording is False, "the list is built again, without the button"


def test_a_recording_the_player_could_not_play_says_why_and_the_button_comes_back(
    world: _World, caplog: pytest.LogCaptureFixture
) -> None:
    world.write(_line(EARLIER, "the sentence"))
    world.keep_recording(EARLIER)
    world.part.refresh()
    world.part.play(_stamp(EARLIER))

    with caplog.at_level(logging.ERROR):
        world.player.end(_stamp(EARLIER), "it is not a recording Tersio wrote (file does not start with RIFF)")

    snap = world.part.snapshot()
    assert "file does not start with RIFF" in (snap.play_failure or ("", ""))[1], "on the row"
    assert snap.notice is None
    assert snap.playing is None
    assert "file does not start with RIFF" in caplog.text


# ---------------------------------------------------------------------------
# Reading again: when it is shown, and when a dictation is logged while it is
# ---------------------------------------------------------------------------


def test_a_dictation_logged_while_the_history_is_shown_appears_without_reopening(
    world: _World,
) -> None:
    world.write(_line(EARLIER, "before"))
    world.part.refresh()
    world.answered.clear()
    world.part.showing(True)
    world.wait_for_an_answer()  # the read that showing it starts
    world.write(_line(LATER, "just logged"))
    world.answered.clear()

    world.part.logged(_stamp(LATER))
    world.wait_for_an_answer()

    assert [row.text for row in world.part.snapshot().view.rows] == ["just logged", "before"]


def _let_the_background_reads_finish() -> None:
    """Wait, bounded, until no thread the part started to read the record is
    still running, so a read that should not have happened has had its chance."""
    for thread in threading.enumerate():
        if thread.name == "tersio-history-refresh":
            thread.join(5)


def test_a_dictation_logged_while_the_history_is_not_shown_reads_nothing(
    world: _World,
) -> None:
    world.write(_line(EARLIER, "before"))
    world.part.refresh()
    reads = world.reads

    world.part.logged(_stamp(LATER))
    _let_the_background_reads_finish()

    assert world.reads == reads
    assert world.part.snapshot().view.rows[0].text == "before"


def test_the_record_is_read_again_when_the_history_comes_in_front(world: _World) -> None:
    world.write(_line(EARLIER, "before"))
    world.part.refresh()
    world.write(_line(LATER, "added while it was away"))
    world.answered.clear()

    world.part.showing(True)
    world.wait_for_an_answer()

    assert [row.text for row in world.part.snapshot().view.rows] == [
        "added while it was away",
        "before",
    ]


def test_the_overlapping_reads_leave_the_newest_one_standing(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read begun earlier but finished last does not put its older reading
    over a newer one (#490): two reads really overlap here, the first held
    inside the reader until the second has been applied."""
    world.write(_line(EARLIER, "only"))
    real_read = mirror.read_record
    inside = threading.Event()
    release = threading.Event()
    calls: "list[int]" = []

    def read(path: Path):  # noqa: ANN202
        mine = len(calls)
        calls.append(mine)
        record = real_read(path)  # what the file held when this read began
        if mine == 0:
            inside.set()
            assert release.wait(5), "the first read was never released"
        return record

    monkeypatch.setattr(mirror, "read_record", read)
    first = threading.Thread(target=world.part.refresh, name="first-read")
    first.start()
    assert inside.wait(5), "the first read never began"
    world.write(_line(LATER, "newer line"))

    world.part.refresh()  # begun later, finished first
    release.set()
    first.join(5)

    assert not first.is_alive()
    assert [row.text for row in world.part.snapshot().view.rows] == ["newer line", "only"]


# ---------------------------------------------------------------------------
# Narrowing through the part
# ---------------------------------------------------------------------------


def test_choosing_a_period_and_a_word_narrow_the_list_from_the_reading_held(
    world: _World,
) -> None:
    yesterday = NOW - timedelta(days=1)
    world.write(_line(yesterday, "invoice from yesterday"), _line(EARLIER, "invoice today"))
    world.part.refresh()
    reads = world.reads

    world.part.set_period(Period.TODAY)
    assert [r.text for r in world.part.snapshot().view.rows] == ["invoice today"]
    world.part.set_period(Period.ALL)
    world.part.set_words("YESTERDAY")
    assert [r.text for r in world.part.snapshot().view.rows] == ["invoice from yesterday"]
    assert world.reads == reads, "narrowing builds the view again, it does not read the record again"


def test_two_typed_dates_narrow_the_list_and_one_that_is_not_a_date_is_said(
    world: _World,
) -> None:
    old = NOW - timedelta(days=10)
    world.write(_line(old, "old one"), _line(EARLIER, "recent one"))
    world.part.refresh()
    world.part.set_period(Period.DATES)

    world.part.set_dates("2026-11-20", "2026-11-23")
    assert [r.text for r in world.part.snapshot().view.rows] == ["old one"]

    world.part.set_dates("2 december", "")
    snap = world.part.snapshot()
    assert "YYYY-MM-DD" in (snap.problem or "")
    assert [r.text for r in snap.view.rows] == ["old one"], "the list stays as it was"


def test_an_unreadable_record_is_said_in_the_snapshot_not_as_an_empty_history(
    world: _World,
) -> None:
    world.path.mkdir()  # a folder where the file should be: it cannot be read

    world.part.refresh()

    snap = world.part.snapshot()
    assert "could not be read" in (snap.problem or "")
    assert snap.empty_line is None, "an unreadable record is not an empty history (#488)"


def test_an_empty_list_says_whether_nothing_has_arrived_or_nothing_matches(
    world: _World,
) -> None:
    world.part.refresh()
    assert world.part.snapshot().empty_line == history_window.NOTHING_YET

    world.write(_line(EARLIER, "something"))
    world.part.refresh()
    world.part.set_words("zzz")
    assert world.part.snapshot().empty_line == history_window.NOTHING_MATCHES
    world.part.set_words("")
    assert world.part.snapshot().empty_line is None


# ---------------------------------------------------------------------------
# The daemon tells the part of every dictation the log takes
# ---------------------------------------------------------------------------


def test_the_daemon_tells_a_listener_of_each_dictation_it_logs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Told when the dictation has ended (#491), not when the line is written:
    :meth:`Dictation._run_pipeline` calls ``_tell_logged_listeners`` with the
    stamp its line took, once the recording is kept; the order is proved by
    ``tests/test_history_fixes_daemon.py``."""
    told: "list[str]" = []
    monkeypatch.setattr(emplog, "write_entry", lambda **_fields: "2026-12-02T12:00:00.000+02:00")
    made = daemon.Dictation.__new__(daemon.Dictation)
    made.marker = types.SimpleNamespace(remember=lambda stamp: None)
    made.logged_listeners = [told.append]
    record = types.SimpleNamespace(stamp=None)

    stamp = made._log_dictation(record, mode="raw")  # noqa: SLF001
    assert told == [], "writing the line tells nobody: the recording is not kept yet"
    made._tell_logged_listeners(record.stamp)  # noqa: SLF001

    assert (stamp, told) == ("2026-12-02T12:00:00.000+02:00", [stamp])


def test_a_line_that_could_not_be_written_tells_nobody_and_a_failing_listener_costs_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    made = daemon.Dictation.__new__(daemon.Dictation)
    made.marker = types.SimpleNamespace(remember=lambda stamp: None)
    told: "list[str]" = []

    def refuses(_stamp: str) -> None:
        raise RuntimeError("the window is gone")

    made.logged_listeners = [refuses, told.append]
    record = types.SimpleNamespace(stamp=None)

    monkeypatch.setattr(emplog, "write_entry", lambda **_fields: None)
    assert made._log_dictation(record, mode="raw") is None  # noqa: SLF001
    made._tell_logged_listeners(record.stamp)  # noqa: SLF001
    assert told == []

    monkeypatch.setattr(emplog, "write_entry", lambda **_fields: "stamp")
    with caplog.at_level(logging.ERROR):
        assert made._log_dictation(record, mode="raw") == "stamp"  # noqa: SLF001
        made._tell_logged_listeners(record.stamp)  # noqa: SLF001
    assert told == ["stamp"], "one listener's trouble does not keep the next from being told"
    assert "the window is gone" in caplog.text


# ---------------------------------------------------------------------------
# The tray's entry
# ---------------------------------------------------------------------------


def _tray(**given) -> tray.Tray:  # noqa: ANN003
    return tray.Tray(pause=tray.Pause(), stop=lambda: None, **given)


def test_history_sits_directly_under_profiles_and_has_a_number_of_its_own() -> None:
    menu = _tray(
        open_mirror=lambda: None, open_profiles=lambda: None, open_history=lambda: None
    ).menu()

    assert [entry.label for entry in menu] == [
        tray.PAUSE_LABEL,
        tray.MIRROR_LABEL,
        "Profiles…",
        "History…",
        tray.QUIT_LABEL,
    ]
    entry = menu[3]
    assert entry.id == tray.HISTORY_ITEM and entry.enabled
    numbers = [getattr(tray, name) for name in dir(tray) if name.endswith("_ITEM")]
    assert numbers.count(tray.HISTORY_ITEM) == 1


def test_a_tray_handed_nothing_to_open_the_history_with_has_no_entry_for_it() -> None:
    menu = _tray(open_profiles=lambda: None).menu()

    assert "History…" not in [entry.label for entry in menu]


def test_choosing_the_entry_opens_the_history_off_the_event_loop() -> None:
    on_the_loop: "list[bool]" = []

    def opener() -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            on_the_loop.append(False)
        else:
            on_the_loop.append(True)

    asyncio.run(_tray(open_history=opener).clicked(tray.HISTORY_ITEM))

    assert on_the_loop == [False]


def test_choosing_the_entry_opens_the_history_and_not_the_profiles() -> None:
    chosen: "list[str]" = []

    asyncio.run(
        _tray(
            open_profiles=lambda: chosen.append("profiles"),
            open_history=lambda: chosen.append("history"),
        ).clicked(tray.HISTORY_ITEM)
    )

    assert chosen == ["history"]


def test_a_history_that_cannot_be_opened_is_said_in_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def opener() -> None:
        raise profile_window.ProfileWindowError("no display here")

    with caplog.at_level(logging.ERROR):
        asyncio.run(_tray(open_history=opener).clicked(tray.HISTORY_ITEM))

    assert "the history could not be opened: ProfileWindowError: no display here" in caplog.text


def test_the_builder_hands_the_opener_on_to_the_menu() -> None:
    async def go() -> tray.Tray:
        return await tray.build(
            None,
            pause=tray.Pause(),
            stop=lambda: None,
            open_history=lambda: None,
            icon=FakeIcon(),
        )

    made = asyncio.run(go())

    assert tray.HISTORY_ITEM in [entry.id for entry in made.menu()]


# ---------------------------------------------------------------------------
# The running daemon wires it up
# ---------------------------------------------------------------------------


def test_the_running_daemon_offers_history_and_choosing_it_opens_the_windows_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: "list[str]" = []
    monkeypatch.setattr(
        NoProfileWindow, "open_history", lambda self: opened.append("history"), raising=False
    )

    async def choose(started) -> None:  # noqa: ANN001
        made = started.trays[0]
        assert tray.HISTORY_ITEM in [entry.id for entry in made.menu()]
        await made.clicked(tray.HISTORY_ITEM)

    _run_until_the_icon_is_up(monkeypatch, choose)

    assert opened == ["history"]


def test_the_running_daemon_hands_the_window_a_history_that_copies_through_the_deliverys_clipboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copied: "list[str]" = []

    async def copy(_self, text: str) -> None:
        copied.append(text)

    monkeypatch.setattr(_FakeStartable, "copy", copy, raising=False)
    seen: dict = {}

    async def choose(started) -> None:  # noqa: ANN001
        part = started.windows[0][1]["history"]
        seen["part"] = part
        seen["told_of_dictations"] = part.logged in started.dictations[0].logged_listeners
        await part._copy("a row's text")  # noqa: SLF001

    _run_until_the_icon_is_up(monkeypatch, choose)

    assert isinstance(seen["part"], HistoryPart)
    assert seen["told_of_dictations"] is True
    assert copied == ["a row's text"]


# ---------------------------------------------------------------------------
# The window opens at the history
# ---------------------------------------------------------------------------


class _Drawings:
    """Stands in for the drawing class, saying which part it was shown at."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.built = 0
        self.attached: list = []
        self.shown: "list[str]" = []
        monkeypatch.setattr(profile_window, "_import_window", lambda: self._make)

    def _make(self, editor):  # noqa: ANN001, ANN202
        self.built += 1
        return self

    def attach_history(self, part) -> None:  # noqa: ANN001
        self.attached.append(part)

    # As the real drawing does (``_showing_changed``): turning to the history
    # tells the part it is in front, turning away tells it it is not (#492).
    def show(self, content) -> None:  # noqa: ANN001
        self.shown.append("profiles")
        for part in self.attached:
            part.showing(False)

    def show_history(self, content) -> None:  # noqa: ANN001
        self.shown.append("history")
        for part in self.attached:
            part.showing(True)


def _config_file() -> None:
    from tersio.config import config_path

    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"profiles": [{"name": "Standard"}]}), encoding="utf-8")


def test_the_window_opens_at_the_history_after_reading_the_record_and_at_the_profiles_otherwise(
    monkeypatch: pytest.MonkeyPatch, world: _World
) -> None:
    drawings = _Drawings(monkeypatch)
    _config_file()
    world.write(_line(EARLIER, "a past dictation"))
    window = profile_window.build(cleanup=tray.CleanupState(), history=world.part)

    window.open_history()
    window.open()
    window.open_history()

    assert drawings.shown == ["history", "profiles", "history"]
    assert drawings.built == 1, "one window, whichever part it is opened at"
    assert drawings.attached == [world.part], "the drawing is given the history once, when it is built"
    _let_the_background_reads_finish()
    assert [row.text for row in world.part.snapshot().view.rows] == ["a past dictation"]
    assert world.reads == 2, "the record is read once at each opening of the history, and only then"


def test_a_window_with_no_history_part_cannot_be_opened_at_it_and_is_never_given_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drawings = _Drawings(monkeypatch)
    _config_file()
    window = profile_window.build(cleanup=tray.CleanupState())

    window.open()
    with pytest.raises(profile_window.ProfileWindowError, match="no history"):
        window.open_history()

    assert (drawings.attached, drawings.shown) == ([], ["profiles"])


# ---------------------------------------------------------------------------
# The drawing, against the stand-in toolkit
# ---------------------------------------------------------------------------

_RUN_LINE = re.search(r"\n# -+ the run\n", _CHILD)
assert _RUN_LINE is not None, (
    "tests/test_profile_window_drawing_stubbed.py lost its 'the run' line, where "
    "this file takes its fakes from"
)
_FAKES = _CHILD[: _RUN_LINE.start()]

_SCENARIO = r'''
import dataclasses
from datetime import datetime, timedelta, timezone

from tersio import history as H
from tersio import history_window as HW
from tersio.desktop.profile_window_gtk import GtkProfileWindow  # noqa: E402


class SearchEntry(Entry):
    pass


Gtk.SearchEntry = SearchEntry
SelectionMode.NONE = "none"  # the toolkit has it; the stand-in only wrote BROWSE
Stack.get_visible_child_name = lambda self: self.props.get("set_visible_child_name")
Window.get_visible = lambda self: True
# A redraw of the history asks which widget holds the keyboard (#510); here none does.
Window.get_focus = lambda self: None


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


def find(root, kind, **wanted):
    return [
        w for w in walk(root)
        if isinstance(w, kind) and all(getattr(w, k) == v for k, v in wanted.items())
    ]


def shown(widget):
    return widget.props.get("set_visible", True)


def classes(widget):
    return [args[0] for name, args in widget.calls if name == "add_css_class"]


ZONE = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 2, 15, 0, tzinfo=ZONE)


def row(n, *, recording, text=None, language="sv", mode="cleaned"):
    when = NOW - timedelta(minutes=n)
    return H.HistoryRow(
        stamp="stamp-%d" % n, when=when, text=text or "text %d" % n, language=language,
        mode=mode, judgment=None, fresh=True, late=False, audio_path="/nowhere/%d.wav" % n,
        recording=recording, heard=None,
    )


class FakePart:
    def __init__(self):
        self.calls = []
        self.listeners = []
        self.reads = 0
        self.rows = ()
        self.filter = H.Filter()
        self.notice = None
        self.problem = None
        self.playing = None
        self.play_failure = None

    def watch(self, listener):
        self.listeners.append(listener)

    def snapshot(self):
        self.reads += 1
        return HW.HistorySnapshot(
            view=H.HistoryView(rows=tuple(self.rows), total=len(self.rows)),
            filter=self.filter, notice=self.notice, problem=self.problem,
            playing=self.playing, play_failure=self.play_failure,
        )

    def showing(self, flag):
        self.calls.append(("showing", flag))

    def set_period(self, period):
        self.calls.append(("set_period", period))

    def set_dates(self, first, last):
        self.calls.append(("set_dates", first, last))

    def set_words(self, words):
        self.calls.append(("set_words", words))

    def copy(self, stamp):
        self.calls.append(("copy", stamp))

    def play(self, stamp):
        self.calls.append(("play", stamp))


editor = FakeEditor()
view = editor.content
part = FakePart()
part.rows = [row(1, recording=True), row(2, recording=False, language="sv → en", mode="translated")]
drawing = GtkProfileWindow(editor)
drawing.attach_history(part)
facts = {"watched": len(part.listeners)}

drawing.show_history(view)
(window,) = [w for w in CREATED if isinstance(w, Window)]
(parts,) = [s for s in find(window, Stack) if [n for n, _ in getattr(s, "names", [])][:1] == ["profiles"]]
history_page = parts.children[1]
facts["pages"] = [list(pair) for pair in parts.names]
facts["switcher_for_the_parts"] = any(
    ("set_stack", (parts,)) in sw.calls for sw in find(window, StackSwitcher)
)
facts["opened_at"] = parts.props.get("set_visible_child_name")
facts["snapshots_for_the_first_drawing"] = part.reads


def history_rows():
    (rows,) = find(history_page, ListBox)
    return rows.children


def row_words(listrow):
    return [
        (w.text, classes(w))
        for w in walk(listrow) if isinstance(w, Label) and not isinstance(w, Button)
    ]


def row_buttons(listrow):
    return [b.text for b in walk(listrow) if isinstance(b, Button)]


facts["rows"] = [
    {"words": [t for t, _ in row_words(r)], "buttons": row_buttons(r)} for r in history_rows()
]
facts["tags"] = [
    [t for t, c in row_words(r) if "tersio-tag" in c] for r in history_rows()
]


def facts_flow(listrow):
    """The row's facts line: the flow box whose first item is the time words."""
    (flow,) = [
        w for w in walk(listrow)
        if isinstance(w, FlowBox) and w.children and isinstance(w.children[0], Label)
        and w.children[0].text.startswith("2026-")
    ]
    return flow


facts["facts_line"] = [
    {
        "items": [c.text for c in facts_flow(r).children],
        "halign": facts_flow(r).props.get("set_halign"),
        "can_focus": facts_flow(r).props.get("set_can_focus"),
        "selection": facts_flow(r).props.get("set_selection_mode"),
        "gaps": [
            facts_flow(r).props.get("set_column_spacing"),
            facts_flow(r).props.get("set_row_spacing"),
        ],
        "classes": classes(facts_flow(r)),
        "items_wrap": [bool(c.props.get("set_wrap")) for c in facts_flow(r).children],
        "items_valign": [c.props.get("set_valign") for c in facts_flow(r).children],
        "items_halign": [c.props.get("set_halign") for c in facts_flow(r).children],
    }
    for r in history_rows()
]

# ---- a press on a row reaches the part with the dictation's own stamp
copy_buttons = [b for b in find(history_page, Button, text="Copy")]
play_buttons = [b for b in find(history_page, Button, text="Play")]
copy_buttons[1].emit("clicked")
play_buttons[0].emit("clicked")
facts["presses"] = list(part.calls)
part.calls.clear()

# ---- the controls
(periods,) = find(history_page, DropDown)
facts["period_choices"] = periods.strings
periods.set_selected(2)
facts["period_chosen"] = [[c[0], c[1].name] for c in part.calls]
part.calls.clear()
dates = find(history_page, Entry)
(search,) = find(history_page, SearchEntry)
first, last = [e for e in dates if not isinstance(e, SearchEntry)]
facts["dates_hidden_until_two_dates"] = [shown(first), shown(last)]
search.text = "Telia"
search.emit("search-changed")
first.text = "2026-12-01"
last.text = ""
first.emit("activate")
facts["typed"] = list(part.calls)
part.calls.clear()
part.filter = H.Filter(H.Period.DATES)
drawing._history_redraw()
facts["dates_shown_for_two_dates"] = [shown(first), shown(last)]
part.filter = H.Filter()
drawing._history_redraw()

# ---- a change told from another thread is drawn on the GTK thread, once
calls_before = len(CALLS)
part.rows = [row(1, recording=True)]
part.notice = HW.COPY_FAILED
queued_before = len(IDLE)
worker = threading.Thread(target=part.listeners[0], name="logging-worker")
worker.start()
worker.join()
facts["nothing_drawn_by_the_telling_thread"] = len(CALLS) == calls_before
facts["queued"] = len(IDLE) - queued_before
reads_before = part.reads
run_idle()
facts["redraw_reads_one_snapshot"] = part.reads - reads_before
facts["rows_after_the_change"] = len(history_rows())
notice_label = [w for w in walk(history_page) if isinstance(w, Label) and w.text == HW.COPY_FAILED]
facts["notice"] = [[w.text, shown(w)] for w in notice_label]

# ---- the row playing shows Stop in place of Play, and its press is the same (#514)
part.rows = [row(1, recording=True), row(2, recording=True)]
part.playing = "stamp-1"
drawing._history_redraw()
facts["buttons_while_playing"] = [row_buttons(r) for r in history_rows()]
part.calls.clear()
find(history_page, Button, text="Stop")[0].emit("clicked")
facts["stop_press"] = list(part.calls)
part.playing = None
part.calls.clear()

# ---- a recording that could not be played says so on its own row (#544)
part.play_failure = ("stamp-2", "The recording could not be played — no sound card")
drawing._history_redraw()
facts["failure_words"] = [
    [t for t, _ in row_words(r)] for r in history_rows()
]
part.play_failure = None

# ---- the buttons stand in a line when the list chooses one (#572)


class Justification:
    LEFT, RIGHT = "left", "right"


Gtk.Justification = Justification


def orientation(box):
    return box.props.get("set_orientation", box.props.get("orientation"))


def parent_of(root, child):
    (found,) = [w for w in walk(root) if child in w.children]
    return found


def button_line(listrow):
    (copy,) = [b for b in walk(listrow) if isinstance(b, Button) and b.text == "Copy"]
    return parent_of(listrow, copy)


(the_list,) = find(history_page, ListBox)
part.rows = [row(1, recording=True), row(2, recording=True)]
drawing._history_redraw()
facts["line_before_the_choice"] = [orientation(button_line(r)) for r in history_rows()]
the_list.choose(True)
facts["line_after_the_choice"] = [orientation(button_line(r)) for r in history_rows()]
words = "The recording could not be played — no sound card"
part.play_failure = ("stamp-2", words)
drawing._history_redraw()
failed_row = history_rows()[1]
line = button_line(failed_row)
(said,) = [w for w in walk(failed_row) if isinstance(w, Label) and w.text == words]
side = parent_of(failed_row, said)
facts["failure_in_a_line"] = {
    "line_orientation": orientation(line),
    "words_inside_the_line": any(w is said for w in walk(line)),
    "line_then_words_in_one_column": (
        line in side.children and side.children.index(line) < side.children.index(said)
    ),
    "column_orientation": orientation(side),
    "words_wrap": said.props.get("set_wrap"),
    "words_kept_to_the_line": said.props.get("set_max_width_chars"),
    "words_to_the_right": said.props.get("set_xalign"),
}
the_list.choose(False)
facts["line_after_the_stack_is_chosen"] = orientation(button_line(history_rows()[1]))
facts["failure_back_in_the_stack"] = {
    "words_to_the_left": said.props.get("set_xalign"),
    "words_as_wide_as_they_need": said.props.get("set_max_width_chars"),
}
part.play_failure = None

# ---- the list decides from its own allocation, on an idle (#572)
# Every word is 10 px a character wide, the font's average character 8 px, so
# the room asked for is 40 x 8 = 320 px.  Copy | Play is 40 + 4 + 40 = 84 px;
# Copy | The recording is gone is 40 + 4 + 210 = 254 px, the widest line.  The
# threshold is 254 + 12 (text to buttons) + 320 = 586 px.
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
part.rows = [row(1, recording=True), row(2, recording=False)]
drawing._history_redraw()


def allocate(width):
    ROW_WIDTH[0] = width
    queued_before = len(IDLE)
    the_list.do_size_allocate(width, 400, -1)
    the_list.do_size_allocate(width, 400, -1)
    queued = len(IDLE) - queued_before
    before = [orientation(button_line(r)) for r in history_rows()]
    run_idle()
    after = [orientation(button_line(r)) for r in history_rows()]
    return [width, {"queued": queued, "before_the_idle": before, "after_the_idle": after}]


facts["allocated"] = [allocate(w) for w in (586, 585, 500, 586, 400)]

# ---- a facts line wider than the room moves the threshold (#575)
# The translated row, drawn second so the first row's facts line is not the
# widest, in one line: 2026-12-02 14:58 (160) + 8 + sv → en (70) + 8 +
# translated (100) = 346 px, wider than the 320 px room.  The widest button
# line is still Copy | The recording is gone (254 px), so the threshold is
# 254 + 12 + 346 = 612 px.
part.rows = [row(1, recording=True), row(2, recording=False, language="sv → en", mode="translated")]
drawing._history_redraw()
facts["allocated_with_a_translation"] = [allocate(w) for w in (611, 612, 611)]

# ---- an empty list, a problem, and more rows than are drawn
part.rows = []
part.notice = None
part.problem = None
drawing._history_redraw()
texts = {w.text: shown(w) for w in walk(history_page) if isinstance(w, Label)}
facts["empty_line"] = texts.get(HW.NOTHING_YET)
part.problem = "The record could not be read."
drawing._history_redraw()
texts = {w.text: shown(w) for w in walk(history_page) if isinstance(w, Label)}
facts["empty_line_beside_a_problem"] = texts.get(HW.NOTHING_YET)
facts["problem_line"] = texts.get("The record could not be read.")
part.problem = None
part.rows = [row(n, recording=False) for n in range(1, H.SHOWN_AT_MOST + 6)]
drawing._history_redraw()
facts["drawn_rows"] = len(history_rows())
more = [w for w in walk(history_page) if isinstance(w, Label) and w.text.startswith("Showing the newest")]
facts["more_line"] = [[w.text, shown(w)] for w in more]

# ---- told whether the history is in front of the user
part.calls.clear()
window.emit("notify::visible")
parts.props["set_visible_child_name"] = "profiles"
parts.emit("notify::visible-child-name")
facts["showing_told"] = [c for c in part.calls if c[0] == "showing"]

# ---- the profiles open at the profiles
drawing.show(view)
facts["profiles_opened_at"] = parts.props.get("set_visible_child_name")
facts["styles"] = [css for css, _ in STYLES]
print(json.dumps(facts))
'''


def _drive() -> dict:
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


@pytest.fixture(scope="module")
def facts() -> dict:
    return _drive()


def test_the_window_has_two_pages_a_switcher_between_them_and_opens_at_the_history(
    facts: dict,
) -> None:
    assert facts["pages"] == [["profiles", "Profiles"], ["history", "History"]]
    assert facts["switcher_for_the_parts"] is True
    assert facts["opened_at"] == "history"
    assert facts["watched"] == 1, "the drawing watches the part once"


def test_each_row_shows_its_text_its_time_its_language_and_mode(facts: dict) -> None:
    first, second = facts["rows"]
    assert "text 1" in first["words"] and "2026-12-02 14:59" in first["words"]
    assert facts["tags"] == [["sv", "cleaned"], ["sv → en", "translated"]]


def test_a_row_with_a_recording_offers_play_and_a_pruned_one_says_so_instead(
    facts: dict,
) -> None:
    first, second = facts["rows"]
    assert first["buttons"] == ["Copy", "Play"]
    assert second["buttons"] == ["Copy"]
    assert history_window.RECORDING_GONE in second["words"]
    assert history_window.RECORDING_GONE not in first["words"]


def test_the_row_playing_offers_stop_in_place_of_play_and_the_press_is_the_same(
    facts: dict,
) -> None:
    """Breaks it forbids: the button still saying Play while the recording plays
    (a second press would start it again), or Stop drawn on every row."""
    assert facts["buttons_while_playing"] == [["Copy", "Stop"], ["Copy", "Play"]]
    assert facts["stop_press"] == [["play", "stamp-1"]]


def test_a_recording_that_could_not_be_played_says_why_on_its_own_row(facts: dict) -> None:
    """Break it forbids: the words only in the line under the list, or on every row."""
    first, second = facts["failure_words"]
    assert "The recording could not be played — no sound card" in second
    assert not any("could not be played" in w for w in first)


def test_the_list_choosing_a_line_lines_up_every_rows_buttons_and_back(facts: dict) -> None:
    """Break it forbids (#572): the list's choice reaching the rows already drawn
    only at the next redraw, or not at all, or the stack never coming back when
    the window narrows again."""
    assert facts["line_before_the_choice"] == ["vertical", "vertical"]
    assert facts["line_after_the_choice"] == ["horizontal", "horizontal"]
    assert facts["line_after_the_stack_is_chosen"] == "vertical"


def test_the_list_chooses_from_its_width_its_widest_row_and_its_font_on_an_idle(
    facts: dict,
) -> None:
    """Break it forbids (#572): the allocation never reaching the choice (every
    row stacked in a wide window), the narrowest row's line taken instead of
    the widest (585 px would go into a line: 585 - 12 - 84 >= 320), the gap
    inside a group (8 px) taken for the gap between text and buttons (585 px
    would go into a line: 585 - 8 - 254 >= 320), the choice made inside the
    allocation instead of on an idle, or two allocations queuing two idles.
    586 px is the threshold the stand-in's widths give."""
    line, stack = ["horizontal", "horizontal"], ["vertical", "vertical"]
    assert facts["allocated"] == [
        [586, {"queued": 1, "before_the_idle": stack, "after_the_idle": line}],
        [585, {"queued": 1, "before_the_idle": line, "after_the_idle": stack}],
        [500, {"queued": 0, "before_the_idle": stack, "after_the_idle": stack}],
        [586, {"queued": 1, "before_the_idle": stack, "after_the_idle": line}],
        [400, {"queued": 1, "before_the_idle": line, "after_the_idle": stack}],
    ]


def test_a_facts_line_wider_than_the_room_moves_the_threshold_to_its_own_width(
    facts: dict,
) -> None:
    """Break it forbids (#575): the list deciding from the forty characters
    alone, which put the buttons in a line at 611 px (611 - 12 - 254 = 345 >=
    320) while the translated row's 346 px facts line wrapped beside them; or
    the facts line measured on the first row only (its 266 px is under the
    room), or on the narrowest row instead of the widest.  612 px is the
    threshold the stand-in's widths give."""
    line, stack = ["horizontal", "horizontal"], ["vertical", "vertical"]
    assert facts["allocated_with_a_translation"] == [
        [611, {"queued": 0, "before_the_idle": stack, "after_the_idle": stack}],
        [612, {"queued": 1, "before_the_idle": stack, "after_the_idle": line}],
        [611, {"queued": 1, "before_the_idle": line, "after_the_idle": stack}],
    ]


def test_the_facts_line_moves_whole_items_and_never_stretches_a_tag(facts: dict) -> None:
    """Breaks it forbids (#575): the facts line left a plain horizontal box, which
    cannot wrap between items and so holds the row wider than the list in a
    narrow window; its items left wrapping, which breaks the date (`2026-12-02`
    / `14:59`) over two lines; the tags left to fill the line's height, which
    draws them as tall pills when a neighbour wraps; the flow box left to fill
    the column, which spreads a line's spare width into its items and so
    stretches the tags sideways; an item left to fill its place, which once
    the line wraps into columns draws a tag as wide as the fact above or
    below it; or the flow box left able to take the keyboard or select an
    item, which would put a tab stop on every fact."""
    first, second = facts["facts_line"]
    assert first["items"] == ["2026-12-02 14:59", "sv", "cleaned"]
    assert second["items"] == ["2026-12-02 14:58", "sv → en", "translated"]
    for line in (first, second):
        assert line["halign"] == "start"
        assert line["can_focus"] is False
        assert line["selection"] == "none"
        assert line["gaps"] == [8, 4]
        assert "tersio-facts" in line["classes"]
        assert line["items_wrap"] == [False, False, False]
        assert line["items_valign"] == ["center", "center", "center"]
        assert line["items_halign"] == ["start", "start", "start"]


def test_in_a_line_the_play_failure_words_sit_under_the_line_not_inside_it(
    facts: dict,
) -> None:
    """Break it forbids (#572): the play-failure words appended to the button
    line, where they would stand beside *Play* as one more item and widen the
    line, instead of below it in the row's right-hand column.  Also red if a row
    drawn while the list stands in a line is drawn stacked, or if the words do
    not wrap within the line's width, right-aligned.  Going back to the stack
    puts the words back as they were drawn before #572."""
    seen = facts["failure_in_a_line"]
    assert seen["line_orientation"] == "horizontal"
    assert seen["words_inside_the_line"] is False
    assert seen["line_then_words_in_one_column"] is True
    assert seen["column_orientation"] == "vertical"
    assert seen["words_wrap"] is True
    assert seen["words_kept_to_the_line"] == 1
    assert seen["words_to_the_right"] == 1.0
    assert facts["failure_back_in_the_stack"] == {
        "words_to_the_left": 0.0,
        "words_as_wide_as_they_need": -1,
    }


def test_the_two_presses_reach_the_part_with_the_stamp_of_the_row_pressed(
    facts: dict,
) -> None:
    assert facts["presses"] == [["copy", "stamp-2"], ["play", "stamp-1"]]


def test_the_period_the_word_and_the_two_dates_reach_the_part_as_typed(facts: dict) -> None:
    assert facts["period_choices"] == [period.value for period in Period]
    assert facts["period_chosen"] == [["set_period", Period.LAST_SEVEN_DAYS.name]]
    assert facts["typed"] == [
        ["set_words", "Telia"],
        ["set_dates", "2026-12-01", ""],
    ]


def test_the_date_fields_are_there_only_while_the_period_is_two_dates(facts: dict) -> None:
    assert facts["dates_hidden_until_two_dates"] == [False, False]
    assert facts["dates_shown_for_two_dates"] == [True, True]


def test_a_change_told_from_another_thread_is_drawn_later_on_the_gtk_thread_from_one_snapshot(
    facts: dict,
) -> None:
    assert facts["nothing_drawn_by_the_telling_thread"] is True
    assert facts["queued"] == 1
    assert facts["redraw_reads_one_snapshot"] == 1
    assert facts["rows_after_the_change"] == 1
    assert facts["notice"] == [[history_window.COPY_FAILED, True]]


def test_an_empty_list_and_a_problem_are_said_and_a_long_one_is_cut_and_counted(
    facts: dict,
) -> None:
    assert facts["empty_line"] is True
    assert facts["problem_line"] is True
    assert facts["empty_line_beside_a_problem"] is not True, (
        "a list that says why it is empty does not also say nothing has arrived (#488)"
    )
    assert facts["drawn_rows"] == history.SHOWN_AT_MOST
    ((words, visible),) = facts["more_line"]
    assert visible is True
    assert str(history.SHOWN_AT_MOST + 5) in words


def test_the_part_is_told_when_the_history_comes_in_front_and_when_it_goes(
    facts: dict,
) -> None:
    assert facts["showing_told"] == [["showing", True], ["showing", False]]


def test_the_profiles_still_open_at_the_profiles(facts: dict) -> None:
    assert facts["profiles_opened_at"] == "profiles"


def test_the_rows_style_is_put_on_the_display(facts: dict) -> None:
    (css,) = set(facts["styles"])
    assert ".tersio-history-row " in css


# ---------------------------------------------------------------------------
# A loop that would not run the press (#578)
# ---------------------------------------------------------------------------


def test_a_copy_pressed_after_the_loop_stopped_says_so(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A loop that is neither running nor closed takes the work and never runs
    it.  Break it catches: the ``is_running`` question left out, so only a closed
    loop is noticed."""
    stopped = asyncio.new_event_loop()
    try:
        made = _World(tmp_path, stopped)
        made.write(_line(EARLIER, "the sentence"))
        made.part.refresh()

        with caplog.at_level(logging.ERROR, logger="tersio.history_window"):
            made.part.copy(_stamp(EARLIER))

        assert made.part.snapshot().notice == history_window.NOT_RUNNING
        (error,) = [r for r in caplog.records if r.levelno == logging.ERROR]
        assert "has stopped" in error.getMessage()
        assert made.copied == []
    finally:
        stopped.close()


@pytest.mark.parametrize("closed", [False, True], ids=["stopped", "closed"])
def test_a_press_on_a_loop_that_cannot_take_it_makes_no_coroutine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, closed: bool
) -> None:
    """Break it catches: the coroutine made before the loop is asked, which
    leaves one nobody awaits; or the work handed to the loop all the same."""
    loop = asyncio.new_event_loop()
    if closed:
        loop.close()
    handed: "list[object]" = []
    asked_to_make: "list[bool]" = []

    def recorder(coroutine, _loop):  # noqa: ANN001, ANN202
        handed.append(coroutine)
        coroutine.close()
        return concurrent.futures.Future()

    async def work() -> None:
        pass

    def make_work():  # noqa: ANN202
        asked_to_make.append(True)
        return work()

    try:
        made = _World(tmp_path, loop)
        made.write(_line(EARLIER, "the sentence"))
        made.part.refresh()
        monkeypatch.setattr(asyncio, "run_coroutine_threadsafe", recorder)

        made.part.copy(_stamp(EARLIER))
        assert handed == []

        made.part._on_the_loop(make_work, lambda _failure: None)
        assert asked_to_make == []
        assert handed == []
    finally:
        loop.close()
