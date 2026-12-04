"""The swallowed press after a cap ending ends when the box leaves (GitHub issue #263).

#243 made the next press of a tapped dictation's key start nothing once the cap
had ended that dictation, because the user may still be talking.  It lasted
however late the press came: copy the box, come back an hour later, tap to
dictate — and nothing happens, or a held key records thirty seconds of speech
into nowhere.  Nicklas decided on 2026-10-23 that the swallow counts only while
that dictation's box is still on screen.  Once the box has been copied,
dismissed or replaced by a newer dictation's box, the user has seen that the
dictation ended, and the key's next press is an ordinary first press.

Driven end to end: the real :class:`~tersio.shortcuts.Gesture`, the real
:class:`~tersio.box.BoxPresenter` over ``tests/test_box.py``'s recording
drawing, and a real ``Dictation`` that the cap ends.  Neither a fake presenter
nor a fake gesture could show *when* the swallow stops, and that is the whole of
this ticket.  A dictation that never got a box keeps today's swallow, because
nothing ever leaves the screen for it.
"""

from __future__ import annotations

import asyncio

import pytest

from test_box import FakeBox, FakeDelivery, FakeNotifier
from test_cap_ends_dictation import (
    SPOKEN,
    FakeClipboard,
    GestureListener,
    _capped_dictation,
    _fire_from_the_audio_thread,
    _settle,
    _until,
)
from test_lost_release import (
    CLEANED_KEY,
    _never_the_real_log,  # noqa: F401  (autouse fixture, reused by import)
)
from desktops import NoProfileWindow
from tersio import box, daemon
from tersio.config import Config
from tersio.present import FinishedDictation
from tersio.shortcuts import (
    SHORTCUT_ID_RAW,
    START_GENERATION,
    BoxLeft,
    EndedAtCap,
    Gesture,
)

#: Far past the cap and past any timer one could have invented: the press the
#: ticket is about comes an hour later.
AN_HOUR_LATER = 3600.0


class TwoKeyListener(GestureListener):
    """:class:`GestureListener` with the raw key's gesture machine as well."""

    def __init__(self) -> None:
        super().__init__()
        self.gestures[SHORTCUT_ID_RAW] = Gesture()
        #: Every reset the daemon asked for, in order: (key, generation).
        self.resets: list[tuple[str, object]] = []

    def reset(self, shortcut_id: str, generation: "int | None" = None) -> None:
        self.resets.append((shortcut_id, generation))
        super().reset(shortcut_id, generation)

    def box_left_resets(self) -> list[str]:
        """The keys a box's leaving was reported for."""
        return [k for k, g in self.resets if isinstance(g, BoxLeft)]


def _driven(monkeypatch: pytest.MonkeyPatch, *, drawing: "FakeBox | None" = None):  # noqa: ANN202
    """A capped dictation with a real gesture machine and a real box presenter."""
    drawing = drawing if drawing is not None else FakeBox()
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing
    )
    obj, parts, cap, calls = _capped_dictation(monkeypatch, presenter=presenter)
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

    return obj, parts, cap, calls, listener, presenter, drawing, deliver


async def _tap_then_cap(listener, deliver, cap, calls, drawing) -> None:  # noqa: ANN001
    """Tap to start at 0.0, then let the recording reach the cap; wait for the box."""
    gesture = listener.gestures[CLEANED_KEY]
    await deliver(CLEANED_KEY, gesture.pressed(0.0))
    await deliver(CLEANED_KEY, gesture.released(0.1))
    _fire_from_the_audio_thread(cap)
    await _until(lambda: calls and drawing.shown)
    await _settle()


async def _raw_key_dictation_replaces_the_box(listener, deliver, calls, drawing) -> None:  # noqa: ANN001
    """The other key dictates a whole sentence; its box replaces the standing one.

    Two taps through the daemon, so the sentence reaches the box by
    ``Dictation._stop`` and ``_finish`` and not by a call to the presenter.
    """
    raw = listener.gestures[SHORTCUT_ID_RAW]
    boxes, finished = len(drawing.shown), len(calls)
    await deliver(SHORTCUT_ID_RAW, raw.pressed(10.0))
    await deliver(SHORTCUT_ID_RAW, raw.released(10.1))
    await deliver(SHORTCUT_ID_RAW, raw.pressed(20.0))
    await deliver(SHORTCUT_ID_RAW, raw.released(20.1))
    await _until(lambda: len(calls) > finished and len(drawing.shown) > boxes)
    await _settle()


async def _press_and_release(deliver, gesture, at: float, held_s: float) -> list:  # noqa: ANN001
    seen = [gesture.pressed(at)]
    await deliver(CLEANED_KEY, seen[0])
    seen.append(gesture.released(at + held_s))
    await deliver(CLEANED_KEY, seen[1])
    await _settle()
    return seen


