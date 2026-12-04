"""GitHub issue #266: a bind check that could not ask raises no start-up card.

Issue #136 decided that *unknown is not missing* and gives no card for a fact
nobody read; issue #249 put the unknown state on the tray alone.  A card for
it would never come down (the daemon discards the id ``stay`` returns), so a
short Hyprland hiccup at login would leave a stale card for the whole session
even after a later check cleared the tray line.  A *missing* result still gets
#136's card.
"""
from __future__ import annotations

import pytest

import test_tray_in_the_daemon as harness
from desktops import PARTS
from tersio import daemon, tray
from tersio.desktop import MissingHotkeys
from tersio.desktop.hyprland import hotkeys as hk
from tersio.shortcuts import default_shortcuts

SHORTCUTS = default_shortcuts()


class _Recording(harness.FakeNotifier):
    made: list["_Recording"] = []

    def __init__(self, _bus: object) -> None:
        super().__init__()
        _Recording.made.append(self)


def _start_up_with(monkeypatch: pytest.MonkeyPatch, answer: MissingHotkeys) -> harness._Started:
    real = harness._fake_the_whole_desktop

    def fake(monkeypatch, error=None, cleanup=None):  # noqa: ANN001, ANN202
        started = real(monkeypatch, error, cleanup)
        monkeypatch.setattr(PARTS, "missing_hotkeys", lambda: answer)
        monkeypatch.setattr(daemon, "Notifier", _Recording)
        return started

    monkeypatch.setattr(harness, "_fake_the_whole_desktop", fake)
    monkeypatch.setattr(_Recording, "made", [])
    seen: list[harness._Started] = []

    async def look(started: harness._Started) -> None:
        seen.append(started)

    harness._run_until_the_icon_is_up(monkeypatch, look)
    return seen[0]


def test_a_check_that_could_not_ask_raises_no_card_and_shows_the_tray_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = _start_up_with(monkeypatch, MissingHotkeys.could_not_check(hk.CANNOT_CHECK_REMEDY))

    assert _Recording.made[0].stayed == []
    [t] = started.trays
    assert [i.id for i in t.menu()].count(tray.MISSING_HOTKEYS_ITEM) == 1
    assert "could not check" in t.tooltip.lower()


def test_a_missing_line_still_raises_its_card(monkeypatch: pytest.MonkeyPatch) -> None:
    missing = MissingHotkeys((SHORTCUTS[2].description,), hk.PRINT_LINES_REMEDY)

    _start_up_with(monkeypatch, missing)

    assert _Recording.made[0].stayed == [missing.card_text]
