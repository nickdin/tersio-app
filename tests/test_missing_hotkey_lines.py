"""Shortcuts with no key say so on a card and in the tray (GitHub issue #136).

Hyprland's portal registers Tersio's shortcuts and attaches no key, so a Tersio
started before the user pasted the bind lines has hotkeys that do nothing.
Until this ticket the only sign was a line in a log nobody reads at login.

Three layers are driven here, each with the one below it faked:

* the Hyprland implementation, with ``hyprctl`` answering strings (nothing
  reaches a compositor);
* the daemon's start-up, through ``tests/test_tray_in_the_daemon.py``'s
  harness, so the card is the real ``run()``'s and the tray is the real one;
* the tray's own words, driven as plain functions.

**What this cannot show**: that Hyprland's ``hyprctl -j binds`` really answers
the shape the fake does (issue #97 measured it) and that a panel draws the
greyed line.  Those are on the machine with Hyprland.
"""
from __future__ import annotations

import asyncio
import json
import logging

import pytest

import test_tray_in_the_daemon as harness
from desktops import PARTS
from tersio import daemon, desktop, tray
from tersio.desktop import MissingHotkeys, hyprland, kde
from tersio.desktop.hyprland import hotkeys as hk
from tersio.identity import APP_ID
from tersio.shortcuts import default_shortcuts

SHORTCUTS = default_shortcuts()
COMMAND = ".venv/bin/python -m tersio.desktop.hyprland"

THE_THREE_PICTURES = {tray.RUNNING_ICON, tray.PAUSED_ICON, tray.CLEANUP_OFF_ICON}


def _binds_for(*shortcuts) -> str:  # noqa: ANN002
    return json.dumps(
        [{"dispatcher": "__lua", "description": hk.description_for(s)} for s in shortcuts]
    )


def _registered() -> str:
    return json.dumps([{"name": f"{APP_ID}:{s.id}"} for s in SHORTCUTS])


class _Bus:
    """Enough of a bus for a desktop to be *built* on: a name, nothing else."""

    unique_name = ":1.9"

    def add_message_handler(self, handler: object) -> None:
        return None


class _Listener:
    async def start(self) -> None:
        return None

    def reset(self, shortcut_id: str) -> None:
        return None


def _hyprctl_answering(binds: str):  # noqa: ANN202
    async def run(args):  # noqa: ANN001, ANN202
        return {"globalshortcuts": _registered(), "binds": binds}[args[-1]]

    return run


def _check(binds: str, state: hk.MissingState) -> None:
    asyncio.run(
        hk.HyprlandHotkeys(_Listener(), SHORTCUTS, _hyprctl_answering(binds), state=state).start()
    )


# ---------------------------------------------------------------------------
# The desktop says which shortcuts have no key
# ---------------------------------------------------------------------------


def test_hyprland_hands_up_the_one_shortcut_whose_line_is_missing() -> None:
    state = hk.MissingState()

    _check(_binds_for(SHORTCUTS[0], SHORTCUTS[1], SHORTCUTS[2], SHORTCUTS[4]), state)

    missing = state.get()
    assert missing is not None
    assert missing.shortcuts == (SHORTCUTS[3].description,)
    assert COMMAND in missing.remedy


def test_with_every_line_pasted_the_desktop_has_nothing_to_say() -> None:
    state = hk.MissingState()

    _check(_binds_for(*SHORTCUTS), state)

    assert state.get() is None


