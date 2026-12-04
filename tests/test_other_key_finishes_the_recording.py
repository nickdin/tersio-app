"""A recording whose own key went silent can be finished another way (GitHub issue #279).

Found on the laptop on 2026-10-23: a raw dictation was started, its key's
release never reached Tersio, and for ten minutes the only answer to the other
dictation key was "Already recording".  Nicklas decided that the recording can
be finished two more ways: by pressing the *other* dictation key, and by a
"Finish the dictation" item in the tray menu.  Both end the recording the way
its own key's second tap would — in the recording's mode, by the road any
dictation takes to the box, nothing lost, nothing new started.

Driven with the real :class:`~tersio.shortcuts.Gesture` for both keys, because
what the stuck key's later release and the pressing key's own release *do* is
decided by the gesture machines, and a fake that only recorded resets could not
show it.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from test_cap_ends_dictation import (
    _capped_dictation,
    _fire_from_the_audio_thread,
    _settle,
    _until,
)
from test_cap_swallow_ends_with_box import (
    TwoKeyListener,
    _driven as _driven_with_box,
    _tap_then_cap,
)
from test_daemon import MARK_KEY, FakeDelivery, _never_the_real_log  # noqa: F401
from test_lost_release import CLEANED_KEY
from tersio import daemon, pipeline, shortcuts, verdict
from tersio.config import Config
from tersio.recording_state import RecordingState
from tersio.shortcuts import (
    SHORTCUT_ID_RAW,
    START_GENERATION,
    EndedAtCap,
    FinishedElsewhere,
    Gesture,
)
from tersio.tray import FINISH_ITEM, FINISH_LABEL, PAUSE_ITEM, Pause, Tray

RAW_KEY = SHORTCUT_ID_RAW


def _driven(monkeypatch: pytest.MonkeyPatch, **overrides):  # noqa: ANN003, ANN202
    """A real Dictation over two real gesture machines, and a way to press keys."""
    obj, parts, cap, calls = _capped_dictation(monkeypatch, **overrides)
    listener = TwoKeyListener()
    obj.attach(listener)

    async def deliver(key: str, action: "str | None") -> None:
        if action is None:
            return
        token = START_GENERATION.set(listener.gestures[key].generation)
        try:
            await obj.on_gesture(key, action)
        finally:
            START_GENERATION.reset(token)

    return obj, parts, cap, calls, listener, deliver


async def _tap(listener, deliver, key: str, at: float) -> "str | None":  # noqa: ANN001
    """Press and let go quickly: what a tap does to the gesture machine."""
    seen = listener.gestures[key].pressed(at)
    await deliver(key, seen)
    await deliver(key, listener.gestures[key].released(at + 0.05))
    return seen


async def _press(listener, deliver, key: str, at: float) -> "str | None":  # noqa: ANN001
    """Press and keep holding: the release is not sent (yet)."""
    seen = listener.gestures[key].pressed(at)
    await deliver(key, seen)
    return seen


# ---------------------------------------------------------------------------
# The other dictation key finishes the recording
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("recording_key", "pressed_key", "mode"),
    [
        (RAW_KEY, CLEANED_KEY, pipeline.MODE_RAW),
        (CLEANED_KEY, RAW_KEY, pipeline.MODE_CLEANED),
    ],
)
def test_the_other_key_delivers_the_recording_in_the_recordings_mode(
    monkeypatch: pytest.MonkeyPatch, recording_key: str, pressed_key: str, mode: str
) -> None:
    """Both ways round: the recording's mode, not the pressed key's; no new one."""
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch)

    async def drive() -> None:
        await _tap(listener, deliver, recording_key, 0.0)
        await _tap(listener, deliver, pressed_key, 5.0)
        await _until(lambda: calls)
        await _settle()

    asyncio.run(drive())
    assert [c["mode"] for c in calls] == [mode]
    assert parts["recorder"].starts == 1, "the press started a second recording"
    assert parts["notifier"].said == [], "a card said something — it was refused"
    assert not obj.recording.running


def test_the_stuck_keys_release_does_nothing_and_its_next_press_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After the finish the stuck key behaves as after a cap ending.

    Its release (when it finally comes) is nothing, and its next press is an
    ordinary first press that starts a dictation — not a stop for nothing.
    """
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch)
    raw = listener.gestures[RAW_KEY]

    async def drive() -> None:
        await _press(listener, deliver, RAW_KEY, 0.0)  # its release never comes
        await _tap(listener, deliver, CLEANED_KEY, 5.0)
        await _until(lambda: calls)
        await _settle()
        assert raw.released(30.0) is None, "the late release ended something"
        assert await _tap(listener, deliver, RAW_KEY, 31.0) == Gesture.START
        await _settle()

    asyncio.run(drive())
    assert parts["recorder"].starts == 2, "the stuck key's next press did not start"
    assert obj.recording.running


