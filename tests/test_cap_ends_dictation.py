"""A dictation that reaches the ten-minute cap ends there (GitHub issue #241).

Until this ticket the cap stopped the recording growing and said so in one
WARNING line, while the sign on screen went on saying *Listening* until the
key's release or the lost-release timer, thirty seconds later, ended the
dictation.  Nicklas decided on 2026-10-02 that the dictation ends at the cap:
the sign then never says something untrue, and the box appearing is itself the
sign that it stopped.

Two halves are driven here.  The recorder's half against the fake sound card
``tests/test_audio.py`` already uses: the cap is told to a listener, once per
recording, on the audio thread and outside ``_frames_lock``.  The daemon's half
against a real ``Dictation`` with the fakes ``tests/test_lost_release.py``
already uses, with the cap fired from a thread of its own the way the audio
thread fires it.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from pathlib import Path

import pytest

from test_audio import FakeSoundDevice, _installed, fake_sd  # noqa: F401
from test_lost_release import (
    CLEANED_KEY,
    FakePortal,
    FakePresenter,
    FakeRecorder,
    _dictation,
    _never_the_real_log,  # noqa: F401  (autouse fixture, reused by import)
)
from tersio import daemon, pipeline
from tersio.audio import CapSignal, Recorder
from tersio.config import Config
from tersio.desktop.kde import SCREEN_LOCK_INTERFACES
from tersio.lostrelease import LostReleaseWatch
from tersio.present import Delivered, FinishedDictation
from tersio.shortcuts import START_GENERATION, Gesture

SPOKEN = "everything said in the first ten minutes"


# ---------------------------------------------------------------------------
# The fakes
# ---------------------------------------------------------------------------

class FakeClipboard:
    """The delivery's one door the clipboard-only road uses."""

    def __init__(self) -> None:
        self.copied: list[str] = []

    async def copy(self, text: str) -> None:
        self.copied.append(text)


class GestureListener:
    """The listener's half that matters here: one real gesture machine per key.

    A fake that only recorded resets could not show what the user's late
    release *does*; the gesture machine is what decides that.
    """

    def __init__(self) -> None:
        self.gestures: dict[str, Gesture] = {CLEANED_KEY: Gesture()}

    def reset(self, shortcut_id: str, generation: "int | None" = None) -> None:
        self.gestures[shortcut_id].reset(generation)


def _delivering(calls: list[dict]):  # noqa: ANN202
    """A pipeline that hands one sentence to the presenter it was given."""

    async def process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        calls.append({"audio": audio, "mode": mode, **kwargs})
        await kwargs["presenter"].present(FinishedDictation(text=SPOKEN, mode=mode))
        return "delivered"

    return process


def _capped_dictation(monkeypatch: pytest.MonkeyPatch, **overrides):  # noqa: ANN003, ANN202
    cap = CapSignal()
    calls: list[dict] = []
    obj, parts, _, _, _ = _dictation(cap=cap, **overrides)
    monkeypatch.setattr(pipeline, "process", _delivering(calls))
    return obj, parts, cap, calls


def _fire_from_the_audio_thread(cap: CapSignal) -> None:
    """The cap is noticed on PortAudio's thread, never on the event loop."""
    thread = threading.Thread(target=cap.fire)
    thread.start()
    thread.join(timeout=5)


