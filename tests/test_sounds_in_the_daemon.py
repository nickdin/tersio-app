"""Where the start and stop sounds fire in a dictation (GitHub issue #31).

The start sound fires when the readiness gate passes, never when the hotkey
arrives — otherwise silence after a press no longer separates "hotkey dead"
from "hotkey alive, microphone dead".  The stop sound fires the moment the
recording ends and processing begins.  These tests drive
:class:`tersio.daemon.Dictation` with the fakes ``tests/test_daemon.py``
uses, and one reads the daemon as text to keep the start sound behind the
gate.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from test_daemon import CLEANED_KEY, RAW_KEY, FakeRecorder, SilentRecorder, _dictation
from tersio import daemon, pipeline, sounds
from tersio.audio import RecorderError
from tersio.config import Config
from tersio.shortcuts import Gesture


class _Played:
    """Stands where :class:`tersio.sounds.Sounds` would be, and only counts."""

    def __init__(self) -> None:
        self.order: list[str] = []
        # The silent half — waking the speaker and letting it sleep — kept
        # apart from the tones so the tests about tones read only tones.
        self.awake: list[str] = []

    def wake(self) -> None:
        self.awake.append("wake")

    def start(self) -> None:
        self.order.append("start")

    def stop(self) -> None:
        self.order.append("stop")

    def rest(self) -> None:
        self.awake.append("rest")


def _drive(obj, *gestures) -> None:  # noqa: ANN001
    async def go() -> None:
        for key, gesture in gestures:
            await obj.on_gesture(key, gesture)

    asyncio.run(go())


def test_a_dictation_plays_the_start_sound_then_the_stop_sound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    played = _Played()
    obj, _, _, _, fake_process = _dictation(sounds=played)
    monkeypatch.setattr(pipeline, "process", fake_process)

    _drive(obj, (CLEANED_KEY, Gesture.START), (CLEANED_KEY, Gesture.STOP_HOLD))

    assert played.order == ["start", "stop"]


def test_a_microphone_that_would_not_open_plays_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 1: silence after a press means the hotkey or the microphone
    is dead, and the card says which.  A start sound here would be a lie."""
    played = _Played()
    recorder = FakeRecorder(start_error=RecorderError("no microphone"))
    obj, parts, _, _, fake_process = _dictation(sounds=played, recorder=recorder)
    monkeypatch.setattr(pipeline, "process", fake_process)

    _drive(obj, (CLEANED_KEY, Gesture.START))

    assert played.order == []
    assert parts["notifier"].said  # the card still names the failure


def test_a_dictation_wakes_the_speaker_once_and_lets_the_stop_sound_close_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The speaker is woken at the press; ``Sounds.stop`` lets it sleep again
    after the stop tone, so the daemon has nothing more to close."""
    played = _Played()
    obj, _, _, _, fake_process = _dictation(sounds=played)
    monkeypatch.setattr(pipeline, "process", fake_process)

    _drive(obj, (CLEANED_KEY, Gesture.START), (CLEANED_KEY, Gesture.STOP_HOLD))

    assert played.awake == ["wake"]


def test_a_microphone_that_would_not_open_lets_the_speaker_sleep_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No recording means no stop sound to close the faint stream, so the
    refusal closes it, or the speaker would be kept awake until quit."""
    played = _Played()
    recorder = FakeRecorder(start_error=RecorderError("no microphone"))
    obj, _, _, _, fake_process = _dictation(sounds=played, recorder=recorder)
    monkeypatch.setattr(pipeline, "process", fake_process)

    _drive(obj, (CLEANED_KEY, Gesture.START))

    assert played.awake == ["wake", "rest"]


def test_a_recorder_that_raises_something_else_still_lets_the_speaker_sleep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    played = _Played()
    recorder = FakeRecorder(start_error=RuntimeError("a defect in the recorder"))
    obj, _, _, _, fake_process = _dictation(sounds=played, recorder=recorder)
    monkeypatch.setattr(pipeline, "process", fake_process)

    with pytest.raises(RuntimeError):
        _drive(obj, (CLEANED_KEY, Gesture.START))

    assert played.awake == ["wake", "rest"]


def test_a_recording_that_could_not_be_closed_still_plays_the_stop_sound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 2: the recording ended either way; the sound says so."""
    played = _Played()
    recorder = FakeRecorder(stop_error=RecorderError("could not close"))
    obj, _, _, calls, fake_process = _dictation(sounds=played, recorder=recorder)
    monkeypatch.setattr(pipeline, "process", fake_process)

    _drive(obj, (CLEANED_KEY, Gesture.START), (CLEANED_KEY, Gesture.STOP_HOLD))

    assert played.order == ["start", "stop"]
    assert calls == []  # nothing reached the pipeline, as before


def test_a_finish_from_the_other_key_plays_the_stop_sound_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GitHub issue #279's ending is a stop like any other, and no second
    recording starts, so no second start sound either."""
    played = _Played()
    obj, _, _, _, fake_process = _dictation(sounds=played)
    monkeypatch.setattr(pipeline, "process", fake_process)

    _drive(obj, (CLEANED_KEY, Gesture.START), (RAW_KEY, Gesture.START))

    assert played.order == ["start", "stop"]


