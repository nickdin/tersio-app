"""Building the sign must not stop the loop that answers the hotkeys.

One ticket's behaviour, in one file: GitHub issue #62.

:func:`tersio.daemon.run` connects the message bus and builds the portal
*before* it builds the overlay.  From that line onwards the asyncio loop is the
one thing serving D-Bus, so anything that waits on it is a desktop that cannot
answer.  Building the sign waits: :mod:`tersio.desktop.layershell` starts a GTK thread
and then blocks on a :class:`threading.Event` for up to five seconds while the
window comes up.  On a slow or hanging Wayland connection that is five seconds
of a deaf Tersio, and the same loop later carries every keypress.

Nobody has felt it — the failure case measured 0.13 s on this machine on
2026-08-24 — so this is a ceiling being closed while it is cheap rather than a
stall being repaired.

The test below is the discriminator, and it is worth saying how it tells the
two arrangements apart.  The fake build parks on an event that only the test
can release, and the test releases it from a coroutine.  Off the loop, that
coroutine gets to run while the build is still parked and the release arrives.
On the loop, the coroutine cannot run *until the build has finished*, so the
build sits out its own timeout and the release comes too late to matter — which
is exactly what the assertion reads.

Nothing here draws anything.  Every collaborator the desktop would supply is a
fake, in the shape ``tests/test_no_cleanup_key.py`` established: the run is
taken as far as the hotkeys and stopped there on a portal that refuses.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from cleanupsources import always, source_from
from lostrelease import FakeLostReleaseWatch
from desktops import NoProfileWindow, PARTS, fake_detect
from tersio import audiostore, daemon, emplog
from tersio.config import Config
from tersio.desktop.portal import PortalError
from tersio.present import Delivered, FinishedDictation
from tersio.transcribe import Transcription

#: How long the fake build waits to be released before it gives up.  It is only
#: ever spent when this test is failing: with the build off the loop the
#: release arrives at once.  Short enough that a red run is still a fast run,
#: and far longer than the loop needs to schedule one coroutine.
RELEASE_TIMEOUT_S = 2.0

#: How long the whole start-up gets before the test gives up on it.  A bound
#: rather than a measurement: nothing in this file waits for anything real.
STARTUP_TIMEOUT_S = 10.0

#: What the fake below calls the model that hears every dictation first.
FIRST_PASS_MODEL = "fake/detecting"


@pytest.fixture(autouse=True)
def _never_the_real_log(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    """Keep this file off ``~/.local/state/tersio/``.

    :func:`tersio.daemon.run` prunes the kept audio at startup and takes no
    ``directory=``, so a test that starts the daemon would *delete* Nicklas's
    own recordings.  :func:`tersio.audiostore.audio_dir` asks
    :func:`tersio.emplog.log_path` where the log is on every call, so
    redirecting the log redirects the audio with it (``CLAUDE.md`` § Tests).
    """
    monkeypatch.setattr(emplog, "log_path", lambda: tmp_path / "empirics.jsonl")
    assert audiostore.audio_dir() == tmp_path / "audio"


class FakeTranscriber:
    """Whisper's answer, without Whisper."""

    first_pass_model = FIRST_PASS_MODEL
    allowed_languages: list[str] = []

    def transcribe(self, audio) -> Transcription:  # noqa: ANN001
        return Transcription(
            text="öh det här är en mening",
            language="sv",
            confidence=None,
            detected=False,
            model=FIRST_PASS_MODEL,
        )


class FakePresenter:
    """The whole presenter surface, and nothing drawn.

    Whole because a fake missing a state is a test that passes while checking
    nothing — both callers catch what the presenter throws (``CLAUDE.md``
    § Tests, GitHub issue #61).
    """

    async def listening(self) -> None:
        return None

    async def transcribing(self) -> None:
        return None

    async def cleaning(self) -> None:
        return None

    async def translating(self) -> None:
        return None

    async def present(self, dictation: FinishedDictation) -> Delivered:
        return Delivered(pasted=True)

    async def ended(self) -> None:
        return None

    async def recorded(self, stamp: str | None) -> None:
        return None


class FakeRecorder:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeFocusGuard:
    async def start(self) -> bool:
        return False

    async def close(self) -> None:
        return None

    async def current(self):  # noqa: ANN202
        return None

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


class FakeNotifier:
    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        return None

    async def stay(self, message: str) -> None:
        return None


class _FakeStartable:
    """A Delivery that takes the keyboard without asking anybody."""

    async def start(self) -> None:
        return None


class FakeBus:
    def disconnect(self) -> None:
        return None


class FailingListener:
    """The hotkeys refuse, which is how ``run()`` ends on its own.

    It is the first step *after* the overlay is built, so the run reaches the
    line under test and then returns instead of waiting for ever on the event
    that keeps the real Tersio alive.
    """

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        pass

    async def start(self) -> None:
        raise PortalError("no shortcuts here")


