"""Ticket #514: a dictation key's press stops a playing recording first.

The History's player and the dictation share one object, built in
:func:`tersio.daemon._serve`.  A press of a dictation key stops it before the
speaker is woken (``Sounds.wake``) and before the microphone opens, so the
microphone never hears the recording.  The mark key does not stop it.

These tests start a real ``run()`` with the whole desktop replaced
(``tests/test_tray_in_the_daemon.py``'s harness: ``fake_detect``, no window, no
overlay, no box) and press the key on the dictation it built.  The sound card is
the stand-in of ``tests/test_history_playback.py``, put at the walled seam.
"""
from __future__ import annotations

import asyncio
import wave
from pathlib import Path

import numpy as np
import pytest

from test_daemon import CLEANED_KEY, _dictation
from test_tray_in_the_daemon import (
    MARK_KEY,
    RAW_KEY,
    TRANSLATE_KEY,
    _run_until_the_icon_is_up,
)
from tests.test_history_playback import _Card
from tersio import daemon, sounds
from tersio.playback import Playback
from tersio.shortcuts import PRESS, Gesture


def _recording(path: Path) -> Path:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(np.arange(1000, dtype="<i2").tobytes())
    return path


async def _until(predicate) -> None:  # noqa: ANN001
    for _ in range(5000):
        if predicate():
            return
        await asyncio.sleep(0.001)
    raise AssertionError("the recording never began to play")


def test_the_one_player_the_daemon_builds_is_the_historys_and_the_dictations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Break it forbids: two players, so a key press stops one the history is
    not using (``HistoryPart`` and ``Dictation`` each building their own)."""
    seen: dict = {}

    async def look(started) -> None:  # noqa: ANN001
        seen["history"] = started.windows[0][1]["history"]._player  # noqa: SLF001
        seen["dictation"] = started.dictations[0]._playback  # noqa: SLF001

    _run_until_the_icon_is_up(monkeypatch, look)

    assert isinstance(seen["history"], Playback)
    assert seen["history"] is seen["dictation"]


def test_the_history_asks_the_one_recording_state_the_dictation_writes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Break it forbids: a second copy of whether a dictation records (the part
    given a state of its own), which would never say true."""
    seen: dict = {}

    async def look(started) -> None:  # noqa: ANN001
        seen["history"] = started.windows[0][1]["history"]._recording  # noqa: SLF001
        seen["dictation"] = started.dictations[0].recording

    _run_until_the_icon_is_up(monkeypatch, look)

    assert seen["history"] is not None
    assert seen["history"] is seen["dictation"]


@pytest.mark.parametrize("key", [CLEANED_KEY, RAW_KEY, TRANSLATE_KEY])
def test_a_dictation_key_stops_playback_before_the_speaker_is_woken_and_the_microphone_opens(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, key: str
) -> None:
    """Break it forbids: stopping after the microphone opened, or not at all.
    The order is read from one list the card, the speaker and the microphone
    all write to."""
    card = _Card()
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: card)
    order: list[str] = []
    real_wake = sounds.Sounds.wake

    class Wakes(sounds.Sounds):
        def wake(self) -> None:
            order.append("wake")
            real_wake(self)

    monkeypatch.setattr(daemon, "Sounds", Wakes)

    async def press(started) -> None:  # noqa: ANN001
        dictation = started.dictations[0]
        dictation._playback.play(  # noqa: SLF001
            "row", _recording(tmp_path / "kept.wav"), lambda *_: None
        )
        await _until(lambda: card.streams and "start" in card.streams[0].events)
        card.log = order  # from here the card writes into the shared order
        recorder = started.recorders[0]
        real_start = recorder.start

        def opens_the_microphone() -> None:
            order.append("microphone")
            real_start()

        recorder.start = opens_the_microphone
        await dictation.on_gesture(key, Gesture.START)

    _run_until_the_icon_is_up(monkeypatch, press)

    # The wake also opens the faint stream on the sounds' own thread, whose
    # lines come between; only the first of each of the three is the question.
    assert order.index("stop") < order.index("wake") < order.index("microphone"), order
    assert card.streams[0].events == ["start", "stop", "close"]


def test_the_mark_key_does_not_stop_playback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Break it forbids: the thumbs-down key stopping the History's recording
    (it opens no microphone, so it has no reason to)."""
    card = _Card()
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: card)
    seen: dict = {}

    async def press(started) -> None:  # noqa: ANN001
        dictation = started.dictations[0]
        dictation._playback.play(  # noqa: SLF001
            "row", _recording(tmp_path / "kept.wav"), lambda *_: None
        )
        await _until(lambda: card.streams and "start" in card.streams[0].events)
        await dictation.on_gesture(MARK_KEY, PRESS)
        seen["playing"] = dictation._playback.playing  # noqa: SLF001

    _run_until_the_icon_is_up(monkeypatch, press)

    assert seen["playing"] == "row"
    assert card.streams[0].events == ["start"], "never stopped or closed"


def test_a_dictation_with_nothing_playing_opens_the_microphone_as_before() -> None:
    """A guard, not evidence of a change: with nothing playing the dictation's
    begin path opens the microphone as it always did.  The break it catches is
    the stop step getting in the way (raising, or waiting) when no recording
    plays; it cannot tell whether a stop was asked for, which the tests above
    hold."""
    obj, parts, _, _, _ = _dictation(playback=Playback(background=lambda work: work()))

    asyncio.run(obj.on_gesture(CLEANED_KEY, Gesture.START))

    assert parts["recorder"].starts == 1
