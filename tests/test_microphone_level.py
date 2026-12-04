"""Listening's bars follow the microphone (GitHub issue #403).

The level crosses four places and each is tested where it lives, by calling it:

* the recorder's audio callback turns each block into a level
  (``tersio/microphone_level.py``, ``Recorder._callback``);
* the daemon hands the recorder and the sign the one same object
  (``daemon._serve``, ``daemon._what_the_user_sees``, ``overlay.wrap``);
* the sign's drawing reads it on its own frame clock and draws the bars from it
  (``GtkSign._tick``, ``GtkSign._paint``, over the stubs of ``test_sign_motion``);
* the bars' arithmetic is plain (``signgeometry.LevelBars``).

What the bars look like to a person, moving with a real voice, is the laptop
hand-drive in ``docs/acceptance-queue.md``.
"""

from __future__ import annotations

import asyncio
import threading

import numpy as np
import pytest

from tersio import daemon, overlay
from tersio.audio import Recorder
from tersio.config import Config
from tersio.desktop import signgeometry as geometry
from tersio.microphone_level import CEILING_DB, FLOOR_DB, MicrophoneLevel, level_of

from cleanupsources import always
from desktops import NoProfileWindow
from tests.test_audio import FakeSoundDevice, _installed, fake_sd  # noqa: F401  (fixture)
from tests.test_input_region import module, on_the_spot  # noqa: F401  (fixtures)
from tests.test_sign_motion import FakeCairo, sign, sign_module  # noqa: F401  (fixtures)


