"""Tap versus hold: one key that means two things.

These checks were run by hand in Phase 1 — 22 of them, passing, none of them
re-runnable (``docs/plans/2026-08-19-tersio-v1-plan.md`` § Build notes,
*Measured, and worth not re-deriving*).  Phase 2 is where they become a test
suite, which is the whole point of standing pytest up.

Timestamps are passed in rather than read from the clock, so a hold of exactly
300 milliseconds is a value in a test rather than a race.
"""

from __future__ import annotations

import logging

import pytest

from tersio.shortcuts import _LOST_RELEASE_QUIET_S, HOLD_THRESHOLD_S, Gesture

# Comfortably longer than a tap, and short enough that no lost-release check
# can be reached by accident.
HOLD = HOLD_THRESHOLD_S + 0.1
TAP = HOLD_THRESHOLD_S / 2

# What the desktop's autorepeat looks like: presses arriving while the key is
# still down, close enough together that the key is plainly still held.
REPEAT_GAP = _LOST_RELEASE_QUIET_S / 4
# Long enough that a key marked held has plainly stopped repeating.
QUIET = _LOST_RELEASE_QUIET_S + 0.5


@pytest.fixture
def gesture() -> Gesture:
    return Gesture()


# ---------------------------------------------------------------------------
# Tap: press, let go, speak, press again
# ---------------------------------------------------------------------------


def test_a_first_press_starts_a_dictation(gesture: Gesture) -> None:
    assert gesture.pressed(0.0) == Gesture.START
    assert gesture.active is True


def test_releasing_a_tap_leaves_the_dictation_running(gesture: Gesture) -> None:
    """Hands free while speaking — that is what tap mode buys."""
    gesture.pressed(0.0)
    assert gesture.released(TAP) is None
    assert gesture.active is True


def test_a_second_tap_ends_the_dictation(gesture: Gesture) -> None:
    gesture.pressed(0.0)
    gesture.released(TAP)
    assert gesture.pressed(5.0) == Gesture.STOP_TOGGLE
    assert gesture.active is False


def test_the_release_after_the_second_tap_does_nothing(gesture: Gesture) -> None:
    """Otherwise one gesture would end the dictation twice."""
    gesture.pressed(0.0)
    gesture.released(TAP)
    gesture.pressed(5.0)
    assert gesture.released(5.0 + TAP) is None
    assert gesture.active is False


def test_a_third_tap_starts_a_fresh_dictation(gesture: Gesture) -> None:
    gesture.pressed(0.0)
    gesture.released(TAP)
    gesture.pressed(5.0)
    gesture.released(5.0 + TAP)
    assert gesture.pressed(10.0) == Gesture.START
    assert gesture.active is True


# ---------------------------------------------------------------------------
# Hold: press, speak, let go
# ---------------------------------------------------------------------------


def test_a_held_key_ends_the_dictation_when_released(gesture: Gesture) -> None:
    assert gesture.pressed(0.0) == Gesture.START
    assert gesture.released(HOLD) == Gesture.STOP_HOLD
    assert gesture.active is False


def test_exactly_the_threshold_counts_as_a_hold(gesture: Gesture) -> None:
    """The boundary is spelled out here so a later edit cannot move it quietly."""
    gesture.pressed(0.0)
    assert gesture.released(HOLD_THRESHOLD_S) == Gesture.STOP_HOLD


def test_a_hair_under_the_threshold_is_still_a_tap(gesture: Gesture) -> None:
    gesture.pressed(0.0)
    assert gesture.released(HOLD_THRESHOLD_S - 0.001) is None
    assert gesture.active is True


def test_a_hold_can_follow_a_completed_hold(gesture: Gesture) -> None:
    gesture.pressed(0.0)
    gesture.released(HOLD)
    assert gesture.pressed(10.0) == Gesture.START
    assert gesture.released(10.0 + HOLD) == Gesture.STOP_HOLD


# ---------------------------------------------------------------------------
# Flanks that mean nothing
# ---------------------------------------------------------------------------


def test_a_release_with_no_press_before_it_is_ignored(gesture: Gesture) -> None:
    """The portal can deliver one at startup, from a key already down."""
    assert gesture.released(1.0) is None
    assert gesture.active is False


def test_autorepeat_while_held_does_not_start_and_stop_repeatedly(
    gesture: Gesture,
) -> None:
    """Measured 2026-08-19: KDE does autorepeat a portal shortcut.

    Two ``Activated`` signals arrived for one 600 ms press.  Without this guard
    the second one would end the dictation the first one started.
    """
    assert gesture.pressed(0.0) == Gesture.START
    assert gesture.pressed(0.2) is None
    assert gesture.pressed(0.4) is None
    assert gesture.active is True
    assert gesture.released(0.6) == Gesture.STOP_HOLD


