"""Ticket #514: the History's *Play* plays the recording inside Tersio.

The real :class:`tersio.playback.Playback` and the real
:class:`tersio.history_window.HistoryPart` run over a sound card of this file's
own (``_Card``), put where the suite's wall puts its stand-in: at
``tersio.sounds._import_sounddevice``.  Nothing here opens a device, a window or
another program.
"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import threading
import time
import wave
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from test_daemon import CLEANED_KEY, FakeRecorder, _dictation
from tests.test_history_window import (  # noqa: F401 — the fixtures are used by name
    EARLIER,
    NOW,
    _World,
    _line,
    _stamp,
    loop,
    world,
)
from tersio import audiostore, history_window, mirror, pipeline, sounds
from tersio.audio import RecorderError
from tersio.history_window import HistoryPart
from tersio.playback import Playback
from tersio.recording_state import RecordingState
from tersio.shortcuts import Gesture

LATER = EARLIER + timedelta(minutes=5)


class _Stream:
    """One ``OutputStream`` of the stand-in card: what it was opened with, and
    what was done to it, in order."""

    def __init__(self, card: "_Card", **kwargs: object) -> None:
        self.kwargs = kwargs
        self.events: "list[str]" = []
        self._card = card

    def start(self) -> None:
        if self._card.start_refused is not None:
            raise self._card.start_refused
        self.events.append("start")
        self._card.log.append(f"start {len(self._card.streams)}")

    def stop(self) -> None:
        self.events.append("stop")
        self._card.log.append("stop")

    def close(self) -> None:
        self.events.append("close")

    def pump(self, frames: int) -> np.ndarray:
        """What the card's thread would do once: ask the callback for a block.
        Answers the block, and calls the finished callback when it ended."""
        block = np.full((frames, self.kwargs["channels"]), 7, dtype=np.int16)
        try:
            self.kwargs["callback"](block, frames, None, None)
        except self._card.CallbackStop:
            self.kwargs["finished_callback"]()
        return block


class _Card:
    """Stands where ``sounddevice`` is, for the tests of the player."""

    class CallbackStop(Exception):  # noqa: N818 — sounddevice's name
        pass

    def __init__(self) -> None:
        self.streams: "list[_Stream]" = []
        self.log: "list[str]" = []
        self.refused: "Exception | None" = None
        self.start_refused: "Exception | None" = None
        self.tones = 0

    def OutputStream(self, **kwargs: object) -> _Stream:  # noqa: N802 — sounddevice's name
        if self.refused is not None:
            raise self.refused
        made = _Stream(self, **kwargs)
        self.streams.append(made)
        return made

    def play(self, *_args: object, **_kwargs: object) -> None:
        """The tones' module-level ``play``; counted, so a test can say the
        recording never went this way."""
        self.tones += 1


@pytest.fixture
def card(monkeypatch: pytest.MonkeyPatch) -> _Card:
    made = _Card()
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: made)
    return made


@pytest.fixture(autouse=True)
def no_other_program(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any program or process start fails the test, not only the old opener: every
    road Python has for starting one is trapped (#547)."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Play started another program or process")

    monkeypatch.setattr(mirror, "xdg_open", refuse)
    monkeypatch.setattr(subprocess.Popen, "__init__", refuse)  # run, call, check_output
    for name in (
        "system", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp",
        "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe",
        "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
    ):
        if hasattr(os, name):
            monkeypatch.setattr(os, name, refuse)


def _wav(path: Path, samples: "list[int]", rate: int = 16000) -> Path:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(np.asarray(samples, dtype="<i2").tobytes())
    return path


def _keep(world: _World, when: datetime, samples: "list[int] | None" = None) -> Path:
    return _wav(
        audiostore.path_for(when.isoformat(timespec="milliseconds"), world.audio),
        samples if samples is not None else [100, 200, 300, 400, 500, 600],
    )


def _part(world: _World, player: Playback, recording: "RecordingState | None" = None) -> HistoryPart:
    state = {} if recording is None else {"recording": recording}
    made = HistoryPart(
        **state,
        loop=world.part._loop,  # noqa: SLF001 — the world's own running loop
        copy=world.part._copy,  # noqa: SLF001
        record=lambda: world.path,
        clock=lambda: NOW,
        player=player,
    )
    made.refresh()
    return made


def _in_line(work) -> None:  # noqa: ANN001
    work()


# ---------------------------------------------------------------------------
# Play plays through Tersio's own stream; no other program
# ---------------------------------------------------------------------------


def test_play_sends_the_recordings_samples_to_a_stream_of_the_players_own(
    world: _World, card: _Card
) -> None:
    """Break it forbids: the opener left in place.  ``mirror.xdg_open`` refuses
    (the autouse fixture), and no stream would be opened."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER, [100, 200, 300, 400, 500, 600])
    part = _part(world, Playback(background=_in_line))

    part.play(_stamp(EARLIER))

    (stream,) = card.streams
    assert stream.kwargs["samplerate"] == 16000
    assert stream.kwargs["channels"] == 1
    assert stream.kwargs["dtype"] == "int16"
    assert stream.events == ["start"]
    assert card.tones == 0, "never through module-level play(), which the next tone would cut"
    block = stream.pump(4)
    assert block[:, 0].tolist() == [100, 200, 300, 400]
    assert part.snapshot().playing == _stamp(EARLIER)


