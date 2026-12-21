"""Makes ``tersio`` importable from the tests, and walls off the real keyring.

pytest puts the directory holding this file at the front of ``sys.path``, so
``from tersio import audio`` works whether the runner is invoked as
``.venv/bin/python -m pytest`` or as plain ``pytest``.

The fixtures below are here rather than beside a test on purpose, and that
is a deliberate exception to "fixtures belong next to the tests that use them".
None is a fixture *for* a test: each is a wall — around Nicklas's own desktop
secret store, around his dictation record, and since GitHub issue #31 around
the sound card — and a wall with a gap in it is not a wall.  Since GitHub issue
#95 the cleanup key is read from ``org.freedesktop.secrets``, so any test that
resolves a credential without a key in the environment would otherwise reach
the real service and read — or, through ``set-key``, write — the passwords on
this machine.  ``CLAUDE.md`` § Tests: nothing in ``tests/`` touches the
desktop.
"""
from __future__ import annotations

import pytest

from tersio import secretstore
from tersio.config import forget_reported_repairs


class _NoSecretService:
    """Stands where the real Secret Service would be, and holds nothing.

    It answers rather than raising, because "the store holds no key" is the
    state most tests want: an empty environment plus an empty store is the
    missing-key path every credential test is about.  A test that wants a
    stored key replaces this with its own.
    """

    def read(self, attributes: dict[str, str]) -> str | None:
        return None

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        raise AssertionError(
            "a test tried to write into the desktop secret store — replace "
            "tersio.secretstore._import_secret_service in the test itself"
        )