def test_the_hold_is_measured_from_the_first_press_not_the_repeat(
    gesture: Gesture,
) -> None:
    """A repeat must not reset the clock, or a long hold would read as a tap."""
    gesture.pressed(0.0)
    gesture.pressed(HOLD_THRESHOLD_S - 0.05)
    assert gesture.released(HOLD_THRESHOLD_S + 0.01) == Gesture.STOP_HOLD


# ---------------------------------------------------------------------------
# A long hold, which used to lose the dictation (GitHub issue #36)
# ---------------------------------------------------------------------------


def _hold_with_repeats(gesture: Gesture, seconds: float) -> list[str | None]:
    """Press once and let the desktop repeat the key for *seconds*.

    Returns what every press reported, first press included, so a test can say
    that exactly one of them started a dictation and none of them ended one.
    """
    said = [gesture.pressed(0.0)]
    now = REPEAT_GAP
    while now < seconds:
        said.append(gesture.pressed(now))
        now += REPEAT_GAP
    return said


def test_a_ninety_second_hold_is_one_dictation(gesture: Gesture) -> None:
    """The defect in GitHub issue #36, stated as a test.

    Holding the key and speaking for a minute and a half used to destroy the
    dictation: the old guard gave up after 30 seconds of a held key and read
    the next repeat as a fresh press, which threw the running dictation away.
    Nothing reached the log, so nothing could show it afterwards either.
    """
    said = _hold_with_repeats(gesture, 90.0)

    assert said[0] == Gesture.START
    assert set(said[1:]) == {None}, "a repeat during the hold meant something"
    assert gesture.active is True
    assert gesture.released(90.0) == Gesture.STOP_HOLD


def test_a_long_hold_is_still_measured_from_its_own_first_press(
    gesture: Gesture,
) -> None:
    """Ninety seconds of repeats must not move the moment the press began.

    If they did, a long hold would read as a tap and the dictation would stay
    open instead of ending when the key came up.
    """
    _hold_with_repeats(gesture, 90.0)
    assert gesture.released(90.0) == Gesture.STOP_HOLD
    assert gesture.active is False


def test_no_hold_is_long_enough_to_be_read_as_a_lost_release(
    gesture: Gesture, caplog: pytest.LogCaptureFixture
) -> None:
    """Ten minutes, and not one word of complaint.

    The point of the rule change: how long a key has been held is not evidence
    of anything, so no amount of it can trigger the recovery below.
    """
    with caplog.at_level(logging.WARNING, logger="tersio.hotkey"):
        said = _hold_with_repeats(gesture, 600.0)
    assert set(said[1:]) == {None}
    assert caplog.text == ""


# ---------------------------------------------------------------------------
# The lost release: repeats that stopped while the key was still marked down
# ---------------------------------------------------------------------------


def test_a_press_after_the_repeats_stopped_ends_the_stranded_dictation(
    gesture: Gesture, caplog: pytest.LogCaptureFixture
) -> None:
    """A screen lock, a suspend or a portal restart can swallow the release.

    Without this the autorepeat guard would swallow every press for the rest of
    the run, and the hotkey would just stop working with nothing said.

    The press clears the dictation the lost press left running and nothing
    else — decided by Nicklas on 2026-08-25, GitHub issue #56, and argued
    beside the guard in ``tersio/shortcuts.py``.  Everything spoken still goes
    through the pipeline; what makes this its own stop rather than an ordinary
    one is that its text must not be pasted (GitHub issue #66).
    """
    gesture.pressed(0.0)
    with caplog.at_level(logging.WARNING, logger="tersio.hotkey"):
        assert gesture.pressed(QUIET) == Gesture.STOP_STRANDED
    assert "its release was lost" in caplog.text
    assert gesture.active is False


def test_the_quiet_is_measured_from_the_last_repeat_not_the_first_press(
    gesture: Gesture, caplog: pytest.LogCaptureFixture
) -> None:
    """The heart of GitHub issue #36's fix, in one test.

    A key held for a minute and then released without the release arriving has
    been down for a minute — and that fact is worth nothing.  What decides is
    the silence that followed the last repeat.
    """
    _hold_with_repeats(gesture, 60.0)
    with caplog.at_level(logging.WARNING, logger="tersio.hotkey"):
        # Still repeating: a fresh press here would be the old defect.
        assert gesture.pressed(60.0) is None
        assert caplog.text == ""
        # The repeats stop, and now the same key means something else.
        assert gesture.pressed(60.0 + QUIET) == Gesture.STOP_STRANDED
    assert "its release was lost" in caplog.text


def test_holding_the_recovery_press_starts_nothing(gesture: Gesture) -> None:
    """The press that used to be a fresh one, held: still nothing begins.

    This is the failure Nicklas hit by hand on 2026-08-24 (GitHub issue #56).
    He pressed the key to stop a dictation the screen lock had stranded, and
    the same press started a second one that nothing told him about; it
    recorded ten minutes of the room and pasted it.  The tap is pinned by
    ``test_recovery_does_not_leave_a_stale_dictation_running`` below; this is
    the hold, which is the one that used to be spelled out as legitimate.
    """
    gesture.pressed(0.0)
    assert gesture.pressed(QUIET) == Gesture.STOP_STRANDED
    # Held well past the threshold, and still nothing is running to end.
    assert gesture.released(QUIET + HOLD) is None
    assert gesture.active is False