def _fake_the_whole_desktop(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace everything ``run()`` would otherwise ask the machine for.

    No microphone, no Whisper, no message bus, no portal, no window.  Only the
    overlay build is left for the test to supply, because it is the thing under
    test.
    """

    async def fake_session_bus():  # noqa: ANN202
        return FakeBus()

    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", lambda **_: FakeTranscriber())
    monkeypatch.setattr(daemon, "Recorder", lambda **_: FakeRecorder())
    monkeypatch.setattr(daemon, "session_bus", fake_session_bus)
    monkeypatch.setattr(daemon, "detect", fake_detect)
    monkeypatch.setattr(PARTS, "portal", lambda _bus: object())
    # The watch that ends a dictation whose key release the desktop lost
    # (GitHub issue #55). It listens on the bus, so it is replaced here for
    # the same reason the portal above is.
    monkeypatch.setattr(daemon, "LostReleaseWatch", FakeLostReleaseWatch)
    monkeypatch.setattr(PARTS, "delivery", lambda _bus, _portal: _FakeStartable())
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: FakeNotifier())
    monkeypatch.setattr(PARTS, "focus", lambda _bus: FakeFocusGuard())
    monkeypatch.setattr(daemon, "PastingPresenter", lambda **_: FakePresenter())
    # The presenter `run()` builds by default since GitHub issue #41, and
    # building it opens a real GTK window on this machine. Replaced for the
    # same reason every other collaborator above is: no test in this repository
    # reaches the desktop.
    monkeypatch.setattr(daemon.box, "build", lambda **_: FakePresenter())
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )
    monkeypatch.setattr(PARTS, "listener", FailingListener)


async def _wait_until(predicate, timeout: float) -> None:  # noqa: ANN001
    """Give the loop something small to do until *predicate* answers True.

    The point of the whole test is that this runs at all while the build is
    parked, so it has to be an ordinary coroutine doing ordinary awaits.
    """
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("the fake overlay build never started")
        await asyncio.sleep(0.001)


def test_the_loop_keeps_running_while_the_overlay_is_being_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The acceptance criterion, stated as the only thing that separates them.

    ``building`` is set by the fake build and cleared when it returns, so the
    two assertions below say: a coroutine ran, and it ran while the build had
    not finished.  With the build on the loop no coroutine can run until the
    build has returned, so ``building`` is False by the time anything looks.
    """
    _fake_the_whole_desktop(monkeypatch)

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    released_in_time: list[bool] = []

    def slow_wrap(inner, **_):  # noqa: ANN001, ANN202
        started.set()
        released_in_time.append(release.wait(timeout=RELEASE_TIMEOUT_S))
        finished.set()
        return inner

    monkeypatch.setattr(daemon.overlay, "wrap", slow_wrap)

    async def drive() -> tuple[int, bool]:
        run = asyncio.create_task(daemon.run())
        await _wait_until(started.is_set, timeout=RELEASE_TIMEOUT_S)
        # Read it before letting the build go: this is the whole measurement.
        still_building = not finished.is_set()
        release.set()
        exit_code = await asyncio.wait_for(run, timeout=STARTUP_TIMEOUT_S)
        return exit_code, still_building

    exit_code, still_building = asyncio.run(drive())

    assert still_building, (
        "the loop only got to run after the overlay build had finished, so the "
        "build is back on the event loop that serves D-Bus"
    )
    assert released_in_time == [True], (
        "the build waited out its own timeout instead of being released, which "
        "means nothing else could run while it waited"
    )
    assert exit_code == daemon.EXIT_FAILURE


def test_a_build_that_fails_still_starts_tersio_without_a_sign(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Moving the call must not move the failure with it.

    :func:`tersio.overlay.wrap` catches everything and hands back the presenter
    it was given, and start-up carries on — that is unchanged by this ticket
    and the ticket says so.  Handing the presenter across a thread boundary is
    the one thing that could have broken it, so it is pinned here: the run gets
    past the overlay line to the hotkeys, which is where this file always stops
    it.

    **What that presenter is changed on 2026-08-27** (GitHub issue #41): it was
    the paster, and it is the box now, because pasting became a setting that is
    off by default.  What this test checks did not change with it — the
    assertion was always about the object surviving the thread hop, and the
    fake standing in for it is now supplied by ``daemon.box.build`` rather than
    by ``daemon.PastingPresenter``.  Which of the two the daemon picks is
    ``tests/test_what_the_user_sees.py``'s.
    """
    _fake_the_whole_desktop(monkeypatch)
    inner: list[object] = []

    def wrap_that_cannot_draw(presenter, **_):  # noqa: ANN001, ANN202
        inner.append(presenter)
        return presenter  # what the real `wrap` does when there is no GTK

    monkeypatch.setattr(daemon.overlay, "wrap", wrap_that_cannot_draw)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE
    assert len(inner) == 1, "the overlay is built once, at startup"
    assert isinstance(inner[0], FakePresenter)


def test_what_wrap_hands_back_is_what_the_dictation_gets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one hazard the thread move created, pinned.

    What used to be an inline expression now crosses a thread boundary through
    a local variable, so dropping ``asyncio.to_thread``'s return value would
    hand the *unwrapped* paster to :class:`~tersio.daemon.Dictation` — Tersio
    would run with no sign for the rest of its life, and (before this test)
    the whole suite stayed green.  The sentinel is distinct from what was
    passed in, so only the returned value can satisfy the assertion.
    """
    _fake_the_whole_desktop(monkeypatch)
    sentinel = FakePresenter()
    handed: list[object] = []

    def wrap_returning_a_different_presenter(presenter, **_):  # noqa: ANN001, ANN202
        return sentinel

    monkeypatch.setattr(daemon.overlay, "wrap", wrap_returning_a_different_presenter)

    real_dictation = daemon.Dictation

    def dictation_recording_its_presenter(**kwargs):  # noqa: ANN003, ANN202
        handed.append(kwargs["presenter"])
        return real_dictation(**kwargs)

    monkeypatch.setattr(daemon, "Dictation", dictation_recording_its_presenter)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE
    assert handed == [sentinel], (
        "the dictation was given something other than what `overlay.wrap` "
        "returned — the wrapped presenter was built and then dropped"
    )
