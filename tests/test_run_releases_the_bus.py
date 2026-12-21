"""Every exit from ``run()`` after the bus exists releases the bus.

GitHub issue #80.  Until GitHub issue #54 moved the bus connection above the
start-up prune there was no such thing as "the bus exists but the daemon has
not finished starting", so these exits could not leak anything.  Now there is a
stretch of :func:`tersio.daemon.run` — the notifier, its two cards, the prune,
both Whisper models, four constructors — where the connection is open and the
teardown that would close it has not been reached.

The impact is cosmetic on its own: the process is exiting and the socket dies
with it.  What the ticket buys is that *every* one of those exits has a stated
owner, cancellation included, rather than three of them happening to be covered
and the rest being covered by the operating system.

The whole desktop is faked, in the shape ``tests/test_shutdown_names_what_it_loses.py``
established: no microphone, no Whisper, no message bus, no portal, no window, no
GTK.  The bus here counts its disconnections rather than merely remembering
that one happened, because "released exactly once" is half of what is being
pinned — a release that fired twice would be a new bug wearing this ticket's
clothes.
"""

from __future__ import annotations

import asyncio
import logging
import threading

import numpy as np
import pytest

from cleanupsources import always, source_from
from lostrelease import FakeLostReleaseWatch
from desktops import NoProfileWindow, PARTS, fake_detect
from tersio import audiostore, daemon, emplog
from tersio.config import Config
from tersio.desktop.portal import PortalError, PortalTimeout
from tersio.present import Delivered, FinishedDictation
from tersio.transcribe import TranscriberError

#: How long the driver waits for the run to reach a state it needs.  A bound
#: rather than a measurement: nothing in this file waits for anything real, so
#: spending any of this means the test is failing.
STEP_TIMEOUT_S = 5.0

#: How long a worker thread parked by a test waits to be let go.  Only reached
#: if the driver failed before it could release it, and then the point is that
#: the run ends rather than that the thread does.
THREAD_TIMEOUT_S = 5.0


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


# ---------------------------------------------------------------------------
# The desktop, faked
# ---------------------------------------------------------------------------

class FakeBus:
    """A session bus that counts how many times it was let go.

    The count is the measurement.  ``disconnect`` on a real
    :class:`dbus_fast.aio.MessageBus` is forgiving of being called twice, so a
    double release would be invisible to a boolean — and a double release is
    exactly the shape a fix for this ticket could accidentally introduce.
    """

    def __init__(self) -> None:
        self.disconnects = 0

    @property
    def disconnected(self) -> bool:
        return self.disconnects > 0

    def disconnect(self) -> None:
        self.disconnects += 1

    async def request_name(self, name, flags=0):  # noqa: ANN001, ANN201
        """Answer the single-instance claim as the only Tersio (issue #11).

        Without this the run took the unknown-answer road through
        ``single_instance.claim`` and logged a warning nothing asserted on
        (wave review of c021483..HEAD, 2026-08-27) — the ordinary road is what
        these tests mean to drive.
        """
        from dbus_fast import RequestNameReply

        return RequestNameReply.PRIMARY_OWNER


class FakeTranscriber:
    """Whisper's name, without Whisper.  Nothing here transcribes anything."""

    first_pass_model = "fake/detecting"
    allowed_languages: list[str] = []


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

    def start(self) -> None:
        return None

    #: What the real recorder reports after a stop; the daemon reads it (#271).
    microphone_lost_after_s = None

    def stop(self):  # noqa: ANN201
        return np.zeros(16, dtype=np.float32)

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
    """The whole notifier surface: ``start``, ``say`` and ``stay``."""

    def __init__(self) -> None:
        self.said: list[str] = []

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.said.append(message)


class _FakeDelivery:
    """A Delivery that takes the keyboard without asking anybody."""

    async def start(self) -> None:
        return None


class SilentListener:
    """Hotkeys that are claimed without a portal and then never fire."""

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        self.resets: list[str] = []

    async def start(self) -> None:
        return None

    def reset(self, shortcut_id: str) -> None:
        self.resets.append(shortcut_id)