def test_a_stuck_key_whose_release_never_comes_still_starts_on_its_next_press(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The release is lost for good: the next press, long after, starts a dictation."""
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch)

    async def drive() -> None:
        await _press(listener, deliver, RAW_KEY, 0.0)
        await _tap(listener, deliver, CLEANED_KEY, 5.0)
        await _until(lambda: calls)
        await _settle()
        assert await _press(listener, deliver, RAW_KEY, 60.0) == Gesture.START
        await _settle()

    asyncio.run(drive())
    assert parts["recorder"].starts == 2


@pytest.mark.parametrize("held_s", [0.05, 3.0], ids=["tap", "hold"])
def test_the_pressing_keys_own_release_does_nothing_and_its_next_press_starts(
    monkeypatch: pytest.MonkeyPatch, held_s: float
) -> None:
    """A tap's release and a hold's release both mean nothing after the finish."""
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch)
    cleaned = listener.gestures[CLEANED_KEY]

    async def drive() -> None:
        await _tap(listener, deliver, RAW_KEY, 0.0)
        await _press(listener, deliver, CLEANED_KEY, 5.0)
        await _until(lambda: calls)
        await _settle()
        assert cleaned.released(5.0 + held_s) is None, "its release ended something"
        assert await _tap(listener, deliver, CLEANED_KEY, 20.0) == Gesture.START
        await _settle()

    asyncio.run(drive())
    assert parts["recorder"].starts == 2
    assert len(calls) == 1


def test_the_finish_is_logged_with_both_keys_and_the_recordings_mode(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """"The log says which key finished which recording" (the ticket)."""
    obj, _, _, calls, listener, deliver = _driven(monkeypatch)

    async def drive() -> None:
        await _tap(listener, deliver, RAW_KEY, 0.0)
        await _tap(listener, deliver, CLEANED_KEY, 5.0)
        await _until(lambda: calls)
        await _settle()

    with caplog.at_level(logging.INFO, logger="tersio.daemon"):
        asyncio.run(drive())
    lines = [r.getMessage() for r in caplog.records if CLEANED_KEY in r.getMessage()]
    assert any(
        RAW_KEY in line and pipeline.MODE_RAW in line for line in lines
    ), f"no line names the pressing key, the recording's key and its mode: {lines}"


def test_the_text_is_never_pasted_when_a_key_that_may_be_held_finished_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With pasting on, the finishing key may still be under a finger.

    Tersio pastes by sending Ctrl+V, and a modifier still down turns that into
    another keystroke — the reason a stranded dictation is kept off the paste
    road (``daemon._ClipboardOnlyPresenter``).  The pressing key is exactly such
    a key, so its text goes to the clipboard.
    """
    delivery = FakeDelivery()
    cfg = Config._defaults()
    cfg.paste_into_focused_window = True
    obj, _, _, calls, listener, deliver = _driven(
        monkeypatch, cfg=cfg, delivery=delivery
    )

    async def drive() -> None:
        await _tap(listener, deliver, RAW_KEY, 0.0)
        await _tap(listener, deliver, CLEANED_KEY, 5.0)
        await _until(lambda: calls)
        await _settle()

    asyncio.run(drive())
    assert isinstance(calls[0]["presenter"], daemon._DeliveryNotingPresenter)  # noqa: SLF001
    assert isinstance(
        calls[0]["presenter"]._inner, daemon._ClipboardOnlyPresenter  # noqa: SLF001
    ), "a text finished by a held key's press could be pasted"


def test_the_mark_key_does_not_finish_a_recording(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It keeps its meaning: thumbs-down, on the last dictation, nothing else."""
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch)

    async def drive() -> None:
        await _tap(listener, deliver, RAW_KEY, 0.0)
        await obj.on_gesture(MARK_KEY, shortcuts.PRESS)
        await _settle()

    asyncio.run(drive())
    assert obj.recording.running, "the mark key finished the recording"
    assert calls == []
    assert parts["recorder"].stops == 0
    assert parts["notifier"].said == [verdict.NOTHING_YET]


# ---------------------------------------------------------------------------
# A pause refuses only beginnings
# ---------------------------------------------------------------------------

def test_a_paused_tersio_still_lets_the_other_key_finish_a_running_recording(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finishing is never a beginning, so the pause does not refuse it."""
    pause = Pause()
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch, pause=pause)

    async def drive() -> None:
        await _tap(listener, deliver, RAW_KEY, 0.0)
        pause.toggle()
        await _tap(listener, deliver, CLEANED_KEY, 5.0)
        await _until(lambda: calls)
        await _settle()

    asyncio.run(drive())
    assert [c["mode"] for c in calls] == [pipeline.MODE_RAW]
    assert parts["recorder"].starts == 1


def test_a_paused_tersio_with_nothing_recording_still_begins_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pause = Pause()
    pause.toggle()
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch, pause=pause)

    async def drive() -> None:
        await _tap(listener, deliver, CLEANED_KEY, 0.0)
        await _settle()

    asyncio.run(drive())
    assert parts["recorder"].starts == 0
    assert calls == []