def test_a_recording_that_plays_to_its_end_puts_the_button_back_and_closes_its_stream(
    world: _World, card: _Card
) -> None:
    """Break it forbids: a button that stays *Stop* after the sound is over, or
    a stream left open on the card."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER, [1, 2, 3, 4, 5, 6])
    part = _part(world, Playback(background=_in_line))
    part.play(_stamp(EARLIER))
    (stream,) = card.streams

    stream.pump(4)
    assert part.snapshot().playing == _stamp(EARLIER), "four of six frames played"
    last = stream.pump(4)

    assert last[:, 0].tolist() == [5, 6, 0, 0], "the tail is padded with silence"
    assert stream.events == ["start", "stop", "close"]
    snap = part.snapshot()
    assert snap.playing is None
    assert snap.notice is None, "a recording that ended says nothing"


# ---------------------------------------------------------------------------
# Stop on a second press; another row's Play stops the first
# ---------------------------------------------------------------------------


def test_a_second_press_stops_the_recording_and_the_button_comes_back(
    world: _World, card: _Card
) -> None:
    """Break it forbids: a second press that starts the recording again, or
    leaves the stream running."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    part = _part(world, Playback(background=_in_line))
    part.play(_stamp(EARLIER))

    part.play(_stamp(EARLIER))

    (stream,) = card.streams
    assert stream.events == ["start", "stop", "close"]
    snap = part.snapshot()
    assert snap.playing is None
    assert snap.notice is None, "a stop is not a failure"


def test_another_rows_play_stops_the_first_recordings_stream_before_the_second_starts(
    world: _World, card: _Card
) -> None:
    """Break it forbids: the first stream left playing when the second starts."""
    world.write(_line(EARLIER, "first"), _line(LATER, "second"))
    _keep(world, EARLIER)
    _keep(world, LATER)
    part = _part(world, Playback(background=_in_line))
    part.play(_stamp(EARLIER))

    part.play(_stamp(LATER))

    first, second = card.streams
    assert first.events == ["start", "stop", "close"]
    assert second.events == ["start"]
    assert card.log == ["start 1", "stop", "start 2"], "the first stops before the second starts"
    assert part.snapshot().playing == _stamp(LATER)
    first.pump(100)  # a late callback of the first stream changes nothing
    assert part.snapshot().playing == _stamp(LATER)


# ---------------------------------------------------------------------------
# A recording that cannot be played says why, on the row
# ---------------------------------------------------------------------------


def _deferred() -> "tuple[list, Playback]":
    queued: list = []
    return queued, Playback(background=queued.append)


def test_a_recording_pruned_between_the_press_and_the_read_says_it_is_no_longer_there(
    world: _World, card: _Card, caplog: pytest.LogCaptureFixture
) -> None:
    """Break it forbids: a swallowed exception, the row left on *Stop* for ever."""
    world.write(_line(EARLIER, "the sentence"))
    kept = _keep(world, EARLIER)
    queued, player = _deferred()
    part = _part(world, player)
    part.play(_stamp(EARLIER))
    kept.unlink()

    with caplog.at_level(logging.ERROR):
        queued.pop(0)()

    snap = part.snapshot()
    assert snap.play_failure == (
        _stamp(EARLIER),
        "The recording could not be played — the recording is no longer there",
    ), "said on the row"
    assert snap.notice is None, "and not in the line under the list"
    assert snap.playing is None
    assert card.streams == []
    assert "no longer there" in caplog.text