class _NoOverlay:
    """Stands in for :mod:`tersio.overlay` so no GTK import can fire."""

    @staticmethod
    def wrap(presenter, **_):  # noqa: ANN001, ANN205
        return presenter


class _NoBox:
    """Stands in for :mod:`tersio.box` so no GTK import can fire.

    Without it a ``run()`` on this machine builds a real GTK window: all four
    system packages are installed here, so the build succeeds
    (``docs/internals/box-and-judgments.md``).
    """

    def __init__(self, presenter: FakePresenter) -> None:
        self._presenter = presenter

    def build(self, **_):  # noqa: ANN003, ANN202
        return self._presenter


class _Desktop:
    """What ``run()`` built while every real collaborator was replaced."""

    def __init__(self) -> None:
        self.bus = FakeBus()
        self.recorders: list[FakeRecorder] = []


def _fake_the_whole_desktop(
    monkeypatch: pytest.MonkeyPatch, *, notifier: FakeNotifier | None = None
) -> _Desktop:
    """Replace everything ``run()`` would otherwise ask the machine for.

    One bus for the whole run, made ahead of it rather than by the seam, so a
    test can read its count after the run has ended.
    """
    built = _Desktop()
    heard = notifier if notifier is not None else FakeNotifier()
    seen = FakePresenter()

    def recording_recorder(**_):  # noqa: ANN003, ANN202
        made = FakeRecorder()
        built.recorders.append(made)
        return made

    async def fake_session_bus():  # noqa: ANN202
        return built.bus

    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", lambda **_: FakeTranscriber())
    monkeypatch.setattr(daemon, "Recorder", recording_recorder)
    monkeypatch.setattr(daemon, "session_bus", fake_session_bus)
    monkeypatch.setattr(daemon, "detect", fake_detect)
    monkeypatch.setattr(PARTS, "portal", lambda _bus: object())
    # The watch that ends a dictation whose key release the desktop lost
    # (GitHub issue #55). It listens on the bus, so it is replaced here for
    # the same reason the portal above is.
    monkeypatch.setattr(daemon, "LostReleaseWatch", FakeLostReleaseWatch)
    monkeypatch.setattr(PARTS, "delivery", lambda _bus, _portal: _FakeDelivery())
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: heard)
    monkeypatch.setattr(PARTS, "focus", lambda _bus: FakeFocusGuard())
    monkeypatch.setattr(daemon, "PastingPresenter", lambda **_: seen)
    monkeypatch.setattr(daemon, "overlay", _NoOverlay())
    monkeypatch.setattr(daemon, "box", _NoBox(seen))
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )
    monkeypatch.setattr(PARTS, "listener", SilentListener)
    return built


async def _wait_until(predicate, timeout: float, what: str) -> None:  # noqa: ANN001
    """Give the loop something small to do until *predicate* answers True."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"{what} never happened")
        await asyncio.sleep(0.001)


# ---------------------------------------------------------------------------
# Cancellation
# ---------------------------------------------------------------------------

def test_a_cancellation_before_the_models_load_still_releases_the_bus(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """``asyncio.CancelledError`` is a ``BaseException``, which is the whole bug.

    It passes straight through every ``except Exception`` on the way out, so
    before this ticket a Ctrl+C landing in the notifier's own start-up left the
    connection open and nothing said so.  The notifier is the first await after
    the bus exists, so it is the earliest place the gap can be reached at all.
    """
    arrived = asyncio.Event()
    parked = asyncio.Event()  # deliberately never set

    class _ParkingNotifier(FakeNotifier):
        async def start(self) -> None:
            arrived.set()
            await parked.wait()

    desktop = _fake_the_whole_desktop(monkeypatch, notifier=_ParkingNotifier())

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await asyncio.wait_for(arrived.wait(), STEP_TIMEOUT_S)
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        asyncio.run(drive())

    assert desktop.bus.disconnects == 1, desktop.bus.disconnects


def test_a_cancellation_during_the_startup_prune_still_releases_the_bus(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The concrete case the ticket names: Ctrl+C during a large sweep.

    The prune runs in a worker thread, so the await this cancellation lands on
    is ``asyncio.to_thread``'s.  The thread itself is let go afterwards — a test
    that left one parked would leak it into the rest of the run.
    """
    entered = threading.Event()
    let_go = threading.Event()

    def parking_prune(directory, *, notify=None):  # noqa: ANN001, ANN202, ARG001
        entered.set()
        let_go.wait(THREAD_TIMEOUT_S)

    desktop = _fake_the_whole_desktop(monkeypatch)
    monkeypatch.setattr(audiostore, "prune", parking_prune)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(entered.is_set, STEP_TIMEOUT_S, "the prune started")
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    try:
        with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
            asyncio.run(drive())
    finally:
        let_go.set()

    assert desktop.bus.disconnects == 1, desktop.bus.disconnects


