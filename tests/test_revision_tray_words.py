"""The tray's words for the revision (GitHub issue #639, spec #624 § The tray).

While a revision's instruction is heard the menu offers *Finish the
instruction*, which sends it and never starts anything, and the hover and the
note name it.  With the revision key on, a missing cleanup key turns off the
revision key too, and every place that says so names it; with the key off
every word is as it was.  The expected strings are written out here from the
ticket, never read from the code under test.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import pytest

import test_tray_in_the_daemon as in_the_daemon
from test_cap_ends_dictation import _settle, _until
from test_missing_hotkey_fixes import _Hyprctl, _Listener
from test_revision_key import CLEANED, PICKED_UP, REVISE, SPOKEN, Parts
from test_tray import FakeIcon
from tersio import cleanup, daemon, tray
from tersio.cleanup import CleanupSource, CleanupUnavailable
from tersio.config import Config
from tersio.desktop.hyprland import hotkeys as hk
from tersio.identity import APP_ID
from tersio.recording_state import RecordingState

REMEDY = "start your own server, then open this menu again"

BOTH_KEYS = "and so are the translate key and the revision key"
ONE_KEY = "and so is the translate key"

RECORDING_INSTRUCTION = (
    "Tersio — recording. Finish it with the same hotkey, "
    "or with Finish the instruction in this menu."
)
RECORDING_DICTATION = (
    "Tersio — recording. Finish it with the same hotkey, "
    "or with Finish the dictation in this menu."
)


def _tray(parts: Parts) -> tray.Tray:
    """The tray over the dictation's own recording state, as the daemon builds it."""
    return tray.Tray(
        pause=tray.Pause(),
        stop=lambda: None,
        recording=parts.dictation.recording,
        finish=parts.dictation.finish_from_tray,
        revision_key=True,
    )


def _labels(built: tray.Tray) -> list[str]:
    return [item.label for item in built.menu()]


async def _cleanup_off(built: tray.Tray) -> None:
    await built._cleanup.record(CleanupUnavailable("no server answered", REMEDY))  # noqa: SLF001


# ---------------------------------------------------------------------------
# While the instruction is heard
# ---------------------------------------------------------------------------


def test_while_an_instruction_is_heard_the_tray_names_finish_the_instruction(
    tmp_path: Path,
) -> None:
    """Breaks if the daemon does not say what it is recording, if the tray
    keeps its own idea of it, if either the menu, the hover or the note still
    says *Finish the dictation*, or if the next dictation is still called an
    instruction."""
    parts = Parts()
    seen: dict[str, object] = {}

    async def go() -> None:
        built = _tray(parts)
        await parts.tap(REVISE, 1.0)
        seen["menu"] = _labels(built)
        seen["hover"] = built.tooltip
        await _cleanup_off(built)
        seen["note"] = built.tooltip
        await built.clicked(tray.FINISH_ITEM)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()
        await built._cleanup.record(object())  # noqa: SLF001  — a key again
        seen["after"] = (_labels(built), built.tooltip)
        await parts.tap(CLEANED, 5.0)
        seen["dictation menu"] = _labels(built)
        seen["dictation hover"] = built.tooltip
        await built.clicked(tray.FINISH_ITEM)
        await _settle()

    asyncio.run(go())

    assert "Finish the instruction" in seen["menu"]  # type: ignore[operator]
    assert "Finish the dictation" not in seen["menu"]  # type: ignore[operator]
    assert seen["hover"] == RECORDING_INSTRUCTION
    assert seen["note"] == (
        "Tersio — ready, but cleaned dictation is off, "
        f"{BOTH_KEYS}. Raw dictation works as usual. {REMEDY}. "
        "A recording is running: finish it with the same hotkey, "
        "or with Finish the instruction in this menu."
    )
    after_menu, after_hover = seen["after"]  # type: ignore[misc]
    assert not [label for label in after_menu if label.startswith("Finish the")]
    assert after_hover == "Tersio — ready. Press a dictation hotkey to talk."
    assert "Finish the dictation" in seen["dictation menu"]  # type: ignore[operator]
    assert "Finish the instruction" not in seen["dictation menu"]  # type: ignore[operator]
    assert seen["dictation hover"] == RECORDING_DICTATION


