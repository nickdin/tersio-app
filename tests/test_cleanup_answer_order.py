"""An old cleanup answer must never overwrite a newer one (GitHub issue #112).

Two things write the shared :class:`tersio.tray.CleanupState` — a cleaned
dictation and the tray menu opening — and both cross a worker-thread boundary,
so the answer that *arrives* last is not always the one that was *asked for*
last.  Each lookup takes a ticket from the state when it starts; the state
refuses an answer whose ticket is older than the one it already holds.  The
second half of the file is the two things a Quit used to get wrong.
"""

from __future__ import annotations

import asyncio
import logging
import threading

import pytest

from tersio import tray
from tersio.cleanup import REMEDY_SETUP, CleanupUnavailable
from tersio.tray import Pause, Tray


class FakeIcon:
    def __init__(self) -> None:
        self.refreshes = 0
        self.closes = 0

    async def start(self) -> None:
        pass

    async def refresh(self) -> None:
        self.refreshes += 1
        if self.closes:
            raise RuntimeError("the icon is no longer exported")

    async def close(self) -> None:
        self.closes += 1


def _off() -> CleanupUnavailable:
    return CleanupUnavailable("no ANTHROPIC_API_KEY anywhere yet", REMEDY_SETUP)


def _tray(ask):  # noqa: ANN001, ANN202
    state = tray.CleanupState()
    icon = FakeIcon()
    obj = Tray(pause=Pause(), stop=lambda: None, cleanup=state, ask=ask)
    obj.attach(icon)
    return obj, icon, state


def test_an_answer_asked_for_earlier_cannot_overwrite_a_newer_one() -> None:
    state = tray.CleanupState()
    earlier = state.begin()
    later = state.begin()

    asyncio.run(state.record(object(), later))
    recorded = asyncio.run(state.record(_off(), earlier))

    assert recorded is False
    assert state.available is True


def test_the_menus_slow_lookup_cannot_put_the_warning_back_over_a_dictation() -> None:
    """The ticket's scenario: the menu asks at t=0 and is slow, a dictation asks
    at t=2 and finds the key, the menu's answer lands at t=7 saying "no key"."""
    release_menu = threading.Event()

    def ask():  # noqa: ANN202
        release_menu.wait(timeout=5.0)
        return _off()

    obj, _, state = _tray(ask)

    async def scenario() -> None:
        opening = asyncio.ensure_future(obj.menu_opening())
        await asyncio.sleep(0.05)  # the menu's lookup has started and is stuck
        ticket = state.begin()  # a cleaned dictation starts its own lookup…
        await state.record(object(), ticket)  # …and finds a key
        assert obj.icon_name == tray.RUNNING_ICON
        release_menu.set()  # the menu's older lookup now answers "no key"
        await asyncio.wait_for(asyncio.shield(obj._checking), 5.0)  # noqa: SLF001
        await opening

    try:
        asyncio.run(scenario())
    finally:
        release_menu.set()

    assert obj.icon_name == tray.RUNNING_ICON


def test_the_second_opening_is_not_answered_by_a_lookup_started_before_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tray, "MENU_ASK_TIMEOUT_S", 0.05)
    release_first = threading.Event()
    calls: list[int] = []

    def ask():  # noqa: ANN202
        calls.append(1)
        if len(calls) == 1:
            release_first.wait(timeout=5.0)
            return _off()
        return object()  # by the second opening the key is stored

    obj, _, state = _tray(ask)
    asyncio.run(state.record(_off(), state.begin()))

    async def scenario() -> None:
        await obj.menu_opening()  # times out waiting; the lookup is still stuck
        await obj.menu_opening()  # must be answered by a lookup of its own
        assert obj.icon_name == tray.RUNNING_ICON

    try:
        asyncio.run(scenario())
    finally:
        release_first.set()

    assert len(calls) == 2


def test_about_to_show_answers_false_when_its_check_is_cancelled_at_shutdown() -> None:
    release = threading.Event()

    def ask():  # noqa: ANN202
        release.wait(timeout=5.0)
        return _off()

    obj, _, _ = _tray(ask)

    async def scenario() -> bool:
        opening = asyncio.ensure_future(obj.menu_opening())
        await asyncio.sleep(0.05)
        await obj.close()
        return await opening

    try:
        answered = asyncio.run(scenario())
    finally:
        release.set()

    assert answered is False


def test_an_ordinary_quit_logs_no_error_from_a_dictation_still_in_flight(
    caplog: pytest.LogCaptureFixture,
) -> None:
    obj, icon, state = _tray(ask=None)

    async def scenario() -> None:
        ticket = state.begin()
        await obj.close()
        await state.record(_off(), ticket)  # the dictation's answer lands late

    with caplog.at_level(logging.DEBUG):
        asyncio.run(scenario())

    assert icon.closes == 1
    assert icon.refreshes == 0, "a closed tray still asked its icon to redraw"
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
