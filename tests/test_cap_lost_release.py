"""A tap whose release was lost still has its press after a cap ending swallowed.

GitHub issue #264, against #243.  Hyprland drops the release of a bind with a
modifier when the modifier comes up first, so a tapped dictation's key can
still be marked down when the ten-minute cap ends it.  The tap meant as *stop*
must start nothing, exactly as when the tap's release did arrive
(``tests/test_cap_tap_starts_nothing.py``); a real hold's release arriving
after the cap, and a lost-release ending without the cap, are unchanged.

Driven with the real :class:`~tersio.shortcuts.Gesture` and made-up timestamps.
"""

from __future__ import annotations

from tersio.shortcuts import EndedAtCap, Gesture


def _tapped_with_the_release_lost() -> Gesture:
    gesture = Gesture()
    assert gesture.pressed(0.0) == Gesture.START
    return gesture


def test_a_tap_with_a_lost_release_after_a_cap_ending_starts_nothing() -> None:
    gesture = _tapped_with_the_release_lost()
    gesture.reset(EndedAtCap(gesture.generation))
    assert gesture.pressed(605.0) != Gesture.START, (
        "the tap meant as stop began a second dictation"
    )
    assert gesture.released(605.1) is None


def test_the_press_after_the_swallowed_one_starts_normally() -> None:
    gesture = _tapped_with_the_release_lost()
    gesture.reset(EndedAtCap(gesture.generation))
    assert gesture.pressed(605.0) is None
    assert gesture.released(605.1) is None
    assert gesture.pressed(606.0) == Gesture.START


def test_a_real_hold_whose_release_arrives_after_the_cap_swallows_nothing() -> None:
    gesture = _tapped_with_the_release_lost()
    gesture.reset(EndedAtCap(gesture.generation))
    assert gesture.released(600.0) in (None, Gesture.STOP_HOLD)
    assert gesture.pressed(610.0) == Gesture.START


def test_a_lost_release_ending_without_the_cap_still_lets_the_next_press_start() -> None:
    gesture = _tapped_with_the_release_lost()
    gesture.reset(gesture.generation)
    assert gesture.pressed(605.0) == Gesture.START