def test_finish_the_instruction_sends_it_and_starts_nothing(tmp_path: Path) -> None:
    """Breaks if the click does not send the instruction as a release would,
    or if it begins a recording of its own."""
    parts = Parts()
    clicked_label: list[str] = []

    async def go() -> None:
        built = _tray(parts)
        await parts.tap(REVISE, 1.0)
        assert parts.engine.sent == []
        (item,) = [i for i in built.menu() if i.id == tray.FINISH_ITEM]
        clicked_label.append(item.label)
        await built.clicked(item.id)
        await _until(lambda: bool(parts.engine.sent))
        await _settle()
        assert not parts.dictation.recording.running

    asyncio.run(go())

    assert clicked_label == ["Finish the instruction"]
    assert parts.engine.sent == [(PICKED_UP, SPOKEN)]
    assert parts.recorder.starts == 1


def test_finish_with_nothing_recording_starts_nothing(tmp_path: Path) -> None:
    """Guard.  Breaks if *Finish* ever begins a recording: a menu drawn a moment
    ago can be clicked after the instruction ended."""
    parts = Parts()

    async def go() -> None:
        await parts.dictation.finish_from_tray()
        await _settle()

    asyncio.run(go())

    assert parts.recorder.starts == 0
    assert parts.engine.sent == []
    assert parts.drawing.shown == []