# ---------------------------------------------------------------------------
# Exceptions below the constructors
# ---------------------------------------------------------------------------

def test_a_model_that_will_not_load_releases_the_bus(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The one exit of this class that was already covered, kept covered.

    GitHub issue #54 added a disconnect to this branch by hand.  The shape this
    ticket chose replaces that hand-written release with the one every exit
    uses, so this test is what says the replacement did not lose it.
    """
    desktop = _fake_the_whole_desktop(monkeypatch)

    def refuses(**_):  # noqa: ANN003, ANN202
        raise TranscriberError("no such model")

    monkeypatch.setattr(daemon, "RoutedTranscriber", refuses)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        code = asyncio.run(daemon.run())

    assert code == daemon.EXIT_FAILURE
    assert desktop.bus.disconnects == 1, desktop.bus.disconnects


def test_an_unexpected_failure_below_the_constructors_releases_the_bus(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The four constructors sit outside every ``try`` that was there before.

    ``Portal``, ``Delivery`` and ``FocusGuard`` are built between the models and
    the block whose ``except`` clauses catch a portal refusing.  Anything they
    raise that is not a portal error left by the front door with the bus open.
    The exception is still allowed out — a start-up that cannot build its own
    collaborators is not something to swallow — but the connection goes first.
    """
    desktop = _fake_the_whole_desktop(monkeypatch)

    def refuses(_bus):  # noqa: ANN001, ANN202
        raise RuntimeError("the focus guard could not be built")

    monkeypatch.setattr(PARTS, "focus", refuses)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        with pytest.raises(RuntimeError):
            asyncio.run(daemon.run())

    assert desktop.bus.disconnects == 1, desktop.bus.disconnects


# ---------------------------------------------------------------------------
# The paths that were already right stay right
# ---------------------------------------------------------------------------

def test_an_ordinary_run_releases_the_bus_exactly_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """No behaviour change on the happy path — including no second disconnect.

    The teardown releases the bus itself, and this ticket adds a release around
    the whole of the run.  If those two were not the same one-shot release, an
    ordinary quit would disconnect twice.
    """
    desktop = _fake_the_whole_desktop(monkeypatch)

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        await _wait_until(
            lambda: any("ready." in r.getMessage() for r in caplog.records),
            STEP_TIMEOUT_S,
            "the daemon became ready",
        )
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        asyncio.run(drive())

    assert desktop.bus.disconnects == 1, desktop.bus.disconnects
    assert [r.closed for r in desktop.recorders] == [True]


@pytest.mark.parametrize(
    ("refusal", "code"),
    [
        (PortalTimeout("the portal never answered"), daemon.EXIT_PORTAL_TIMEOUT),
        (PortalError("the portal refused"), daemon.EXIT_FAILURE),
    ],
)
def test_a_portal_that_refuses_still_releases_the_bus_exactly_once(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    refusal: Exception,
    code: int,
) -> None:
    """The two portal exits already released the bus through the teardown.

    They are here so the shape this ticket chose is pinned as covering them too
    — and, as above, as covering them once.
    """
    desktop = _fake_the_whole_desktop(monkeypatch)

    class _RefusingDelivery(_FakeDelivery):
        async def start(self) -> None:
            raise refusal

    monkeypatch.setattr(PARTS, "delivery", lambda _bus, _portal: _RefusingDelivery())

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        assert asyncio.run(daemon.run()) == code

    assert desktop.bus.disconnects == 1, desktop.bus.disconnects
    assert [r.closed for r in desktop.recorders] == [True]