@pytest.fixture(autouse=True)
def no_real_secret_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the secret-store seam at nothing, for every test in the suite.

    Also empties the process cache on the way in, because a value remembered
    by one test would silently satisfy the next one's lookup and the second
    test would pass while checking nothing.
    """
    secretstore.forget_cached_secrets()
    monkeypatch.setattr(
        secretstore, "_import_secret_service", lambda: _NoSecretService()
    )


@pytest.fixture(autouse=True)
def no_repairs_remembered() -> None:
    """Empty the memory of reported config repairs, for every test in the suite.

    Same reason as the secret store's cache above: a repair remembered by one
    test would silence the next test's identical WARNING, and that test would
    pass while hearing nothing (ticket #430).
    """
    forget_reported_repairs()


@pytest.fixture(autouse=True)
def no_real_config(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    """Point the home and settings folders at this test's own, for every test.

    A wall like the ones around it: ``~/.config/tersio/config.json`` holds every
    profile the user has, and a test that wrote to :func:`tersio.config.config_path`
    overwrote the real file (GitHub issue #669).

    It moves the environment rather than replacing the function, so that every
    road to the file is covered: a module that imported ``config_path`` by name,
    the program's own start-up, and a child process.  ``HOME`` moves too, for a
    child that is handed an environment of its own without the ``XDG_``
    variables, and ``XDG_STATE_HOME`` because a child never sees the log's wall
    below.  The folders are not created: a test that wants a file makes it.
    """
    home = tmp_path / "walled-home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local" / "state"))


@pytest.fixture(autouse=True)
def no_real_empirics_log(request, tmp_path, monkeypatch):  # noqa: ANN001, ANN201
    """Point the log at this test's own directory, for every test in the suite.

    Here for the same reason as :func:`no_real_secret_service` above, and it is
    a wall rather than a convenience: ``~/.local/state/tersio/empirics.jsonl``
    holds the text of things Nicklas said out loud, and
    :func:`tersio.audiostore.audio_dir` asks :func:`tersio.emplog.log_path` on
    every call — so the recordings move with it and a test cannot delete them
    either (``CLAUDE.md`` § Tests).

    **What made it suite-wide** was GitHub issue #42, found by the standards
    review of ``4c5af35..HEAD``: a box now files judgments, and ``BoxPresenter``
    builds a plain ``Marker()`` when it is not handed one — which writes to the
    real file.  Every test that reaches that road today passes its own
    ``path=``, and that was a property of those tests rather than a promise.
    A prose instruction is not a wall; this is.

    Individual files keep their own ``path=`` and ``directory=`` arguments.
    Those stay: they are what a test asserts *about*, while this only decides
    where an unclaimed write would land.

    **The opt-out** is ``@pytest.mark.real_log_path``, for the handful of tests
    whose subject *is* what :func:`tersio.emplog.log_path` returns.  They are
    the only tests that may see the real answer, and they only read it.
    """
    if request.node.get_closest_marker("real_log_path") is not None:
        return
    from tersio import emplog  # noqa: PLC0415

    monkeypatch.setattr(emplog, "log_path", lambda: tmp_path / "empirics.jsonl")


@pytest.fixture(autouse=True)
def never_the_real_window_builder(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """Make the road to the real window's drawing fail every test that reaches it.

    ``tersio.profile_window._import_window`` is how the window's logic — the
    profiles and, since #475, the history — reaches its GTK drawing.  A test
    that takes ``daemon.run()`` far enough must replace ``daemon.profile_window.build``
    (``CLAUDE.md`` § The sign, the box and the judgments), or it may open a real
    window.  Before GitHub issue #497 that was each test's own care; now a test
    that forgets fails here, by name.

    **The opt-out** is ``@pytest.mark.real_window_builder``, for the tests whose
    subject is that road itself (``tests/test_desktop_layer.py``); they replace
    the desktop's surface, so nothing is drawn.
    """
    if request.node.get_closest_marker("real_window_builder") is not None:
        return
    from tersio import profile_window  # noqa: PLC0415

    def refuse() -> type:
        raise AssertionError(
            "a test reached the real window builder, tersio.profile_window._import_window: "
            "replace daemon.profile_window.build, or mark the test real_window_builder"
        )

    monkeypatch.setattr(profile_window, "_import_window", refuse)


class _NoAnthropic:
    """Stands where the ``anthropic`` library would be, and offers nothing.

    Importing it is quiet, because the daemon does that in the background on
    every start; asking it for anything fails by name.
    """

    def __getattr__(self, name: str):  # noqa: ANN204
        raise AssertionError(
            f"a test reached the anthropic library ({name}) — replace "
            "tersio.cleanup._import_anthropic in the test itself"
        )


@pytest.fixture(autouse=True)
def no_real_anthropic_import(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the library's import seam at nothing, for every test in the suite.

    A test that takes ``daemon.run()`` to ready starts a thread that imports the
    library (``tersio.cleanup.load_anthropic_ahead``).  The real import takes a
    second or more and outlives the test, and a run that ends while it is going
    on can abort with status 134 although every test passed (GitHub issue #605).
    """
    from tersio import cleanup  # noqa: PLC0415

    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: _NoAnthropic())


@pytest.fixture(autouse=True)
def the_silence_check_hears_speech(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the daemon's silence check answer *speech*, for every test in the suite.

    GitHub issue #694: a short hold of a dictating key is checked for speech with
    Whisper's own silence filter (``tersio.silence``), which loads a model.  Only
    ``tests/test_audio_so_far.py`` runs the real filter (on a second of zeros, by
    calling ``tersio.silence.audio_has_speech`` itself); no test that goes through
    the daemon reaches it, and a check that answers *speech* ends a hold as it always
    ended, so every test that was written before the check keeps the road it
    tests.  A test about the check replaces ``tersio.daemon.audio_has_speech``
    again with its own answer (``tests/test_silent_short_hold.py``).
    """
    from tersio import daemon  # noqa: PLC0415

    monkeypatch.setattr(daemon, "audio_has_speech", lambda audio: True)


class _NoSoundCard:
    """Stands where ``sounddevice`` would be for the start and stop sounds, and
    plays nothing.

    Silent rather than raising, for the reason :class:`_NoSecretService`
    answers: the daemon plays a sound on every recording it starts and stops,
    and a stub that raised would put a WARNING into every test that drives one.
    A test about the sounds themselves replaces the seam again with a sound
    card of its own (``tests/test_sounds.py``).
    """

    def play(self, data, samplerate) -> None:  # noqa: ANN001
        return None

    def OutputStream(self, **kwargs) -> "_NoStream":  # noqa: ANN003, N802 — sounddevice's name
        return _NoStream()


class _NoStream:
    """The faint stream that keeps the speaker awake, opened on nothing."""

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def close(self) -> None:
        return None


@pytest.fixture(autouse=True)
def no_real_sound_card(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the sounds' seam at a card that plays nothing, for every test.

    The third wall, beside the keyring's and the log's: since GitHub issue #31
    a dictation plays a tone when the microphone opens and another when it
    closes, through ``sounddevice``, and a test that drives the daemon would
    otherwise open an output stream on whatever machine runs the suite.
    """
    from tersio import sounds  # noqa: PLC0415

    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: _NoSoundCard())