def test_a_file_that_is_not_a_wav_tersio_wrote_says_so(world: _World, card: _Card) -> None:
    """Break it forbids: a swallowed ``wave.Error`` / ``EOFError``."""
    world.write(_line(EARLIER, "the sentence"))
    world.keep_recording(EARLIER)  # the world's keeps are the four bytes ``RIFF``
    part = _part(world, Playback(background=_in_line))

    part.play(_stamp(EARLIER))

    snap = part.snapshot()
    assert snap.play_failure is not None
    assert snap.play_failure[0] == _stamp(EARLIER)
    assert "it is not a recording Tersio wrote" in snap.play_failure[1]
    assert snap.notice is None
    assert snap.playing is None
    assert card.streams == []


def test_a_card_with_no_output_device_says_so_with_its_own_words(
    world: _World, card: _Card, caplog: pytest.LogCaptureFixture
) -> None:
    """Break it forbids: a swallowed exception from the card, or one that
    escapes the part and reaches the drawing."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    card.refused = OSError("Error querying device -1")
    part = _part(world, Playback(background=_in_line))

    with caplog.at_level(logging.ERROR):
        part.play(_stamp(EARLIER))

    snap = part.snapshot()
    assert snap.play_failure is not None
    assert snap.play_failure[0] == _stamp(EARLIER)
    assert "Error querying device -1" in snap.play_failure[1]
    assert snap.play_failure[1].startswith("The recording could not be played")
    assert snap.notice is None
    assert snap.playing is None
    assert "Error querying device -1" in caplog.text


def test_a_card_that_refuses_to_start_closes_the_stream_and_says_why(
    world: _World, card: _Card
) -> None:
    """Break it forbids: a stream the card refused to start left open, or a
    refusal that is swallowed and said nowhere."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    card.start_refused = OSError("device busy")
    part = _part(world, Playback(background=_in_line))

    part.play(_stamp(EARLIER))

    (stream,) = card.streams
    assert "close" in stream.events
    assert "device busy" in (part.snapshot().play_failure or ("", ""))[1]
    assert part.snapshot().playing is None


def test_a_stop_that_comes_while_the_stream_is_still_opening_never_starts_it(
    world: _World, card: _Card
) -> None:
    """Break it forbids: a recording that begins sounding after it was stopped
    (it would be heard by the microphone that opens next)."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    queued, player = _deferred()
    part = _part(world, player)
    part.play(_stamp(EARLIER))

    part.play(_stamp(EARLIER))  # the second press, before the stream was opened
    queued.pop(0)()

    assert all("start" not in stream.events for stream in card.streams)
    assert part.snapshot().playing is None


# ---------------------------------------------------------------------------
# Leaving History stops it
# ---------------------------------------------------------------------------


def test_playback_stops_when_the_page_leaves_history_or_the_window_closes(
    world: _World, card: _Card
) -> None:
    """Break it forbids: a recording that goes on sounding behind a closed window."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    part = _part(world, Playback(background=_in_line))
    part.showing(True)
    part.play(_stamp(EARLIER))
    (stream,) = card.streams

    part.showing(False)

    assert stream.events == ["start", "stop", "close"]
    assert part.snapshot().playing is None


# ---------------------------------------------------------------------------
# One road to the card: the wall's seam
# ---------------------------------------------------------------------------