def test_a_hyprland_that_cannot_be_asked_is_not_a_missing_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unknown is not missing: it names no shortcut (issue #249 makes it a line of its own)."""
    state = hk.MissingState()

    async def run(args):  # noqa: ANN001, ANN202
        raise OSError("no socket")

    with caplog.at_level(logging.WARNING):
        asyncio.run(hk.HyprlandHotkeys(_Listener(), SHORTCUTS, run, state=state).start())

    assert state.get() is not None
    assert state.get().unknown is True
    assert state.get().shortcuts == ()


def test_the_hyprland_desktop_answers_from_the_state_its_listener_writes() -> None:
    built = hyprland.build(_Bus())
    assert built.missing_hotkeys() is None

    listener = built.hotkeys(lambda *_: asyncio.sleep(0), None)
    listener._listener = _Listener()  # the portal is not this test's subject
    listener._hyprctl = _hyprctl_answering("[]")
    asyncio.run(listener.start())

    missing = built.missing_hotkeys()
    assert missing is not None
    assert len(missing.shortcuts) == len(SHORTCUTS)


def test_a_desktop_that_attaches_its_own_keys_answers_nothing_missing() -> None:
    assert desktop.nothing_missing() is None
    assert kde.build(_Bus()).missing_hotkeys() is None


def test_the_names_read_as_a_phrase() -> None:
    assert MissingHotkeys(("a",), "r").names == "a"
    assert MissingHotkeys(("a", "b"), "r").names == "a and b"
    assert MissingHotkeys(("a", "b", "c"), "r").names == "a, b and c"


# ---------------------------------------------------------------------------
# Start-up raises one card, and the tray follows
# ---------------------------------------------------------------------------


class _Recording(harness.FakeNotifier):
    made: list["_Recording"] = []

    def __init__(self, _bus: object) -> None:
        super().__init__()
        _Recording.made.append(self)


def _one_missing() -> MissingHotkeys:
    return MissingHotkeys((SHORTCUTS[2].description,), hk.PRINT_LINES_REMEDY)


def _start(monkeypatch: pytest.MonkeyPatch, missing) -> tuple[dict, _Recording]:  # noqa: ANN001
    """A real ``run()`` on a desktop answering *missing*; what the tray showed."""
    real = harness._fake_the_whole_desktop

    def fake(monkeypatch, error=None, cleanup=None):  # noqa: ANN001, ANN202
        started = real(monkeypatch, error, cleanup)
        monkeypatch.setattr(PARTS, "missing_hotkeys", missing)
        monkeypatch.setattr(daemon, "Notifier", _Recording)
        return started

    monkeypatch.setattr(harness, "_fake_the_whole_desktop", fake)
    monkeypatch.setattr(_Recording, "made", [])
    seen: dict = {}

    async def look(started: harness._Started) -> None:
        seen["menu"] = started.trays[0].menu()
        seen["tooltip"] = started.trays[0].tooltip
        seen["icon"] = started.trays[0].icon_name

    harness._run_until_the_icon_is_up(monkeypatch, look)
    return seen, _Recording.made[0]


def test_start_up_raises_one_card_naming_the_shortcut_and_the_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seen, notifier = _start(monkeypatch, _one_missing)

    assert len(notifier.stayed) == 1
    assert SHORTCUTS[2].description in notifier.stayed[0]
    assert COMMAND in notifier.stayed[0]


def test_with_every_line_present_no_card_and_no_tray_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen, notifier = _start(monkeypatch, desktop.nothing_missing)

    assert notifier.stayed == []
    assert tray.MISSING_HOTKEYS_ITEM not in [i.id for i in seen["menu"]]
    assert COMMAND not in seen["tooltip"]


def test_the_tray_carries_the_tooltip_line_and_a_greyed_menu_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen, _notifier = _start(monkeypatch, _one_missing)

    assert SHORTCUTS[2].description in seen["tooltip"]
    assert COMMAND in seen["tooltip"]
    [line] = [i for i in seen["menu"] if i.id == tray.MISSING_HOTKEYS_ITEM]
    assert line.enabled is False
    assert COMMAND in line.label
    assert seen["icon"] in THE_THREE_PICTURES


# ---------------------------------------------------------------------------
# The tray's words, on their own
# ---------------------------------------------------------------------------


def _tray(missing: MissingHotkeys | None, *, paused: bool = False) -> tray.Tray:
    pause = tray.Pause()
    if paused:
        pause.toggle()
    return tray.Tray(pause=pause, stop=lambda: None, missing_hotkeys=missing)


@pytest.mark.parametrize("paused", [False, True])
def test_a_missing_line_turns_the_picture_to_the_warning_unless_paused(
    paused: bool,
) -> None:
    # Issue #278: missing hotkeys are one of the warnings the picture covers;
    # a pause still wins the picture.
    with_lines = _tray(_one_missing(), paused=paused).icon_name
    without = _tray(None, paused=paused).icon_name

    assert with_lines in THE_THREE_PICTURES
    assert without == (tray.PAUSED_ICON if paused else tray.RUNNING_ICON)
    assert with_lines == (tray.PAUSED_ICON if paused else tray.CLEANUP_OFF_ICON)


def test_a_hotkey_check_that_could_not_ask_leaves_the_picture_alone() -> None:
    unknown = MissingHotkeys.could_not_check("Press a key to find out.")

    assert _tray(unknown).icon_name == _tray(None).icon_name


def test_the_missing_line_sits_before_pause_and_quit() -> None:
    ids = [i.id for i in _tray(_one_missing()).menu()]

    assert ids == [tray.MISSING_HOTKEYS_ITEM, tray.PAUSE_ITEM, tray.QUIT_ITEM]
