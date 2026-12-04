"""A cleaned dictation's late cleanup answer cannot overwrite a newer one (GitHub issues #204, #205).

GitHub issue #112 made the shared :class:`tersio.tray.CleanupState` order answers
by when their lookup *started*.  ``tests/test_cleanup_answer_order.py`` proves
the state does that when it is handed tickets by hand.  What only this file
proves is the dictation's half: :meth:`tersio.daemon.Dictation._run_pipeline`
takes its ticket **before** it asks the source, and hands that same ticket back
with the answer.  Take it after the lookup, or drop it, and a slow "no key"
from a dictation would outrank the menu's newer "key found" and put the warning
icon back over a Tersio that can clean.

It goes through the real ``run()`` with the desktop faked, the way
``tests/test_tray_in_the_daemon.py`` does, because the dictation and the tray
must be the two real writers on the one real state.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from cleanupsources import source_from
from test_tray_in_the_daemon import (  # noqa: F401
    CLEANED_KEY,
    STEP_TIMEOUT_S,
    _never_the_real_log,
    _run_until_the_icon_is_up,
    _wait_until,
)
from tersio import tray
from tersio.cleanup import CredentialError
from tersio.shortcuts import Gesture


def test_a_dictations_slow_no_key_cannot_put_the_warning_back_over_the_menus_newer_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The dictation asks first and is slow; the menu asks second and is quick.

    Asks, in the order they *start*: (1) start-up finds a key, (2) the dictation
    is held and will answer "no key", (3) the menu finds the key.  The
    dictation's answer arrives last but was asked for before the menu's, so it
    must be refused and the icon must stay the ordinary one.
    """
    release_dictation = threading.Event()
    lock = threading.Lock()
    asks: list[int] = []

    def build(_cfg):  # noqa: ANN001, ANN202
        with lock:
            asks.append(len(asks) + 1)
            which = asks[-1]
        if which == 2:  # the dictation's lookup: slow, and finds nothing
            release_dictation.wait(timeout=STEP_TIMEOUT_S)
            raise CredentialError("ANTHROPIC_API_KEY is not set")
        return object()  # start-up and the menu both find the key

    async def scenario(started) -> None:  # noqa: ANN001
        obj = started.dictations[0]
        shown = started.trays[0]
        assert shown.icon_name == tray.RUNNING_ICON

        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        stopping = asyncio.ensure_future(obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD))
        try:
            await _wait_until(lambda: len(asks) >= 2, "the dictation's lookup started")

            await shown.menu_opening()  # the newer lookup: finds the key, completes
            assert len(asks) == 3
            assert shown.icon_name == tray.RUNNING_ICON

            release_dictation.set()  # the older lookup now answers "no key"
            await asyncio.wait_for(stopping, STEP_TIMEOUT_S)
        finally:
            release_dictation.set()

        assert obj.cleanup_state.available is True
        assert shown.icon_name == tray.RUNNING_ICON
        assert shown.cleanup_available is True

    _run_until_the_icon_is_up(monkeypatch, scenario, cleanup=source_from(build))