# ---------------------------------------------------------------------------
# While the box stands, the press is still swallowed
# ---------------------------------------------------------------------------

def test_while_the_box_stands_the_next_press_is_still_swallowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Holds for the old code too: #243's rule is unchanged while the box is up."""
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven(monkeypatch)
    gesture = listener.gestures[CLEANED_KEY]

    async def drive() -> list:
        await _tap_then_cap(listener, deliver, cap, calls, drawing)
        return await _press_and_release(deliver, gesture, 605.0, 0.1)

    seen = asyncio.run(drive())
    assert seen == [None, None], "the tap meant as stop began a dictation"
    assert (parts["recorder"].starts, parts["recorder"].stops) == (1, 1)
    assert drawing.hides == 0, "the swallowed tap took the box down"


# ---------------------------------------------------------------------------
# Once the box has left, the press is an ordinary first press
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("leaving", ["copied", "dismissed", "replaced"])
def test_a_press_an_hour_after_the_box_left_starts_a_dictation(
    monkeypatch: pytest.MonkeyPatch, leaving: str
) -> None:
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven(monkeypatch)
    gesture = listener.gestures[CLEANED_KEY]

    async def drive() -> list:
        await _tap_then_cap(listener, deliver, cap, calls, drawing)
        if leaving == "copied":
            drawing.press_copy()
        elif leaving == "dismissed":
            drawing.press_dismiss()
        else:
            await _raw_key_dictation_replaces_the_box(
                listener, deliver, calls, drawing
            )
        await _settle()
        return await _press_and_release(deliver, gesture, AN_HOUR_LATER, 0.1)

    seen = asyncio.run(drive())
    assert seen == [Gesture.START, None], (
        f"a press an hour after the box was {leaving} was still swallowed"
    )
    # The capped dictation, the raw key's whole one when it replaced the box,
    # and the one just begun.
    others = 1 if leaving == "replaced" else 0
    assert (parts["recorder"].starts, parts["recorder"].stops) == (
        2 + others,
        1 + others,
    ), "no dictation began"


def test_a_hold_after_the_box_was_dismissed_records_what_is_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ticket's worst case: thirty seconds held, thirty seconds lost."""
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven(monkeypatch)
    gesture = listener.gestures[CLEANED_KEY]

    async def drive() -> list:
        await _tap_then_cap(listener, deliver, cap, calls, drawing)
        drawing.press_dismiss()
        await _settle()
        return await _press_and_release(deliver, gesture, 7200.0, 30.0)

    seen = asyncio.run(drive())
    assert seen == [Gesture.START, Gesture.STOP_HOLD]
    recorder = parts["recorder"]
    assert (recorder.starts, recorder.stops) == (2, 2), (
        "thirty seconds of speech were never recorded"
    )


def test_a_hold_started_dictation_then_a_dismissed_box_then_a_hold_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ticket's literal hold criterion.  Holds for the old code too.

    The key is down at the cap, so its release disarms the swallow already
    (#264); the box leaving later adds nothing and must take nothing away.
    """
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven(monkeypatch)
    gesture = listener.gestures[CLEANED_KEY]

    async def drive() -> list:
        await deliver(CLEANED_KEY, gesture.pressed(0.0))
        _fire_from_the_audio_thread(cap)
        await _until(lambda: calls and drawing.shown)
        await _settle()
        await deliver(CLEANED_KEY, gesture.released(605.0))
        drawing.press_dismiss()
        await _settle()
        return await _press_and_release(deliver, gesture, 7200.0, 30.0)

    seen = asyncio.run(drive())
    assert seen == [Gesture.START, Gesture.STOP_HOLD]
    assert (parts["recorder"].starts, parts["recorder"].stops) == (2, 2)


# ---------------------------------------------------------------------------
# A dictation that never got a box keeps today's swallow
# ---------------------------------------------------------------------------

def test_with_no_box_for_the_dictation_the_press_is_still_swallowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pasting on shows no box; nothing leaves the screen, so nothing ends it.

    Holds for the old code too.  The presenter is the one the daemon builds with
    ``paste_into_focused_window`` on (``_what_the_user_sees``), and a cap ending
    is a stranded ending, so it reaches ``_ClipboardOnlyPresenter`` and the
    clipboard: no box is shown and none can leave.
    """
    monkeypatch.setattr(daemon.overlay, "wrap", lambda inner, **_: inner)

    def no_box_on_this_road(**_kwargs: object) -> None:
        raise AssertionError("pasting is on, so no box may be built")

    monkeypatch.setattr(daemon.box, "build", no_box_on_this_road)
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )
    cfg = Config._defaults()
    cfg.paste_into_focused_window = True
    clipboard = FakeClipboard()
    presenter = daemon._what_the_user_sees(  # noqa: SLF001
        cfg, delivery=clipboard, notifier=FakeNotifier(), focus=None
    )
    obj, parts, cap, calls = _capped_dictation(
        monkeypatch, cfg=cfg, delivery=clipboard, presenter=presenter
    )
    listener = TwoKeyListener()
    obj.attach(listener)
    gesture = listener.gestures[CLEANED_KEY]

    async def drive() -> list:
        action = gesture.pressed(0.0)
        token = START_GENERATION.set(gesture.generation)
        try:
            await obj.on_gesture(CLEANED_KEY, action)
        finally:
            START_GENERATION.reset(token)
        gesture.released(0.1)
        _fire_from_the_audio_thread(cap)
        await _until(lambda: clipboard.copied)
        await _settle()
        return [gesture.pressed(AN_HOUR_LATER)]

    assert asyncio.run(drive()) == [None]
    assert clipboard.copied == [SPOKEN], "the cap ending did not take the clipboard road"
    assert listener.box_left_resets() == []


