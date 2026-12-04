"""One fake for :class:`tersio.cleanup.CleanupSource`, shared by every daemon test.

Seven test files start :func:`tersio.daemon.run`, and each of them has to stand
something where the cleanup goes.  Until GitHub issue #95 that something was a
fake ``build_cleaner``, patched onto the daemon module, and each file wrote its
own one-liner for it.  #95 replaced the single build with a *source* the daemon
asks per dictation — because the key now lives in the desktop secret store and
can appear while Tersio is running — so the seam moved from a function to a
class, and a class is more than a one-liner's worth of fake.

It lives here rather than in ``conftest.py`` because it is not a fixture and
nothing should get it without asking: a test that starts the daemon without
replacing :class:`tersio.daemon.CleanupSource` would reach the real credential
lookup, and ``conftest.py``'s own wall around the desktop secret store is what
stops that becoming a read of Nicklas's keyring.  Two walls, two jobs.

``tests/surfaces.py`` is the prior art for a shared test module in this tree.
"""
from __future__ import annotations

from typing import Callable

from tersio.cleanup import CleanupUnavailable, CredentialError


class FakeCleanupSource:
    """Answers ``current()`` by calling whatever was handed in.

    It swallows :class:`~tersio.cleanup.CredentialError` into a
    :class:`~tersio.cleanup.CleanupUnavailable` exactly as the real
    :class:`~tersio.cleanup.CleanupSource` does, so a test that wants the
    no-key road writes a ``build`` that raises and gets the same object the
    daemon would really hold.  ``current()`` never raising is a promise the
    daemon relies on: it is called once per dictation with nothing catching it.
    """

    def __init__(self, build: Callable[[object], object]) -> None:
        self._build = build
        #: How many times the daemon asked. The point of #95 is that it asks
        #: more than once, so a test can check that it did.
        self.asked = 0

    def current(self) -> object:
        self.asked += 1
        try:
            return self._build(None)
        except CredentialError as exc:
            return CleanupUnavailable.from_error(exc)


def source_from(build: Callable[[object], object]) -> Callable[[object], FakeCleanupSource]:
    """A stand-in for the ``CleanupSource`` *class*, for ``monkeypatch.setattr``.

    The daemon writes ``CleanupSource(cfg)``, so what replaces it has to be
    callable with a config and return something with ``current()``.  *build*
    plays ``build_cleaner``'s old part and is called with ``None``, since no
    fake in this tree has ever read the config it was handed.
    """
    return lambda _cfg: FakeCleanupSource(build)


def always(cleaner: object | None = None) -> Callable[[object], FakeCleanupSource]:
    """A source that always has a cleanup. The ordinary case."""
    made = object() if cleaner is None else cleaner
    return source_from(lambda _cfg: made)