def test_the_pause_is_checked_again_under_the_lock_before_anything_begins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other key's press passes the pause because a recording runs.

    If that recording ended before the press got the lock, nothing runs any
    more, so the press has become a beginning — and a pause refuses those.
    """
    pause = Pause()
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch)
    obj._pause = pause  # noqa: SLF001

    async def drive() -> None:
        await _tap(listener, deliver, RAW_KEY, 0.0)
        pause.toggle()
        # The press is let past the pause check by the running recording...
        task = asyncio.create_task(
            obj._start(CLEANED_KEY, listener.gestures[CLEANED_KEY].generation)  # noqa: SLF001
        )
        # ...and the recording's own key ends it before the press has the lock.
        await deliver(RAW_KEY, Gesture.STOP_TOGGLE)
        await task
        await _settle()

    asyncio.run(drive())
    assert parts["recorder"].starts == 1, "a paused Tersio began a dictation"


# ---------------------------------------------------------------------------
# The tray's "Finish the dictation"
# ---------------------------------------------------------------------------

def test_finishing_from_the_tray_delivers_the_recording_like_a_normal_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch)

    async def drive() -> None:
        await _press(listener, deliver, CLEANED_KEY, 0.0)  # its release never comes
        await obj.finish_from_tray()
        await _settle()

    asyncio.run(drive())
    assert [c["mode"] for c in calls] == [pipeline.MODE_CLEANED]
    assert parts["recorder"].stops == 1
    assert not obj.recording.running
    assert parts["notifier"].said == []


def test_finishing_from_the_tray_leaves_the_recordings_key_ready_to_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch)
    cleaned = listener.gestures[CLEANED_KEY]

    async def drive() -> None:
        await _press(listener, deliver, CLEANED_KEY, 0.0)
        await obj.finish_from_tray()
        await _settle()
        assert cleaned.released(40.0) is None
        assert await _tap(listener, deliver, CLEANED_KEY, 41.0) == Gesture.START
        await _settle()

    asyncio.run(drive())
    assert parts["recorder"].starts == 2


def test_finishing_from_the_tray_with_nothing_recording_does_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A click on an item that was drawn a moment ago, for a recording now over."""
    obj, parts, _, calls, listener, deliver = _driven(monkeypatch)

    asyncio.run(obj.finish_from_tray())
    assert calls == []
    assert parts["recorder"].stops == 0
    assert listener.resets == []