async def _until(condition, *, timeout: float = 5.0) -> None:  # noqa: ANN001
    """Wait for something a task on the loop will do, never for a fixed time."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("waited and it never happened")
        await asyncio.sleep(0.01)


async def _settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0.01)


# ---------------------------------------------------------------------------
# The recorder tells the cap, once, outside its lock
# ---------------------------------------------------------------------------

def test_the_recorder_tells_the_cap_once_per_recording_outside_its_lock(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    """On the audio thread, and never inside ``_frames_lock``.

    The listener crosses to the event loop; a crossing made under the lock
    would be latency charged to the next dictation's start, the reason the
    WARNING is already logged outside it.
    """
    told: list[bool] = []
    rec: Recorder

    def listener() -> None:
        told.append(rec._frames_lock.locked())  # noqa: SLF001

    rec = Recorder(max_seconds=2 / 16_000, on_cap=listener)
    rec.start()
    for _ in range(10):
        _installed(fake_sd).deliver([0.1])
    rec.stop()
    assert told == [False]

    rec.start()
    for _ in range(10):
        _installed(fake_sd).deliver([0.1])
    rec.stop()
    assert told == [False, False], "the second recording's cap was never told"


def test_a_cap_listener_that_raises_does_not_stop_the_microphone(
    fake_sd: FakeSoundDevice,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The callback runs inside PortAudio, where an exception is a dead stream."""

    def listener() -> None:
        raise RuntimeError("the loop has gone")

    rec = Recorder(max_seconds=2 / 16_000, on_cap=listener)
    rec.start()
    with caplog.at_level(logging.ERROR, logger="tersio.audio"):
        for _ in range(5):
            _installed(fake_sd).deliver([0.1])
    assert rec.stop() is not None
    assert "the loop has gone" in caplog.text


# ---------------------------------------------------------------------------
# The dictation ends at the cap
# ---------------------------------------------------------------------------

def test_a_dictation_past_the_cap_ends_and_is_delivered_without_a_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, cap, calls = _capped_dictation(monkeypatch)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        _fire_from_the_audio_thread(cap)
        await _until(lambda: calls)
        await _settle()

    asyncio.run(drive())
    assert parts["recorder"].stops == 1
    assert len(calls) == 1
    presenter: FakePresenter = parts["presenter"]
    assert presenter.presented == [SPOKEN]
    # The sign leaves *Listening* the moment the dictation ends.
    assert presenter.states == ["listening", "transcribing"]


def test_with_pasting_on_a_capped_dictation_is_not_pasted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The key may still be held at the cap, so this is a stranded ending."""
    cfg = Config._defaults()
    cfg.paste_into_focused_window = True
    clipboard = FakeClipboard()
    obj, parts, cap, calls = _capped_dictation(
        monkeypatch, cfg=cfg, delivery=clipboard
    )

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        _fire_from_the_audio_thread(cap)
        await _until(lambda: calls)
        await _settle()

    asyncio.run(drive())
    presenter: FakePresenter = parts["presenter"]
    assert presenter.presented == [], "the pasting presenter was handed the text"
    assert clipboard.copied == [SPOKEN]
    assert presenter.states[-1] == "ended"


def test_a_release_after_the_cap_ending_starts_ends_and_delivers_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A held key at ten minutes: its release arrives after the dictation is over."""
    obj, parts, cap, calls = _capped_dictation(monkeypatch)
    listener = GestureListener()
    obj.attach(listener)
    gesture = listener.gestures[CLEANED_KEY]

    async def deliver(action: "str | None") -> None:
        if action is None:
            return
        token = START_GENERATION.set(gesture.generation)
        try:
            await obj.on_gesture(CLEANED_KEY, action)
        finally:
            START_GENERATION.reset(token)

    async def drive() -> list["str | None"]:
        await deliver(gesture.pressed(0.0))
        _fire_from_the_audio_thread(cap)
        await _until(lambda: calls)
        await _settle()
        late = gesture.released(605.0)
        await deliver(late)
        await _settle()
        return [late]

    late = asyncio.run(drive())
    assert late == [None], "the late release still meant something"
    assert parts["recorder"].starts == 1
    assert parts["recorder"].stops == 1
    assert len(calls) == 1