def test_the_daemon_start_up_hands_the_tray_and_the_card_the_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real ``run()`` with ``revision_key`` on and no cleanup key stored.

    Breaks if ``tray.build`` is not told the switch, or the start-up card is
    built without it: the card and the menu would name only the translate key.
    """
    defaults = Config._defaults

    def switched_on(cls) -> Config:  # noqa: ANN001
        cfg = defaults()
        cfg.revision_key = True
        return cfg

    monkeypatch.setattr(Config, "_defaults", classmethod(switched_on))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    notifiers: list = []

    class Noting(in_the_daemon.FakeNotifier):
        def __init__(self) -> None:
            super().__init__()
            notifiers.append(self)

    monkeypatch.setattr(in_the_daemon, "FakeNotifier", Noting)
    menus: list = []
    tooltips: list = []

    async def use(started) -> None:  # noqa: ANN001
        menus.append(_labels(started.trays[0]))
        tooltips.append(started.trays[0].tooltip)

    in_the_daemon._run_until_the_icon_is_up(monkeypatch, use, cleanup=CleanupSource)

    # Since #699 the menu's line is the clickable *Set up cleanup…*; the words
    # naming the keys that are off are the tooltip's.
    assert tray.SET_UP_CLEANUP_LABEL in menus[0]
    assert f"cleaned dictation is off, {BOTH_KEYS}. " in tooltips[0]
    cards = [words for notifier in notifiers for words in notifier.stayed]
    assert any(
        words.startswith(f"Cleaned dictation is off, {BOTH_KEYS}. ") for words in cards
    ), cards


# ---------------------------------------------------------------------------
# The no-key words
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("revision_key", "keys"), [(True, BOTH_KEYS), (False, ONE_KEY)],
)
def test_every_no_key_line_names_the_keys_that_are_off(
    revision_key: bool, keys: str, caplog: pytest.LogCaptureFixture
) -> None:
    """With the switch on, breaks if the menu line, either tooltip or the log
    line leaves the revision key out; with it off, if any of them mentions it."""
    built = tray.Tray(
        pause=(pause := tray.Pause()), stop=lambda: None, revision_key=revision_key
    )
    built.attach(FakeIcon(RuntimeError("the panel is gone")))

    async def go() -> "dict[str, str]":
        words = {}
        await _cleanup_off(built)
        words["menu"] = _labels(built)[0]
        words["hover"] = built.tooltip
        with caplog.at_level(logging.ERROR, logger="tersio.tray"):
            await built.clicked(tray.PAUSE_ITEM)
        words["paused hover"] = built.tooltip
        return words

    words = asyncio.run(go())

    assert pause.paused
    assert words["menu"] == f"Cleaned dictation is off, {keys} — {REMEDY}"
    assert words["hover"] == (
        f"Tersio — ready, but cleaned dictation is off, {keys}. "
        f"Raw dictation works as usual. {REMEDY}."
    )
    assert words["paused hover"] == (
        "Tersio — paused. The hotkeys do nothing until you resume. "
        f"Cleaned dictation is off as well, {keys}. {REMEDY}."
    )
    assert f"and cleaned dictation is off, {keys}" in caplog.text


@pytest.mark.parametrize(
    ("revision_key", "keys"), [(True, BOTH_KEYS), (False, ONE_KEY)],
)
def test_the_start_up_card_on_the_own_server_road_names_the_keys(
    monkeypatch: pytest.MonkeyPatch, revision_key: bool, keys: str
) -> None:
    """Breaks if only the missing-key road tells the card about the switch, and
    the unreachable-server road leaves the revision key out."""
    cfg = Config._defaults()
    cfg.cleanup_provider = "own-server"
    cfg.cleanup_address = "http://127.0.0.1:1"
    cfg.revision_key = revision_key
    monkeypatch.setattr(
        cleanup,
        "check_own_server",
        lambda _cleaner: CleanupUnavailable("no server answered", REMEDY),
    )

    card = CleanupSource(cfg).current().startup_notice

    assert card.startswith(f"Cleaned dictation is off, {keys}. "), card


# ---------------------------------------------------------------------------
# The missing-shortcut line
# ---------------------------------------------------------------------------


def _checked(cfg: Config, held_back: str) -> "str | None":
    """The tray's line about a missing shortcut after a start in which every
    claimed shortcut but *held_back* has its line in the desktop's config."""
    claimed = daemon._shortcuts_from(cfg)
    binds = json.dumps(
        [
            {"dispatcher": "__lua", "description": hk.description_for(s, APP_ID)}
            for s in claimed
            if s.id != held_back
        ]
    )
    state = hk.MissingState()
    asyncio.run(
        hk.HyprlandHotkeys(_Listener(), claimed, _Hyprctl(binds), state=state).start()
    )
    missing = state.get()
    return None if missing is None else tray.missing_hotkeys_label(missing)


def test_the_revision_key_with_no_bind_joins_the_missing_shortcut_line() -> None:
    """Guard.  Breaks if the shortcuts the daemon claims leave ``tersio-revise``
    out of what the desktop is checked for."""
    cfg = Config._defaults()
    cfg.revision_key = True

    assert _checked(cfg, held_back="tersio-revise") == (
        "No keyboard shortcut yet for Revise the marked text with Tersio. "
        f"{hk.PRINT_LINES_REMEDY}"
    )


def test_with_the_switch_off_no_revision_shortcut_is_missing() -> None:
    """Guard.  Breaks if a Tersio with the key off complains about its bind."""
    off = Config._defaults()
    off.revision_key = False
    assert _checked(off, held_back="tersio-revise") is None


# ---------------------------------------------------------------------------
# What is being recorded
# ---------------------------------------------------------------------------


def test_the_recording_state_forgets_the_instruction_when_it_ends() -> None:
    """Breaks if the kind outlives its recording, so a later dictation is
    called an instruction."""
    state = RecordingState()
    state.set_running(True, instruction=True)
    assert state.instruction
    state.set_running(False)
    assert not state.instruction
    state.set_running(True)
    assert not state.instruction