def test_finishing_from_the_tray_pastes_like_a_normal_stop_when_pasting_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A menu click involves no dictation key, so nothing may be held (issue #286).

    #279: "Choosing it delivers the recording like a normal stop."  With
    pasting on, a normal stop hands the text to the daemon's own presenter (the
    pasting one, behind the focus guard); only the other key's press, which may
    still be under a finger, is kept off the paste road.
    """
    cfg = Config._defaults()
    cfg.paste_into_focused_window = True
    obj, parts, _, calls, listener, deliver = _driven(
        monkeypatch, cfg=cfg, delivery=FakeDelivery()
    )

    async def drive() -> None:
        await _tap(listener, deliver, RAW_KEY, 0.0)
        await obj.finish_from_tray()
        await _settle()

    asyncio.run(drive())
    inner = calls[0]["presenter"]._inner  # noqa: SLF001
    assert not isinstance(inner, daemon._ClipboardOnlyPresenter), (  # noqa: SLF001
        "a tray click was kept off the paste road"
    )
    assert inner is parts["presenter"], "the tray's ending must use the normal presenter"


def test_finishing_from_the_tray_works_while_paused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pause = Pause()
    obj, _, _, calls, listener, deliver = _driven(monkeypatch, pause=pause)

    async def drive() -> None:
        await _tap(listener, deliver, RAW_KEY, 0.0)
        pause.toggle()
        await obj.finish_from_tray()
        await _settle()

    asyncio.run(drive())
    assert [c["mode"] for c in calls] == [pipeline.MODE_RAW]


# ---------------------------------------------------------------------------
# What the tray shows and does
# ---------------------------------------------------------------------------

class FakeIcon:
    def __init__(self) -> None:
        self.refreshes = 0

    async def start(self) -> None: ...

    async def refresh(self) -> None:
        self.refreshes += 1

    async def close(self) -> None: ...


def _tray(finishes: "list[str] | None" = None, *, with_finish: bool = True):  # noqa: ANN202
    recording = RecordingState()
    pause = Pause()
    finishes = finishes if finishes is not None else []

    async def finish() -> None:
        finishes.append("finished")

    icon = FakeIcon()
    obj = Tray(
        pause=pause,
        stop=lambda: None,
        recording=recording,
        finish=finish if with_finish else None,
    )
    obj.attach(icon)
    return obj, recording, pause, icon, finishes


def _labels(tray: Tray) -> list[str]:
    return [item.label for item in tray.menu()]


def test_the_menu_holds_finish_the_dictation_only_while_a_recording_runs() -> None:
    async def drive() -> None:
        tray, recording, _, _, _ = _tray()
        assert FINISH_LABEL not in _labels(tray), "offered while idle"
        recording.set_running(True)
        assert FINISH_LABEL in _labels(tray)
        recording.set_running(False)
        assert FINISH_LABEL not in _labels(tray)
        await tray.close()

    asyncio.run(drive())


def test_the_menu_holds_it_while_paused_and_recording_too() -> None:
    async def drive() -> None:
        tray, recording, pause, _, _ = _tray()
        recording.set_running(True)
        pause.toggle()
        assert FINISH_LABEL in _labels(tray)
        assert any(item.id == PAUSE_ITEM for item in tray.menu())
        await tray.close()

    asyncio.run(drive())


def test_the_item_is_not_a_warning_and_the_idle_menu_is_unchanged() -> None:
    async def drive() -> None:
        tray, recording, _, _, _ = _tray()
        before = [item.id for item in tray.menu()]
        recording.set_running(True)
        assert not tray.needs_attention, "a recording running is not a fault"
        recording.set_running(False)
        assert [item.id for item in tray.menu()] == before
        await tray.close()

    asyncio.run(drive())


def test_a_tray_with_nothing_to_finish_with_never_offers_the_item() -> None:
    """The click would do nothing, and an entry that does nothing is worse than none."""
    async def drive() -> None:
        tray, recording, _, _, _ = _tray(with_finish=False)
        recording.set_running(True)
        assert FINISH_LABEL not in _labels(tray)
        await tray.close()

    asyncio.run(drive())


def test_the_panel_is_redrawn_when_a_recording_starts_and_when_it_ends() -> None:
    async def drive() -> None:
        tray, recording, _, icon, _ = _tray()
        recording.set_running(True)
        await _settle()
        assert icon.refreshes == 1
        recording.set_running(False)
        await _settle()
        assert icon.refreshes == 2
        recording.set_running(False)  # no change, no news
        await _settle()
        assert icon.refreshes == 2
        await tray.close()

    asyncio.run(drive())


def test_clicking_the_item_asks_for_the_recording_to_be_finished() -> None:
    async def drive() -> None:
        tray, recording, _, _, finishes = _tray()
        recording.set_running(True)
        await tray.clicked(FINISH_ITEM)
        await _until(lambda: finishes)
        await tray.close()
        return finishes

    assert asyncio.run(drive()) == ["finished"]


def test_the_click_does_not_wait_for_the_whole_pipeline() -> None:
    """The panel's handler must come back at once; the ending takes seconds."""
    async def drive() -> bool:
        tray, recording, _, _, _ = _tray()
        release = asyncio.Event()

        async def slow() -> None:
            await release.wait()

        tray._finish = slow  # noqa: SLF001
        recording.set_running(True)
        await asyncio.wait_for(tray.clicked(FINISH_ITEM), timeout=1.0)
        release.set()
        await _settle()
        await tray.close()
        return True

    assert asyncio.run(drive())


