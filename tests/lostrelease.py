"""The stand-in for the watch that ends a dictation whose release was lost.

:class:`tersio.lostrelease.LostReleaseWatch` is a desktop collaborator like every
other one: it installs a handler on the session bus and asks the bus daemon to
forward two signals.  So every test that takes :func:`tersio.daemon.run` as far
as the hotkeys has to replace it, exactly as those tests already replace the
portal, the notifier, the overlay and the box (``CLAUDE.md`` § Tests).

It lives in one file rather than being written out six times so that a method
added to the real watch is added once here — and
``tests/test_lost_release.py::test_every_test_that_starts_the_daemon_replaces_the_watch_too``
is what fails when the seventh such test forgets it altogether.
"""

from __future__ import annotations


class FakeLostReleaseWatch:
    """Answers the whole of the watch's surface and listens to nothing.

    Records what it was armed for, so a test that wants to can check that a
    recording arms the fallback timer without ever waiting ten minutes for it.
    """

    def __init__(self, _portal: object = None, **_kwargs: object) -> None:
        self.when_lost = None
        self.armed: list[tuple[str, float]] = []

    async def start(self, when_lost: object) -> None:
        self.when_lost = when_lost

    def arm(self, shortcut_id: str, started_at: float) -> None:
        self.armed.append((shortcut_id, started_at))