def test_a_box_that_could_not_be_drawn_keeps_the_swallow_when_an_older_box_leaves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An older box going away says nothing about a dictation that never got one.

    Holds for the old code too.  The capped dictation's show fails, the older
    dictation's box stays up, and that older box is what the user then
    dismisses: the capped dictation has no box, so the swallow stays.
    """
    drawing = FakeBox()
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven(
        monkeypatch, drawing=drawing
    )
    gesture = listener.gestures[CLEANED_KEY]

    async def drive() -> list:
        # An earlier dictation's box is already standing.
        await presenter.present(FinishedDictation(text="the earlier one", mode="raw"))
        drawing.appears = False  # ... and the next show never comes up.
        await deliver(CLEANED_KEY, gesture.pressed(0.0))
        await deliver(CLEANED_KEY, gesture.released(0.1))
        _fire_from_the_audio_thread(cap)
        await _until(lambda: len(drawing.shown) == 2)
        await _settle()
        drawing.appears = True
        # The earlier box is still the one on screen, and the user dismisses it.
        drawing.shown[0][2].dismiss()
        await _settle()
        return [gesture.pressed(AN_HOUR_LATER)]

    assert asyncio.run(drive()) == [None]


# ---------------------------------------------------------------------------
# Forgetting the swallow changes nothing else
# ---------------------------------------------------------------------------

#: The two fields the swallow lives in.  Everything else on the gesture is the
#: key's running state, and forgetting a swallow must leave all of it alone.
_SWALLOW_FIELDS = {"_swallow_next_press", "_swallow_ends_at_release"}


def _running_state(gesture: Gesture) -> dict:
    return {k: v for k, v in vars(gesture).items() if k not in _SWALLOW_FIELDS}


def test_forgetting_the_swallow_leaves_a_running_dictation_and_both_gestures_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven(monkeypatch)
    cleaned = listener.gestures[CLEANED_KEY]
    raw = listener.gestures[SHORTCUT_ID_RAW]

    async def drive() -> tuple:
        await _tap_then_cap(listener, deliver, cap, calls, drawing)
        # The other key now has a dictation running ...
        await deliver(SHORTCUT_ID_RAW, raw.pressed(10.0))
        await deliver(SHORTCUT_ID_RAW, raw.released(10.1))
        await _settle()
        before = (_running_state(cleaned), _running_state(raw))
        starts, stops = parts["recorder"].starts, parts["recorder"].stops
        # ... when the cleaned dictation's box is dismissed.
        drawing.press_dismiss()
        await _settle()
        after = (_running_state(cleaned), _running_state(raw))
        return before, after, (starts, stops)

    before, after, (starts, stops) = asyncio.run(drive())
    assert raw.active, "the other key's running dictation was cleared"
    assert before == after, "forgetting the swallow changed a gesture's running state"
    assert (parts["recorder"].starts, parts["recorder"].stops) == (starts, stops)
    assert cleaned._swallow_next_press is False, "the swallow was not forgotten"  # noqa: SLF001


def test_an_older_boxs_leaving_does_not_wipe_a_newer_cap_endings_swallow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The race the generation guards.

    The first dictation is capped and its box stands.  The swallowed press is
    spent, a second dictation starts on the same key and is capped too, and its
    box replaces the first.  The first box leaving must not forget the swallow
    the *second* cap ending armed: that box is still standing.
    """
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven(monkeypatch)
    gesture = listener.gestures[CLEANED_KEY]

    async def drive() -> list:
        await _tap_then_cap(listener, deliver, cap, calls, drawing)
        # The swallowed tap, then a second dictation by the same key ...
        await _press_and_release(deliver, gesture, 605.0, 0.1)
        await _press_and_release(deliver, gesture, 606.0, 0.1)
        assert parts["recorder"].starts == 2
        # ... which the cap ends as well.  Its box replaces the first one.
        _fire_from_the_audio_thread(cap)
        await _until(lambda: len(drawing.shown) == 2)
        await _settle()
        return [gesture.pressed(700.0)]

    assert asyncio.run(drive()) == [None], (
        "the first box's leaving wiped the second cap ending's swallow"
    )


