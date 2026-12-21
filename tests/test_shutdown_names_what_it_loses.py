"""A dictation the shutdown takes with it is named, never dropped in silence.

One behaviour, in one file: GitHub issue #69, widened by #77 and #78 until it
covers the whole road a dictation travels.  #69 named a dictation inside the
pipeline.  #77 added the one still being recorded, and #78 the one in the gap
between the microphone handing its samples over and the pipeline door — a gap
the stranded path holds already-captured speech in for as long as a notification
card takes to answer.

Tersio does not wait for a transcription when it is asked to quit, and it never
will — a user pressing Ctrl+C wants the program gone, not four more seconds of
Whisper.  The consequence is that a dictation inside the pipeline at that moment
is lost, and until this ticket it was lost with nothing said anywhere.  The
audio is written *after* the transcription succeeds
(:func:`tersio.pipeline.process`), so what disappears is the recording as well
as the text — potentially minutes of speech.

#79 then put the same announcement where the user is: a notification card that
does not expire, raised from the teardown after the log lines are written.  The
log was the only place it went, and a Tersio started at login (#39) has no
terminal — so the most valuable thing Tersio ever has to say was being said to
nobody.

What is tested here is the announcement, not a rescue.  The teardown names the
loss and moves on; nothing below waits for a pipeline, and one of the tests
pins that it cannot start to.  The card obeys the same rule from the outside:
it is raised after the synchronous report and bounded by the notifier's own
short call timeout, and one of the tests pins that a card which fails cannot
cost the microphone.

#89 then stopped the announcement being wrong about the one dictation it is
worst to be wrong about: the one the user is looking at.  A record stays in
flight until the pipeline returns, and the text reaches the user well before
that — so a Quit landing in the tail put "1 dictation was lost" on a card that
does not expire, beside the box holding the text.  Those records are worded
apart now: the text is safe, and what may be missing is the log line and the
recording.

#90 carried the whole announcement down the two roads it had never been carried
down — a portal that never answers and a portal that refuses.  Both used to
clear a dictation with nothing said anywhere.  #91 then moved the card behind
the microphone in the queue: it needs the bus and nothing else, so waiting on it
in front of the release held the microphone and the KWin script for as long as a
notification service that had stopped answering took to time out.

The whole desktop is faked, in the shape ``tests/test_no_cleanup_key.py``
established and ``tests/test_overlay_off_the_loop.py`` reused: no microphone, no
Whisper, no message bus, no portal, no window, no GTK.  The difference from
those two files is that the hotkeys here usually *succeed*, because most of this
file has to reach :func:`tersio.daemon.run`'s final ``finally`` — the two files
above stop the run at a portal that refuses, which leaves by the other route.
Since #90 that route is tested here too, and by the same door.
"""

from __future__ import annotations

import asyncio
import logging

import numpy as np
import pytest

from cleanupsources import always, source_from
from lostrelease import FakeLostReleaseWatch
from desktops import NoProfileWindow, PARTS, fake_detect
from tersio import audiostore, daemon, emplog, pipeline
from tersio.config import Config
from tersio.shortcuts import Gesture, default_shortcuts
from tersio.desktop.portal import PortalError, PortalTimeout
from tersio.present import Delivered, FinishedDictation

CLEANED_KEY, RAW_KEY, MARK_KEY, TRANSLATE_KEY, _REVISE_KEY = (s.id for s in default_shortcuts())

#: How long the driver waits for the run to reach a state it needs.  A bound
#: rather than a measurement: nothing in this file waits for anything real, so
#: spending any of this means the test is failing.
STEP_TIMEOUT_S = 5.0

#: The recording the fake microphone hands over.  Written as the arithmetic
#: rather than as two constants so the seconds and the samples cannot drift.
RECORDED_SECONDS = 3.5
RECORDED_SAMPLES = int(Config._defaults().sample_rate * RECORDED_SECONDS)

#: What the fake below calls the model that hears every dictation first.
FIRST_PASS_MODEL = "fake/detecting"