def _tone(amplitude: float, samples: int = 480) -> list[float]:
    """A block of a square wave: its RMS is exactly *amplitude*."""
    return [amplitude, -amplitude] * (samples // 2)


LOUD = _tone(0.2)
QUIET = _tone(0.0003)
SILENT = [0.0] * 480


def _flat(strokes) -> list[float]:
    return [v for line in strokes for v in (line.x1, line.y1, line.x2, line.y2)]


# ---------------------------------------------------------------------------
# The recorder offers a level
# ---------------------------------------------------------------------------


def test_the_level_the_sign_reads_rises_with_loud_audio_and_falls_with_silence(
    fake_sd: FakeSoundDevice,
) -> None:
    """Criterion 1: feed the recorder loud then silent audio and read the level."""
    level = MicrophoneLevel()
    recorder = Recorder(level=level)
    recorder.start()
    stream = _installed(fake_sd)
    before = level.value

    stream.deliver(LOUD)
    loud = level.value
    stream.deliver(SILENT)
    silent = level.value

    recorder.stop()
    assert before == 0.0
    assert loud > 0.5, f"a loud block read as {loud}"
    assert silent == 0.0, f"a silent block after it read as {silent}"


def test_a_quiet_block_reads_between_silence_and_loud(fake_sd: FakeSoundDevice) -> None:
    level = MicrophoneLevel()
    recorder = Recorder(level=level)
    recorder.start()
    stream = _installed(fake_sd)

    stream.deliver(_tone(0.01))
    middling = level.value

    recorder.stop()
    assert 0.0 < middling < level_of(np.array(LOUD, dtype=np.float32))


def test_the_recorder_writes_the_object_it_was_handed_not_a_copy(
    fake_sd: FakeSoundDevice,
) -> None:
    """One object for the writer and the reader (``CLAUDE.md`` § Traps)."""
    level = MicrophoneLevel()
    recorder = Recorder(level=level)
    recorder.start()

    _installed(fake_sd).deliver(LOUD)

    recorder.stop()
    assert recorder._level is level


def test_a_recording_begins_and_ends_quiet(fake_sd: FakeSoundDevice) -> None:
    """The last dictation's loudest block is not where the next one opens."""
    level = MicrophoneLevel()
    recorder = Recorder(level=level)
    recorder.start()
    _installed(fake_sd).deliver(LOUD)
    assert level.value > 0.5

    recorder.stop()
    assert level.value == 0.0, "the level outlived its recording"

    level.feed(np.array(LOUD, dtype=np.float32))  # stale, as if left over
    recorder.start()
    started = level.value
    recorder.stop()
    assert started == 0.0, "a new recording began on the last one's level"


def test_a_block_from_a_stream_that_is_no_longer_current_does_not_move_the_level(
    fake_sd: FakeSoundDevice,
) -> None:
    """A late block of a closed stream is dropped from the buffer, and from the level."""
    level = MicrophoneLevel()
    recorder = Recorder(level=level)
    recorder.start()
    old = _installed(fake_sd)
    recorder.stop()
    recorder.start()
    assert _installed(fake_sd) is not old

    old.deliver(LOUD)

    # Read while the new recording is still going: stop() would reset it anyway.
    heard = level.value
    recorder.stop()
    assert heard == 0.0, "a closed stream's late block moved the level"


def test_a_block_after_stop_does_not_move_the_level(fake_sd: FakeSoundDevice) -> None:
    level = MicrophoneLevel()
    recorder = Recorder(level=level)
    recorder.start()
    stream = _installed(fake_sd)
    recorder.stop()

    stream.deliver(LOUD)

    assert level.value == 0.0


def test_a_level_that_cannot_be_measured_is_said_once_and_the_recording_goes_on(
    fake_sd: FakeSoundDevice, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(MicrophoneLevel):
        def feed(self, block) -> None:  # noqa: ANN001
            raise ValueError("no level today")

    recorder = Recorder(level=Broken())
    recorder.start()
    stream = _installed(fake_sd)

    with caplog.at_level("ERROR", logger="tersio.audio"):
        stream.deliver(LOUD)
        stream.deliver(LOUD)
        stream.deliver(LOUD)

    audio = recorder.stop()
    said = [r for r in caplog.records if "level could not be measured" in r.getMessage()]
    assert len(said) == 1, f"said {len(said)} times for three blocks"
    assert "no level today" in said[0].getMessage()
    assert audio is not None and len(audio) > 1, "the audio was lost with the level"


class _HoldsAfterRelease:
    """The recorder's buffer lock, which keeps one thread waiting just after it lets go.

    ``thread`` is the one held: when it leaves the lock it says so (``released``)
    and waits to be told (``proceed``).  Every other thread goes through freely.
    """

    def __init__(self, thread: threading.Thread | None = None) -> None:
        self._lock = threading.Lock()
        self.thread = thread
        self.released = threading.Event()
        self.proceed = threading.Event()

    def __enter__(self) -> None:
        self._lock.acquire()

    def __exit__(self, *_exc: object) -> None:
        self._lock.release()
        if self.thread is not None and threading.current_thread() is self.thread:
            self.released.set()
            assert self.proceed.wait(5.0), "the held thread was never let go"


def test_a_late_block_of_the_last_recording_does_not_silence_the_next_ones_level_failure(
    fake_sd: FakeSoundDevice, caplog: pytest.LogCaptureFixture
) -> None:
    """GitHub issue #465: the said-once flag belongs to the recording it was raised in.

    A block of recording one fails to measure; its callback leaves the buffer
    lock; recording two starts and clears the flag; the late callback then
    finishes.  Recording two's own failure must still be said.
    """
    armed = threading.Event()

    class BreaksWhenArmed(MicrophoneLevel):
        def feed(self, block) -> None:  # noqa: ANN001
            if armed.is_set():
                raise ValueError("no level today")
            super().feed(block)

    recorder = Recorder(level=BreaksWhenArmed())
    recorder.start()
    first = _installed(fake_sd)

    armed.set()
    late = threading.Thread(target=first.deliver, args=(LOUD,), name="the late callback")
    holding = _HoldsAfterRelease(late)
    recorder._frames_lock = holding  # type: ignore[assignment]
    with caplog.at_level("ERROR", logger="tersio.audio"):
        late.start()
        assert holding.released.wait(5.0), "the late callback never left the buffer lock"
        armed.clear()
        recorder.stop()
        recorder.start()  # the second recording clears the flag
        holding.proceed.set()
        late.join(timeout=5.0)
        assert not late.is_alive()
        caplog.clear()

        armed.set()
        _installed(fake_sd).deliver(LOUD)

    recorder.stop()
    said = [r for r in caplog.records if "level could not be measured" in r.getMessage()]
    assert len(said) == 1, "the second recording's level failure went unsaid"


def test_reading_the_level_never_waits_for_the_recorders_locks(
    fake_sd: FakeSoundDevice,
) -> None:
    """Reading the level while the audio thread holds the buffer lock does not wait.

    The audio callback takes the buffer lock; the sign reads the level on another
    thread.  With that lock held here, the read must still come back.
    """
    level = MicrophoneLevel()
    recorder = Recorder(level=level)
    recorder.start()
    _installed(fake_sd).deliver(LOUD)
    read: list[float] = []

    with recorder._frames_lock, recorder._state_lock:
        reader = threading.Thread(target=lambda: read.append(level.value))
        reader.start()
        reader.join(timeout=2.0)
        assert not reader.is_alive(), "reading the level waited on a recorder lock"

    recorder.stop()
    assert read and read[0] > 0.5


def test_the_loudness_scale_runs_from_the_floor_to_the_ceiling() -> None:
    def rms_of(decibels: float) -> np.ndarray:
        return np.full(64, 10 ** (decibels / 20.0), dtype=np.float32)

    assert level_of(rms_of(FLOOR_DB - 6)) == 0.0
    assert level_of(rms_of(CEILING_DB + 6)) == 1.0
    assert level_of(rms_of((FLOOR_DB + CEILING_DB) / 2)) == pytest.approx(0.5, abs=1e-3)
    assert level_of(np.array([], dtype=np.float32)) == 0.0
    assert level_of(np.array([np.nan, np.nan], dtype=np.float32)) == 0.0


# ---------------------------------------------------------------------------
# The bars' arithmetic
# ---------------------------------------------------------------------------


def _bar_lengths(bars: geometry.LevelBars) -> list[float]:
    return [line.y2 - line.y1 for line in bars.strokes()]


def test_bars_at_rest_are_dots_and_a_loud_level_lifts_them() -> None:
    bars = geometry.LevelBars()
    rest = _bar_lengths(bars)
    assert len(rest) == 5 and len(set(rest)) == 1 and rest[0] < 4

    for _ in range(20):
        bars.step(1.0, 0.016)

    loud = _bar_lengths(bars)
    assert loud[2] > rest[2] * 4, "the middle bar did not rise with the level"
    assert max(loud) <= 14.0 + 1e-9, "a bar left the picture's 3-to-17 range"


def test_the_bars_settle_in_quiet() -> None:
    bars = geometry.LevelBars()
    for _ in range(20):
        bars.step(1.0, 0.016)
    for _ in range(120):
        bars.step(0.0, 0.016)

    settled = _bar_lengths(bars)
    assert max(settled) - min(settled) < 1e-3
    assert settled[0] < 2.2


def test_a_rise_is_followed_faster_than_a_fall() -> None:
    rising, falling = geometry.LevelBars(), geometry.LevelBars()
    rising.step(1.0, 0.03)
    for _ in range(30):
        falling.step(1.0, 0.016)
    peak = falling.now
    falling.step(0.0, 0.03)

    assert rising.now > 0.5, "a rise took more than one rise-time to be half-way"
    assert falling.now > peak * 0.7, "a fall dropped faster than it should"


def test_a_word_spreads_outwards_from_the_middle_bar() -> None:
    bars = geometry.LevelBars()
    for _ in range(3):
        bars.step(1.0, 0.016)
    early = _bar_lengths(bars)
    assert early[2] > early[1] >= early[0]
    assert early[1] == early[3] and early[0] == early[4]

    for _ in range(40):
        bars.step(1.0, 0.016)
    assert _bar_lengths(bars)[0] > early[0], "the outer bars never caught up"


def test_the_bars_keep_the_stand_in_loops_positions() -> None:
    xs = [line.x1 for line in geometry.LevelBars().strokes()]
    assert xs == [line.x1 for line in geometry.shapes(geometry.LISTENING, 0.0)]


# ---------------------------------------------------------------------------
# The sign draws from the level
# ---------------------------------------------------------------------------


def _following(sign_module, level: MicrophoneLevel):  # noqa: ANN001, ANN202
    built = sign_module.GtkSign.__new__(sign_module.GtkSign)
    built._attach(*sign_module.GtkSign._make(), level=level)
    built.module = sign_module
    return built


def _frame(sign, seconds: float) -> list[tuple]:  # noqa: ANN001
    """Advance the clock, run the sign's frame, and answer what it paints."""
    [tick] = sign._graphic.ticks.values()
    sign.module.clock.now += seconds
    tick(sign._graphic, None)
    cr = FakeCairo()
    sign._draw(sign._graphic, cr, 44, 20)
    return cr.strokes()


def test_listening_draws_the_microphone_level_not_the_stand_in_loop(sign_module) -> None:
    level = MicrophoneLevel()
    sign = _following(sign_module, level)
    sign._show_now("Listening")

    # Where the stand-in loop would be after the frames below, and what it draws.
    loop_after = geometry.shapes(geometry.LISTENING, 0.2)
    level.feed(np.array(LOUD, dtype=np.float32))
    for _ in range(12):
        strokes = _frame(sign, 0.016)

    assert [v for s in strokes for v in s] != pytest.approx(_flat(loop_after)), (
        "Listening still draws the stand-in loop"
    )
    heights = [y2 - y1 for _x1, y1, _x2, y2 in strokes]
    assert heights[2] > 10, f"loud audio drew a middle bar {heights[2]} tall"


def test_the_bars_rise_when_the_user_speaks_and_settle_when_they_stop(sign_module) -> None:
    level = MicrophoneLevel()
    sign = _following(sign_module, level)
    sign._show_now("Listening")

    def middle_bar() -> float:
        strokes = _frame(sign, 0.016)
        return strokes[2][3] - strokes[2][1]

    silent = [middle_bar() for _ in range(5)]
    level.feed(np.array(LOUD, dtype=np.float32))
    speaking = [middle_bar() for _ in range(15)]
    level.feed(np.array(SILENT, dtype=np.float32))
    quiet = [middle_bar() for _ in range(60)]

    assert max(silent) < 3
    assert speaking[-1] > 10 and speaking[-1] > speaking[0]
    assert quiet[-1] < 3 and quiet[-1] < quiet[0]


def test_the_sign_reads_the_one_object_it_was_given(sign_module) -> None:
    level = MicrophoneLevel()
    sign = _following(sign_module, level)
    assert sign._level is level


def test_a_second_listening_begins_at_rest(sign_module) -> None:
    level = MicrophoneLevel()
    sign = _following(sign_module, level)
    sign._show_now("Listening")
    level.feed(np.array(LOUD, dtype=np.float32))
    for _ in range(12):
        _frame(sign, 0.016)
    sign._hide_now()
    sign_module.run_the_timers()
    level.reset()

    sign._show_now("Listening")
    cr = FakeCairo()
    sign._draw(sign._graphic, cr, 44, 20)

    heights = [y2 - y1 for _x1, y1, _x2, y2 in cr.strokes()]
    assert max(heights) < 3, "the new Listening opened on the last one's bars"


def test_with_animations_off_listening_holds_its_still_frame_whatever_the_level(
    sign_module,
) -> None:
    sign_module.settings.animations = False
    level = MicrophoneLevel()
    sign = _following(sign_module, level)
    level.feed(np.array(LOUD, dtype=np.float32))

    sign._show_now("Listening")
    cr = FakeCairo()
    sign._draw(sign._graphic, cr, 44, 20)

    assert cr.strokes() == [
        (l.x1, l.y1, l.x2, l.y2) for l in geometry.still(geometry.LISTENING)
    ]
    assert sign._graphic.ticks == {}


def test_the_other_states_do_not_follow_the_level(sign_module) -> None:
    level = MicrophoneLevel()
    sign = _following(sign_module, level)
    level.feed(np.array(LOUD, dtype=np.float32))
    sign._show_now("Transcribing")
    sign.module.clock.now += 0.28

    cr = FakeCairo()
    sign._draw(sign._graphic, cr, 44, 20)

    expected = geometry.shapes(geometry.TRANSCRIBING, 0.28)
    assert _flat_tuples(cr.strokes()) == pytest.approx(_flat(expected))


def _flat_tuples(strokes) -> list[float]:  # noqa: ANN001
    return [v for stroke in strokes for v in stroke]


def test_a_sign_with_no_level_still_draws_the_stand_in_loop(sign) -> None:
    sign._show_now("Listening")
    sign.module.clock.now = 100.0 + 0.28
    cr = FakeCairo()
    sign._draw(sign._graphic, cr, 44, 20)

    expected = geometry.shapes(geometry.LISTENING, 0.28)
    assert _flat_tuples(cr.strokes()) == pytest.approx(_flat(expected))


def test_the_level_is_read_on_the_frame_clock_and_not_when_the_drawing_is_asked(
    sign_module,
) -> None:
    """The draw callback computes nothing: asking for a drawing does not step the bars."""

    class Counting(MicrophoneLevel):
        reads = 0

        @property
        def value(self) -> float:
            Counting.reads += 1
            return 0.0

    sign = _following(sign_module, Counting())
    sign._show_now("Listening")
    _frame(sign, 0.016)
    after_frame = Counting.reads
    assert after_frame == 1, "a frame read the level other than once"

    sign._draw(sign._graphic, FakeCairo(), 44, 20)
    sign._draw(sign._graphic, FakeCairo(), 44, 20)

    assert Counting.reads == after_frame


# ---------------------------------------------------------------------------
# The one object reaches the sign
# ---------------------------------------------------------------------------


def test_the_overlay_builds_the_sign_around_the_level_it_was_handed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    given: list[object] = []

    class SignThatKeeps:
        def __init__(self, *args: object) -> None:
            given.extend(args)

        def show(self, words: str) -> None: ...

        def hide(self) -> None: ...

    monkeypatch.setattr(overlay, "_import_sign", lambda: SignThatKeeps)
    level = MicrophoneLevel()

    overlay.wrap(object(), level=level)  # type: ignore[arg-type]

    assert given == [level]
    assert given[0] is level


@pytest.mark.parametrize("pasting", [False, True], ids=["the box road", "the paste road"])
def test_the_screen_is_built_with_the_daemons_level(
    monkeypatch: pytest.MonkeyPatch, pasting: bool
) -> None:
    """Both roads (GitHub issue #464): the box, and ``paste_into_focused_window`` on."""
    from tests.test_what_the_user_sees import (  # noqa: PLC0415
        FakeDelivery,
        FakeNotifier,
        _no_drawing,
    )

    _no_drawing(monkeypatch)
    seen: list[object] = []

    def wrap(inner, **kwargs):  # noqa: ANN001, ANN202
        seen.append(kwargs.get("level"))
        return inner

    monkeypatch.setattr(overlay, "wrap", wrap)
    level = MicrophoneLevel()
    cfg = Config._defaults()
    cfg.paste_into_focused_window = pasting

    daemon._what_the_user_sees(
        cfg,
        delivery=FakeDelivery(),
        notifier=FakeNotifier(),
        focus=None,
        level=level,
    )

    assert seen == [level] and seen[0] is level


def test_run_hands_the_recorder_and_the_sign_the_same_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.test_tray_in_the_daemon import (  # noqa: PLC0415
        FakeRecorder,
        _fake_the_whole_desktop,
        _NoBox,
        _wait_until,
    )

    started = _fake_the_whole_desktop(monkeypatch)
    recorder_given: list[object] = []
    sign_given: list[object] = []

    def recording_recorder(**kwargs):  # noqa: ANN003, ANN202
        recorder_given.append(kwargs.get("level"))
        made = FakeRecorder(started.order)
        started.recorders.append(made)
        return made

    class WatchingOverlay:
        @staticmethod
        def wrap(presenter, **kwargs):  # noqa: ANN001, ANN205
            sign_given.append(kwargs.get("level"))
            return presenter

    monkeypatch.setattr(daemon, "Recorder", recording_recorder)
    monkeypatch.setattr(daemon, "overlay", WatchingOverlay())
    # The box is replaced here too, in this file's own text, as the guard in
    # tests/test_box.py reads it: a run past the overlay must not build a window.
    monkeypatch.setattr(daemon, "box", _NoBox())
    # The cleanup source and the profile window likewise (the guards in
    # tests/test_cleanupsources.py and tests/test_profile_window.py).
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon.profile_window, "build", lambda **_: NoProfileWindow())

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        try:
            await _wait_until(lambda: bool(started.dictations), "the daemon was built")
        finally:
            run.cancel()
            try:
                await run
            except asyncio.CancelledError:
                pass

    asyncio.run(drive())

    assert isinstance(recorder_given[0], MicrophoneLevel)
    assert sign_given == recorder_given, "the sign and the recorder hold two objects"


# ---------------------------------------------------------------------------
# What #401 and #413 built holds on the sign production builds (GitHub issue #462)
#
# Production always hands the sign a MicrophoneLevel, so the sign the user sees
# is the following one.  The plate's ticks, the input region and the leave are
# checked here on that sign, with loud blocks fed to its level, by the same
# helpers test_fade.py and test_input_region.py use.
# ---------------------------------------------------------------------------


def _loud_following_sign(sign_module):  # noqa: ANN001, ANN202
    level = MicrophoneLevel()
    level.feed(np.array(LOUD, dtype=np.float32))
    return _following(sign_module, level), level


def test_a_following_sign_keeps_one_tick_on_its_plate_and_one_on_its_picture(
    sign_module,
) -> None:
    """#401's entry and #403's frame clock: one callback each, however many frames run."""
    from tests.test_fade import ENTERING, _first_frame  # noqa: PLC0415

    sign, level = _loud_following_sign(sign_module)
    sign._show_now("Listening")
    assert ENTERING in sign._plate.classes
    assert len(sign._plate.ticks) == 1, "the entry's one frame was not waiting on the plate"
    _first_frame(sign._plate)
    assert ENTERING not in sign._plate.classes
    for _ in range(20):
        _frame(sign, 0.016)

    assert sign._plate.ticks_added == 1, "the plate was given more than its entry's tick"
    assert sign._graphic.ticks_added == 1, "the picture was given a second frame clock"
    assert len(sign._graphic.ticks) == 1
    assert sign._window.ticks_added == 1, "the window has the input region's tick and no other"
    assert level.value > 0.5, "the sign was never following a loud level"


def test_a_following_sign_leaves_by_the_class_a_wait_and_then_the_window_goes(
    sign_module,
) -> None:
    """The leave of test_fade.py, on a sign whose bars are following loud audio."""
    from tests.test_fade import ENTERING, _first_frame  # noqa: PLC0415

    sign, _level = _loud_following_sign(sign_module)
    sign._show_now("Listening")
    _first_frame(sign._plate)
    for _ in range(12):
        _frame(sign, 0.016)

    sign._hide_now()
    assert ENTERING in sign._plate.classes
    assert sign._window.visible
    [(milliseconds, _func, _args)] = sign_module.timers.values()
    assert milliseconds == 120
    assert sign._graphic.ticks == {}, "the bars kept redrawing through the leave"
    sign_module.run_the_timers()
    assert not sign._window.visible
    assert sign._plate.ticks_added == 1, "the level added a tick to the plate during the leave"


def test_a_following_signs_input_region_stays_on_its_plate_through_loud_frames(
    on_the_spot,  # noqa: F811
) -> None:
    """The input region of test_input_region.py, on a sign built with a loud level."""
    from tests.test_input_region import PLATE, Surface, _region, _Shown  # noqa: PLC0415

    level = MicrophoneLevel()
    level.feed(np.array(LOUD, dtype=np.float32))
    sign = on_the_spot.GtkSign(level=level)
    sign._window.surface = Surface()
    sign._plate.bounds = PLATE
    shown = _Shown(sign._window)

    sign.show("Listening")
    [tick] = sign._graphic.ticks
    for _ in range(10):
        tick(sign._graphic, None)
        sign._window.frame()

    assert sign._level is level
    assert shown.calls == ["present"]
    assert sign._window.surface.regions == [_region(*PLATE)], (
        "the following sign's region moved off the plate or was set again"
    )
    assert len(sign._window.ticks) == 1, "the window has the region's tick and nothing else"
    assert len(sign._plate.ticks) == 1, "the plate has its entry's tick and nothing else"
