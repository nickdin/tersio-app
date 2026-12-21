"""The sequencing the daemon owns: one microphone, one dictation at a time.

Everything the daemon holds together is faked here.  What is left is the part
that could not be tested anywhere else, because it only exists once several hotkeys
share one microphone: what happens when the second key is pressed while the
first is still recording, and what the pipeline is handed when the dictation
ends.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from cleanupsources import FakeCleanupSource, always, source_from
from tersio import audiostore, daemon, emplog, pipeline, shortcuts, tray, verdict
from tersio.desktop import portal_hotkeys
from tersio.audio import RecorderError
from tersio.cleanup import CleanupUnavailable, CredentialError
from tersio.config import Config, Profile
from tersio.desktop import Window
from tersio.shortcuts import Gesture, default_shortcuts
from tersio.present import Delivered, FinishedDictation

CLEANED_KEY, RAW_KEY, MARK_KEY, TRANSLATE_KEY, REVISE_KEY = (s.id for s in default_shortcuts())


class FakeRecorder:
    def __init__(self, start_error: Exception | None = None,
                 stop_error: Exception | None = None) -> None:
        self._start_error = start_error
        self._stop_error = stop_error
        self.starts = 0
        self.stops = 0
        self.closed = False

    def start(self) -> None:
        if self._start_error is not None:
            raise self._start_error
        self.starts += 1

    #: What the real recorder reports after a stop; the daemon reads it (#271).
    microphone_lost_after_s = None

    def stop(self):  # noqa: ANN201
        if self._stop_error is not None:
            raise self._stop_error
        self.stops += 1
        return np.zeros(16000, dtype=np.float32)

    def audio_so_far(self):  # noqa: ANN201
        """What the real recorder hands over without stopping (GitHub issue #694):
        one second of 16 kHz audio, as :meth:`stop` ends with."""
        return np.zeros(16000, dtype=np.float32)

    def close(self) -> None:
        self.closed = True


class FakeNotifier:
    """Collects every statement made to the user, kind by kind.

    It answers the whole of :class:`~tersio.notify.Notifier` because a fake
    that has lost a method does not fail a test — the caller catches the
    ``AttributeError`` and the message silently never happens (GitHub issue
    #76).  ``tests/test_notify.py`` is where the next omission is made to fail.
    """

    def __init__(self) -> None:
        self.said: list[str] = []
        self.stayed: list[str] = []

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.stayed.append(message)


class FakeFocus:
    """Answers *window*; after ``move_to``, answers the window moved to."""

    def __init__(self, window: Window | None = None) -> None:
        self._window = window
        self.readings = 0

    def move_to(self, window: Window | None) -> None:
        """The user changes window: every reading from now on answers *window*."""
        self._window = window

    async def start(self) -> bool:
        return True

    async def close(self) -> None:
        return None

    async def current(self) -> Window | None:
        self.readings += 1
        return self._window

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


class FakePresenter:
    """Records what the user would have been shown, and draws nothing.

    The daemon's half of :mod:`tersio.present`: it says when a dictation is
    listening and when it is transcribing, and the pipeline does the rest.
    There are three states the sign can be in — listening, transcribing, and
    the ending a dictation that produced nothing gets (GitHub issue #33) — and
    *error* makes all three raise.  That is how the "a sign on screen is never
    worth a dictation" rule is checked rather than claimed.

    ``present`` and ``recorded`` are here so that a presenter the daemon wraps
    can be handed the real thing to delegate to.  Those two never raise:
    *error* is about the sign on screen, which is the only part of a presenter
    that is allowed to fail without costing the dictation.
    """

    def __init__(self, error: Exception | None = None) -> None:
        self._error = error
        self.states: list[str] = []
        self.presented: list[str] = []
        self.stamps: list[str | None] = []

    async def listening(self) -> None:
        self.states.append("listening")
        if self._error is not None:
            raise self._error

    async def transcribing(self) -> None:
        self.states.append("transcribing")
        if self._error is not None:
            raise self._error

    async def cleaning(self) -> None:
        return None

    async def translating(self) -> None:
        return None

    async def present(self, dictation: FinishedDictation) -> Delivered:
        self.presented.append(dictation.text)
        return Delivered(pasted=True)

    async def ended(self) -> None:
        self.states.append("ended")
        if self._error is not None:
            raise self._error

    async def recorded(self, stamp: str | None) -> None:
        self.stamps.append(stamp)


class FakeDelivery:
    """The clipboard and the keystroke, kept apart so a paste can be spotted."""

    def __init__(self) -> None:
        self.pasted: list[str] = []
        self.copied: list[str] = []

    async def deliver(self, text: str) -> None:
        self.pasted.append(text)

    async def copy(self, text: str) -> None:
        self.copied.append(text)


class FakeListener:
    def __init__(self) -> None:
        self.resets: list[str] = []

    def reset(self, shortcut_id: str) -> None:
        self.resets.append(shortcut_id)


@pytest.fixture(autouse=True)
def _never_the_real_log(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    """Keep every test in this file off ``~/.local/state/tersio/empirics.jsonl``.

    ``Dictation`` builds a default :class:`~tersio.verdict.Marker` when none is
    passed, and a default Marker writes to the real log — the one file
    ``CLAUDE.md`` § Tests says the suite must never touch.  Every mark test here
    passes its own ``path=``, so nothing writes there today; this fixture is what
    stops the next test that forgets.  Raised by review 2026-08-23.

    **It covers the kept audio too**, and here that is not a convenience but the
    thing that makes these tests safe to run: :func:`tersio.daemon.run` prunes
    the audio directory at startup and takes no ``directory=``, so a test that
    starts the daemon would *delete* Nicklas's own recordings.
    :func:`tersio.audiostore.audio_dir` asks this same function where the log is
    on every call, so redirecting the log redirects the audio with it.
    """
    monkeypatch.setattr(emplog, "log_path", lambda: tmp_path / "empirics.jsonl")
    assert audiostore.audio_dir() == tmp_path / "audio"


def _paused() -> tray.Pause:
    """A pause flag already switched on, for the tests that start there."""
    flag = tray.Pause()
    flag.toggle()
    return flag


def _dictation(**overrides):  # noqa: ANN201
    """A Dictation with everything faked, plus the pipeline calls it made."""
    calls: list[dict] = []

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        calls.append({"audio": audio, "mode": mode, **kwargs})
        return "pasted_cleaned"

    parts = {
        "cfg": Config._defaults(),
        "recorder": FakeRecorder(),
        "transcriber": object(),
        "cleanup": FakeCleanupSource(lambda _cfg: object()),
        "presenter": FakePresenter(),
        "delivery": object(),
        "notifier": FakeNotifier(),
        "focus": None,
    }
    parts.update(overrides)
    obj = daemon.Dictation(**parts)
    listener = FakeListener()
    obj.attach(listener)
    return obj, parts, listener, calls, fake_process


def _under_the_note(presenter):  # noqa: ANN001, ANN201
    """The presenter the pipeline was really given, without its note-taker.

    Every dictation reaches :func:`tersio.pipeline.process` inside a
    :class:`tersio.daemon._DeliveryNotingPresenter`, which watches for the
    moment the user has the text and changes nothing else (GitHub issue #89).
    Tests that ask *which* presenter a dictation got mean the one underneath,
    so the unwrapping lives here rather than in each of them.

    It asserts the note-taker is there rather than tolerating its absence: the
    stamp it writes is what stops a shutdown calling a delivered dictation
    lost, and a wrapper quietly dropped from ``_run_pipeline`` would take that
    with it while every assertion below still passed.
    """
    assert isinstance(presenter, daemon._DeliveryNotingPresenter), (  # noqa: SLF001
        "the pipeline was handed a presenter with nobody watching for the "
        "delivery — a shutdown would call this dictation lost (issue #89)"
    )
    return presenter._inner  # noqa: SLF001


# ---------------------------------------------------------------------------
# Which key means what
# ---------------------------------------------------------------------------

def test_the_two_hotkeys_map_to_the_two_modes() -> None:
    assert daemon.MODE_BY_SHORTCUT[CLEANED_KEY] == pipeline.MODE_CLEANED
    assert daemon.MODE_BY_SHORTCUT[RAW_KEY] == pipeline.MODE_RAW


def test_each_hotkey_runs_the_pipeline_in_its_own_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key, mode in ((CLEANED_KEY, pipeline.MODE_CLEANED), (RAW_KEY, pipeline.MODE_RAW)):
        obj, _, _, calls, fake_process = _dictation()
        monkeypatch.setattr(pipeline, "process", fake_process)

        async def drive() -> None:
            await obj.on_gesture(key, Gesture.START)
            await obj.on_gesture(key, Gesture.STOP_HOLD)

        asyncio.run(drive())
        assert [c["mode"] for c in calls] == [mode]


# ---------------------------------------------------------------------------
# One microphone
# ---------------------------------------------------------------------------

def test_the_second_hotkey_finishes_the_recording_instead_of_being_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GitHub issue #279: "The other dictation key finishes the running recording
    instead of being refused."  It used to say "Already recording" and do
    nothing, which left a recording whose own key had gone silent running to the
    ten-minute cap.  The recording ends in *its* mode, and no second one starts.
    """
    obj, parts, listener, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.START)

    asyncio.run(drive())
    assert parts["recorder"].starts == 1
    assert parts["recorder"].stops == 1
    assert [c["mode"] for c in calls] == [pipeline.MODE_CLEANED]
    assert parts["notifier"].said == []


def test_the_pressing_key_and_the_recording_key_are_both_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Otherwise a next press on either key would be read as a stop.

    The gesture machine of the key that was pressed reported START, so it
    believes it owns a dictation it never got; the machine of the key whose
    recording was finished believes in a dictation that ended.  Left believing
    it, the key does nothing every other press — which is the kind of fault that
    takes a week of irritation to notice.  The pressing key is reset first,
    straight away; the recording's key when the recording is closed.
    """
    obj, _, listener, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.START)

    asyncio.run(drive())
    assert listener.resets == [RAW_KEY, CLEANED_KEY]


def test_a_stop_from_the_key_that_did_not_start_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert parts["recorder"].stops == 0
    assert calls == []


def test_the_microphone_is_free_again_after_a_dictation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        for _ in range(2):
            await obj.on_gesture(CLEANED_KEY, Gesture.START)
            await obj.on_gesture(CLEANED_KEY, Gesture.STOP_TOGGLE)

    asyncio.run(drive())
    assert parts["recorder"].starts == 2
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# What is snapshotted when the dictation starts
# ---------------------------------------------------------------------------

def test_the_focused_window_is_read_when_the_dictation_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Not when it ends — by then the user may already have moved.

    Turns red when the focus is read at the stop instead of the start
    (``_begin_locked`` leaving the target window empty and ``_stop`` reading
    ``self._focus.current()``): the focus guard would then compare against the
    window the user moved to, not the one they dictated into.  The focus moves
    from window A to window B between the two gestures, so a late read finds B.
    """
    window_a = Window("uuid-a", "org.kde.kate", "Kate")
    window_b = Window("uuid-b", "org.kde.konsole", "Konsole")
    focus = FakeFocus(window_a)
    obj, parts, _, calls, fake_process = _dictation(focus=focus)
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        focus.move_to(window_b)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert parts["focus"].readings == 1
    assert calls[0]["target_window"] == window_a


def test_no_focus_guard_means_no_target_window(monkeypatch: pytest.MonkeyPatch) -> None:
    obj, _, _, calls, fake_process = _dictation(focus=None)
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert calls[0]["target_window"] is None


def test_the_profile_is_snapshotted_at_the_start_not_at_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A profile changed while this one was cleaning must not clean it.

    Turns red when the profile is resolved at cleanup instead of at the start:
    ``self._profile = self._cfg.get_active_profile()`` deleted from
    ``Dictation._begin_locked``, so ``process`` falls back to whatever is
    active by then.  The switch is to a second profile that really exists; a
    name absent from the config falls back to Standard and proves nothing.
    """
    cfg = Config._defaults()
    # Replaced by assignment, never mutated in place: ``get_active_profile`` is
    # copy-on-write.
    cfg.profiles = [*cfg.profiles, Profile(name="Terse", polish=3)]
    assert cfg.get_active_profile().name == "Standard"
    obj, _, _, calls, fake_process = _dictation(cfg=cfg)
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        cfg.active_profile = "Terse"
        assert cfg.get_active_profile().name == "Terse"
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert calls[0]["profile"].name == "Standard"


# ---------------------------------------------------------------------------
# The microphone failing
# ---------------------------------------------------------------------------

def test_a_microphone_that_will_not_open_says_so_and_leaves_nothing_armed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, listener, calls, fake_process = _dictation(
        recorder=FakeRecorder(start_error=RecorderError("no microphone"))
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        # A second press must be a fresh start, not the tap that ends nothing.
        await obj.on_gesture(CLEANED_KEY, Gesture.START)

    asyncio.run(drive())
    assert parts["notifier"].said == ["The microphone would not open"] * 2
    assert listener.resets == [CLEANED_KEY, CLEANED_KEY]
    assert calls == []


def test_a_microphone_that_fails_at_the_stop_loses_the_dictation_loudly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, _, calls, fake_process = _dictation(
        recorder=FakeRecorder(stop_error=RecorderError("the stream died"))
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)
        # And the microphone must be free again, not stuck as busy.
        await obj.on_gesture(CLEANED_KEY, Gesture.START)

    asyncio.run(drive())
    assert calls == []
    assert parts["notifier"].said[0] == "The microphone failed — this dictation is lost"
    assert parts["recorder"].starts == 2


# ---------------------------------------------------------------------------
# Exit codes
# ---------------------------------------------------------------------------

def test_a_missing_key_is_no_longer_an_exit_at_all() -> None:
    """Reversed on 2026-08-24 by GitHub issue #59, exit code and all.

    A missing key used to end the daemon, and had its own exit code so a shell
    could see why.  It no longer ends anything — Tersio starts, raw dictation
    works, and the cleaned hotkey explains itself — so the code went with the
    refusal rather than staying as an exit nothing can produce.  Pinned by name
    so that re-adding one has to be a decision.  What the daemon does instead
    is ``tests/test_no_cleanup_key.py``.
    """
    assert not hasattr(daemon, "EXIT_NO_CREDENTIAL")


def test_the_key_is_still_checked_before_the_models_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Building the Cleaner *is* the key check, and it still comes first.

    GitHub issue #59 changed what a failed check costs, not when it happens: a
    key typo must still be found in the first second rather than after the ten
    it takes to load both Whisper models.  The load is made to fail so start-up
    stops there — everything after it wants a microphone and a compositor.
    """
    from tersio.cleanup import CredentialError
    from tersio.transcribe import TranscriberError

    order: list[str] = []

    def refuse(_cfg):  # noqa: ANN001, ANN202
        order.append("key")
        raise CredentialError("ANTHROPIC_API_KEY is not set")

    def no_models(**_kwargs: str):  # noqa: ANN202
        order.append("models")
        raise TranscriberError("no weights here")

    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(daemon, "CleanupSource", source_from(refuse))
    monkeypatch.setattr(daemon, "RoutedTranscriber", no_models)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE
    assert order == ["key", "models"]


def test_both_whisper_models_and_the_allowed_languages_reach_the_router(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both models load at start, and every config field reaches the role it names.

    GitHub issue #23: a model loaded on demand would put a one to two second
    pause into the first Swedish dictation after every start.  The load is made
    to fail so the test stops there — everything after it wants a microphone and
    a compositor.

    **``allowed_languages`` is asserted here for GitHub issue #101**, and the
    exact-dict comparison is the point: that setting is read from the config,
    checked and logged in :mod:`tersio.route`, and for one commit it was then
    never handed over — a setting that does nothing, which nothing else in the
    suite would have noticed.
    """
    from tersio.config import Config
    from tersio.transcribe import TranscriberError

    cfg = Config._defaults()
    cfg.whisper_model_detecting = "first/model"
    cfg.whisper_model_swedish = "second/model"
    cfg.allowed_languages = ["sv", "en"]
    asked: dict[str, object] = {}

    def refuse(**kwargs: object):  # noqa: ANN202
        asked.update(kwargs)
        raise TranscriberError("no weights here")

    monkeypatch.setattr(daemon.Config, "load", classmethod(lambda cls, *a: cfg))  # noqa: ARG005
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", refuse)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE
    assert asked == {
        "detecting_model": "first/model",
        "swedish_model": "second/model",
        "allowed_languages": ["sv", "en"],
    }


# ---------------------------------------------------------------------------
# The kept audio, at startup
# ---------------------------------------------------------------------------


def _stops_at_the_model_load(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take start-up as far as the model load and stop it there.

    Everything after that wants a microphone and a compositor.  The message bus
    is above the model load since GitHub issue #54 and is faked for the whole
    file by :func:`startup_notifier`.  The config is pinned too, because the
    real one is Nicklas's.
    """
    from tersio.transcribe import TranscriberError

    def refuse(**_kwargs: str):  # noqa: ANN202
        raise TranscriberError("no weights here")

    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", refuse)


def test_starting_prunes_the_kept_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    """The 90-day promise holds for a Tersio that is running and not being used.

    Until 2026-08-23 pruning only followed a write, so somebody who stopped
    dictating in March still had March's recordings in September.  Decided by
    Nicklas after a review: every start clears them too.

    Start-up is made to fail at the model load, which is *after* the prune —
    so this also pins that the audio is cleared before anything the user can
    dictate into exists.
    """
    directory = audiostore.audio_dir()
    directory.mkdir(parents=True)
    stale = directory / "20260101T120000.000+0200.wav"
    stale.write_bytes(b"\0" * 100)
    long_ago = time.time() - (audiostore.MAX_AGE_DAYS + 1) * 86_400
    os.utime(stale, (long_ago, long_ago))

    _stops_at_the_model_load(monkeypatch)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE
    assert not stale.exists(), "a recording past the age limit survived a start"


def test_a_prune_that_fails_never_stops_tersio_starting(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A tidy directory is worth less than a dictation, and the failure is loud.

    The exit code is the model load's, which is the step *after* the prune: so
    start-up carried on past a directory it could not clear.
    """
    def explode(*_args: object, **_kwargs: object) -> None:
        raise OSError("the state directory is not there")

    monkeypatch.setattr(daemon.audiostore, "prune", explode)
    _stops_at_the_model_load(monkeypatch)

    with caplog.at_level("ERROR"):
        assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE

    assert "could not be pruned" in caplog.text


def test_a_model_load_that_fails_releases_the_bus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bus lives above the model load since GitHub issue #54, so the exit
    that stops there has to give it back.

    Pins the ``bus.disconnect()`` the reordering added: the wave review of
    2026-08-26 deleted that block and the whole suite stayed green, which is
    exactly the silence this assertion ends.
    """
    bus = FakeBus()

    async def this_bus():  # noqa: ANN202
        return bus

    monkeypatch.setattr(daemon, "session_bus", this_bus)
    _stops_at_the_model_load(monkeypatch)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE
    assert bus.disconnected, (
        "start-up died at the model load and left the message bus connected"
    )


# ---------------------------------------------------------------------------
# The kept audio, and telling the user it was not cleared
# ---------------------------------------------------------------------------
# GitHub issue #54.  The prune above used to run before anything existed that
# could reach the screen, so a directory that refused to be cleared wrote one
# log line and told the user nothing.  Read from a terminal that is a message;
# read from a Tersio started at login it is silence, and both disk bounds can
# stop holding for ever with nothing ever saying so.


class StartupNotifier:
    """A notifier that answers the whole surface and remembers every word.

    All three methods, always.  Both callers catch whatever a notifier throws,
    so a fake that has lost one swallows a single ``AttributeError`` and the run
    still reports success — the trap ``CLAUDE.md`` § Tests records for fake
    presenters (GitHub issue #61) and for notifier wrappers (GitHub issue #71).
    """

    def __init__(self) -> None:
        self.starts = 0
        self.said: list[str] = []
        self.stayed: list[str] = []

    async def start(self) -> None:
        self.starts += 1

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.stayed.append(message)


class FakeBus:
    """The message bus, minus the desktop.  Only ``run()`` ever holds one."""

    def __init__(self) -> None:
        self.disconnected = False

    def disconnect(self) -> None:
        self.disconnected = True

    async def request_name(self, name, flags=0):  # noqa: ANN001, ANN201
        """Answer the single-instance claim as the only Tersio (issue #11).

        Without this the run took the unknown-answer road through
        ``single_instance.claim`` and logged a warning nothing asserted on
        (wave review of c021483..HEAD, 2026-08-27) — the ordinary road is what
        these tests mean to drive.
        """
        from dbus_fast import RequestNameReply

        return RequestNameReply.PRIMARY_OWNER


@pytest.fixture(autouse=True)
def startup_notifier(monkeypatch: pytest.MonkeyPatch) -> StartupNotifier:
    """Keep this file off the real message bus, and record what Tersio says.

    Two jobs, because they are the same job: :func:`tersio.daemon.run` connects
    to the session bus and builds its notifier from it, and since GitHub issue
    #54 it does both *before* the model load — which is where every test here
    that starts the daemon stops it.  Without this fixture those tests would
    reach Nicklas's own desktop, which ``CLAUDE.md`` § Tests rules out.

    Autouse so a test cannot forget; returned so a test can read the cards.
    """
    notifier = StartupNotifier()

    async def fake_session_bus():  # noqa: ANN202
        return FakeBus()

    monkeypatch.setattr(daemon, "session_bus", fake_session_bus)
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: notifier)
    return notifier


def test_the_notifier_can_speak_before_the_prune_runs(
    monkeypatch: pytest.MonkeyPatch, startup_notifier: StartupNotifier
) -> None:
    """The whole of GitHub issue #54, as an order rather than as a card.

    Whatever can speak has to exist before the first thing that might need to
    speak.  Pinned here as the order itself, because a test that only asserts
    the card would still pass if the card came from somewhere new — and a
    second way of speaking is what this ticket must not grow.
    """
    order: list[str] = []
    started = startup_notifier.start

    async def watched_start() -> None:
        order.append("notifier")
        await started()

    def watched_prune(*_args: object, **_kwargs: object) -> list:
        order.append("prune")
        return []

    monkeypatch.setattr(startup_notifier, "start", watched_start)
    monkeypatch.setattr(daemon.audiostore, "prune", watched_prune)
    _stops_at_the_model_load(monkeypatch)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE
    assert order == ["notifier", "prune"]


def test_a_startup_prune_that_clears_nothing_puts_a_card_on_screen(
    monkeypatch: pytest.MonkeyPatch, startup_notifier: StartupNotifier
) -> None:
    """The failure the ticket is about, driven through the real cleanup.

    A directory nothing may be deleted from is what a stopped disk bound looks
    like from inside :func:`tersio.audiostore.prune`: it finds a recording past
    the age limit, cannot remove it, and reports that neither bound is holding.
    Nothing here is stubbed between that report and the card, so what is pinned
    is the whole route.

    **The card is one that stays.**  ``prune`` reports through *notify* once per
    run, and this start-up prune is what spends that budget — so a six-second
    card raised while the user is logging in would leave the rest of the run
    with no route to the screen at all.
    """
    audiostore.reset_first_error_flag()
    directory = audiostore.audio_dir()
    directory.mkdir(parents=True)
    stale = directory / "20260101T120000.000+0200.wav"
    stale.write_bytes(b"\0" * 100)
    long_ago = time.time() - (audiostore.MAX_AGE_DAYS + 1) * 86_400
    os.utime(stale, (long_ago, long_ago))
    # Readable and walkable, and nothing in it may be unlinked.  Restored below
    # so the directory can be torn down with the rest of ``tmp_path``.
    directory.chmod(0o500)

    _stops_at_the_model_load(monkeypatch)
    try:
        assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE
    finally:
        directory.chmod(0o700)

    assert startup_notifier.stayed == [audiostore.PRUNE_FAILED_NOTICE]
    assert startup_notifier.said == [], "a card that expires is one nobody sees"
    assert stale.exists(), "the drive did not actually stop the cleanup"


def test_a_startup_prune_that_raises_still_puts_a_card_on_screen(
    monkeypatch: pytest.MonkeyPatch, startup_notifier: StartupNotifier
) -> None:
    """:func:`tersio.audiostore.prune` promises never to raise.

    A broken promise is still a directory that was not cleared, and the user's
    news is the same news — so it is said in the same words, from the one home
    :data:`tersio.audiostore.PRUNE_FAILED_NOTICE` gives them.  Logging it and
    saying nothing is a swallowed failure, and no failure may be swallowed.
    """
    audiostore.reset_first_error_flag()

    def explode(*_args: object, **_kwargs: object) -> None:
        raise OSError("the state directory is not there")

    monkeypatch.setattr(daemon.audiostore, "prune", explode)
    _stops_at_the_model_load(monkeypatch)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE
    assert startup_notifier.stayed == [audiostore.PRUNE_FAILED_NOTICE]


def test_a_start_whose_prune_works_says_nothing_at_all(
    monkeypatch: pytest.MonkeyPatch, startup_notifier: StartupNotifier
) -> None:
    """No news is no card.  A directory that is not there yet is not a failure.

    This is the ordinary start on a fresh install, and it is the one that would
    turn the fix into a nuisance if the card were raised for anything less than
    a bound that has stopped holding.
    """
    audiostore.reset_first_error_flag()
    _stops_at_the_model_load(monkeypatch)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE
    assert startup_notifier.stayed == []
    assert startup_notifier.said == []


# ---------------------------------------------------------------------------
# The two races the Phase 5 review found
# ---------------------------------------------------------------------------
# Both wedge the program permanently: the microphone stays open until the
# ten-minute cap and every later press is refused, with only a restart to
# recover.  Both come from the same root — two things believing they know
# whether a dictation is running, and being allowed to disagree.


class SlowRecorder(FakeRecorder):
    """A microphone whose open blocks until the test lets it finish.

    Not a contrivance: the first ``Recorder.start()`` of a run measured
    **204 ms** on this machine (PortAudio's first stream open; later ones are
    2 ms). A double-tap lands well inside that.
    """

    def __init__(self) -> None:
        super().__init__()
        self.opening = asyncio.Event()
        self.may_finish = asyncio.Event()
        self._loop: "asyncio.AbstractEventLoop | None" = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        """Name the event loop ``opening`` belongs to; call from inside it."""
        self._loop = loop

    def start(self) -> None:
        # Called through asyncio.to_thread, so this blocks a worker thread
        # while the event loop goes on serving the next hotkey press.
        # ``asyncio.Event.set`` is not thread-safe, so the loop sets it.
        assert self._loop is not None, "bind() the recorder to the running loop"
        self._loop.call_soon_threadsafe(self.opening.set)
        while not self.may_finish.is_set():
            time.sleep(0.005)
        super().start()


def test_a_stop_arriving_while_the_microphone_is_opening_is_not_lost(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A quick double-tap on the first dictation of a run must still work.

    The daemon claimed the recording only *after* awaiting the focus reading
    and the microphone open — about 213 ms on this machine's first dictation.
    A second press inside that window found nothing recording, was dropped as
    a stop with no owner, and then the start completed. The gesture machine
    was idle, the daemon believed it was recording, and every later press took
    the "Already recording" branch for the rest of the run while the
    microphone ran to the ten-minute cap.
    """
    recorder = SlowRecorder()
    # Production always loads its config from a file, so each dictation
    # re-reads the profiles on a worker thread before the microphone opens.
    # A config loaded from a file takes that same hop here.
    cfg = Config.load(tmp_path / "config.json")
    assert cfg.source is not None
    obj, parts, listener, calls, fake_process = _dictation(
        recorder=recorder, cfg=cfg
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        recorder.bind(asyncio.get_running_loop())
        press = asyncio.create_task(obj.on_gesture(CLEANED_KEY, Gesture.START))
        await recorder.opening.wait()          # the start is mid-open
        stop = asyncio.create_task(obj.on_gesture(CLEANED_KEY, Gesture.STOP_TOGGLE))
        await asyncio.sleep(0)                 # let the stop get as far as it can
        recorder.may_finish.set()
        await asyncio.gather(press, stop)

    asyncio.run(drive())
    assert len(calls) == 1, "the double-tap produced no dictation"
    assert parts["notifier"].said == []


def test_two_hotkeys_pressed_together_cannot_both_claim_the_microphone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second one finishes the first, and the mode must stay the first one's.

    Both presses used to pass the "is anything recording" check while the
    first was still opening. ``Recorder.start()`` ignores the second, but the
    daemon recorded the *second* shortcut as the owner — so a cleaned press
    was delivered raw, or a raw press was sent to the API.  Since GitHub issue
    #279 the second press, finding the first's recording, ends it rather than
    being refused; the one dictation that comes out is still the first's.
    """
    recorder = SlowRecorder()
    obj, parts, listener, calls, fake_process = _dictation(recorder=recorder)
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        recorder.bind(asyncio.get_running_loop())
        first = asyncio.create_task(obj.on_gesture(CLEANED_KEY, Gesture.START))
        await recorder.opening.wait()
        second = asyncio.create_task(obj.on_gesture(RAW_KEY, Gesture.START))
        await asyncio.sleep(0)
        recorder.may_finish.set()
        await asyncio.gather(first, second)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_TOGGLE)

    asyncio.run(drive())
    assert listener.resets == [RAW_KEY, CLEANED_KEY]
    assert [c["mode"] for c in calls] == [pipeline.MODE_CLEANED]


def test_a_key_that_lost_its_release_can_dictate_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``Gesture`` recovers from a lost release; the daemon must let it.

    A release can go missing — a screen lock, a suspend, a portal restart while
    the key was down. The daemon used to refuse the press that followed, because
    its own ``_recording_for`` was still set from the press whose release
    vanished, and nothing could ever clear it. Dead hotkey, open microphone,
    restart the only way out.

    Two dictations come out of this, not one: the stranded one, which is
    finished rather than thrown away (GitHub issue #36, and the tests below it),
    and the one the user starts with the *next* press. That extra press is the
    whole cost of Nicklas's decision of 2026-08-25 (GitHub issue #56).

    **This drove two ``START``s in a row until 2026-08-25**, which is a sequence
    ``Gesture`` cannot produce: a key whose release was lost now reports
    ``STOP_STRANDED``, never a second ``START`` (GitHub issue #66, defect 3).
    """
    obj, parts, listener, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        # The release never arrived; this press clears what it left running.
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_STRANDED)
        # And the key still works, which is what was in doubt.
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_TOGGLE)

    asyncio.run(drive())
    assert len(calls) == 2, "the key never dictated again"
    assert parts["recorder"].starts == 2
    assert any("never reported a release" in m for m in parts["notifier"].said), (
        parts["notifier"].said
    )


def test_the_same_key_reporting_a_second_start_is_refused_and_named(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """A state ``Gesture`` has no route to, kept loud rather than handled.

    Until 2026-08-25 this was how a lost release reached the daemon, and there
    was a whole rescue path here to meet it. ``Gesture.STOP_STRANDED`` replaced
    it (GitHub issue #66), and the only thing that could produce a second
    ``START`` now is something upstream losing track of the key — at which point
    the log has to say so, rather than the daemon growing a second rescue for a
    case that cannot arise.
    """
    obj, parts, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.START)

    with caplog.at_level("ERROR"):
        asyncio.run(drive())

    assert "already owns the recording" in caplog.text
    assert parts["recorder"].starts == 1, "a second recording was opened"
    assert calls == []


def test_the_same_key_refusal_leaves_the_owning_gesture_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resetting the key that owns the recording is what would make this permanent.

    ``Gesture.reset`` clears the flag that says a dictation is running, and it
    is written for the *other* refusal — a key that owns nothing, being told
    that the start it reported was not taken up.  Called on the key that does
    own the recording, it would leave that gesture believing nothing is running,
    so the user's next press would report another ``START``, arrive at this same
    branch, and repeat the same card for the rest of the run.

    It also falsified the branch's own impossibility argument, which rests on
    ``Gesture.reset`` never being called for a key this daemon is recording for
    (GitHub issue #70, 2026-08-26).
    """
    obj, _, listener, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.START)

    asyncio.run(drive())
    assert listener.resets == []


def test_the_same_key_refusal_says_something_the_user_can_act_on(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """The card and the log line must tell one story, and it must be actionable.

    The two refusals used to share "Already recording — finish that dictation
    first".  For the *other* key that is an instruction the user can follow.
    For the key that already owns the recording it is not: the log line beside
    it says something upstream has lost track of that key, so finishing the
    dictation is the one thing the user has no reliable way to do.  Restarting
    Tersio is true, and it is something they can actually do (GitHub issue #70,
    2026-08-26).
    """
    obj, parts, _, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.START)

    with caplog.at_level("ERROR"):
        asyncio.run(drive())

    said = parts["notifier"].said
    assert said == ["Tersio has lost track of that hotkey — restart Tersio"], said
    assert "lost track of this key" in caplog.text
    assert "restarting Tersio" in caplog.text


def test_a_dictation_the_same_key_re_started_can_still_be_ended(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Leaving the owning gesture alone keeps an ordinary ending reachable.

    Not a rescue path — nothing here handles the impossible second ``START``,
    and GitHub issue #66's decision to keep this branch a loud guard stands.
    This is what follows from *not* resetting: the daemon still holds the
    recording for this key, so a stop from it is an ordinary stop and the audio
    already recorded is not thrown away.
    """
    obj, parts, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_TOGGLE)

    asyncio.run(drive())
    assert len(calls) == 1, "the recording was not handed over"
    assert parts["recorder"].stops == 1


# ---------------------------------------------------------------------------
# A recording whose release never arrived is finished, never discarded
# ---------------------------------------------------------------------------
# GitHub issue #36, acceptance criterion 4: "No path through the guard discards
# recorded audio. If a dictation must end early, it is transcribed and handed
# over." The guard in question is ``tersio/shortcuts.py``'s lost-release detector,
# whose quiet window can fire on a genuine hold. With these tests passing, the
# window being too short costs a dictation ending early rather than a dictation.


class LengthCountingRecorder(FakeRecorder):
    """Each recording is a different length, so two of them can be told apart."""

    def stop(self):  # noqa: ANN201
        super().stop()
        return np.full(self.stops * 1000, float(self.stops), dtype=np.float32)


class SilentRecorder(FakeRecorder):
    """Closes cleanly with nothing in it, which is what a real one does.

    ``Recorder.stop`` returns ``None`` when no audio ever arrived rather than
    raising (``tersio/audio.py``), so this is the empty recording the daemon
    actually meets.
    """

    def stop(self):  # noqa: ANN201
        super().stop()
        return None


# A note on the sequence every test below drives, because it changed on
# 2026-08-25 and the old one still reads as plausible.  A lost release reaches
# the daemon as ``Gesture.STOP_STRANDED`` — one press, one action.  These tests
# drove ``START`` twice in a row instead, which was what the gesture machine
# emitted until GitHub issue #56 and is a sequence it can no longer produce; they
# went on passing against a path production could not take, which is how issue
# #66's first defect landed with nothing red.


def test_a_lost_release_is_transcribed_and_handed_over_not_discarded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The recording that was thrown away now goes through the pipeline.

    Everything it was started with goes with it — its own audio, the mode of
    the key that owns it, the window that had focus and the profile that was
    snapshotted — because "handed over" means handed over as the dictation it
    was, not as an anonymous blob of samples.
    """
    window = Window("uuid-a", "org.kde.kate", "Kate")
    obj, parts, _, calls, fake_process = _dictation(
        recorder=LengthCountingRecorder(), focus=FakeFocus(window)
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        # The release never arrived, so the next press ends what it stranded.
        await obj.on_gesture(RAW_KEY, Gesture.STOP_STRANDED)

    asyncio.run(drive())
    stranded = calls[0]
    assert len(stranded["audio"]) == 1000, "the first recording was not the stranded one"
    assert stranded["mode"] == pipeline.MODE_RAW
    assert stranded["target_window"] == window
    assert stranded["profile"].name == "Standard"


def test_the_stranded_dictation_reaches_the_user_before_the_one_after_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Speaking order still holds, and the stranded dictation is the earlier speech.

    Two dictations arriving out of order paste the second sentence before the
    first, and nothing on screen says which happened.

    Turns red when ``Dictation._pipeline_lock`` no longer wraps
    ``pipeline.process``: the stranded run is held inside the pipeline while the
    next dictation is spoken and ended, so without the lock the second one
    reaches the user first. The order is read on delivery, never on entry.
    """
    obj, _, _, _, _ = _dictation(recorder=LengthCountingRecorder())
    delivered: list[int] = []
    in_pipeline = asyncio.Event()
    release_stranded = asyncio.Event()
    second_entered = asyncio.Event()

    async def slow_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        if len(audio) == 2000:
            second_entered.set()
        if len(audio) == 1000:
            # The stranded one is still transcribing when the next arrives.
            in_pipeline.set()
            await release_stranded.wait()
        delivered.append(len(audio))
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", slow_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        # The stranded stop runs as its own task, exactly as the listener
        # dispatches every gesture, so the next dictation genuinely overlaps it
        # rather than being driven after it has finished.
        stranded = asyncio.create_task(
            obj.on_gesture(RAW_KEY, Gesture.STOP_STRANDED)
        )
        await asyncio.wait_for(in_pipeline.wait(), timeout=5)
        await obj.on_gesture(RAW_KEY, Gesture.START)
        second = asyncio.create_task(obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD))
        # Give the second dictation every chance to overtake the first: wait
        # until it has really entered the pipeline, however long its stop takes
        # to cross to a thread (#539). With the lock it never does, so the wait
        # runs out and its timeout is ignored.
        try:
            await asyncio.wait_for(second_entered.wait(), timeout=0.5)
        except asyncio.TimeoutError:
            pass
        release_stranded.set()
        await asyncio.wait_for(asyncio.gather(stranded, second), timeout=5)

    asyncio.run(drive())
    assert delivered == [1000, 2000]


def test_the_next_dictation_does_not_wait_for_the_stranded_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The microphone opens again mid-transcription of the stranded dictation.

    This is what makes finishing the recording affordable at all: after a screen
    lock it can be minutes of audio, and the user is standing there wanting to
    speak. The state lock is let go before the pipeline is entered, so the press
    that starts the next dictation never waits behind a transcription — only the
    order the two reach the user in is held back, by the other lock.
    """
    obj, parts, _, _, _ = _dictation()
    in_pipeline = asyncio.Event()
    may_finish = asyncio.Event()

    async def blocking_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        in_pipeline.set()
        await may_finish.wait()
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", blocking_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        # As a task, because it does not return until its pipeline does — the
        # listener dispatches every gesture this way for that very reason.
        stranded = asyncio.create_task(
            obj.on_gesture(RAW_KEY, Gesture.STOP_STRANDED)
        )
        # Both waits carry a timeout so that a stranded stop which never reaches
        # the pipeline fails this test rather than hanging the whole run.
        await asyncio.wait_for(in_pipeline.wait(), timeout=5)
        # The second microphone open happens while the first dictation is still
        # inside the pipeline, which is the whole claim.
        await asyncio.wait_for(
            obj.on_gesture(RAW_KEY, Gesture.START), timeout=5
        )
        assert parts["recorder"].starts == 2
        assert not may_finish.is_set(), "the pipeline was let go before the check"
        may_finish.set()
        await asyncio.wait_for(stranded, timeout=5)

    asyncio.run(drive())


def test_a_stranded_dictation_whose_recording_will_not_close_says_it_is_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one path with nothing left to hand over, and it is the microphone's.

    A stop that raises means the audio was gone before the guard could reach
    it, so there is nothing to transcribe. It is said in one line, the same
    line an ordinary stop uses, rather than sending an empty recording through
    the pipeline to be reported as "nothing was heard".
    """
    obj, parts, _, calls, fake_process = _dictation(
        recorder=FakeRecorder(stop_error=RecorderError("the stream died"))
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_STRANDED)

    asyncio.run(drive())
    assert calls == [], "an empty recording was sent through the pipeline"
    assert parts["notifier"].said == ["The microphone failed — this dictation is lost"]
    # And the microphone is free again: the next press must be able to dictate.
    assert obj._recording_for is None  # noqa: SLF001


# Two tests stood here until 2026-08-25, both about a stranded dictation failing
# inside the pipeline without saying so.  They existed because that dictation
# used to run on a detached task, whose exception asyncio reports at
# garbage-collection time if at all.  It is now awaited inside the gesture
# handler, so the backstop is ``HotkeyListener._finished`` — the same one every
# other gesture already has — and the check moved to
# ``tests/test_hotkey_shortcuts.py`` with it (GitHub issue #66).


def test_a_stranded_dictation_with_nothing_recorded_never_reaches_the_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The empty recording that actually happens, as opposed to the one guarded.

    ``Recorder.stop`` does not raise when it has nothing to give back — it
    returns ``None`` (``tersio/audio.py``). Checking only for the exception let
    that walk into the pipeline, which told the user "Nothing was heard — check
    the microphone level" about a dictation they never asked to end, while they
    were speaking a different one. Found by review 2026-08-23.
    """
    obj, parts, _, calls, fake_process = _dictation(recorder=SilentRecorder())
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_STRANDED)

    asyncio.run(drive())
    assert calls == [], "an empty recording was sent through the pipeline"
    assert parts["notifier"].said == ["The microphone failed — this dictation is lost"]
    assert obj._recording_for is None  # noqa: SLF001


def test_an_ordinary_stop_with_nothing_recorded_still_reaches_the_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guard above belongs to the stranded ending only, and here is why.

    A dictation the user ended themselves, with nothing in it, *is* the user
    finding out their microphone heard nothing — and "Nothing was heard — check
    the microphone level" is exactly the right sentence for that. It is only
    wrong about a dictation nobody asked to end, arriving unbidden.
    """
    obj, _, _, calls, fake_process = _dictation(recorder=SilentRecorder())
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert len(calls) == 1, "the empty recording never reached the pipeline"
    assert calls[0]["audio"] is None


def test_a_stranded_dictation_is_put_on_the_clipboard_and_never_pasted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The key may still be held, and Tersio pastes by sending Ctrl+V.

    A dictation is stranded because a press arrived while the previous one was
    still believed to be down, so the finger may well be on the key as the text
    is delivered — and with the raw key held the desktop sees Meta+Ctrl+V, which
    lands nowhere while the log records a delivery. The clipboard costs the
    user one keystroke instead, which is the trade ``tersio/desktop/kde/focus.py``
    already makes.

    What comes back is what a clipboard-only delivery always is, so the
    pipeline names it ``clipboard_raw`` or ``clipboard_cleaned`` with nothing
    added for it (``tests/test_pipeline.py`` covers that half).
    """
    delivery = FakeDelivery()
    # Pasting is on: with it off the stranded dictation goes to the box instead
    # (GitHub issue #152), so there is nothing here to keep from being pasted.
    cfg = Config._defaults()
    cfg.paste_into_focused_window = True
    obj, parts, _, calls, fake_process = _dictation(
        cfg=cfg, delivery=delivery, recorder=LengthCountingRecorder()
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_STRANDED)
        # An ordinary dictation after it, so the wrapping can be shown to be
        # this dictation's and not the daemon's from now on.
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())

    stranded = calls[0]["presenter"]
    delivered = asyncio.run(
        stranded.present(FinishedDictation(text="hej", mode=pipeline.MODE_RAW))
    )
    assert delivery.copied == ["hej"]
    assert delivery.pasted == [], "the stranded text was pasted while the key was held"
    assert delivered.pasted is False
    assert delivered.failure == daemon.RESCUED_ON_CLIPBOARD
    assert isinstance(
        _under_the_note(stranded), daemon._ClipboardOnlyPresenter  # noqa: SLF001
    ), "the rescue's clipboard-only wrapper is not the one the pipeline got"
    assert _under_the_note(calls[1]["presenter"]) is parts["presenter"], (
        "the ordinary dictation stopped pasting too"
    )


def test_every_line_about_a_stranded_dictation_says_which_dictation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its sentence arrives while the user is speaking the next dictation.

    One card is shown at a time (``tersio/notify.py``), so this dictation's own
    explanation is replaced by whatever the pipeline says a few seconds later.
    Unprefixed, that leaves a bare "Nothing was heard" on screen with nothing
    to attach it to but the dictation being spoken right then — which is not
    the one it is about. Found by review 2026-08-23.
    """
    obj, parts, _, calls, fake_process = _dictation(recorder=LengthCountingRecorder())
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_STRANDED)
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())

    notice = pipeline.OUTCOME_NOTICE["empty"]
    asyncio.run(calls[0]["notifier"].say(notice))
    assert parts["notifier"].said[-1] == f"{daemon.RESCUED_PREFIX}{notice}"
    assert calls[1]["notifier"] is parts["notifier"], (
        "the ordinary dictation was labelled a stranded one too"
    )


# Two more tests stood here until 2026-08-25, about ``report_unfinished_rescues``
# naming a stranded dictation that Ctrl+C dropped while it was still in the
# pipeline.  That method existed only because such a dictation ran on a task
# nobody awaited, so quitting could drop it without anything noticing.  It is now
# an ordinary awaited dictation and Ctrl+C loses it exactly as it loses any
# other, so there was nothing rescue-specific left for the method to say and it
# went with the tests (GitHub issue #66).


# ---------------------------------------------------------------------------
# Marking the last dictation wrong (GitHub issue #35)
# ---------------------------------------------------------------------------

def test_the_mark_key_has_no_mode() -> None:
    """It starts no recording, so pairing it with one would be a lie."""
    assert MARK_KEY not in daemon.MODE_BY_SHORTCUT


def _JUST_LOGGED() -> str:  # noqa: N802
    """A dictation stamp from this moment: the mark key refuses one over an hour old (#480)."""
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def test_the_default_marker_does_not_write_the_real_log(tmp_path) -> None:  # noqa: ANN001
    """The default Marker takes ``emplog.log_path()``, which the fixture redirects.

    Pinned rather than assumed: this is the guard that stops a future test
    appending to the text of things Nicklas said out loud.
    """
    obj, _, _, _, _ = _dictation()
    obj.marker.remember(_JUST_LOGGED())

    asyncio.run(obj.on_gesture(MARK_KEY, shortcuts.PRESS))

    assert (tmp_path / "empirics.jsonl").exists()


def test_the_mark_key_marks_the_last_dictation(
    monkeypatch: pytest.MonkeyPatch, tmp_path,  # noqa: ANN001
) -> None:
    obj, parts, _, calls, fake_process = _dictation(
        marker=verdict.Marker(path=tmp_path / "empirics.jsonl")
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)
        # The pipeline is faked, so tell the marker what a real one would have.
        obj.marker.remember(_JUST_LOGGED())
        await obj.on_gesture(MARK_KEY, shortcuts.PRESS)

    asyncio.run(drive())
    assert parts["notifier"].said == [verdict.MARKED]


def test_the_mark_key_says_so_when_there_is_nothing_to_mark(
    tmp_path,  # noqa: ANN001
) -> None:
    obj, parts, _, _, _ = _dictation(
        marker=verdict.Marker(path=tmp_path / "empirics.jsonl")
    )

    asyncio.run(obj.on_gesture(MARK_KEY, shortcuts.PRESS))

    assert parts["notifier"].said == [verdict.NOTHING_YET]


def test_the_mark_key_never_touches_the_microphone(tmp_path) -> None:  # noqa: ANN001
    """A press must not start, stop or interrupt a recording."""
    obj, parts, _, _, _ = _dictation(
        marker=verdict.Marker(path=tmp_path / "empirics.jsonl")
    )

    asyncio.run(obj.on_gesture(MARK_KEY, shortcuts.PRESS))

    assert (parts["recorder"].starts, parts["recorder"].stops) == (0, 0)


def test_marking_during_a_recording_leaves_it_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path,  # noqa: ANN001
) -> None:
    """The last dictation can be marked while the next one is being spoken."""
    obj, parts, _, calls, fake_process = _dictation(
        marker=verdict.Marker(path=tmp_path / "empirics.jsonl")
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(MARK_KEY, shortcuts.PRESS)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert len(calls) == 1, "the dictation still ran"
    assert parts["recorder"].stops == 1


def test_the_pipeline_is_given_a_write_entry_that_feeds_the_marker(
    monkeypatch: pytest.MonkeyPatch, tmp_path,  # noqa: ANN001
) -> None:
    """The link between a dictation's log line and a mark on it."""
    path = tmp_path / "empirics.jsonl"
    obj, parts, _, calls, fake_process = _dictation(marker=verdict.Marker(path=path))
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)
        # Whatever the daemon handed the pipeline is what writes the log line.
        calls[0]["write_entry"](
            mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
            path=path,
        )
        await obj.on_gesture(MARK_KEY, shortcuts.PRESS)

    asyncio.run(drive())
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    assert lines[1]["dictation"] == lines[0]["timestamp"]


# ---------------------------------------------------------------------------
# What the user is told is happening (GitHub issue #38)
# ---------------------------------------------------------------------------
# The daemon owns two of the three things the user sees: that Tersio is
# listening, and that it is transcribing.  The third — the finished text — is
# the pipeline's.  All three go through one collaborator, so that #33's overlay
# and #41's box replace an object rather than rewriting this file.


def test_a_dictation_reports_listening_and_then_transcribing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, _, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert parts["presenter"].states == ["listening", "transcribing"]


def test_listening_is_reported_only_once_the_microphone_is_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A sign that says *listening* has to be true, or it is a confident lie.

    Tersio shows nothing today, so nothing is visible either way — but the call
    is placed where the word is already true, which is what GitHub issue #33
    then puts on screen.
    """
    obj, parts, _, _, fake_process = _dictation(
        recorder=FakeRecorder(start_error=RecorderError("no microphone"))
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    asyncio.run(obj.on_gesture(CLEANED_KEY, Gesture.START))

    assert parts["presenter"].states == []


def test_a_presenter_that_falls_over_never_costs_a_dictation(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """GitHub issue #33's acceptance criterion, from the inside.

    The overlay and the box will live inside Tersio rather than beside it, so a
    crash while drawing must cost the sign and nothing else.  It is said out
    loud in the log rather than swallowed — the tree's fail-loud rule.
    """
    obj, parts, _, calls, fake_process = _dictation(
        presenter=FakePresenter(error=RuntimeError("the overlay fell over"))
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    with caplog.at_level("ERROR"):
        asyncio.run(drive())

    assert len(calls) == 1, "the dictation ran anyway"
    assert parts["notifier"].said == []
    assert "could not show listening" in caplog.text
    assert "could not show transcribing" in caplog.text


def test_the_pipeline_is_handed_the_same_presenter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One collaborator for the whole dictation, not one per half of it."""
    obj, parts, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert _under_the_note(calls[0]["presenter"]) is parts["presenter"]


def test_a_key_stored_while_tersio_runs_reaches_the_next_dictation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GitHub issue #95's headline promise, at the seam that keeps it.

    The key lives in the desktop secret store, which answers a running process
    at any time — so a key stored at nine o'clock has to reach a dictation
    spoken at nine-oh-one, with no restart.  The only thing that can deliver
    that is asking per dictation, and this is the test that fails if anybody
    goes back to holding one answer for the whole run.

    The empty-then-holding store here stands for the real thing: Tersio starts
    with nothing stored, Nicklas runs ``./run.sh setup`` in a terminal, and
    the very next cleaned dictation works.
    """
    stored: list[object] = []
    cleaner = object()

    def build(_cfg):  # noqa: ANN001, ANN202
        if not stored:
            raise CredentialError("ANTHROPIC_API_KEY is not set")
        return cleaner

    obj, _, _, calls, fake_process = _dictation(cleanup=FakeCleanupSource(build))
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def dictate() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    asyncio.run(dictate())
    assert isinstance(calls[0]["cleaner"], CleanupUnavailable), (
        "the first dictation was handed a cleaner from an empty store"
    )

    stored.append("a key arrived while Tersio was running")

    asyncio.run(dictate())
    assert calls[1]["cleaner"] is cleaner, (
        "the second dictation did not see the key — the daemon is holding one "
        "answer for the whole run again (issue #95)"
    )


def test_a_raw_dictation_never_asks_where_the_key_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``docs/internals/api-key.md``: raw dictation needs no key and no network.

    Since issue #95 the answer comes from the desktop secret store rather than
    from start-up, so asking for it costs a D-Bus round trip.  Asking on the
    raw road would put that round trip in front of the one hotkey that is meant
    to work offline — and it would do it on every single raw dictation, because
    a machine with no key stored caches nothing.
    """
    source = FakeCleanupSource(lambda _cfg: object())
    obj, _, _, calls, fake_process = _dictation(cleanup=source)
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert source.asked == 0, "a raw dictation went looking for the cleanup key"
    assert calls[0]["cleaner"] is None


def test_the_key_is_looked_for_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The lookup blocks, so it must not block the loop.

    ``tersio/secretstore_dbus.py`` ends every read in a bounded
    ``thread.join`` — up to seven seconds when there is nothing to find, which
    is the ordinary state between login and ``./run.sh setup``.  Run on the
    daemon's own loop that is seven seconds with no hotkeys, no notifications
    and no box confirmations: the whole of Tersio, stopped, by the one dictation
    that had no key.

    Checked by which thread the lookup runs on, because that is the fact the
    fix turns on and a timing assertion would be a flake.
    """
    loop_thread = threading.current_thread()
    ran_on: list[object] = []

    def build(_cfg):  # noqa: ANN001, ANN202
        ran_on.append(threading.current_thread())
        return object()

    obj, _, _, _, fake_process = _dictation(cleanup=FakeCleanupSource(build))
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert ran_on, "the cleaned dictation never asked for a key at all"
    assert ran_on[0] is not loop_thread, (
        "the secret-store lookup ran on the event loop — a locked or missing "
        "keyring would freeze Tersio for as long as it takes to give up"
    )


def test_a_cleaned_dictation_tells_the_tray_what_it_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GitHub issue #43: the icon in the panel is what says there is no key.

    It costs no extra lookup — the answer a cleaned dictation already asked for
    is the answer the icon needs — and it is the cheapest moment to learn,
    because a cleaned dictation is exactly when a missing key matters.
    """
    stored: list[object] = []

    def build(_cfg):  # noqa: ANN001, ANN202
        if not stored:
            raise CredentialError("ANTHROPIC_API_KEY is not set")
        return object()

    obj, _, _, _, fake_process = _dictation(cleanup=FakeCleanupSource(build))
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def dictate() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    asyncio.run(dictate())
    assert obj.cleanup_state.available is False
    assert obj.cleanup_state.remedy is not None, "the icon has no fix to name"

    stored.append("a key arrived while Tersio was running")

    asyncio.run(dictate())
    assert obj.cleanup_state.available is True, (
        "the icon would still be saying there is no key after one was stored"
    )


def test_a_raw_dictation_tells_the_tray_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It never asked, so it has nothing to report.

    Recording anything here would mean either a second lookup on the one road
    that must not make one, or writing "cleanup works" from a dictation that
    never checked.

    Turns red when a raw dictation calls ``cleanup_state.record(...)`` (for
    example ``record(None, None)``): the state starts as *unavailable*, so
    any write from the raw road flips it, and any lookup shows in ``asked``.
    """
    def refuse(_cfg):  # noqa: ANN001, ANN202
        raise CredentialError("ANTHROPIC_API_KEY is not set")

    source = FakeCleanupSource(refuse)
    obj, _, _, _, fake_process = _dictation(cleanup=source)
    monkeypatch.setattr(pipeline, "process", fake_process)
    unavailable = source.current()
    assert isinstance(unavailable, CleanupUnavailable)
    source.asked = 0

    async def drive() -> None:
        await obj.cleanup_state.record(unavailable)
        assert obj.cleanup_state.available is False
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())

    assert source.asked == 0, "a raw dictation looked the cleanup key up"
    assert obj.cleanup_state.available is False
    assert obj.cleanup_state.reason == unavailable.reason


# ---------------------------------------------------------------------------
# The endings the presenter used to never hear (GitHub issue #33)
# ---------------------------------------------------------------------------
# The daemon holds one of the three, and it is the one that happens while the
# sign still says *listening*: a recording the microphone would not close.
# Until the overlay was drawn this cost nothing; afterwards it is a sign left up
# for a dictation that is already over.  ``tersio/present.py`` has the argument.


def test_a_microphone_that_fails_at_the_stop_takes_the_sign_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The dictation is lost, and the sign has to stop claiming otherwise.

    There is no *transcribing* here — the recording never closed, so nothing
    reaches the models and nothing reaches the pipeline.  The presenter hears
    the ending from the daemon or from nowhere.
    """
    obj, parts, _, calls, fake_process = _dictation(
        recorder=FakeRecorder(stop_error=RecorderError("the stream died"))
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())
    assert calls == []
    assert parts["presenter"].states == ["listening", "ended"]


def test_a_stranded_dictation_with_nothing_to_hand_over_takes_the_sign_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It claimed the sign when it started, so it owes an ending.

    Without it the sign stays on *Listening* for a dictation that is over, and
    the next one ends without the sign coming down.
    """
    obj, parts, _, calls, fake_process = _dictation(
        recorder=FakeRecorder(stop_error=RecorderError("the stream died"))
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_STRANDED)

    asyncio.run(drive())
    assert calls == []
    assert parts["presenter"].states == ["listening", "ended"]


def test_a_stranded_dictation_says_it_is_transcribing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It is the only thing Tersio is doing, so the sign should say so.

    The old mid-flight rescue deliberately skipped this, because a *new*
    dictation was starting in the same breath and the sign had to show that one
    listening rather than this one transcribing.  Since GitHub issue #56 the
    press that ends a stranded dictation starts nothing, so there is no second
    dictation to defer to and the honest thing is what every other ending does.
    """
    obj, parts, _, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_STRANDED)

    asyncio.run(drive())
    assert parts["presenter"].states == ["listening", "transcribing"]


def test_a_stranded_dictation_gives_the_sign_back_when_its_text_is_delivered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stranded dictation is delivered by a road the wrapped presenter does not lay.

    :class:`tersio.daemon._ClipboardOnlyPresenter` copies the text itself
    rather than letting the presenter underneath paste it, so that presenter
    would otherwise never learn the dictation was over — and the sign would
    count it as live for the rest of the run.  Every dictation told *listening*
    owes exactly one ending, and this is how a stranded one pays it.
    """
    delivery = FakeDelivery()
    # Pasting on, because the wrapper this test is about exists only then
    # (GitHub issue #152).
    cfg = Config._defaults()
    cfg.paste_into_focused_window = True
    obj, parts, _, calls, fake_process = _dictation(
        cfg=cfg, delivery=delivery, recorder=LengthCountingRecorder()
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_STRANDED)

    asyncio.run(drive())

    stranded = calls[0]["presenter"]
    before = list(parts["presenter"].states)
    asyncio.run(stranded.present(FinishedDictation(text="hej", mode=pipeline.MODE_RAW)))
    assert parts["presenter"].states == [*before, "ended"]

    # And the other ending goes through too, for a stranded dictation that
    # produced no text at all — the pipeline calls it on exactly the same
    # presenter.
    asyncio.run(stranded.ended())
    assert parts["presenter"].states == [*before, "ended", "ended"]


def test_a_presenter_that_falls_over_at_the_ending_never_costs_a_dictation(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """The third state gets the same tolerance as the first two.

    ``FakePresenter`` raises on every state it is asked to show, including this
    one, and the dictation still ends the way it was going to end: the user is
    told the microphone failed, and Tersio's own breakage is in the log rather
    than swallowed.
    """
    obj, parts, _, _, fake_process = _dictation(
        presenter=FakePresenter(error=RuntimeError("the overlay fell over")),
        recorder=FakeRecorder(stop_error=RecorderError("the stream died")),
    )
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    with caplog.at_level("ERROR"):
        asyncio.run(drive())

    assert parts["notifier"].said == ["The microphone failed — this dictation is lost"]
    assert "could not show ended" in caplog.text


# ---------------------------------------------------------------------------
# Paused
# ---------------------------------------------------------------------------
# GitHub issue #39.  A paused Tersio still holds its four global shortcuts and
# still has both Whisper models in memory, so it comes back instantly.  What it
# does is refuse to *begin* anything.  The flag lives in `tersio/tray.py`,
# because the tray is the only thing that writes it; this is the seam the
# ticket names as the one that has to be tested, because it is the only place
# the refusal actually happens.


def test_a_paused_daemon_opens_no_microphone() -> None:
    obj, parts, _, _, _ = _dictation(pause=_paused())

    asyncio.run(obj.on_gesture(CLEANED_KEY, Gesture.START))

    assert parts["recorder"].starts == 0


def test_a_paused_daemon_runs_no_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    """No stop of any kind reaches the pipeline while nothing was started.

    Honestly stated: production cannot produce this exact pair — the refused
    ``START`` resets the gesture machine, so the real listener could never
    emit a ``STOP_HOLD`` after it (wave review 2026-08-27, finding 6).  The
    stray stop is driven anyway because ``on_gesture`` is a public seam and a
    stop arriving with nothing started must run nothing, whatever sent it.
    """
    obj, _, _, calls, fake_process = _dictation(pause=_paused())
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())

    assert calls == []


def test_a_paused_daemon_writes_no_log_line(tmp_path) -> None:  # noqa: ANN001
    """The acceptance criterion, and it is about ``empirics.jsonl``.

    That file is the record of everything Tersio has been asked to do, and a
    pause is Tersio not being asked.  A line written for a press that did
    nothing would put a dictation that never happened into the corpus the
    cleanup is measured against.
    """
    obj, _, _, _, _ = _dictation(
        pause=_paused(), marker=verdict.Marker(path=tmp_path / "empirics.jsonl")
    )
    obj.marker.remember("2026-08-23T10:00:00.000+02:00")

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(MARK_KEY, shortcuts.PRESS)

    asyncio.run(drive())

    assert not (tmp_path / "empirics.jsonl").exists()


def test_the_mark_key_records_no_judgment_while_paused(tmp_path) -> None:  # noqa: ANN001
    """It is a hotkey like the other three, and pause is about all four.

    Pausing for somebody else at the keyboard and coming back to find the last
    dictation marked wrong would be worse than a lost press: the mark is what
    the cleanup is tuned against (GitHub issue #35).
    """
    obj, parts, _, _, _ = _dictation(
        pause=_paused(), marker=verdict.Marker(path=tmp_path / "empirics.jsonl")
    )

    asyncio.run(obj.on_gesture(MARK_KEY, shortcuts.PRESS))

    assert parts["notifier"].said == []


def test_a_paused_press_is_taken_back_off_the_gesture_machine() -> None:
    """Otherwise the key does nothing every *other* press after a resume.

    The gesture machine reported START, so it believes a dictation is running.
    Left believing it, the next press reads as the second tap that ends one —
    the same fault a refused press has, and the same fix.
    """
    obj, _, listener, _, _ = _dictation(pause=_paused())

    asyncio.run(obj.on_gesture(CLEANED_KEY, Gesture.START))

    assert listener.resets == [CLEANED_KEY]


def test_a_paused_daemon_says_nothing_on_screen() -> None:
    """The icon is the answer, and it is already showing it.

    A card per press would turn a deliberate pause into a program complaining
    about being paused.
    """
    obj, parts, _, _, _ = _dictation(pause=_paused())

    asyncio.run(obj.on_gesture(CLEANED_KEY, Gesture.START))

    assert parts["notifier"].said == []


def test_a_dictation_already_being_spoken_survives_a_pause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the beginnings are refused.  Nothing recorded is ever thrown away.

    Pausing mid-sentence is an ordinary thing to do — the call comes in while
    the key is held — and the speech already in the microphone is worth as much
    as any other.  So the ending goes through and the pipeline runs.
    """
    pause = tray.Pause()
    obj, parts, _, calls, fake_process = _dictation(pause=pause)
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        pause.toggle()
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())

    assert parts["recorder"].stops == 1
    assert [c["mode"] for c in calls] == [pipeline.MODE_RAW]


def test_resuming_dictates_again_with_nothing_rebuilt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """"Unpause restores them, all without restarting" — the criterion.

    The same object, the same microphone, the same models: the flag goes back
    and the next press is an ordinary press.
    """
    pause = _paused()
    obj, parts, _, calls, fake_process = _dictation(pause=pause)
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        pause.toggle()
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    asyncio.run(drive())

    assert parts["recorder"].starts == 1
    assert [c["mode"] for c in calls] == [pipeline.MODE_RAW]


def test_a_daemon_nobody_paused_is_not_paused() -> None:
    """``Dictation`` builds its own flag when none is passed, and it is off.

    Every other test in this file relies on that, and it is what the daemon
    relies on for the run in which the tray could not be built at all.
    """
    obj, _, _, _, _ = _dictation()

    assert obj.paused is False


# ---------------------------------------------------------------------------
# What the teardown can see about a recording that never ended
# (GitHub issue #77 — the whole-run half is driven in
# ``tests/test_shutdown_names_what_it_loses.py``)
# ---------------------------------------------------------------------------

def _running_recording_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The lines about a recording the shutdown was about to clear."""
    return [
        record.getMessage()
        for record in caplog.records
        if "still being recorded when Tersio was shut down" in record.getMessage()
    ]


def test_the_running_recording_is_named_by_the_hotkey_that_owns_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Which key was held decides what the lost dictation would have been.

    A cleaned dictation and a raw one are different losses to the person who
    spoke them — one was going to be tidied up, the other was going to come back
    word for word — so the line names the mode rather than saying "a dictation".
    """
    obj, _, _, _, _ = _dictation()

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        asyncio.run(drive())
        obj.report_lost_dictations()

    lines = _running_recording_lines(caplog)
    assert len(lines) == 1, lines
    assert lines[0].startswith(f"a {pipeline.MODE_CLEANED} dictation"), lines[0]
    assert "s of speaking so far" in lines[0], lines[0]


def test_a_microphone_that_never_opened_leaves_nothing_for_the_teardown_to_name(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The clock is started with the claim on the microphone, not before it.

    A start that failed leaves the key owning nothing, and a teardown that
    announced a lost recording there would be inventing speech that was never
    captured — which is worse than saying nothing, because it is the one line
    the user is meant to trust.
    """
    obj, _, _, _, _ = _dictation(
        recorder=FakeRecorder(start_error=RecorderError("no microphone"))
    )

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, Gesture.START)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        asyncio.run(drive())
        obj.report_lost_dictations()

    assert _running_recording_lines(caplog) == []


def test_a_finished_dictation_leaves_no_recording_for_the_teardown_to_name(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The clock is cleared with the claim, in the same breath.

    Left set, every quit for the rest of the run would announce the last
    dictation as a recording still in progress — and a report that cries wolf on
    every quit is worth nothing on the quit where it mattered.
    """
    obj, _, _, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        asyncio.run(drive())
        obj.report_lost_dictations()

    assert _running_recording_lines(caplog) == []


# ---------------------------------------------------------------------------
# An exception on its way out of a gesture (GitHub issue #73)
# ---------------------------------------------------------------------------
# The chain was asserted at both ends and not across the join. Two tests used to
# drive a raising ``pipeline.process`` from here; GitHub issue #66 deleted them,
# rightly — they reached into a set that no longer exists and drove a ``START,
# START`` sequence ``Gesture`` cannot emit. What went with them was the only
# proof that an exception escaping ``_stop`` actually *reaches* the backstop.
# ``tests/test_hotkey_shortcuts.py::test_a_gesture_handler_that_falls_over_is_never_silent``
# shows the backstop logging properly, but it substitutes a deliberately broken
# handler for the real ``Dictation.on_gesture`` — so a change that swallowed an
# exception inside ``on_gesture`` left every test green.
#
# **This is the daemon's file and not the hotkey file**, for two reasons. The
# link that had no test is inside ``Dictation`` — that a failed dictation is not
# quietly absorbed on its way out of ``on_gesture`` — and the listener's own end
# of the chain is already driven where the listener lives. And a real
# ``Dictation`` writes to the empirics log unless something stops it: the
# autouse ``_never_the_real_log`` fixture at the top of this file is what stops
# it, and ``CLAUDE.md`` § Tests is unambiguous about the one directory the suite
# must never touch. Building a Dictation in the hotkey file would mean copying
# that fixture there or trusting nothing to reach the log.
#
# What is faked here is the desktop, not the daemon: a bus that takes the
# listener's message handler and a portal that says all four shortcuts are
# already registered. That is deliberately the *quiet* answer — a portal
# reporting a missing shortcut would have the listener call ``BindShortcuts``,
# which on a real desktop opens KDE's Shortcuts window (``CLAUDE.md`` § Traps).


class _DeafBus:
    """Takes the listener's message handler and offers nothing else."""

    def __init__(self) -> None:
        self.handlers: list = []

    def add_message_handler(self, handler) -> None:  # noqa: ANN001
        self.handlers.append(handler)


class _SettledPortal:
    """Answers the two calls ``HotkeyListener.start`` makes on a settled desktop.

    Every shortcut is reported as already registered, so nothing is bound and no
    settings window would open on a real one.
    """

    async def add_match(self, rule: str) -> None:  # noqa: ARG002
        return None

    async def request(self, interface, member, signature, body, **kwargs):  # noqa: ANN001, ARG002
        class _Value:
            def __init__(self, value) -> None:  # noqa: ANN001
                self.value = value

        if member == "CreateSession":
            return None, {"session_handle": _Value("/session/1")}
        if member == "ListShortcuts":
            return None, {
                "shortcuts": _Value([(s.id, {}) for s in default_shortcuts()])
            }
        raise AssertionError(f"the listener asked the desktop for {member}")


def _portal_signal(shortcut_id: str, member: str) -> object:
    """One ``Activated`` or ``Deactivated`` message, as the portal sends it."""
    from dbus_fast import MessageType

    class Signal:
        message_type = MessageType.SIGNAL
        interface = portal_hotkeys.INTERFACE
        member = ""
        body: list = []

    signal = Signal()
    signal.member = member
    signal.body = ["/session/1", shortcut_id, 0, {}]
    return signal


def test_a_dictation_that_fails_in_the_pipeline_reaches_the_listeners_backstop(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The whole chain, driven once: a real gesture, a real handler, a real backstop.

    Nothing awaits a gesture's task, so an exception has exactly one place left
    to go — ``HotkeyListener._finished``. If it never gets there, a dictation is
    lost with nothing said about it anywhere, which is a silent failure, and no
    failure may be silent.

    **The sequence is one ``Gesture`` can actually emit**, and that is half the
    point of the ticket (GitHub issue #73). Two signals in and one out: press,
    release inside the hold threshold, press again — the tap-to-start,
    tap-to-stop gesture, which the machine reports as ``START`` and then
    ``STOP_TOGGLE``. The pair of tests this replaces drove ``START`` twice in a
    row, a sequence that stopped existing with GitHub issue #56, and they went
    on passing against a path production could not take.

    Only the desktop is faked. ``Dictation.on_gesture`` is the real one, the
    listener is the real one, and ``pipeline.process`` is the one thing replaced
    — with something that raises, which is what a dictation failing looks like
    from here.
    """
    obj, _, _, _, _ = _dictation()

    async def explode(*_args: object, **_kwargs: object) -> None:
        # No message, deliberately: under ``%s`` an exception like this prints
        # as an empty string, and the backstop's line would name nothing. It is
        # logged with ``%r`` for exactly that reason.
        raise RuntimeError

    monkeypatch.setattr(pipeline, "process", explode)

    async def drive() -> None:
        listener = portal_hotkeys.HotkeyListener(_DeafBus(), _SettledPortal(), obj.on_gesture)
        await listener.start()
        obj.attach(listener)

        listener._on_signal(_portal_signal(CLEANED_KEY, "Activated"))     # noqa: SLF001
        listener._on_signal(_portal_signal(CLEANED_KEY, "Deactivated"))   # noqa: SLF001
        listener._on_signal(_portal_signal(CLEANED_KEY, "Activated"))     # noqa: SLF001

        while listener._tasks:  # noqa: SLF001
            await asyncio.gather(*listener._tasks, return_exceptions=True)  # noqa: SLF001
            # The done callback runs on the next turn of the loop, not when
            # gather returns, so give it one.
            await asyncio.sleep(0)

    with caplog.at_level(logging.ERROR, logger="tersio.hotkey"):
        asyncio.run(drive())

    assert "the gesture handler failed" in caplog.text, (
        "the pipeline's failure never reached the listener's backstop"
    )
    assert "RuntimeError" in caplog.text, "the failure was logged as an empty string"
    assert "Traceback" in caplog.text, "nothing says where it broke"