def test_a_finish_from_the_tray_plays_the_stop_sound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 2: the tray's *Finish the dictation* (#279) is a stop too."""
    played = _Played()
    obj, _, _, _, fake_process = _dictation(sounds=played)
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def go() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.finish_from_tray()

    asyncio.run(go())
    assert played.order == ["start", "stop"]


def test_a_cap_ending_plays_the_stop_sound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 2: the ten-minute cap (#241) ends the recording, so it sounds."""
    played = _Played()
    obj, _, _, _, fake_process = _dictation(sounds=played)
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def go() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.end_at_cap(CLEANED_KEY, obj._recording_since)  # noqa: SLF001

    asyncio.run(go())
    assert played.order == ["start", "stop"]


def test_an_empty_recording_still_plays_the_stop_sound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 2: the recording did end, whatever it held."""
    played = _Played()
    obj, _, _, _, fake_process = _dictation(sounds=played, recorder=SilentRecorder())
    monkeypatch.setattr(pipeline, "process", fake_process)

    _drive(obj, (CLEANED_KEY, Gesture.START), (CLEANED_KEY, Gesture.STOP_HOLD))

    assert played.order == ["start", "stop"]


def test_a_dictation_built_without_sounds_plays_nothing_and_still_dictates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pattern every shared object in ``Dictation`` follows: built without
    one, it dictates and tells nobody."""
    seen: list[str] = []
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: _Card(seen))
    obj, _, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    _drive(obj, (CLEANED_KEY, Gesture.START), (CLEANED_KEY, Gesture.STOP_HOLD))

    assert len(calls) == 1
    assert seen == []


class _Card:
    def __init__(self, seen: list[str]) -> None:
        self._seen = seen

    def play(self, data, samplerate) -> None:  # noqa: ANN001
        self._seen.append("play")


# ---------------------------------------------------------------------------
# The order is load-bearing, so it is read off the source
# ---------------------------------------------------------------------------

def _method_source(name: str) -> str:
    source = Path(daemon.__file__).read_text(encoding="utf-8")
    match = re.search(
        rf"\n    (?:async )?def {name}\(.*?(?=\n    (?:async )?def |\nclass |\Z)",
        source,
        re.DOTALL,
    )
    assert match is not None, f"Dictation.{name} not found"
    return match.group(0)


def test_the_start_sound_is_played_only_after_the_recorder_started() -> None:
    """Criterion 1, as a wall: the gate is ``Recorder.start`` returning.

    The sound's one call in ``_begin_locked`` must come after the recorder's
    ``start`` and after the ``except`` that catches its refusal, so a
    microphone that never opened never gets a sound.
    """
    begin = _method_source("_begin_locked")
    recorder_start = begin.index("self._recorder.start")
    sound_starts = [m.start() for m in re.finditer(r"self\._sounds\.start\(\)", begin)]
    assert len(sound_starts) == 1, "exactly one start sound per recording"
    assert sound_starts[0] > recorder_start
    assert sound_starts[0] > begin.index("except RecorderError")
    assert sound_starts[0] > begin.index("self._reset(shortcut_id)")

    source = Path(daemon.__file__).read_text(encoding="utf-8")
    assert source.count("self._sounds.start()") == 1, (
        "the start sound is played in _begin_locked and nowhere else"
    )


def test_the_speaker_is_woken_before_the_microphone_is_asked_to_open() -> None:
    """The wake is silent, so it may come before the gate; it must, because
    the speaker takes longer to wake (about 170 ms, measured on the laptop
    2026-10-31) than the microphone takes to open (about 90 ms)."""
    begin = _method_source("_begin_locked")
    wakes = [m.start() for m in re.finditer(r"self\._sounds\.wake\(\)", begin)]
    assert len(wakes) == 1
    assert wakes[0] < begin.index("self._recorder.start")
    assert "self._sounds.rest()" in begin

    source = Path(daemon.__file__).read_text(encoding="utf-8")
    assert source.count("self._sounds.wake()") == 1


def test_the_stop_sound_is_played_once_the_recorder_was_asked_to_stop() -> None:
    """Criterion 2: after the recorder's ``stop`` — whether or not it raised —
    and before anything that could decide the dictation is lost or run the
    pipeline."""
    stop = _method_source("_stop")
    sound_stops = [m.start() for m in re.finditer(r"self\._sounds\.stop\(\)", stop)]
    assert len(sound_stops) == 1, "exactly one stop sound per recording"
    assert sound_stops[0] > stop.index("self._recorder.stop")
    assert sound_stops[0] < stop.index("if lost is not None")
    assert sound_stops[0] < stop.index("self._finish(")

    source = Path(daemon.__file__).read_text(encoding="utf-8")
    assert source.count("self._sounds.stop()") == 1


def test_the_daemon_builds_the_sounds_from_the_setting() -> None:
    """``run()`` hands ``Dictation`` a ``Sounds`` made from ``cfg.sounds`` —
    a setting that is read and never handed over is a setting that does
    nothing (``docs/internals/prompts-and-routing.md``, on ``allowed_languages``)."""
    source = Path(daemon.__file__).read_text(encoding="utf-8")
    assert "Sounds(enabled=cfg.sounds)" in source
    assert re.search(r"Dictation\((?:.|\n)*?sounds=sounds,", source), (
        "the Sounds built from the setting never reach the Dictation"
    )
    assert Config._defaults().sounds is True  # noqa: SLF001 — the field exists
