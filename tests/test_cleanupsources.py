"""The guard that keeps a daemon test off Nicklas's own keyring.

``tests/cleanupsources.py`` names the hazard and cannot enforce it; this file
enforces it.  Found by the wave review of ``929cbd9..HEAD``, 2026-08-27, in the
same shape as ``tests/test_box.py``'s box guard and for the same reason: seven
files start :func:`tersio.daemon.run` today and every one of them replaces
:class:`tersio.daemon.CleanupSource`, and nothing whatever made that true.

**Why an eighth file forgetting would not fail.**  The real ``CleanupSource``
would be built, ``conftest.py``'s wall would make the store answer empty,
``current()`` would return a :class:`~tersio.cleanup.CleanupUnavailable` — and
``run()`` carries on, because since GitHub issue #59 a missing key is a degraded
state rather than a refusal.  The test goes green while exercising the no-key
road instead of the ordinary one, and every later assertion in that file about
a cleaned dictation is measuring a Tersio with no cleanup at all.  That is the
worst available failure: not an error, a quieter kind of success.

Read as text rather than imported, for ``tests/surfaces.py``'s reason — a guard
that needs the rest of the suite loaded is a guard that gets skipped.
"""
from __future__ import annotations

from pathlib import Path

from cleanupsources import FakeCleanupSource, always, source_from
from tersio.cleanup import CleanupUnavailable, CredentialError

#: How a file says it starts the daemon for real.  ``run()`` is the only entry
#: point that builds a ``CleanupSource`` of its own; a file that drives
#: ``Dictation`` directly passes one in and is covered by the constructor.
_STARTS_THE_DAEMON = ("daemon.run(",)

#: How a file says it has replaced the source — by reaching into the module or
#: by naming it as a ``monkeypatch.setattr`` target.
_REPLACES_THE_SOURCE = ('daemon, "CleanupSource"', "daemon.CleanupSource")


def test_every_test_that_starts_the_daemon_replaces_the_cleanup_source() -> None:
    """A file that runs the daemon without one reaches the real credential lookup."""
    here = Path(__file__).name
    missing: list[str] = []
    for path in sorted(Path(__file__).parent.glob("test_*.py")):
        if path.name == here:
            continue
        source = path.read_text(encoding="utf-8")
        if not any(shape in source for shape in _STARTS_THE_DAEMON):
            continue
        if not any(shape in source for shape in _REPLACES_THE_SOURCE):
            missing.append(path.name)

    assert missing == [], (
        "these files start the daemon without replacing daemon.CleanupSource, "
        "so they run the real credential lookup and silently measure a Tersio "
        f"with no cleanup: {missing}"
    )


def test_the_reading_itself_can_fail() -> None:
    """The guard above is worthless if it finds nothing to look at.

    ``tests/test_surfaces.py`` exists for the same reason: a text-reading guard
    that silently matched no files would pass for ever while checking nothing.
    """
    found = [
        path.name
        for path in sorted(Path(__file__).parent.glob("test_*.py"))
        if any(shape in path.read_text(encoding="utf-8") for shape in _STARTS_THE_DAEMON)
    ]
    assert len(found) >= 7, f"the daemon-starting files stopped being findable: {found}"


# ---------------------------------------------------------------------------
# The fake itself
# ---------------------------------------------------------------------------
# It stands where the real CleanupSource stands in every daemon test, so a fake
# that answered differently would make all seven files lie in the same way.


def test_the_fake_swallows_a_credential_error_the_way_the_real_one_does() -> None:
    """``current()`` never raising is what lets the daemon catch nothing around it."""

    def refuse(_cfg):  # noqa: ANN001, ANN202
        raise CredentialError("ANTHROPIC_API_KEY is not set")

    answer = FakeCleanupSource(refuse).current()
    assert isinstance(answer, CleanupUnavailable)


def test_the_fake_counts_the_asks() -> None:
    """The point of issue #95 is that the daemon asks more than once."""
    source = always()(object())
    source.current()
    source.current()
    assert source.asked == 2


def test_source_from_is_callable_with_a_config_like_the_class_it_replaces() -> None:
    """The daemon writes ``CleanupSource(cfg)``, so what replaces it must take one."""
    made = object()
    source = source_from(lambda _cfg: made)(object())
    assert source.current() is made