@pytest.fixture(autouse=True)
def _never_the_real_log(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    """Keep this file off ``~/.local/state/tersio/``.

    :func:`tersio.daemon.run` prunes the kept audio at startup and takes no
    ``directory=``, so a test that starts the daemon would *delete* Nicklas's
    own recordings.  :func:`tersio.audiostore.audio_dir` asks
    :func:`tersio.emplog.log_path` where the log is on every call, so
    redirecting the log redirects the audio with it (``CLAUDE.md`` § Tests).
    """
    monkeypatch.setattr(emplog, "log_path", lambda: tmp_path / "empirics.jsonl")
    assert audiostore.audio_dir() == tmp_path / "audio"


# ---------------------------------------------------------------------------
# The desktop, faked
# ---------------------------------------------------------------------------

class FakeTranscriber:
    """Whisper's name, without Whisper.  Nothing here transcribes anything."""

    first_pass_model = FIRST_PASS_MODEL
    allowed_languages: list[str] = []


class FakePresenter:
    """The whole presenter surface, and nothing drawn.

    Whole because a fake missing a state is a test that passes while checking
    nothing — both callers catch what the presenter throws (``CLAUDE.md``
    § Tests, GitHub issue #61).
    """

    def standing_box_to_put_away(self):  # noqa: ANN201
        """The box surface a dictation press asks with pasting off: none stands
        here (GitHub issues #723, #725)."""
        return None

    async def listening(self) -> None:
        return None

    async def transcribing(self) -> None:
        return None

    async def cleaning(self) -> None:
        return None

    async def translating(self) -> None:
        return None

    async def present(self, dictation: FinishedDictation) -> Delivered:
        return Delivered(pasted=True)

    async def ended(self) -> None:
        return None

    async def recorded(self, stamp: str | None) -> None:
        return None


class FakeRecorder:
    """A microphone that opens instantly and hands over a known length.

    It counts its stops because the teardown must never make one: a report of a
    running recording asks the recorder nothing (GitHub issue #77).  Asking
    would be a rescue, and ``Recorder.stop`` takes the lock a start in progress
    can hold for the whole readiness timeout — which is a shutdown made to wait.
    """

    def __init__(self) -> None:
        self.closed = False
        self.stops = 0

    def start(self) -> None:
        return None

    #: What the real recorder reports after a stop; the daemon reads it (#271).
    microphone_lost_after_s = None

    def stop(self):  # noqa: ANN201
        self.stops += 1
        return np.zeros(RECORDED_SAMPLES, dtype=np.float32)

    def close(self) -> None:
        self.closed = True


class FakeFocusGuard:
    """The KWin script, without KWin.

    ``closed`` is read by GitHub issue #91's tests: the teardown lets this go
    before it waits for anything on screen, and the only way to see the order
    is to look at the flag from inside the notifier.
    """

    def __init__(self) -> None:
        self.closed = False

    async def start(self) -> bool:
        return False

    async def close(self) -> None:
        self.closed = True

    async def current(self):  # noqa: ANN202
        return None

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


class FakeNotifier:
    """The whole notifier surface: ``start``, ``say`` and ``stay``.

    ``stayed`` is kept apart from ``said`` because which of the two a message
    arrived on is part of what GitHub issue #79 decided: a shutdown's loss is
    news that has to outlive the process, and a six-second card raised as
    Tersio disappears is one the user may never look at.
    """

    def __init__(self) -> None:
        self.said: list[str] = []
        self.stayed: list[str] = []
        #: The desktop this notifier was built into, filled in by
        #: :func:`_fake_the_whole_desktop` before the run starts.  It is how a
        #: notifier can look at the bus *while it is speaking*, which is the
        #: only way to tell a card raised before the teardown from one raised
        #: after it — the notifier speaks over that bus, and nothing in it
        #: raises when the bus has gone (GitHub issue #79).
        self.desktop: "_Desktop | None" = None

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.said.append(message)
        self.stayed.append(message)


class _FakeStartable:
    """A Delivery that takes the keyboard without asking anybody."""

    async def start(self) -> None:
        return None


class FakeBus:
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


class SilentListener:
    """Hotkeys that are claimed without a portal and then never fire.

    Every gesture in this file is delivered by calling
    :meth:`~tersio.daemon.Dictation.on_gesture` directly, which is what the real
    listener does with the signals it receives.  This one exists so that
    ``run()`` gets *past* the hotkeys and reaches the wait an interrupt ends —
    the two other whole-desktop test files stop the run right here instead.
    """

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        self.resets: list[str] = []

    async def start(self) -> None:
        return None

    def reset(self, shortcut_id: str) -> None:
        self.resets.append(shortcut_id)


class _NoOverlay:
    """Stands in for :mod:`tersio.overlay` so no GTK import can fire.

    ``wrap`` hands the paster straight back, which is what the real one does on
    a machine that cannot draw.
    """

    @staticmethod
    def wrap(presenter, **_):  # noqa: ANN001, ANN205
        return presenter


class _NoBox:
    """Stands in for :mod:`tersio.box` so no GTK import can fire.

    ``build`` hands back a presenter with no drawing, which is what the real
    one does on a machine that cannot draw — and which is what every dictation
    in this file needs, since none of them may reach a window.  Without it a
    ``run()`` on this machine builds a real box: all four system packages are
    installed here, so the build succeeds (``docs/internals/box-and-judgments.md``).

    It is handed the presenter to give back rather than making one, so a test
    that has to park *inside* a state can pass its own — which is how the gap
    before the pipeline is reached at all (GitHub issue #78).
    """

    def __init__(self, presenter: FakePresenter) -> None:
        self._presenter = presenter

    def build(self, **_):  # noqa: ANN003, ANN202
        return self._presenter


class _Desktop:
    """What ``run()`` built while every real collaborator was replaced."""

    def __init__(self) -> None:
        self.dictations: list[daemon.Dictation] = []
        self.recorders: list[FakeRecorder] = []
        #: The one bus the run is given, made here rather than by the seam so a
        #: test can read it after the run has ended (GitHub issue #79 needs to
        #: know the card was raised while it was still connected).
        self.bus = FakeBus()
        #: The notifier the run speaks through, which is where a shutdown's
        #: loss now goes as well as to the log (GitHub issue #79).
        self.notifier = FakeNotifier()
        #: The focus guards the run built — one, always.  Kept so a test can
        #: read whether it had been let go when the card was raised (GitHub
        #: issue #91).
        self.focus_guards: list[FakeFocusGuard] = []


def _fake_the_whole_desktop(
    monkeypatch: pytest.MonkeyPatch,
    *,
    presenter: FakePresenter | None = None,
    notifier: FakeNotifier | None = None,
) -> _Desktop:
    """Replace everything ``run()`` would otherwise ask the machine for.

    The returned object collects the two things the tests need a handle on: the
    :class:`~tersio.daemon.Dictation` the run builds, which is how a dictation
    is put into the pipeline, and the recorder, which is how the teardown's
    other half is checked.

    *presenter* and *notifier* stand in for the defaults when a test needs to
    park inside one of them.  Both are the daemon's own — the presenter reaches
    :class:`~tersio.daemon.Dictation` through the box seam, and the notifier
    through :class:`~tersio.notify.Notifier` — which is what puts a shutdown
    between the microphone handover and the pipeline (GitHub issue #78).
    """
    built = _Desktop()
    real_dictation = daemon.Dictation
    seen = presenter if presenter is not None else FakePresenter()
    heard = notifier if notifier is not None else built.notifier
    built.notifier = heard
    heard.desktop = built

    def recording_dictation(**kwargs):  # noqa: ANN003, ANN202
        obj = real_dictation(**kwargs)
        built.dictations.append(obj)
        return obj

    def recording_recorder(**_):  # noqa: ANN003, ANN202
        made = FakeRecorder()
        built.recorders.append(made)
        return made

    async def fake_session_bus():  # noqa: ANN202
        return built.bus

    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", lambda **_: FakeTranscriber())
    monkeypatch.setattr(daemon, "Recorder", recording_recorder)
    monkeypatch.setattr(daemon, "session_bus", fake_session_bus)
    monkeypatch.setattr(daemon, "detect", fake_detect)
    monkeypatch.setattr(PARTS, "portal", lambda _bus: object())
    # The watch that ends a dictation whose key release the desktop lost
    # (GitHub issue #55). It listens on the bus, so it is replaced here for
    # the same reason the portal above is.
    monkeypatch.setattr(daemon, "LostReleaseWatch", FakeLostReleaseWatch)
    monkeypatch.setattr(PARTS, "delivery", lambda _bus, _portal: _FakeStartable())
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: heard)
    def recording_focus_guard(_bus):  # noqa: ANN001, ANN202
        made = FakeFocusGuard()
        built.focus_guards.append(made)
        return made

    monkeypatch.setattr(PARTS, "focus", recording_focus_guard)
    monkeypatch.setattr(daemon, "PastingPresenter", lambda **_: seen)
    monkeypatch.setattr(daemon, "overlay", _NoOverlay())
    monkeypatch.setattr(daemon, "box", _NoBox(seen))
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )
    monkeypatch.setattr(PARTS, "listener", SilentListener)
    monkeypatch.setattr(daemon, "Dictation", recording_dictation)
    return built


