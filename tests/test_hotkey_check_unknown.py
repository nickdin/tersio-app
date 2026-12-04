"""GitHub issue #249: the tray says when Tersio could not check the Hyprland hotkeys.

Both ways the start-up bind check can fail — Hyprland not answering, and
Hyprland answering in a shape Tersio does not know — used to leave a line in
the log and nothing on the tray, so a Tersio whose keys might be dead looked
healthy.  Every fake here answers strings or raises; nothing reaches a
compositor, and the tray is built the way the daemon builds it, from the
desktop's own answer and recheck.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from tersio import tray
from tersio.desktop.hyprland import hotkeys as hk
from tersio.identity import APP_ID
from tersio.shortcuts import default_shortcuts

SHORTCUTS = default_shortcuts()
COMMAND = ".venv/bin/python -m tersio.desktop.hyprland"
UNKNOWN_WORDS = "could not check whether your hotkeys are bound"


class _Listener:
    async def start(self) -> None:
        return None

    def reset(self, shortcut_id: str) -> None:
        return None


class _Hyprctl:
    """A ``hyprctl`` that answers, or fails the way the test says, and can change its mind."""

    def __init__(self, *, bound: tuple = SHORTCUTS, failure: BaseException | str | None = None) -> None:
        self.bound = bound
        self.failure = failure

    async def __call__(self, args):  # noqa: ANN001, ANN202
        if isinstance(self.failure, BaseException):
            raise self.failure
        if isinstance(self.failure, str):
            return self.failure
        if args[-1] == "globalshortcuts":
            return json.dumps([{"name": f"{APP_ID}:{s.id}"} for s in SHORTCUTS])
        return json.dumps(
            [{"dispatcher": "__lua", "description": hk.description_for(s)} for s in self.bound]
        )


def _started(hyprctl: _Hyprctl) -> tuple[hk.HyprlandHotkeys, hk.MissingState]:
    state = hk.MissingState()
    hotkeys = hk.HyprlandHotkeys(_Listener(), SHORTCUTS, hyprctl, state=state)
    asyncio.run(hotkeys.start())
    return hotkeys, state


def _tray_for(state: hk.MissingState) -> tray.Tray:
    """The tray as the daemon builds it: the desktop's answer now, and how to ask again."""
    return tray.Tray(
        pause=tray.Pause(),
        stop=lambda: None,
        missing_hotkeys=state.get(),
        recheck_missing=state.recheck,
    )


def _says_unknown(t: tray.Tray) -> bool:
    menu_lines = [i for i in t.menu() if i.id == tray.MISSING_HOTKEYS_ITEM]
    return (
        UNKNOWN_WORDS in t.tooltip.lower()
        and COMMAND in t.tooltip
        and len(menu_lines) == 1
        and UNKNOWN_WORDS in menu_lines[0].label.lower()
        and COMMAND in menu_lines[0].label
        and not menu_lines[0].enabled
    )


@pytest.mark.parametrize(
    "failure",
    [
        OSError("no socket"),
        RuntimeError("hyprctl exited 1"),
        asyncio.TimeoutError(),
        "this is not json",
        json.dumps({"not": "a list"}),
    ],
    ids=["no-socket", "hyprctl-failed", "timed-out", "not-json", "not-a-list"],
)
def test_a_start_up_check_that_could_not_ask_puts_the_unknown_line_on_the_tray(
    failure: BaseException | str,
) -> None:
    _hotkeys, state = _started(_Hyprctl(failure=failure))

    assert _says_unknown(_tray_for(state))


def test_the_unknown_line_is_a_greyed_menu_line_before_pause_and_quit() -> None:
    _hotkeys, state = _started(_Hyprctl(failure=OSError("no socket")))
    menu = _tray_for(state).menu()
    ids = [i.id for i in menu]
    [line] = [i for i in menu if i.id == tray.MISSING_HOTKEYS_ITEM]

    assert not line.enabled
    assert ids.index(tray.MISSING_HOTKEYS_ITEM) < ids.index(tray.PAUSE_ITEM)


def test_a_later_successful_check_clears_the_unknown_line() -> None:
    hyprctl = _Hyprctl(failure=OSError("no socket"))
    _hotkeys, state = _started(hyprctl)
    t = _tray_for(state)
    assert _says_unknown(t)

    hyprctl.failure = None  # Hyprland is answering again, and every line is there
    changed = asyncio.run(t.menu_opening())

    assert changed is True
    assert tray.MISSING_HOTKEYS_ITEM not in [i.id for i in t.menu()]
    assert UNKNOWN_WORDS not in t.tooltip.lower()
    assert state.get() is None


def test_a_later_check_that_finds_a_missing_line_shows_the_missing_words_not_the_unknown_ones() -> None:
    hyprctl = _Hyprctl(failure=OSError("no socket"))
    _hotkeys, state = _started(hyprctl)
    t = _tray_for(state)

    hyprctl.failure = None
    hyprctl.bound = SHORTCUTS[:2]
    asyncio.run(t.menu_opening())

    assert UNKNOWN_WORDS not in t.tooltip.lower()
    assert tray.missing_hotkeys_label(state.get()) in t.tooltip  # type: ignore[arg-type]
    assert SHORTCUTS[2].description in t.tooltip


def test_a_missing_result_still_shows_the_missing_hotkeys_line_and_not_the_unknown_one() -> None:
    _hotkeys, state = _started(_Hyprctl(bound=SHORTCUTS[:2]))
    t = _tray_for(state)

    assert SHORTCUTS[2].description in t.tooltip
    assert UNKNOWN_WORDS not in t.tooltip.lower()
    assert [i.id for i in t.menu()].count(tray.MISSING_HOTKEYS_ITEM) == 1


def test_a_check_that_found_every_bind_says_nothing() -> None:
    _hotkeys, state = _started(_Hyprctl())

    assert state.get() is None
    assert tray.MISSING_HOTKEYS_ITEM not in [i.id for i in _tray_for(state).menu()]


def test_the_unknown_sentence_names_the_command_and_is_not_a_card() -> None:
    """Issue #266: unknown gets the tray's sentence only; the daemon raises no card for it
    (``tests/test_no_card_for_unknown_hotkeys.py``)."""
    _hotkeys, state = _started(_Hyprctl(failure=OSError("no socket")))

    sentence = state.get().unknown_text  # type: ignore[union-attr]

    assert UNKNOWN_WORDS in sentence.lower()
    assert COMMAND in sentence