def test_the_player_gets_its_stream_from_the_walled_seam_and_nowhere_else(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break it forbids: a player that imports ``sounddevice`` itself and so
    slips past ``conftest.py``'s wall.  The seam is spied on, not replaced."""
    walled = sounds._import_sounddevice  # noqa: SLF001 — what conftest's wall put there
    handed: list = []

    def spy():  # noqa: ANN202
        handed.append(walled())
        return handed[-1]

    monkeypatch.setattr(sounds, "_import_sounddevice", spy)
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    part = _part(world, Playback(background=_in_line))

    part.play(_stamp(EARLIER))

    assert len(handed) == 1
    assert type(handed[0]).__name__ == "_NoSoundCard", "the wall's own stand-in"
    assert part.snapshot().playing == _stamp(EARLIER), "and its stream took the recording"
    part.stop_playing()


# ---------------------------------------------------------------------------
# #542: a stop that does not come from the History reaches the History
# ---------------------------------------------------------------------------


def test_a_stop_from_the_dictations_road_puts_the_button_back_and_redraws(
    world: _World, card: _Card
) -> None:
    """Break it forbids: the History keeping its own copy of which row plays,
    so a dictation key's ``Playback.stop`` (the daemon calls the player direct,
    never through the part) leaves the row reading *Stop* and its next press
    only flips it back without playing."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    player = Playback(background=_in_line)
    part = _part(world, player)
    part.play(_stamp(EARLIER))
    redrawn: "list[str | None]" = []
    part.watch(lambda: redrawn.append(part.snapshot().playing))

    player.stop()  # what ``Dictation._begin_locked`` does

    (stream,) = card.streams
    assert stream.events == ["start", "stop", "close"]
    assert part.snapshot().playing is None
    assert redrawn == [None], "the drawing was told, and read the row as not playing"
    part.play(_stamp(EARLIER))
    assert len(card.streams) == 2, "the next press plays; it does not just flip the button"


# ---------------------------------------------------------------------------
# #543: the drawing's presses never wait for the card
# ---------------------------------------------------------------------------


class _SlowStopCard(_Card):
    """A card whose streams stop only when the test lets them: a real card's
    ``stop()`` waits for its pending buffers to be played."""

    def __init__(self) -> None:
        super().__init__()
        self.let_stop = threading.Event()

    def OutputStream(self, **kwargs: object) -> _Stream:  # noqa: N802
        made = super().OutputStream(**kwargs)
        let = self.let_stop

        def stop() -> None:
            let.wait(10)
            made.events.append("stop")

        made.stop = stop  # type: ignore[method-assign]
        return made


def _wait_for(predicate, what: str) -> None:  # noqa: ANN001
    for _ in range(5000):
        if predicate():
            return
        time.sleep(0.001)
    raise AssertionError(f"never happened: {what}")


def _returns_at_once(press, card: _SlowStopCard) -> bool:  # noqa: ANN001
    """Whether *press*, run as the GTK thread would run it, returns while the
    card's stop is still waiting."""
    pressed = threading.Thread(target=press, daemon=True)
    pressed.start()
    pressed.join(2)
    returned = not pressed.is_alive()
    card.let_stop.set()
    pressed.join(5)
    return returned


@pytest.mark.parametrize("press", ["second press", "other row", "leave history"])
def test_a_press_on_the_drawing_thread_returns_while_the_card_is_still_stopping(
    world: _World, monkeypatch: pytest.MonkeyPatch, press: str
) -> None:
    """Break it forbids: ``Playback.stop`` / the release of the previous run
    done on the caller's thread (the GTK thread), where a real card's ``stop()``
    waits for its buffers.  The stream's stop here waits for an event."""
    card = _SlowStopCard()
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: card)
    world.write(_line(EARLIER, "first"), _line(LATER, "second"))
    _keep(world, EARLIER)
    _keep(world, LATER)
    part = _part(world, Playback())  # the real thread, as the daemon builds it
    part.showing(True)
    part.play(_stamp(EARLIER))
    _wait_for(lambda: card.streams and "start" in card.streams[0].events, "the stream started")
    action = {
        "second press": lambda: part.play(_stamp(EARLIER)),
        "other row": lambda: part.play(_stamp(LATER)),
        "leave history": lambda: part.showing(False),
    }[press]

    assert _returns_at_once(action, card), "the press waited for the card's stop"


