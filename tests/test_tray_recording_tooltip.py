"""GitHub issue #291: while a recording runs, the tray's hover says so.

The menu has offered *Finish the dictation* during a recording since issue
#279, but the hover went on saying "ready — press a dictation hotkey to talk",
which is false at that moment.  Omarchy's bar shows only the tooltip's *title*
on hover, so the title changes too; a warning still wins it.
"""
from __future__ import annotations

import asyncio

import pytest

from tersio import tray
from tersio.card_failure import CardFailure
from tersio.cleanup import CleanupUnavailable
from tersio.desktop import MissingHotkeys
from tersio.microphone_fallback import MicrophoneFallback
from tersio.recording_state import RecordingState


def _make(warning: str | None = None, *, paused: bool = False):  # noqa: ANN202
    """A tray with at most one warning, and the recording state it reads."""
    pause = tray.Pause()
    if paused:
        pause.toggle()
    microphone = MicrophoneFallback()
    card_failure = CardFailure()
    cleanup = tray.CleanupState()
    missing = None
    paste_guard = None
    if warning == "hotkeys":
        missing = MissingHotkeys(("Dictate cleaned",), "Run the command.")
    elif warning == "paste":
        paste_guard = "Pasting runs without the window check."
    elif warning == "card":
        card_failure.report("Tersio could not show this card")
    elif warning == "microphone":
        microphone.report("Desk mic", "not plugged in")
    elif warning == "cleanup":
        asyncio.run(cleanup.record(CleanupUnavailable("no key", "Store one")))
    recording = RecordingState()
    obj = tray.Tray(
        pause=pause,
        stop=lambda: None,
        cleanup=cleanup,
        missing_hotkeys=missing,
        microphone=microphone,
        card_failure=card_failure,
        paste_guard=paste_guard,
        recording=recording,
    )
    return obj, recording


def test_a_recording_with_nothing_wrong_says_recording_in_the_title_and_the_text() -> None:
    obj, recording = _make()

    recording.set_running(True)

    assert obj.tooltip_title == "Tersio — recording"
    assert obj.tooltip.startswith(
        "Tersio — recording. Finish it with the same hotkey, "
        "or with Finish the dictation in this menu."
    )
    assert tray.RUNNING_TOOLTIP not in obj.tooltip


@pytest.mark.parametrize("warning", ["cleanup", "hotkeys", "card", "microphone", "paste"])
def test_a_warning_still_wins_the_title_while_recording(warning: str) -> None:
    obj, recording = _make(warning)

    recording.set_running(True)

    assert obj.tooltip_title == tray.NEEDS_ATTENTION_TITLE


def test_paused_and_recording_keeps_the_pause_first_then_says_a_recording_runs() -> None:
    obj, recording = _make(paused=True)

    recording.set_running(True)

    assert obj.tooltip.startswith(
        tray.PAUSED_TOOLTIP
        + " A recording is running: finish it with the same hotkey, "
        "or with Finish the dictation in this menu."
    )
    assert tray.RECORDING_TOOLTIP not in obj.tooltip


def test_cleanup_off_and_recording_keeps_the_remedy_then_says_a_recording_runs() -> None:
    obj, recording = _make("cleanup")

    recording.set_running(True)

    assert obj.tooltip.startswith(
        f"{tray.CLEANUP_OFF_TOOLTIP} Store one. {tray.RECORDING_NOTE}"
    )


def test_the_recording_note_comes_before_the_fault_lines() -> None:
    obj, recording = _make("microphone", paused=True)

    recording.set_running(True)

    words = obj.tooltip
    assert words.index(tray.RECORDING_NOTE) < words.index("Desk mic")


@pytest.mark.parametrize(
    ("warning", "paused"),
    [(None, False), (None, True), ("cleanup", False), ("cleanup", True), ("hotkeys", False)],
)
def test_when_the_recording_ends_the_title_and_text_are_as_before(
    warning: str | None, paused: bool
) -> None:
    obj, recording = _make(warning, paused=paused)
    before = (obj.tooltip_title, obj.tooltip)

    recording.set_running(True)
    assert (obj.tooltip_title, obj.tooltip) != before
    recording.set_running(False)

    assert (obj.tooltip_title, obj.tooltip) == before


@pytest.mark.parametrize(
    ("warning", "paused"),
    [(None, False), (None, True), ("cleanup", False), ("paste", True)],
)
def test_a_recording_changes_neither_the_picture_nor_the_warning(
    warning: str | None, paused: bool
) -> None:
    obj, recording = _make(warning, paused=paused)
    before = (obj.icon_name, obj.needs_attention)

    recording.set_running(True)

    assert (obj.icon_name, obj.needs_attention) == before
