"""Wave 2 fixes to what the daemon tells the history, and when (#475's findings).

Each test names the finding it answers.  Nothing here touches the desktop: the
daemon is either built with everything faked (``tests/test_daemon.py``'s
``_dictation``) or run through ``tests/test_tray_in_the_daemon.py``'s faked
desktop, and the log is each test's own (``conftest.py``'s wall).
"""
from __future__ import annotations

import asyncio
import threading

import pytest

from desktops import NoProfileWindow  # noqa: F401 — the run's fake windows
from test_daemon import RAW_KEY, _dictation
from test_tray_in_the_daemon import _run_until_the_icon_is_up
from tersio import audiostore, emplog, pipeline
from tersio.shortcuts import Gesture


# ---------------------------------------------------------------------------
# #491: the history is told once the recording is kept, not when the line is written
# ---------------------------------------------------------------------------


def test_491_a_listener_is_told_of_a_dictation_only_after_its_recording_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pipeline writes the line, then keeps the recording.  A listener that
    reads the folder when it is told has to find the recording."""
    obj, _parts, _listener, _calls, _fake = _dictation()
    seen: "list[tuple[str, bool]]" = []
    wrote: "list[str]" = []

    async def process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        stamp = kwargs["write_entry"](mode="raw", outcome="boxed_raw", raw_text="hej", whisper_model="m")
        wrote.append(stamp)
        # The pipeline's next step: the recording gets its real name.
        audiostore.path_for(stamp, audiostore.audio_dir()).parent.mkdir(parents=True, exist_ok=True)
        audiostore.path_for(stamp, audiostore.audio_dir()).write_bytes(b"RIFF")
        return "boxed_raw"

    def told(stamp: str) -> None:
        seen.append((stamp, audiostore.path_for(stamp, audiostore.audio_dir()).exists()))

    obj.logged_listeners.append(told)
    monkeypatch.setattr(pipeline, "process", process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())

    assert seen == [(wrote[0], True)]


def test_491_a_dictation_that_fails_after_its_line_was_written_still_tells_the_listeners(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, _parts, _listener, _calls, _fake = _dictation()
    told: "list[str]" = []

    async def process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        kwargs["write_entry"](mode="raw", outcome="boxed_raw", raw_text="hej", whisper_model="m")
        raise RuntimeError("the disk went away")

    obj.logged_listeners.append(told.append)
    monkeypatch.setattr(pipeline, "process", process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        try:
            await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)
        except RuntimeError:
            pass

    asyncio.run(drive())

    assert len(told) == 1, "a line was written, so the history has a row to show"


# ---------------------------------------------------------------------------
# #493: a judgment written after the line reaches an open history
# ---------------------------------------------------------------------------


def test_493_an_edit_made_in_the_box_reaches_a_history_that_is_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict = {}

    async def scenario(started) -> None:  # noqa: ANN001
        part = started.windows[0][1]["history"]
        marker = started.dictations[0].marker
        changed = threading.Event()
        part.watch(changed.set)
        stamp = emplog.write_entry(
            mode="raw", outcome="boxed_raw", raw_text="delivered words", whisper_model="m"
        )
        part.showing(True)  # the history is in front: the record is read
        assert changed.wait(5), "the history never read the record"
        changed.clear()
        seen["before"] = [row.text for row in part.snapshot().view.rows]

        # What the box does when the user edits and closes it.
        assert marker.judge(stamp, emplog.VERDICT_EDITED, edited_text="my words")

        assert changed.wait(5), "the history was not told of the edit"
        seen["after"] = [row.text for row in part.snapshot().view.rows]

    _run_until_the_icon_is_up(monkeypatch, scenario)

    assert seen["before"] == ["delivered words"]
    assert seen["after"] == ["my words"]