def test_the_dictations_stop_still_waits_for_a_stop_the_drawing_began(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break it forbids: a stop begun off the drawing's thread that the
    dictation's own ``stop()`` does not wait for, so the microphone opens while
    the card still sounds the recording."""
    card = _SlowStopCard()
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: card)
    world.write(_line(EARLIER, "first"))
    _keep(world, EARLIER)
    player = Playback()
    part = _part(world, player)
    part.play(_stamp(EARLIER))
    _wait_for(lambda: card.streams and "start" in card.streams[0].events, "the stream started")
    part.stop_playing()  # the drawing's press: returns, the card still stopping
    assert player.playing is None
    assert player.active, "the card has not finished stopping"

    waited = threading.Thread(target=player.stop, daemon=True)
    waited.start()
    waited.join(0.3)
    still_waiting = waited.is_alive()
    card.let_stop.set()
    waited.join(5)

    assert still_waiting, "the dictation's stop returned before the card's stop did"
    assert not player.active
    assert card.streams[0].events == ["start", "stop", "close"]


# ---------------------------------------------------------------------------
# #544: the words are on the row, and go when the next press is made
# ---------------------------------------------------------------------------


def test_the_words_of_a_failed_play_belong_to_that_row_until_the_next_press(
    world: _World, card: _Card
) -> None:
    """Break it forbids: the failure put in the part's notice line only, which
    leaves the row the user pressed unchanged (the drawn row reads
    ``HistorySnapshot.play_failure``)."""
    world.write(_line(EARLIER, "first"), _line(LATER, "second"))
    _keep(world, EARLIER)
    _keep(world, LATER)
    card.refused = OSError("no card")
    part = _part(world, Playback(background=_in_line))

    part.play(_stamp(EARLIER))

    stamp, words = part.snapshot().play_failure
    assert stamp == _stamp(EARLIER)
    assert "no card" in words
    card.refused = None
    part.play(_stamp(LATER))
    assert part.snapshot().play_failure is None, "the next press clears it"
    assert part.snapshot().playing == _stamp(LATER)


# ---------------------------------------------------------------------------
# #546: a recording that exists and cannot be read
# ---------------------------------------------------------------------------


def test_a_recording_that_exists_and_cannot_be_read_says_it_could_not_be_read(
    world: _World, card: _Card, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Break it forbids: a read failure (``PermissionError``, an ``OSError``)
    swallowed, or reported as the recording being gone or not a recording
    Tersio wrote.  The file is there, so the part's own existence check passes."""
    world.write(_line(EARLIER, "the sentence"))
    kept = _keep(world, EARLIER)
    real_open = wave.open

    def refuse_that_one(file, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        if str(file) == str(kept):
            raise PermissionError(13, "Permission denied", str(kept))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(wave, "open", refuse_that_one)
    part = _part(world, Playback(background=_in_line))

    with caplog.at_level(logging.ERROR):
        part.play(_stamp(EARLIER))

    stamp, words = part.snapshot().play_failure
    assert stamp == _stamp(EARLIER)
    assert "it could not be read" in words
    assert "Permission denied" in words
    assert "no longer there" not in words
    assert "not a recording Tersio wrote" not in words
    assert part.snapshot().playing is None
    assert card.streams == []
    assert "it could not be read" in caplog.text, "logged too"


@pytest.mark.parametrize(
    ("error", "shown", "logged"),
    [
        (
            lambda path: PermissionError(13, "Permission denied", str(path)),
            "The recording could not be played — it could not be read (Permission denied)",
            "[Errno 13] Permission denied",
        ),
        # A read that fails once the file is open names no file.
        (
            lambda path: OSError(5, "Input/output error"),
            "The recording could not be played — it could not be read (Input/output error)",
            "[Errno 5] Input/output error",
        ),
        # No short reason of the system's: only the error's own text, path and all.
        (
            lambda path: OSError(f"cannot read {path}"),
            "The recording could not be played — it could not be read",
            "cannot read ",
        ),
    ],
    ids=["refused", "names-no-file", "no-short-reason"],
)
def test_an_unreadable_recording_gives_a_short_reason_on_its_row_and_the_whole_error_in_the_log(
    world: _World,
    card: _Card,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error,  # noqa: ANN001
    shown: str,
    logged: str,
) -> None:
    """Breaks it forbids (#607): the error number or the file path in the words
    the row shows, and the path or the full error missing from the log because
    the log was written from those same words."""
    world.write(_line(EARLIER, "the sentence"))
    kept = _keep(world, EARLIER)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise error(kept)

    monkeypatch.setattr(wave, "open", refuse)
    part = _part(world, Playback(background=_in_line))

    with caplog.at_level(logging.ERROR):
        part.play(_stamp(EARLIER))

    assert part.snapshot().play_failure == (_stamp(EARLIER), shown)
    assert str(kept) in caplog.text
    assert logged in caplog.text


# ---------------------------------------------------------------------------
# #547: the trap itself
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "start",
    [
        lambda: subprocess.run(["true"], check=False),
        lambda: subprocess.Popen(["true"]),
        lambda: os.system("true"),
        lambda: os.posix_spawn("/bin/true", ["true"], {}),
        lambda: os.execv("/bin/true", ["true"]),
        lambda: os.spawnv(os.P_NOWAIT, "/bin/true", ["true"]),
        lambda: mirror.xdg_open("/nowhere"),
    ],
    ids=["run", "Popen", "system", "posix_spawn", "execv", "spawnv", "xdg_open"],
)
def test_any_start_of_another_program_fails_the_test_that_makes_it(start) -> None:  # noqa: ANN001
    """Break it forbids: a player that launched any program but the old opener
    passing every test in this file.  Each road a program can be started by
    raises under this file's autouse trap."""
    with pytest.raises(AssertionError, match="another program"):
        start()


def test_playing_a_recording_starts_no_program_or_process(world: _World, card: _Card) -> None:
    """Break it forbids: Play launching a program or process of any kind (the
    autouse trap raises inside the player, which says it on the row)."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    part = _part(world, Playback(background=_in_line))

    part.play(_stamp(EARLIER))

    assert part.snapshot().play_failure is None
    assert part.snapshot().playing == _stamp(EARLIER)
    part.stop_playing()


# ---------------------------------------------------------------------------
# #548: no Play while a dictation records
# ---------------------------------------------------------------------------


def test_play_pressed_while_a_dictation_records_plays_nothing_and_says_so_on_the_row(
    world: _World, card: _Card
) -> None:
    """Break it forbids: a recording played into the open microphone, or a
    refusal said nowhere.  The part asks the daemon's one ``RecordingState``."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    recording = RecordingState()
    recording.set_running(True)
    part = _part(world, Playback(background=_in_line), recording)

    part.play(_stamp(EARLIER))

    assert card.streams == []
    snap = part.snapshot()
    assert snap.playing is None
    assert snap.play_failure == (_stamp(EARLIER), history_window.PLAY_WHILE_RECORDING)
    assert "dictation is recording" in snap.play_failure[1]


def test_play_works_again_when_the_dictation_is_over_and_the_refusal_goes(
    world: _World, card: _Card
) -> None:
    """Break it forbids: a refusal that outlives the dictation, or a part that
    read the state once and keeps refusing."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    recording = RecordingState()
    recording.set_running(True)
    part = _part(world, Playback(background=_in_line), recording)
    part.play(_stamp(EARLIER))

    recording.set_running(False)
    part.play(_stamp(EARLIER))

    assert len(card.streams) == 1
    snap = part.snapshot()
    assert snap.playing == _stamp(EARLIER)
    assert snap.play_failure is None


# ---------------------------------------------------------------------------
# #554: the refusal goes by itself when the recording ends
# ---------------------------------------------------------------------------


def test_the_refusal_goes_by_itself_when_the_dictation_that_caused_it_ends(
    world: _World, card: _Card
) -> None:
    """Break it forbids: the refusal outlives the recording — the row goes on
    saying a dictation is recording after it has ended, until the next press.
    The expected value is written from the ticket: no failure on the row, and
    the window told so it draws again."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    recording = RecordingState()
    recording.set_running(True)
    part = _part(world, Playback(background=_in_line), recording)
    told: "list[str]" = []
    part.watch(lambda: told.append("changed"))
    part.play(_stamp(EARLIER))
    assert part.snapshot().play_failure is not None
    told.clear()

    recording.set_running(False)

    assert part.snapshot().play_failure is None
    assert told, "the window must be told, or the row is not drawn again"


def test_the_end_of_a_recording_leaves_an_unrelated_play_failure_in_place(
    world: _World, card: _Card
) -> None:
    """Break it forbids: the end of a recording wipes an unrelated failure — a
    listener that clears every failure, so "The recording could not be played"
    disappears because some dictation ended."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    card.refused = OSError("no card")
    recording = RecordingState()
    part = _part(world, Playback(background=_in_line), recording)
    part.play(_stamp(EARLIER))
    before = part.snapshot().play_failure
    assert before is not None and "no card" in before[1]
    recording.set_running(True)

    recording.set_running(False)

    assert part.snapshot().play_failure == before


# ---------------------------------------------------------------------------
# #550: no Play while a dictation begins; behaviour around a started one is as before
# ---------------------------------------------------------------------------

GOLDEN_AROUND_A_STARTED_DICTATION = (
    Path(__file__).parent / "goldens" / "550-play-around-a-started-dictation.txt"
)


def _play_around_a_started_dictation(
    world: _World, card: _Card, monkeypatch: pytest.MonkeyPatch
) -> str:
    """One line per *Play* press around a dictation whose microphone opens at
    once, written from what the part showed: the refusal's words, or that a
    stream opened.  The dictation is the daemon's real ``Dictation`` and the
    part and the dictation share one ``RecordingState``."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    recording = RecordingState()
    player = Playback(background=_in_line)
    part = _part(world, player, recording)
    dictation, _, _, _, fake_process = _dictation(recording=recording, playback=player)
    monkeypatch.setattr(pipeline, "process", fake_process)
    lines: "list[str]" = []

    def press(what: str) -> None:
        streams = len(card.streams)
        part.play(_stamp(EARLIER))
        failure = part.snapshot().play_failure
        if failure is not None:
            lines.append(f"{what}: refused, the row says: {failure[1]}")
        elif len(card.streams) == streams + 1:
            lines.append(f"{what}: a stream opened")
        else:
            lines.append(f"{what}: nothing happened")

    async def drive() -> None:
        await dictation.on_gesture(CLEANED_KEY, Gesture.START)
        press("Play while the dictation records")
        await dictation.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)
        press("Play after the dictation ended")

    asyncio.run(drive())
    return "\n".join(lines) + "\n"


