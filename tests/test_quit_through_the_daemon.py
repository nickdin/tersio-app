"""The running daemon hands the tray the profile window's quit question (GitHub
issue #409, against #379).

``tests/test_quit_with_unsaved_edits.py`` builds its own :class:`tersio.tray.Tray`
and gives it ``ask_to_quit`` by hand, and every other test that starts
:func:`tersio.daemon.run` gets ``tests/desktops.py``'s ``NoProfileWindow``,
which answers "nothing is unsaved".  Neither would notice the daemon ceasing to
pass the window's question on, and *Quit* in the running program would drop
unsaved edits again without a word.

So this file starts a real ``run()`` with the desktop replaced (the helpers of
``tests/test_tray_in_the_daemon.py``), puts a window in it that has something
unsaved, and clicks *Quit* on the tray the daemon built.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from cleanupsources import always
from desktops import fake_detect  # noqa: F401 — the guard of the daemon tests looks for it
from test_tray_in_the_daemon import (
    STEP_TIMEOUT_S,
    _fake_the_whole_desktop,
    _never_the_real_log,  # noqa: F401 — autouse fixture, see that file
    _Started,
    _wait_until,
)
from tersio import daemon
from tersio.tray import QUIT_ITEM


class _WindowWithUnsavedEdits:
    """A profile window that has something unsaved: it asks, and keeps the
    *quit_now* it was given, as the real one does until the answer comes."""

    def __init__(self) -> None:
        self.asked = 0
        self.quit_now = None

    def open(self) -> None:
        return None

    def ask_to_quit(self, quit_now) -> bool:  # noqa: ANN001
        self.asked += 1
        self.quit_now = quit_now
        return True


def test_quit_asks_the_window_first_and_the_answer_ends_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: _Started = _fake_the_whole_desktop(monkeypatch)
    # Said here as well as in the helper: ``tests/test_cleanupsources.py`` reads
    # the file for it, and no test may reach the real credential lookup.
    monkeypatch.setattr(daemon, "CleanupSource", always())
    window = _WindowWithUnsavedEdits()
    monkeypatch.setattr(daemon.profile_window, "build", lambda **_: window)
    seen: dict = {}

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        try:
            await _wait_until(lambda: bool(started.trays), "the tray was built")
            await started.trays[0].clicked(QUIT_ITEM)
            # Had *Quit* stopped the run, it would have ended by now.
            await asyncio.sleep(0.2)
            seen["asked"] = window.asked
            seen["running_after_the_click"] = not run.done()

            # The answer arrives on another thread, as the GTK thread's does.
            assert window.quit_now is not None
            thread = threading.Thread(target=window.quit_now)
            thread.start()
            seen["exit"] = await asyncio.wait_for(run, STEP_TIMEOUT_S)
            thread.join()
        finally:
            if not run.done():
                run.cancel()
                try:
                    await run
                except asyncio.CancelledError:
                    pass

    asyncio.run(drive())

    assert seen["asked"] == 1
    assert seen["running_after_the_click"] is True
    assert seen["exit"] == daemon.EXIT_OK