# ---------------------------------------------------------------------------
# One interrupted run
# ---------------------------------------------------------------------------

class _Shutdown:
    """What one interrupted run leaves behind for the assertions to read."""

    def __init__(self, desktop: _Desktop) -> None:
        self.desktop = desktop
        #: How many fake pipeline calls ever *returned*.  Always zero: the fake
        #: parks on an event nothing sets, so anything above zero would mean a
        #: pipeline was released, and a run that ended is a run that did not
        #: wait for one.
        self.pipeline_returns = 0
        #: The log line the fake pipeline wrote, when it was told to write one.
        self.stamp: str | None = None
        #: What ``run()`` answered, for the drivers whose run *returns* rather
        #: than being cancelled — the two portal failures (GitHub issue #90).
        self.exit_code: int | None = None


async def _wait_until(predicate, timeout: float, what: str) -> None:  # noqa: ANN001
    """Give the loop something small to do until *predicate* answers True."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"{what} never happened")
        await asyncio.sleep(0.001)


async def _one_dictation(obj: daemon.Dictation) -> None:
    """Press the raw hotkey and let it go, which ends inside the pipeline."""
    await obj.on_gesture(RAW_KEY, Gesture.START)
    await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)


def _shut_down_mid_pipeline(
    monkeypatch: pytest.MonkeyPatch,
    *,
    dictations: int = 1,
    log_the_line: bool = False,
    keep_the_audio: bool = False,
    notifier: FakeNotifier | None = None,
) -> _Shutdown:
    """Interrupt a real ``run()`` with *dictations* stuck in the pipeline.

    The pipeline is faked to park on an event nothing ever sets, so the
    dictations are inside it and staying there.  The run is then **cancelled**,
    which is what ``asyncio.run`` does to it when Ctrl+C arrives — so the
    teardown under test is reached the way the real one is, rather than by
    calling the announcing method.

    Only the first dictation gets as far as the fake pipeline; any after it are
    held at the pipeline lock, which is where a second dictation spoken while
    the first is transcribing really does wait.

    *log_the_line* makes the fake pipeline write the first dictation's log line
    before it parks, which is what the real one does immediately before it
    writes the audio.  *keep_the_audio* then puts a file where that line's
    timestamp says it goes, standing in for a write that succeeded.

    *notifier* stands in for the default when a test needs to watch the card the
    teardown raises, or to make raising it fail (GitHub issue #79).
    """
    desktop = _fake_the_whole_desktop(monkeypatch, notifier=notifier)
    result = _Shutdown(desktop)
    parked = asyncio.Event()  # deliberately never set
    entered = 0

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        nonlocal entered
        if log_the_line:
            result.stamp = await asyncio.to_thread(
                kwargs["write_entry"],
                mode=mode,
                outcome="pasted_raw",
                raw_text="en mening",
                whisper_model=FIRST_PASS_MODEL,
            )
            if keep_the_audio and result.stamp is not None:
                path = audiostore.path_for(result.stamp)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"not really a wav")
        entered += 1
        await parked.wait()
        result.pipeline_returns += 1  # pragma: no cover — nothing releases it
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: bool(desktop.dictations), STEP_TIMEOUT_S, "the daemon started"
        )
        obj = desktop.dictations[0]

        gestures = []
        for wanted in range(1, dictations + 1):
            gestures.append(asyncio.create_task(_one_dictation(obj)))
            # ``_in_flight`` rather than the fake pipeline's own counter,
            # because only the first dictation reaches the fake at all: the
            # rest are queued at the pipeline lock and there is nothing else
            # that says they have got that far.  This is sequencing, not the
            # measurement — every assertion below reads the log.
            await _wait_until(
                lambda n=wanted: len(obj._in_flight) == n,
                STEP_TIMEOUT_S,
                "the dictation reached the pipeline",
            )
        # A dictation is in flight before the fake has written its log line
        # and its stand-in WAV, so a cancel sent now could land between the
        # two and make the teardown right to say the audio was never written
        # (GitHub issue #153).  ``entered`` counts only after both writes.
        await _wait_until(
            lambda: entered >= 1, STEP_TIMEOUT_S, "the fake pipeline did its writes"
        )

        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

        for gesture in gestures:
            gesture.cancel()
            with pytest.raises(asyncio.CancelledError):
                await gesture

    asyncio.run(drive())
    return result


def _losses(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The lines the teardown wrote about dictations it could not save."""
    return [
        record.getMessage()
        for record in caplog.records
        if "still in the pipeline when Tersio was shut down" in record.getMessage()
    ]


def _losses_before_the_pipeline(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The lines about a dictation that left the microphone and got no further.

    A sentence of its own rather than a clause inside :func:`_losses`' one,
    because it is a different fact: this dictation never reached the pipeline
    at all, so "still in the pipeline" would be the teardown saying something
    untrue about where the speech got to (GitHub issue #78).
    """
    return [
        record.getMessage()
        for record in caplog.records
        if "had not reached the pipeline when Tersio was shut down"
        in record.getMessage()
    ]


def _recordings_lost(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The lines about a recording that was still running (GitHub issue #77)."""
    return [
        record.getMessage()
        for record in caplog.records
        if "still being recorded when Tersio was shut down" in record.getMessage()
    ]


async def _stranded_dictation(obj: daemon.Dictation) -> None:
    """Press the raw hotkey, then end it as a dictation nobody released.

    The ending that takes the long way out of :meth:`~tersio.daemon.Dictation._stop`:
    it says so on a notification card before it hands anything to the pipeline,
    and that card is the window GitHub issue #78 is about.
    """
    await obj.on_gesture(RAW_KEY, Gesture.START)
    await obj.on_gesture(RAW_KEY, Gesture.STOP_STRANDED)


def _shut_down_mid_recording(monkeypatch: pytest.MonkeyPatch) -> _Shutdown:
    """Interrupt a real ``run()`` with the microphone still open.

    The hotkey is pressed and never let go, so the speech is inside the
    :class:`~tersio.audio.Recorder` — which :func:`tersio.daemon._shut_down`
    clears on the way past.  As with every other driver here the run is
    **cancelled**, so the announcement has to come out of ``run()``'s own
    ``finally`` rather than from a method a test called (GitHub issue #77).
    """
    desktop = _fake_the_whole_desktop(monkeypatch)
    result = _Shutdown(desktop)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: bool(desktop.dictations), STEP_TIMEOUT_S, "the daemon started"
        )
        obj = desktop.dictations[0]
        await obj.on_gesture(RAW_KEY, Gesture.START)
        assert obj._recording_for == RAW_KEY, (  # noqa: SLF001
            "the microphone never opened, so this test proves nothing"
        )

        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    asyncio.run(drive())
    return result


def _shut_down_before_the_pipeline(
    monkeypatch: pytest.MonkeyPatch, *, stranded: bool
) -> _Shutdown:
    """Interrupt a real ``run()`` inside the gap GitHub issue #78 is about.

    The samples have left the recorder and the pipeline has not been called
    yet.  Both awaits in that gap are driven, one per *stranded*: the
    notification card a dictation nobody released puts on screen, which is the
    two-second one the ticket names, and the ordinary path's *transcribing*
    sign.  Whichever is being driven parks on an event nothing sets, so the
    shutdown lands exactly there.

    The notifier parks only on the card that names a lost release — start-up
    puts cards of its own on screen, and a notifier that parked on the first
    of those would stop the run before it was ever ready.
    """
    arrived = asyncio.Event()
    parked = asyncio.Event()  # deliberately never set

    class _ParkingNotifier(FakeNotifier):
        async def say(self, message: str) -> None:
            await super().say(message)
            if "reported a release" in message:
                arrived.set()
                await parked.wait()

    class _ParkingPresenter(FakePresenter):
        async def transcribing(self) -> None:
            arrived.set()
            await parked.wait()

    desktop = _fake_the_whole_desktop(
        monkeypatch,
        notifier=_ParkingNotifier() if stranded else None,
        presenter=None if stranded else _ParkingPresenter(),
    )
    result = _Shutdown(desktop)

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        result.pipeline_returns += 1  # pragma: no cover — nothing gets here
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: bool(desktop.dictations), STEP_TIMEOUT_S, "the daemon started"
        )
        obj = desktop.dictations[0]
        speak = _stranded_dictation(obj) if stranded else _one_dictation(obj)
        gesture = asyncio.create_task(speak)
        await asyncio.wait_for(arrived.wait(), STEP_TIMEOUT_S)

        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

        gesture.cancel()
        with pytest.raises(asyncio.CancelledError):
            await gesture

    asyncio.run(drive())
    return result


# ---------------------------------------------------------------------------
# The announcement
# ---------------------------------------------------------------------------

def test_a_dictation_in_the_pipeline_at_shutdown_is_named_in_the_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The acceptance criterion, driven through the real teardown.

    Nothing here calls the announcing method: the run is cancelled, which is
    what happens to it when Ctrl+C reaches ``asyncio.run``, and the line has to
    come out of ``run()``'s own ``finally``.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        _shut_down_mid_pipeline(monkeypatch)

    lines = _losses(caplog)
    assert len(lines) == 1
    assert f"{RECORDED_SECONDS:.1f} s of speech" in lines[0], lines[0]
    assert "audio was never written" in lines[0], lines[0]


def test_the_line_says_the_audio_survived_when_it_did(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The interrupt can land *after* the write, and then nothing is gone.

    Saying "the recording is gone" about a recording sitting on disk would send
    the user looking for something they already have — and it would be the
    teardown guessing rather than looking.  The file's name is the log line's
    timestamp (:mod:`tersio.audiostore`), so it can be looked for.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(
            monkeypatch, log_the_line=True, keep_the_audio=True
        )

    assert result.stamp is not None
    line = _losses(caplog)[0]
    assert "audio was written" in line, line
    assert str(audiostore.path_for(result.stamp)) in line, line


def test_a_line_written_without_its_audio_still_reports_the_loss(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A log line proves nothing about the WAV: the line is written first."""
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(monkeypatch, log_the_line=True)

    assert result.stamp is not None
    line = _losses(caplog)[0]
    assert "audio was never written" in line, line


def test_every_dictation_the_shutdown_loses_is_named(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A second dictation queued behind the first is lost just as completely.

    The pipeline lock serialises dictations, so one being transcribed while the
    next waits its turn is ordinary — and both are inside the pipeline as far as
    the user is concerned.  Naming only the one holding the lock would leave the
    other exactly as silent as it was before this ticket.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        _shut_down_mid_pipeline(monkeypatch, dictations=2)

    assert len(_losses(caplog)) == 2


def test_an_ordinary_shutdown_with_nothing_in_flight_says_nothing_extra(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Which is every shutdown but the rare one.

    A line on every quit is a line nobody reads on the quit that matters.
    """
    desktop = _fake_the_whole_desktop(monkeypatch)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: any("ready." in r.getMessage() for r in caplog.records),
            STEP_TIMEOUT_S,
            "the daemon became ready",
        )
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        asyncio.run(drive())

    assert _losses(caplog) == []
    assert [r.closed for r in desktop.recorders] == [True]


def test_a_dictation_that_finished_is_not_announced_as_lost(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The bookkeeping has to be taken off again, or every quit names the last one.

    A dictation the user finished half an hour ago is not a loss, and reporting
    it as one would make the real report worthless — it would be one line among
    a hundred that mean nothing.
    """
    desktop = _fake_the_whole_desktop(monkeypatch)

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: bool(desktop.dictations), STEP_TIMEOUT_S, "the daemon started"
        )
        await _one_dictation(desktop.dictations[0])
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        asyncio.run(drive())

    assert any(
        "dictation ended:" in r.getMessage() for r in caplog.records
    ), "the dictation never ran, so this test proves nothing"
    assert _losses(caplog) == []


# ---------------------------------------------------------------------------
# A report of a loss, not a rescue
# ---------------------------------------------------------------------------

def test_the_shutdown_does_not_wait_for_the_pipeline(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The one thing this ticket must not quietly become.

    The fake pipeline parks on an event nothing ever sets, so a teardown that
    waited for it would never return and the driver would time out on its own
    bound.  The assertion reads the other half: the run ended and no pipeline
    call ever finished.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(monkeypatch)

    assert result.pipeline_returns == 0, (
        "a pipeline call finished, so the run may have waited for one — this "
        "test can no longer tell a report of a loss from a rescue"
    )
    assert len(_losses(caplog)) == 1


def test_the_microphone_is_still_released_after_the_announcement(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The announcement is added to the teardown, not put in front of it.

    A report that stopped the tidying would trade a log line for a microphone
    left open — and the teardown's own rule is that no step stops the next one.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(monkeypatch)

    assert [r.closed for r in result.desktop.recorders] == [True]


# ---------------------------------------------------------------------------
# A recording still running (GitHub issue #77)
# ---------------------------------------------------------------------------

def test_a_recording_still_running_at_shutdown_is_named_with_its_length(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The acceptance criterion, driven through the real teardown.

    A key held down when the machine logs out is the ordinary way this happens,
    and until this ticket the samples went into :func:`tersio.daemon._shut_down`
    and out again with nothing said.  Nothing here calls the announcing method:
    the run is cancelled, which is what Ctrl+C does to it, so the line has to
    come out of ``run()``'s own ``finally`` — the same one Quit leaves by.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        _shut_down_mid_recording(monkeypatch)

    lines = _recordings_lost(caplog)
    assert len(lines) == 1, lines
    assert "s of speaking so far" in lines[0], lines[0]
    assert "the recording is gone" in lines[0], lines[0]


def test_the_running_recording_is_never_asked_for_its_audio(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A report of a loss, not a rescue — the #77 half of that rule.

    ``Recorder.stop`` takes the lock a start in progress holds for the whole
    readiness timeout, so a teardown that called it to count the samples would
    be a shutdown that can wait seconds.  The length is measured from the clock
    instead, and the recorder is only ever *released*.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_recording(monkeypatch)

    assert [r.stops for r in result.desktop.recorders] == [0]
    assert [r.closed for r in result.desktop.recorders] == [True]


def test_a_shutdown_with_no_recording_running_says_nothing_about_one(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Which is every shutdown but the rare one, exactly as #69's line is.

    The dictation here is finished before the interrupt, so the microphone is
    closed and there is nothing being recorded.  A line here would be a line on
    almost every quit, and one nobody reads on the quit where it mattered.
    """
    desktop = _fake_the_whole_desktop(monkeypatch)

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: bool(desktop.dictations), STEP_TIMEOUT_S, "the daemon started"
        )
        await _one_dictation(desktop.dictations[0])
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        asyncio.run(drive())

    assert any(
        "dictation ended:" in r.getMessage() for r in caplog.records
    ), "the dictation never ran, so this test proves nothing"
    assert _recordings_lost(caplog) == []


# ---------------------------------------------------------------------------
# The gap between the microphone and the pipeline (GitHub issue #78)
# ---------------------------------------------------------------------------

def test_a_shutdown_between_the_microphone_and_the_pipeline_is_named(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The acceptance criterion for the ordinary ending.

    The samples are out of the recorder and the pipeline has not been called,
    so the old bookkeeping — taken at the pipeline door — had nothing on its
    list and the teardown printed nothing at all.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_before_the_pipeline(monkeypatch, stranded=False)

    lines = _losses_before_the_pipeline(caplog)
    assert len(lines) == 1, lines
    assert f"{RECORDED_SECONDS:.1f} s of speech" in lines[0], lines[0]
    assert "audio was never written" in lines[0], lines[0]
    assert result.pipeline_returns == 0, "the pipeline ran, so the gap was missed"


def test_the_stranded_path_is_covered_between_the_microphone_and_the_pipeline(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The window the ticket was actually filed about.

    A dictation nobody released says so on a notification card *before* it goes
    anywhere near the pipeline, and a card can take up to two seconds to be
    answered.  That is the longest this gap ever is, and it is the case where
    the recording is most likely to be minutes long.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_before_the_pipeline(monkeypatch, stranded=True)

    lines = _losses_before_the_pipeline(caplog)
    assert len(lines) == 1, lines
    assert f"{RECORDED_SECONDS:.1f} s of speech" in lines[0], lines[0]
    assert result.pipeline_returns == 0, "the pipeline ran, so the gap was missed"


def test_a_dictation_lost_before_the_pipeline_is_not_called_a_pipeline_loss(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Two windows, two sentences: the line has to say where the speech got to.

    Reporting this one as "still in the pipeline" would send whoever reads the
    log looking at a transcription that was never started.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        _shut_down_before_the_pipeline(monkeypatch, stranded=False)

    assert _losses(caplog) == []
    assert _recordings_lost(caplog) == [], (
        "the microphone had already handed its samples over, so nothing was "
        "still being recorded"
    )


# ---------------------------------------------------------------------------
# On screen, not only in the log (GitHub issue #79)
# ---------------------------------------------------------------------------

def _cards(desktop: _Desktop) -> list[str]:
    """The cards the shutdown raised about speech it could not save.

    Filtered rather than counted, because start-up raises cards of its own and
    a test that counted everything would be a test about the start-up.
    """
    return [m for m in desktop.notifier.stayed if "when Tersio shut down" in m]


def test_a_shutdown_that_loses_a_dictation_says_so_on_screen(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The acceptance criterion: visible without a terminal.

    The log line is unchanged and still written; this is the same news put
    somewhere a Tersio started at login (GitHub issue #39) can actually be read.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(monkeypatch)

    assert len(_losses(caplog)) == 1, "the log line went missing"
    cards = _cards(result.desktop)
    assert len(cards) == 1, result.desktop.notifier.stayed
    assert cards[0].startswith("1 dictation was lost"), cards[0]


def test_the_card_counts_every_dictation_the_shutdown_loses(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """One card, not one per loss.

    A dictation queued behind another is lost just as completely, and both are
    named in the log — but two cards raised as Tersio disappears is a column the
    user has to dismiss twice to read once.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(monkeypatch, dictations=2)

    cards = _cards(result.desktop)
    assert len(cards) == 1, cards
    assert cards[0].startswith("2 dictations were lost"), cards[0]


def test_a_recording_still_running_reaches_the_card_too(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The stretch with no samples handed over is counted like the others.

    It is the loss most likely to be minutes long — a key held down when the
    machine logs out — so a card that named only what had reached the pipeline
    would miss the worst case (GitHub issue #77's road, GitHub issue #79's
    surface).
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_recording(monkeypatch)

    cards = _cards(result.desktop)
    assert len(cards) == 1, cards
    assert cards[0].startswith("1 dictation was lost"), cards[0]


def test_an_ordinary_shutdown_puts_no_card_on_screen(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Which is every shutdown but the rare one.

    A card on every quit is a card the user learns to dismiss without reading,
    and the one that mattered would go with the rest.
    """
    desktop = _fake_the_whole_desktop(monkeypatch)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: any("ready." in r.getMessage() for r in caplog.records),
            STEP_TIMEOUT_S,
            "the daemon became ready",
        )
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        asyncio.run(drive())

    assert _cards(desktop) == []


def test_the_card_is_raised_while_the_bus_is_still_connected(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Order, and the whole reason the card sits where it does.

    The notifier speaks over the session bus, and :func:`tersio.daemon._shut_down`
    disconnects it.  Raised after the teardown instead of before it, this card
    would fail every single time — and fail quietly, because nothing in the
    notifier raises.
    """
    gone: list[bool] = []

    class _WatchingNotifier(FakeNotifier):
        async def stay(self, message: str) -> None:
            await super().stay(message)
            assert self.desktop is not None
            gone.append(self.desktop.bus.disconnected)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(monkeypatch, notifier=_WatchingNotifier())

    assert _cards(result.desktop) != [], "no card was raised, so nothing was timed"
    assert gone[-1] is False, "the bus was already gone when the card was raised"


def test_a_card_that_fails_cannot_cost_the_microphone(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Best-effort means the teardown does not depend on it.

    The real notifier never raises, so this is about the day one of its wrappers
    does.  The teardown's own rule is that no step stops the next, and a card
    added in front of the release must not become the exception to it.
    """
    class _RefusingNotifier(FakeNotifier):
        def __init__(self) -> None:
            super().__init__()
            #: Counted rather than inferred from ``stayed``, which stays empty
            #: here — without it this test would pass just as well against a
            #: Tersio that never tried to raise a card at all.
            self.attempts = 0

        async def stay(self, message: str) -> None:
            if "when Tersio shut down" in message:
                self.attempts += 1
            raise RuntimeError("no notification service")

    refusing = _RefusingNotifier()
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(monkeypatch, notifier=refusing)

    assert refusing.attempts == 1, "no card was attempted, so nothing was refused"
    assert [r.closed for r in result.desktop.recorders] == [True]
    assert result.desktop.bus.disconnected
    assert len(_losses(caplog)) == 1, "the log line went missing with the card"


# ---------------------------------------------------------------------------
# A portal that fails at start-up (GitHub issue #90)
# ---------------------------------------------------------------------------
# The two portal-failure exits used to call `_shut_down` and nothing else, so a
# dictation caught by either was cleared with no line and no card.  A press
# really can land there: the signal handler is installed and the session set
# before ``ListShortcuts`` and ``BindShortcuts``, and a fresh session already
# receives presses of shortcuts earlier runs registered (`CLAUDE.md` § Traps).

def _shut_down_at_the_portal(
    monkeypatch: pytest.MonkeyPatch, *, error: Exception, recording: bool
) -> _Shutdown:
    """Fail the hotkey listener's start with a dictation already under way.

    The listener parks inside ``start()`` — which is where the real one is
    making its two further round trips — so the test can put speech into the
    window before letting it fail.  ``run()`` then *returns* rather than being
    cancelled, which is the difference from every other driver here and the
    whole reason this road was missed.

    *recording* chooses which stretch is under way: the microphone still open
    (GitHub issue #77's stretch), or a dictation already inside the pipeline
    (#69's).
    """
    arrived = asyncio.Event()
    fail_now = asyncio.Event()

    class _RefusingListener(SilentListener):
        async def start(self) -> None:
            arrived.set()
            await fail_now.wait()
            raise error

    desktop = _fake_the_whole_desktop(monkeypatch)
    monkeypatch.setattr(PARTS, "listener", _RefusingListener)
    result = _Shutdown(desktop)
    parked = asyncio.Event()  # deliberately never set

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        await parked.wait()
        result.pipeline_returns += 1  # pragma: no cover — nothing releases it
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await asyncio.wait_for(arrived.wait(), STEP_TIMEOUT_S)
        obj = desktop.dictations[0]

        gesture = None
        if recording:
            await obj.on_gesture(RAW_KEY, Gesture.START)
            assert obj._recording_for == RAW_KEY, (  # noqa: SLF001
                "the microphone never opened, so this test proves nothing"
            )
        else:
            gesture = asyncio.create_task(_one_dictation(obj))
            await _wait_until(
                lambda: len(obj._in_flight) == 1,  # noqa: SLF001
                STEP_TIMEOUT_S,
                "the dictation reached the pipeline",
            )

        fail_now.set()
        result.exit_code = await asyncio.wait_for(run, STEP_TIMEOUT_S)

        if gesture is not None:
            gesture.cancel()
            with pytest.raises(asyncio.CancelledError):
                await gesture

    asyncio.run(drive())
    return result


def test_a_portal_that_never_answers_still_names_what_it_takes_with_it(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The acceptance criterion, on the timeout exit.

    A recording is running when the portal gives up, and it is cleared a moment
    later by the same teardown every other exit uses.  Until this ticket that
    was speech dropped in silence on a road GitHub issue #69 had never been
    carried down.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_at_the_portal(
            monkeypatch, error=PortalTimeout("no answer"), recording=True
        )

    assert result.exit_code == daemon.EXIT_PORTAL_TIMEOUT
    lines = _recordings_lost(caplog)
    assert len(lines) == 1, lines
    cards = _cards(result.desktop)
    assert len(cards) == 1, cards
    assert cards[0].startswith("1 dictation was lost"), cards[0]


def test_a_portal_that_refuses_still_names_what_it_takes_with_it(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The same criterion on the other exit, with a dictation in the pipeline.

    Two exits, one door: the second is the one a press that arrives during
    ``BindShortcuts`` is most likely to reach, and it had the same hole.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_at_the_portal(
            monkeypatch, error=PortalError("refused"), recording=False
        )

    assert result.exit_code == daemon.EXIT_FAILURE
    assert len(_losses(caplog)) == 1, _losses(caplog)
    cards = _cards(result.desktop)
    assert len(cards) == 1, cards
    assert cards[0].startswith("1 dictation was lost"), cards[0]


def test_a_portal_failure_with_nothing_under_way_still_says_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Which is what a portal failure ordinarily is.

    The rule the ordinary teardown keeps has to hold on this road too: a line
    and a card on every failed start-up are a line and a card nobody reads on
    the one where speech was lost.
    """
    desktop = _fake_the_whole_desktop(monkeypatch)

    class _RefusingListener(SilentListener):
        async def start(self) -> None:
            raise PortalError("refused")

    monkeypatch.setattr(PARTS, "listener", _RefusingListener)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        code = asyncio.run(daemon.run())

    assert code == daemon.EXIT_FAILURE
    assert _losses(caplog) == []
    assert _recordings_lost(caplog) == []
    assert _cards(desktop) == []


def test_the_portal_exits_still_release_everything_they_used_to(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The report is added to that teardown, not put in front of it.

    These two exits released the microphone, the KWin script and the bus before
    this ticket, and a report that cost any of them would be trading a log line
    for an open microphone on a start-up that has already failed.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_at_the_portal(
            monkeypatch, error=PortalTimeout("no answer"), recording=True
        )

    assert [r.closed for r in result.desktop.recorders] == [True]
    assert [g.closed for g in result.desktop.focus_guards] == [True]
    assert result.desktop.bus.disconnected


# ---------------------------------------------------------------------------
# A dictation the user already has (GitHub issue #89)
# ---------------------------------------------------------------------------
# The record comes off ``_in_flight`` when the pipeline returns, and the user
# has the text well before that: ``show()`` returns as soon as the box is up,
# and the pipeline then says one thing on a card, writes the log line in a
# thread and writes the WAV in another.  A Quit landing in that tail used to put
# "1 dictation was lost" on a card that does not expire, beside the box holding
# the text — while the log said in the same breath where that dictation's audio
# was.

def _delivered_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The lines about a dictation that was finishing but was not lost."""
    return [
        record.getMessage()
        for record in caplog.records
        if "the user already had its text" in record.getMessage()
    ]


def _shut_down_after_the_text_arrived(
    monkeypatch: pytest.MonkeyPatch,
    *,
    presenter: FakePresenter | None = None,
    log_the_line: bool = False,
    keep_the_audio: bool = False,
    also_lose_one: bool = False,
) -> _Shutdown:
    """Interrupt a real ``run()`` in the tail after the text was handed over.

    The fake pipeline does what the real one does in the same order: it asks the
    presenter to show the text, then — with *log_the_line* — writes the log
    line, then parks.  The shutdown therefore lands where GitHub issue #89 says
    it lands, with the user looking at the text and the record still on
    ``_in_flight``.

    *keep_the_audio* puts a file where that line's timestamp says it goes, which
    is a WAV write that succeeded.

    *also_lose_one* speaks a second dictation that never reaches the presenter,
    so a test can check that the delivered one is left out of the count while a
    real loss is still counted into it.
    """
    desktop = _fake_the_whole_desktop(monkeypatch, presenter=presenter)
    result = _Shutdown(desktop)
    parked = asyncio.Event()  # deliberately never set
    shown = 0
    done = 0

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        nonlocal shown, done
        first = shown == 0
        shown += 1
        if first:
            # The presenter the daemon handed over, which is the one carrying
            # the note-taker: this is the call that tells the record the user
            # has the text (`tersio.daemon._DeliveryNotingPresenter`).
            await kwargs["presenter"].present(
                FinishedDictation(text="en mening", mode=mode)
            )
            if log_the_line:
                result.stamp = await asyncio.to_thread(
                    kwargs["write_entry"],
                    mode=mode,
                    outcome="pasted_raw",
                    raw_text="en mening",
                    whisper_model=FIRST_PASS_MODEL,
                )
                if keep_the_audio and result.stamp is not None:
                    path = audiostore.path_for(result.stamp)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"not really a wav")
            done += 1
        await parked.wait()
        result.pipeline_returns += 1  # pragma: no cover — nothing releases it
        return "pasted_raw"

    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: bool(desktop.dictations), STEP_TIMEOUT_S, "the daemon started"
        )
        obj = desktop.dictations[0]

        wanted = 2 if also_lose_one else 1
        gestures = []
        for n in range(1, wanted + 1):
            gestures.append(asyncio.create_task(_one_dictation(obj)))
            await _wait_until(
                lambda m=n: len(obj._in_flight) == m,  # noqa: SLF001
                STEP_TIMEOUT_S,
                "the dictation reached the pipeline",
            )
        # ``shown`` counts before the presenter has returned and before the log
        # line and the stand-in WAV are written, so a cancel sent on it alone
        # could land between them (GitHub issue #153).  ``done`` counts after.
        await _wait_until(
            lambda: done >= 1, STEP_TIMEOUT_S, "the first dictation did its writes"
        )

        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

        for gesture in gestures:
            gesture.cancel()
            with pytest.raises(asyncio.CancelledError):
                await gesture

    asyncio.run(drive())
    return result


def test_a_dictation_the_user_already_has_is_never_called_lost(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The acceptance criterion, driven through the real teardown.

    The run is cancelled, which is what ``asyncio.run`` does to it when Ctrl+C
    arrives, so the wording has to come out of ``_serve``'s own ``finally``.
    Nothing here calls the announcing method.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_after_the_text_arrived(monkeypatch)

    assert _losses(caplog) == [], (
        "a dictation the user was looking at was reported as lost"
    )
    assert _cards(result.desktop) == [], (
        "the card said a dictation was lost while its text was on screen"
    )
    lines = _delivered_lines(caplog)
    assert len(lines) == 1, lines
    assert "is not lost" in lines[0], lines[0]


def test_the_delivered_dictation_still_says_its_record_was_never_written(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The second criterion: honest about what really did go missing.

    The text is safe and the paperwork may not be — the log line and the WAV are
    both written after the delivery.  A dictation missing from
    ``empirics.jsonl`` is one the eval loop never sees, so the fact is worth a
    line even though nothing anybody said has gone.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        _shut_down_after_the_text_arrived(monkeypatch)

    line = _delivered_lines(caplog)[0]
    assert "audio was never written" in line, line
    assert f"{RECORDED_SECONDS:.1f} s of speech" in line, line


def test_the_delivered_dictation_says_where_its_audio_is_when_it_has_one(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The interrupt can land after both writes, and then nothing at all is gone.

    Saying "the recording is gone" about a file on disk would send the user
    looking for something they already have — the same evidence
    :meth:`~tersio.daemon.Dictation._whereabouts` uses everywhere else, from
    the same place, so the two answers cannot drift apart.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_after_the_text_arrived(
            monkeypatch, log_the_line=True, keep_the_audio=True
        )

    assert result.stamp is not None
    line = _delivered_lines(caplog)[0]
    assert "audio was written" in line, line
    assert str(audiostore.path_for(result.stamp)) in line, line


def test_a_real_loss_beside_a_delivered_one_is_still_counted_alone(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The count is what reaches the card, so it has to be the losses only.

    A second dictation queued behind the first never reaches the presenter, so
    it is lost exactly as it always was.  A card reading "2 dictations were
    lost" would be this ticket half done — and a card reading nothing at all
    would be it overshot.
    """
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_after_the_text_arrived(monkeypatch, also_lose_one=True)

    assert len(_delivered_lines(caplog)) == 1
    assert len(_losses(caplog)) == 1, _losses(caplog)
    cards = _cards(result.desktop)
    assert len(cards) == 1, cards
    assert cards[0].startswith("1 dictation was lost"), cards[0]


def test_a_delivery_that_never_reached_the_user_is_still_a_loss(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The flag read is *reached*, not *the presenter returned*.

    A clipboard that refused the text is a road taken and a delivery that did
    not happen (:class:`tersio.present.Delivered`).  Reading the return of
    ``present`` as proof the user has the text would quietly stop announcing
    the one case where they have nothing at all.
    """
    class _RefusedPresenter(FakePresenter):
        async def present(self, dictation: FinishedDictation) -> Delivered:
            return Delivered(pasted=True, reached=False)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_after_the_text_arrived(
            monkeypatch, presenter=_RefusedPresenter()
        )

    assert _delivered_lines(caplog) == []
    assert len(_losses(caplog)) == 1
    assert _cards(result.desktop) != []


# ---------------------------------------------------------------------------
# The card waits behind the microphone, not in front of it (GitHub issue #91)
# ---------------------------------------------------------------------------
# The card needs the bus, so it has to be raised before the disconnect.  It
# needs nothing else the teardown holds — so until this ticket the microphone,
# the KWin script and the icon in the panel were all held for as long as the
# card took, which against a notification service that has stopped answering is
# the notifier's whole call timeout.  Two seconds of a Tersio the user has
# already asked to go away.

class _StateWhenTheCardWasRaised(FakeNotifier):
    """A notifier that looks at the teardown from inside it.

    The only way to see the order: a shutdown's steps leave no trace of *when*
    they ran, and the card is the one step that can look around while it is
    happening.
    """

    def __init__(self) -> None:
        super().__init__()
        #: What was already let go when the loss card was raised.
        self.seen: list[dict[str, bool]] = []

    async def stay(self, message: str) -> None:
        await super().stay(message)
        if "when Tersio shut down" not in message:
            return
        assert self.desktop is not None
        self.seen.append(
            {
                "microphone": all(r.closed for r in self.desktop.recorders),
                "focus guard": all(g.closed for g in self.desktop.focus_guards),
                "bus": self.desktop.bus.disconnected,
            }
        )


def test_the_microphone_and_the_guard_are_free_before_the_card_is_waited_on(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The acceptance criterion, read from inside the wait itself.

    Nothing about the card needs a microphone.  Raised in front of the release
    it made a hung notification service into two seconds of an open microphone
    and a loaded KWin script, on a program the user had asked to quit.
    """
    watching = _StateWhenTheCardWasRaised()
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(monkeypatch, notifier=watching)

    assert _cards(result.desktop) != [], "no card was raised, so nothing was timed"
    assert result.desktop.focus_guards != [], "no focus guard was built"
    # One reading, because one card: a teardown that raised it twice would make
    # every ``seen[-1]`` below true whatever the first raise saw.
    assert len(watching.seen) == 1, watching.seen
    assert watching.seen[-1]["microphone"] is True, (
        "the microphone was still open while the card was being waited on"
    )
    assert watching.seen[-1]["focus guard"] is True, (
        "the KWin script was still loaded while the card was being waited on"
    )


def test_the_card_still_precedes_the_bus_release(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The half of the order that must not move with the other half.

    The notifier speaks over the session bus.  Moved past the disconnect to get
    it out of the microphone's way, this card would fail every single time —
    and fail quietly, because nothing in the notifier raises.
    ``test_the_card_is_raised_while_the_bus_is_still_connected`` says the same
    thing about the ordinary road; this one says it about the reordering.
    """
    watching = _StateWhenTheCardWasRaised()
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(monkeypatch, notifier=watching)

    assert _cards(result.desktop) != [], "no card was raised, so nothing was timed"
    assert len(watching.seen) == 1, watching.seen
    assert watching.seen[-1]["bus"] is False, (
        "the bus was already gone when the card was raised"
    )
    assert result.desktop.bus.disconnected, "the bus was never released at all"


def test_a_card_nobody_answers_does_not_hold_the_microphone(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The cost this ticket removes, driven rather than argued.

    The notification service here never answers — which is what the notifier's
    own call timeout exists for — and the microphone has to be free by then.
    A shutdown that hung here would time the driver out on its own bound
    instead, so the assertion below could not be reached at all.
    """
    slow = asyncio.Event()  # deliberately never set

    class _UnansweredNotifier(_StateWhenTheCardWasRaised):
        async def stay(self, message: str) -> None:
            await super().stay(message)
            if "when Tersio shut down" in message:
                # Stands in for `tersio/notify.py`'s call timeout: the real one
                # waits and then gives up, and what is under test is what is
                # still being held while it waits.
                await asyncio.wait_for(slow.wait(), 0.05)

    unanswered = _UnansweredNotifier()
    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        result = _shut_down_mid_pipeline(monkeypatch, notifier=unanswered)

    assert len(unanswered.seen) == 1, unanswered.seen
    assert unanswered.seen[-1]["microphone"] is True
    assert [r.closed for r in result.desktop.recorders] == [True]
    assert result.desktop.bus.disconnected, "the timeout took the bus with it"
    assert "could not put the shutdown's loss on screen" in caplog.text


# ---------------------------------------------------------------------------
# What the module docstring promises
# ---------------------------------------------------------------------------

def test_the_module_docstring_no_longer_promises_a_silent_loss() -> None:
    """The docstring is part of what this ticket had to change.

    It stated the gap plainly — a dictation lost to Ctrl+C with nothing said —
    and a document that still says that after the code stopped doing it is a
    document that will be believed.

    The whitespace is collapsed before the phrases are looked for: the docstring
    is hard-wrapped prose, so any sentence in it may have a newline through the
    middle, and a test that broke on rewrapping would be a test about the
    wrapping.
    """
    assert daemon.__doc__ is not None
    promise = " ".join(daemon.__doc__.split())

    assert "GitHub issue #69" in promise
    assert "no longer do is lose one in silence" in promise
    assert "A shutdown with nothing in flight says nothing extra." in promise
    # The two holes #69 left open were closed by GitHub issues #77 and #78, and
    # the paragraph that named them as open had to stop saying so — a document
    # still promising a silent loss is a document that will be believed.
    assert "Two holes of the same shape are still open" not in promise
    assert "A recording still running when the shutdown arrives" in promise
    assert "GitHub issue #77" in promise
    assert "GitHub issue #78" in promise
    # And the log is no longer the only place it goes (GitHub issue #79).  A
    # docstring that still described a log-only report would send the next
    # reader looking for a journal on a machine whose user never opens one.
    assert "not only in the log" in promise
    assert "GitHub issue #79" in promise