def test_play_around_a_dictation_that_started_is_as_it_was_before_550(
    world: _World, card: _Card, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A guard, not evidence of a change: box 3 of #550 says that after a
    successful start *Play* is refused while the dictation records and accepted
    after it ends.  The whole sequence, driven through the daemon's real
    ``Dictation``, is compared to the output the base (before #550) wrote to
    ``tests/goldens/550-play-around-a-started-dictation.txt``.  The break it
    catches is the new state refusing too much (a *Play* refused after the
    dictation ended) or too little (accepted while it records)."""
    got = _play_around_a_started_dictation(world, card, monkeypatch)

    assert got == GOLDEN_AROUND_A_STARTED_DICTATION.read_text()


class _OpeningMicrophone(FakeRecorder):
    """A recorder whose ``start`` is the microphone opening: it says it has
    begun (``opening``), waits until the test lets it go (``let_it_finish``),
    and then succeeds or raises the error it was given."""

    def __init__(self, start_error: "Exception | None" = None) -> None:
        super().__init__()
        self._error_when_it_ends = start_error
        self.opening = threading.Event()
        self.let_it_finish = threading.Event()

    def start(self) -> None:
        self.opening.set()
        assert self.let_it_finish.wait(timeout=10), "the test never let the microphone finish"
        if self._error_when_it_ends is not None:
            raise self._error_when_it_ends
        self.starts += 1


async def _until_the_microphone_is_opening(recorder: _OpeningMicrophone) -> None:
    for _ in range(5000):
        if recorder.opening.is_set():
            return
        await asyncio.sleep(0.001)
    raise AssertionError("the dictation never reached the microphone")


def test_play_pressed_while_the_microphone_is_opening_opens_no_stream_and_says_so_on_the_row(
    world: _World, card: _Card, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break it forbids (#550): the state going up only after ``Recorder.start``
    returned, so a *Play* pressed while the microphone opens plays into it.
    *Play* is pressed only while ``Recorder.start`` blocks, which is after the
    player's stop; the window before the stop is the next test's.  The microphone here is held open by an
    event and *Play* is pressed while it is; the expected values are the
    ticket's: no stream, and the existing recording-in-progress words on the
    row."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    recording = RecordingState()
    player = Playback(background=_in_line)
    part = _part(world, player, recording)
    recorder = _OpeningMicrophone()
    dictation, *_ = _dictation(recording=recording, playback=player, recorder=recorder)
    seen: dict = {}

    async def drive() -> None:
        began = asyncio.ensure_future(dictation.on_gesture(CLEANED_KEY, Gesture.START))
        await _until_the_microphone_is_opening(recorder)
        part.play(_stamp(EARLIER))
        seen["streams"] = len(card.streams)
        seen["failure"] = part.snapshot().play_failure
        seen["playing"] = part.snapshot().playing
        recorder.let_it_finish.set()
        await began

    asyncio.run(drive())

    assert seen["streams"] == 0
    assert seen["playing"] is None
    assert seen["failure"] == (_stamp(EARLIER), "A dictation is recording, so Play waits. Press it again when it is done.")


def test_play_works_again_after_a_dictation_whose_microphone_would_not_open(
    world: _World, card: _Card, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break it forbids (#550): a failed start (``RecorderError``) that leaves
    the beginning state raised, so *Play* stays refused for ever and the row
    keeps saying a dictation is recording.  *Play* is pressed once during the
    opening (refused), the start then fails, and the row must have no refusal
    and *Play* pressed again must open a stream."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    recording = RecordingState()
    player = Playback(background=_in_line)
    part = _part(world, player, recording)
    recorder = _OpeningMicrophone(start_error=RecorderError("no card"))
    dictation, *_ = _dictation(recording=recording, playback=player, recorder=recorder)
    seen: dict = {}

    async def drive() -> None:
        began = asyncio.ensure_future(dictation.on_gesture(CLEANED_KEY, Gesture.START))
        await _until_the_microphone_is_opening(recorder)
        part.play(_stamp(EARLIER))
        seen["during"] = part.snapshot().play_failure
        recorder.let_it_finish.set()
        await began
        seen["after_the_failure"] = part.snapshot().play_failure
        part.play(_stamp(EARLIER))
        seen["streams"] = len(card.streams)
        seen["playing"] = part.snapshot().playing

    asyncio.run(drive())

    assert seen["during"] is not None, "the refusal during the opening is the other test's box"
    assert seen["after_the_failure"] is None
    assert seen["streams"] == 1
    assert seen["playing"] == _stamp(EARLIER)


class _SlowFocus:
    """A focus reader whose ``current`` waits until the test lets it answer.
    It stands for the focus read at the top of ``Dictation._begin_locked``,
    which comes before the player's stop."""

    def __init__(self) -> None:
        self.reading = asyncio.Event()
        self.let_it_answer = asyncio.Event()

    async def start(self) -> bool:
        return True

    async def close(self) -> None:
        return None

    async def current(self):  # noqa: ANN201
        self.reading.set()
        await self.let_it_answer.wait()
        return None

    async def bring_forward(self, window):  # noqa: ANN001, ANN201
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN201
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


def test_play_pressed_while_the_focus_is_read_before_the_players_stop_opens_no_stream_and_says_so_on_the_row(
    world: _World, card: _Card, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Break it forbids (#550, #565): the beginning being raised only after the
    player's stop (for instance just above ``Recorder.start``), so a *Play*
    pressed after the stop and before the microphone opens starts a stream the
    stop has already passed.  The dictation is held at the focus read, which
    comes before the stop; *Play* is pressed there, and the expected values are
    the ticket's: no stream, and the recording-in-progress words on the row."""
    world.write(_line(EARLIER, "the sentence"))
    _keep(world, EARLIER)
    recording = RecordingState()
    player = Playback(background=_in_line)
    part = _part(world, player, recording)
    focus = _SlowFocus()
    dictation, *_ = _dictation(recording=recording, playback=player, focus=focus)
    seen: dict = {}

    async def drive() -> None:
        began = asyncio.ensure_future(dictation.on_gesture(CLEANED_KEY, Gesture.START))
        await asyncio.wait_for(focus.reading.wait(), timeout=10)
        part.play(_stamp(EARLIER))
        seen["streams"] = len(card.streams)
        seen["failure"] = part.snapshot().play_failure
        seen["playing"] = part.snapshot().playing
        focus.let_it_answer.set()
        await began

    asyncio.run(drive())

    assert seen["streams"] == 0
    assert seen["playing"] is None
    assert seen["failure"] == (_stamp(EARLIER), "A dictation is recording, so Play waits. Press it again when it is done.")