def test_a_click_on_the_item_after_the_recording_ended_still_calls_the_finish() -> None:
    """The daemon, not the tray, knows the recording is over; it answers by doing nothing."""
    async def drive() -> list[str]:
        tray, _, _, _, finishes = _tray()
        await tray.clicked(FINISH_ITEM)
        await _until(lambda: finishes)
        await tray.close()
        return finishes

    assert asyncio.run(drive()) == ["finished"]


def test_a_finish_that_raises_is_logged_and_never_reaches_the_panel(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def drive() -> None:
        recording = RecordingState()

        async def finish() -> None:
            raise RuntimeError("boom")

        tray = Tray(
            pause=Pause(), stop=lambda: None, recording=recording, finish=finish
        )
        await tray.clicked(FINISH_ITEM)
        await _settle()
        await tray.close()

    with caplog.at_level(logging.ERROR, logger="tersio.tray"):
        asyncio.run(drive())
    assert any("boom" in r.getMessage() for r in caplog.records)


def test_the_daemons_dictation_writes_the_state_the_tray_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One object on both sides: running while a recording runs, not otherwise."""
    shared = RecordingState()
    obj, _, _, calls, listener, deliver = _driven(monkeypatch, recording=shared)
    assert obj.recording is shared
    seen: list[bool] = []

    async def drive() -> None:
        seen.append(shared.running)
        await _tap(listener, deliver, RAW_KEY, 0.0)
        seen.append(shared.running)
        await _tap(listener, deliver, RAW_KEY, 5.0)
        await _until(lambda: calls)
        seen.append(shared.running)

    asyncio.run(drive())
    assert seen == [False, True, False]


def test_the_already_recording_card_is_gone() -> None:
    """Nothing is refused for the microphone being busy any more."""
    from pathlib import Path

    assert "Already recording" not in Path(daemon.__file__).read_text()


# ---------------------------------------------------------------------------
# A standing cap swallow is neither armed nor wiped
# ---------------------------------------------------------------------------

def test_the_finishing_reset_never_wipes_a_swallow_the_machine_holds() -> None:
    """The machine's own contract, kept as defence in depth (issue #284).

    **No sequence the daemon emits reaches this**: a swallowed press reports no
    START and counts no generation, so a finishing reset never meets a standing
    swallow (``tests/test_cap_swallow_ends_with_box.py`` and the two daemon-level
    tests below drive what does happen).  The unit stays because the branch in
    ``Gesture.reset`` exists to say it, and removing the guarantee should fail
    somewhere.
    """
    gesture = Gesture()
    gesture.pressed(0.0)
    gesture.released(0.05)
    gesture.reset(EndedAtCap(gesture.generation))
    gesture.reset(FinishedElsewhere(gesture.generation))
    assert gesture.pressed(10.0) is None, "the finishing reset wiped the swallow"


def test_the_reset_that_finishes_a_recording_arms_no_swallow() -> None:
    """A tapped dictation finished from elsewhere: the next press starts one."""
    gesture = Gesture()
    assert gesture.pressed(0.0) == Gesture.START
    gesture.released(0.05)
    gesture.reset(FinishedElsewhere(gesture.generation))
    assert gesture.pressed(10.0) == Gesture.START, "a swallow was armed"


def test_a_finishing_reset_for_an_older_start_changes_nothing() -> None:
    """The same guard every reset has: a later START has been reported since."""
    gesture = Gesture()
    gesture.pressed(0.0)
    older = gesture.generation
    gesture.released(0.05)
    gesture.reset(older)
    gesture.pressed(10.0)  # a later start
    gesture.reset(FinishedElsewhere(older))
    assert gesture.active, "an older start's finishing wiped the later one"


def test_the_daemon_resets_both_keys_with_the_finishing_kind_and_never_the_cap_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Neither key gets a swallow armed or ended: only the finishing kind is used."""
    obj, _, _, calls, listener, deliver = _driven(monkeypatch)

    async def drive() -> None:
        await _tap(listener, deliver, RAW_KEY, 0.0)
        await _tap(listener, deliver, CLEANED_KEY, 5.0)
        await _until(lambda: calls)
        await _settle()

    asyncio.run(drive())
    kinds = {(key, type(generation)) for key, generation in listener.resets}
    assert kinds == {
        (CLEANED_KEY, FinishedElsewhere),
        (RAW_KEY, FinishedElsewhere),
    }


def test_a_standing_swallow_is_spent_by_its_own_press_and_the_next_press_finishes_the_other_recording(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Driven through the daemon (issue #284): the cleaned key's tapped dictation
    ended at the cap with its box standing, the raw key records, and the cleaned
    key is pressed twice.  The first press is the swallowed one; the second is an
    ordinary first press, which finds the raw recording and finishes it in the
    raw mode.  The box then leaves and the cleaned key starts a dictation.
    """
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven_with_box(
        monkeypatch
    )

    async def drive() -> "tuple[str | None, str | None, str | None]":
        await _tap_then_cap(listener, deliver, cap, calls, drawing)
        await _tap(listener, deliver, RAW_KEY, 10.0)  # the raw recording runs
        first = await _tap(listener, deliver, CLEANED_KEY, 20.0)
        assert [c["mode"] for c in calls] == [pipeline.MODE_CLEANED], (
            "the swallowed press finished the raw recording"
        )
        second = await _tap(listener, deliver, CLEANED_KEY, 30.0)
        await _until(lambda: len(calls) == 2)
        await _settle()
        # The raw dictation's box replaced the capped one: the box has left.
        third = await _tap(listener, deliver, CLEANED_KEY, 40.0)
        await _settle()
        return first, second, third

    first, second, third = asyncio.run(drive())
    assert first is None, "the cap swallow did not stand"
    assert second == Gesture.START
    assert [c["mode"] for c in calls] == [pipeline.MODE_CLEANED, pipeline.MODE_RAW]
    assert third == Gesture.START, "the swallow outlived the box that held it"
    assert parts["recorder"].starts == 3
    assert listener.box_left_resets() == [CLEANED_KEY]


def test_the_boxs_leaving_still_ends_a_swallow_after_the_tray_finished_the_other_recording(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cleaned key's swallow stands while the raw recording is finished from
    the tray (which resets the raw key only); the raw dictation's box then
    replaces the capped one, and that leaving still ends the swallow, so the
    cleaned key's next press starts a dictation (issues #263, #284)."""
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven_with_box(
        monkeypatch
    )

    async def drive() -> "tuple[str | None, str | None]":
        await _tap_then_cap(listener, deliver, cap, calls, drawing)
        await _tap(listener, deliver, RAW_KEY, 10.0)
        await obj.finish_from_tray()
        await _until(lambda: len(calls) == 2)
        await _settle()
        # The raw dictation's box replaced the capped one: BoxLeft ended it.
        return (
            await _tap(listener, deliver, CLEANED_KEY, 30.0),
            await _tap(listener, deliver, CLEANED_KEY, 40.0),
        )

    first, second = asyncio.run(drive())
    assert first == Gesture.START, "BoxLeft did not end the cleaned key's swallow"
    assert second == Gesture.STOP_TOGGLE
    assert listener.box_left_resets() == [CLEANED_KEY]