def test_the_press_after_the_recovery_is_the_one_that_dictates(
    gesture: Gesture,
) -> None:
    """The whole cost of the decision: one extra keystroke, and it works."""
    gesture.pressed(0.0)
    gesture.pressed(QUIET)
    gesture.released(QUIET + TAP)
    assert gesture.pressed(QUIET + 1.0) == Gesture.START
    assert gesture.active is True


def test_a_recovery_press_with_nothing_running_is_an_ordinary_first_press(
    gesture: Gesture,
) -> None:
    """A refused press can strand the key without stranding a dictation.

    :meth:`Gesture.reset` is the caller saying it would not take the dictation
    this press asked for, because the microphone would not open.  If that
    key's release then goes missing there is a key marked down and nothing to
    clear — so there is nothing for Nicklas's "a recovery press starts nothing"
    to bite on, and the press is just a press.

    **It reported ``None`` until GitHub issue #66, and that was the bug**: the
    key stayed marked down, so every later press came back to this same branch,
    found nothing to clear, and reported nothing again.
    """
    gesture.pressed(0.0)
    gesture.reset()
    assert gesture.pressed(QUIET) == Gesture.START
    assert gesture.active is True


def test_a_second_lost_release_does_not_kill_the_key(
    gesture: Gesture,
) -> None:
    """Two screen locks in a row, each swallowing a release.  The key survives.

    This is GitHub issue #66's second defect, driven end to end.  The first
    recovery press ends the stranded dictation and marks the key down again,
    because as far as anything here knows it *is* down.  If that press's own
    release is lost as well, the next press reaches the same branch — and the
    old code, finding nothing left to clear, reported ``None`` and went on
    doing so for the rest of the run.  One warning per press was the only sign,
    and the hotkey was dead until Tersio was restarted.

    The branch exists precisely because releases go missing, so it must not
    assume the next one arrives.
    """
    # A dictation, and its release never comes.
    assert gesture.pressed(0.0) == Gesture.START
    # First lost release: this press clears the stranded dictation.
    assert gesture.pressed(QUIET) == Gesture.STOP_STRANDED
    assert gesture.active is False
    # And that press's release is lost too — nothing arrives.
    # Second lost release: nothing is running, so this is a fresh press.
    assert gesture.pressed(2 * QUIET) == Gesture.START
    assert gesture.active is True
    # The key is fully itself again: a hold ends the dictation it just began.
    assert gesture.released(2 * QUIET + HOLD) == Gesture.STOP_HOLD
    assert gesture.active is False


def test_the_stranded_stop_is_not_the_ordinary_one(gesture: Gesture) -> None:
    """The daemon routes on this difference, so it has to be a difference.

    A stranded dictation's text goes to the clipboard and is never pasted; an
    ordinary one is pasted.  Spelling the two constants apart here is what stops
    a later edit collapsing them back together (GitHub issue #66, defect 1).
    """
    assert Gesture.STOP_STRANDED != Gesture.STOP_TOGGLE
    assert Gesture.STOP_STRANDED != Gesture.STOP_HOLD


def test_recovery_does_not_leave_a_stale_dictation_running(gesture: Gesture) -> None:
    """The dictation the lost press started is ended, not resumed."""
    gesture.pressed(0.0)
    gesture.pressed(QUIET)
    # If the old press were still counted as having started something, this
    # release would be its second stop.
    assert gesture.released(QUIET + TAP) is None
    assert gesture.active is False


def test_a_recovery_press_swallowed_too_early_still_delivers_the_words(
    gesture: Gesture,
) -> None:
    """Guessing "repeat" when it was really a recovery costs one press, not words.

    This is what makes the length of the quiet window undelicate.  A press that
    comes back too soon after the last repeat is read as a repeat and does
    nothing — and then its own release arrives, and that release ends the
    dictation the normal way.  Everything spoken is transcribed and handed
    over; the user presses once more to start the next one.
    """
    gesture.pressed(0.0)
    assert gesture.pressed(_LOST_RELEASE_QUIET_S / 2) is None
    assert gesture.released(_LOST_RELEASE_QUIET_S / 2 + 0.1) == Gesture.STOP_HOLD
    assert gesture.active is False
    assert gesture.pressed(10.0) == Gesture.START


def test_a_release_ends_the_quiet_window(gesture: Gesture) -> None:
    """Once the key is up, the next press is fresh however soon it comes.

    The quiet window only ever asks about a key still marked down, so ordinary
    fast typing on the hotkey never meets it.
    """
    gesture.pressed(0.0)
    gesture.released(0.05)
    assert gesture.pressed(0.06) == Gesture.STOP_TOGGLE
    gesture.released(0.07)
    assert gesture.pressed(0.08) == Gesture.START