def test_a_capped_dictation_is_ended_once_when_the_timer_fires_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cap and the lost-release timer, both speaking about one recording.

    The timer here is the real :class:`LostReleaseWatch`, shortened so it fires
    while the cap's ending is still in the pipeline.
    """
    portal = FakePortal()
    watch = LostReleaseWatch(portal, interfaces=SCREEN_LOCK_INTERFACES, after_s=0.05)
    obj, parts, cap, calls = _capped_dictation(monkeypatch, watch=watch)
    in_pipeline = asyncio.Event()
    let_go = asyncio.Event()
    delivering = _delivering(calls)

    async def slow(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        in_pipeline.set()
        await let_go.wait()
        return await delivering(audio, mode, **kwargs)

    monkeypatch.setattr(pipeline, "process", slow)

    async def drive() -> None:
        await watch.start(obj.end_stranded)
        await obj.on_gesture(CLEANED_KEY, "start")
        _fire_from_the_audio_thread(cap)
        await asyncio.wait_for(in_pipeline.wait(), timeout=5)
        await asyncio.sleep(0.2)  # the timer's moment comes and goes
        let_go.set()
        await _until(lambda: calls)
        await _settle()

    asyncio.run(drive())
    assert parts["recorder"].stops == 1
    assert len(calls) == 1


def test_a_cap_arriving_after_the_timer_ended_the_dictation_ends_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other order: the cap's crossing is late, and the recording is over.

    Reaching this order for real needs the cap's crossing to wait longer than
    the lost-release timer, so this is a guard on a practically unreachable
    order.
    """
    obj, parts, cap, calls = _capped_dictation(monkeypatch)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        since = obj._recording_since  # noqa: SLF001
        await obj.end_stranded("no release arrived in 630 s", CLEANED_KEY, since)
        _fire_from_the_audio_thread(cap)
        await _settle()

    asyncio.run(drive())
    assert parts["recorder"].stops == 1
    assert len(calls) == 1


def test_a_cap_from_an_earlier_recording_never_ends_a_later_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cap told while recording A is crossing must not land on recording B."""
    obj, parts, cap, calls = _capped_dictation(monkeypatch)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        loop = asyncio.get_running_loop()
        # Held: the crossing is queued but the loop has not run it yet.
        held: list = []
        real = loop.call_soon_threadsafe
        monkeypatch.setattr(
            loop, "call_soon_threadsafe", lambda *a, **k: held.append((a, k))
        )
        _fire_from_the_audio_thread(cap)
        monkeypatch.setattr(loop, "call_soon_threadsafe", real)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_TOGGLE)
        await obj.on_gesture(CLEANED_KEY, "start")
        for args, kwargs in held:
            real(*args, **kwargs)
        await _settle()

    asyncio.run(drive())
    assert parts["recorder"].starts == 2
    assert parts["recorder"].stops == 1, "the later recording was ended by A's cap"
    assert obj._recording_for == CLEANED_KEY  # noqa: SLF001


def test_the_log_line_says_it_ended_at_the_cap(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """And does not say its key lost a release, which is not what happened."""
    obj, parts, cap, calls = _capped_dictation(monkeypatch)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        _fire_from_the_audio_thread(cap)
        await _until(lambda: calls)
        await _settle()

    with caplog.at_level(logging.INFO, logger="tersio.daemon"):
        asyncio.run(drive())
    lines = [r.getMessage() for r in caplog.records if r.name == "tersio.daemon"]
    assert any("ended at the cap" in line for line in lines), lines
    assert not any("never reported its release" in line for line in lines), lines
    said = parts["notifier"].said
    assert any("limit" in m for m in said), said
    assert not any("never reported a release" in m for m in said), said


# ---------------------------------------------------------------------------
# The wiring in the daemon
# ---------------------------------------------------------------------------

def test_the_daemon_hands_the_recorder_and_the_dictation_one_cap() -> None:
    """Built apart, they would each hold a cap the other never hears.

    Read as text, the way ``tests/test_what_the_user_sees.py`` checks that the
    box and the mark hotkey share one marker: driving ``_serve`` far enough to
    see it would build every desktop collaborator for one assignment.
    """
    source = (Path(daemon.__file__)).read_text(encoding="utf-8")
    made = re.findall(r"^\s+(\w+) = CapSignal\(\)", source, re.MULTILINE)
    assert len(made) == 1, made
    name = made[0]
    assert re.search(rf"Recorder\([^)]*on_cap={name}\.fire", source), (
        "the recorder is not told the daemon's cap"
    )
    assert re.search(rf"Dictation\([^)]*\bcap={name}\b", source), (
        "the dictation does not listen to the daemon's cap"
    )