def test_a_box_left_reset_changes_only_the_swallow_on_a_gesture_that_is_running() -> None:
    """The machine itself, on a state the daemon's flow cannot reach.

    The generation guard already keeps a ``BoxLeft`` away from a key that has
    started again, so through the daemon the gesture is never mid-dictation when
    one arrives.  Whatever else the reset might clear is therefore invisible
    there; this drives it directly with a dictation running and a swallow
    armed, and reads every field but the swallow back.
    """
    gesture = Gesture()
    assert gesture.pressed(0.0) == Gesture.START
    gesture._swallow_next_press = True  # noqa: SLF001
    gesture._swallow_ends_at_release = True  # noqa: SLF001
    before = _running_state(gesture)
    gesture.reset(BoxLeft(gesture.generation))
    assert _running_state(gesture) == before
    assert gesture._swallow_next_press is False  # noqa: SLF001
    assert gesture._swallow_ends_at_release is False  # noqa: SLF001
    # The dictation it left running is still the key's to end.
    assert gesture.released(0.1) is None
    assert gesture.pressed(5.0) == Gesture.STOP_TOGGLE


def test_a_box_left_for_an_earlier_start_does_nothing_at_all() -> None:
    gesture = Gesture()
    gesture.pressed(0.0)
    gesture.released(0.1)
    gesture.reset(EndedAtCap(gesture.generation))
    first = gesture.generation
    assert gesture.pressed(10.0) is None  # the swallowed press
    gesture.released(10.1)
    gesture.pressed(20.0)  # a second start
    gesture.released(20.1)
    gesture.reset(EndedAtCap(gesture.generation))  # ... capped as well
    before = dict(vars(gesture))
    gesture.reset(BoxLeft(first))
    assert vars(gesture) == before


# ---------------------------------------------------------------------------
# The swallow ends once, and only for the box that was the capped dictation's
# ---------------------------------------------------------------------------

def test_the_other_keys_box_leaving_later_tells_the_capped_key_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cap ending's callback belongs to its own box, not to the next one.

    The raw key's dictation goes through the same ``Dictation._stop`` as the
    capped one.  If the callback leaked into its context (a ``ContextVar`` set
    and never reset on the task that runs both), the raw key's box would carry
    it and report a departure that is not the capped dictation's.
    """
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven(monkeypatch)

    async def drive() -> None:
        await _tap_then_cap(listener, deliver, cap, calls, drawing)
        await _raw_key_dictation_replaces_the_box(listener, deliver, calls, drawing)
        assert listener.box_left_resets() == [CLEANED_KEY], (
            "the capped box's replacement was not reported exactly once"
        )
        drawing.press_dismiss()
        await _settle()

    asyncio.run(drive())
    assert listener.box_left_resets() == [CLEANED_KEY], (
        "the raw key's own box leaving was reported as the capped dictation's"
    )


def test_a_box_leaving_while_the_capped_key_is_held_again_changes_nothing_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forgetting the swallow touches the swallow and nothing the key is doing.

    The capped key is pressed again after the cap ending (swallowed) and is
    still held when its box is dismissed.  That is a key with state worth
    keeping: ``_down`` is what makes a repeat of the press a repeat, and the
    release that follows must be counted as it would have been.
    """
    obj, parts, cap, calls, listener, presenter, drawing, deliver = _driven(monkeypatch)
    cleaned = listener.gestures[CLEANED_KEY]

    async def drive() -> tuple:
        await _tap_then_cap(listener, deliver, cap, calls, drawing)
        await deliver(CLEANED_KEY, cleaned.pressed(605.0))  # swallowed, still held
        before = _running_state(cleaned)
        drawing.press_dismiss()
        await _settle()
        after = _running_state(cleaned)
        # The desktop repeats the held key's press; it is a repeat, not a start.
        repeat = cleaned.pressed(605.1)
        await deliver(CLEANED_KEY, repeat)
        release = cleaned.released(605.5)
        await deliver(CLEANED_KEY, release)
        await _settle()
        return before, after, repeat, release

    before, after, repeat, release = asyncio.run(drive())
    assert listener.box_left_resets() == [CLEANED_KEY], "the box's leaving was not heard"
    assert before["_down"] is True and before["_press_started"] is False
    assert before == after, "forgetting the swallow changed the held key's state"
    assert repeat is None, "a repeat of the held key was read as a new press"
    assert release is None
    assert (parts["recorder"].starts, parts["recorder"].stops) == (1, 1)
