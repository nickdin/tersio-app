"""A second Tersio refuses to start rather than competing with the first.

GitHub issue #11.  The measurement behind it is in that thread: on 2026-08-23
two instances ran side by side for nearly two hours, both held the same three
shortcut ids, both received every press, and every dictation was therefore
recorded twice, transcribed twice and pasted twice into the field — one pair
twelve milliseconds apart.  The dictation record gained two lines per sentence
with no way to tell which process wrote which.  Neither instance's own log
showed anything wrong.

What this file pins is a refusal with four properties, because a refusal
missing any one of them is worse than none at all:

* it happens **before** anything is taken — no microphone, no model, no portal
  call, no sweep of the kept audio, no line in the dictation record;
* it is **visible without a terminal**, since the collision this exists for is
  a hand-started copy beside the one the desktop started at login;
* it leaves the **running instance untouched** — in particular it never calls
  ``BindShortcuts``, which replaces this component's whole shortcut set and
  would delete the first instance's keys (``CLAUDE.md`` § Traps);
* it changes **nothing** about a start with no other instance present.

The whole desktop is faked, in the shape ``tests/test_run_releases_the_bus.py``
established: no microphone, no Whisper, no message bus, no portal, no window,
no GTK.
"""

from __future__ import annotations

from typing import NoReturn

import asyncio
import logging

import numpy as np
import pytest
from dbus_fast import NameFlag, RequestNameReply

from cleanupsources import always, source_from
from lostrelease import FakeLostReleaseWatch
from desktops import NoProfileWindow, PARTS, fake_detect
from tersio import audiostore, daemon, emplog, single_instance
from tersio.desktop.kde import focus
from tersio.config import Config
from tersio.desktop import NoDesktop
from tersio.present import Delivered, FinishedDictation

#: How long the driver waits for the run to reach a state it needs.  A bound
#: rather than a measurement: nothing in this file waits for anything real, so
#: spending any of this means the test is failing.
STEP_TIMEOUT_S = 5.0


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
# The claim itself
# ---------------------------------------------------------------------------

class _NameBus:
    """A bus that answers ``request_name`` with whatever it was given.

    ``request_name`` on a real connection does **not** raise when the name is
    taken — it answers, and the answer is the whole measurement here.  The
    focus guard once ignored that reply and served as second in the queue
    while another process owned the name (the v1 plan's Phase 5 review).
    """

    def __init__(self, reply: RequestNameReply = RequestNameReply.PRIMARY_OWNER) -> None:
        self._reply = reply
        self.asked: list[tuple[str, object]] = []

    async def request_name(self, name: str, flags: object = None) -> RequestNameReply:
        self.asked.append((name, flags))
        return self._reply


def test_the_name_claimed_is_the_focus_guards_own() -> None:
    """One name, not a second one — and that is a decision, not a shortcut.

    A Tersio built before this ticket claims ``org.tersio.FocusGuard`` and
    nothing else, so a fresh name would see an already-running older instance
    as absent and start beside it.  The name that detects every version is the
    one every version already takes.
    """
    assert single_instance.SERVICE_NAME == focus.SERVICE_NAME


def test_claiming_a_free_name_says_this_is_the_only_tersio() -> None:
    bus = _NameBus(RequestNameReply.PRIMARY_OWNER)

    assert asyncio.run(single_instance.claim(bus)) is True


def test_the_claim_does_not_queue_for_the_name() -> None:
    """``DO_NOT_QUEUE``, so a taken name is answered rather than waited for.

    Without the flag the reply is ``IN_QUEUE``: this process would be told it
    may inherit the name later, and a start-up cannot wait for later.
    """
    bus = _NameBus()

    asyncio.run(single_instance.claim(bus))

    assert bus.asked == [(focus.SERVICE_NAME, NameFlag.DO_NOT_QUEUE)]


def test_owning_the_name_already_is_not_another_tersio() -> None:
    """``ALREADY_OWNER`` is this process answering itself, not a second one."""
    bus = _NameBus(RequestNameReply.ALREADY_OWNER)

    assert asyncio.run(single_instance.claim(bus)) is True


@pytest.mark.parametrize(
    "reply", [RequestNameReply.EXISTS, RequestNameReply.IN_QUEUE]
)
def test_a_taken_name_means_another_tersio_is_running(
    reply: RequestNameReply,
) -> None:
    """Both non-owning replies mean the same thing: somebody else has it."""
    bus = _NameBus(reply)

    assert asyncio.run(single_instance.claim(bus)) is False


def test_a_bus_that_refuses_the_question_starts_anyway(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unknown is not taken — never guard on a missing fact (``CLAUDE.md``).

    A refusal built on a failed reading would be a Tersio that will not start
    because the bus hiccupped, and the user has no way to tell that apart from
    a Tersio that is broken.  The wrong direction costs a whole program; this
    direction costs what the day before this ticket already cost.
    """

    class _Refuses:
        async def request_name(self, name: str, flags: object = None) -> RequestNameReply:
            raise OSError("the bus went away")

    with caplog.at_level(logging.DEBUG, logger="tersio.single_instance"):
        assert asyncio.run(single_instance.claim(_Refuses())) is True

    assert any(
        "could not tell" in r.getMessage() for r in caplog.records
    ), [r.getMessage() for r in caplog.records]


def test_a_bus_that_never_answers_does_not_hold_the_start_up(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A wedged bus is unknown too, and it is unknown within a bound.

    ``tersio/desktop/kde/focus.py`` bounds its own ``request_name`` for the same
    reason: an unanswered call has no timeout of its own, and a start-up that
    waits forever is the failure this ticket exists to prevent, in another
    form.
    """

    class _Silent:
        async def request_name(self, name: str, flags: object = None) -> RequestNameReply:
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

    monkeypatch.setattr(single_instance, "_CALL_TIMEOUT_S", 0.05)

    with caplog.at_level(logging.DEBUG, logger="tersio.single_instance"):
        assert asyncio.run(single_instance.claim(_Silent())) is True


def test_the_refusal_names_what_is_running_and_what_to_do() -> None:
    """The words are one string in one place: the card and the log share them."""
    assert "already running" in single_instance.ALREADY_RUNNING
    assert "microphone" in single_instance.ALREADY_RUNNING


# ---------------------------------------------------------------------------
# The desktop, faked
# ---------------------------------------------------------------------------

class FakeBus:
    """A session bus that answers ``request_name`` and records everything else.

    ``calls`` is how the "the first instance is untouched" criterion is
    asserted: every portal message — ``BindShortcuts`` above all — travels as a
    ``bus.call``, so a refusal that sent none sent no ``BindShortcuts`` either.
    """

    def __init__(self, reply: RequestNameReply = RequestNameReply.PRIMARY_OWNER) -> None:
        self.disconnects = 0
        self.calls: list[object] = []
        self.asked: list[tuple[str, object]] = []
        self._reply = reply

    async def request_name(self, name: str, flags: object = None) -> RequestNameReply:
        self.asked.append((name, flags))
        return self._reply

    async def call(self, message: object) -> None:
        self.calls.append(message)
        return None

    def disconnect(self) -> None:
        self.disconnects += 1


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
        self.stayed: list[str] = []

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.said.append(message)
        self.stayed.append(message)


class _FakeDelivery:
    """A Delivery that takes the keyboard without asking anybody."""

    async def start(self) -> None:
        return None


class SilentListener:
    """Hotkeys that are claimed without a portal and then never fire."""

    built: list[SilentListener] = []

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        SilentListener.built.append(self)
        self.started = False

    async def start(self) -> None:
        self.started = True

    def reset(self, shortcut_id: str) -> None:
        return None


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

    def __init__(self, bus: FakeBus, notifier: FakeNotifier) -> None:
        self.bus = bus
        self.notifier = notifier
        self.recorders: list[FakeRecorder] = []
        self.models_loaded = 0
        self.prunes = 0


def _fake_the_whole_desktop(
    monkeypatch: pytest.MonkeyPatch, *, reply: RequestNameReply
) -> _Desktop:
    """Replace everything ``run()`` would otherwise ask the machine for.

    *reply* is what the bus answers when the name is claimed, which is the one
    thing these tests vary: it is how "another Tersio is running" is said.
    """
    built = _Desktop(FakeBus(reply), FakeNotifier())
    seen = FakePresenter()
    SilentListener.built.clear()

    def recording_recorder(**_):  # noqa: ANN003, ANN202
        made = FakeRecorder()
        built.recorders.append(made)
        return made

    def counting_model(**_):  # noqa: ANN003, ANN202
        built.models_loaded += 1
        return FakeTranscriber()

    def counting_prune(directory, *, notify=None):  # noqa: ANN001, ANN202, ARG001
        built.prunes += 1
        return []

    async def fake_session_bus():  # noqa: ANN202
        return built.bus

    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", counting_model)
    monkeypatch.setattr(daemon, "Recorder", recording_recorder)
    monkeypatch.setattr(daemon, "session_bus", fake_session_bus)
    monkeypatch.setattr(daemon, "detect", fake_detect)
    monkeypatch.setattr(PARTS, "portal", lambda _bus: object())
    # The watch that ends a dictation whose key release the desktop lost
    # (GitHub issue #55). It listens on the bus, so it is replaced here for
    # the same reason the portal above is.
    monkeypatch.setattr(daemon, "LostReleaseWatch", FakeLostReleaseWatch)
    monkeypatch.setattr(PARTS, "delivery", lambda _bus, _portal: _FakeDelivery())
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: built.notifier)
    monkeypatch.setattr(PARTS, "focus", lambda _bus: FakeFocusGuard())
    monkeypatch.setattr(daemon, "PastingPresenter", lambda **_: seen)
    monkeypatch.setattr(daemon, "overlay", _NoOverlay())
    monkeypatch.setattr(daemon, "box", _NoBox(seen))
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )
    monkeypatch.setattr(PARTS, "listener", SilentListener)
    monkeypatch.setattr(audiostore, "prune", counting_prune)
    return built


async def _wait_until(predicate, timeout: float, what: str) -> None:  # noqa: ANN001
    """Give the loop something small to do until *predicate* answers True."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"{what} never happened")
        await asyncio.sleep(0.001)


# ---------------------------------------------------------------------------
# The second instance
# ---------------------------------------------------------------------------

def test_a_second_start_exits_instead_of_dictating(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The whole of the ticket in one exit code: it stops, it does not compete."""
    desktop = _fake_the_whole_desktop(monkeypatch, reply=RequestNameReply.EXISTS)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        code = asyncio.run(daemon.run())

    assert code == daemon.EXIT_ALREADY_RUNNING


def test_a_second_start_takes_nothing_the_first_one_is_using(
    monkeypatch: pytest.MonkeyPatch, tmp_path, caplog: pytest.LogCaptureFixture  # noqa: ANN001
) -> None:
    """No microphone, no models, no hotkeys, no sweep, no line in the record.

    Each of these is a thing the running instance owns or a thing the user
    would have to undo.  The sweep is in the list because it *deletes* — a
    refusing instance that pruned the kept audio would take something from the
    running one on its way out.
    """
    desktop = _fake_the_whole_desktop(monkeypatch, reply=RequestNameReply.EXISTS)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        assert asyncio.run(daemon.run()) == daemon.EXIT_ALREADY_RUNNING

    assert desktop.recorders == []
    assert desktop.models_loaded == 0
    assert SilentListener.built == []
    assert desktop.prunes == 0
    assert not (tmp_path / "empirics.jsonl").exists()


def test_a_second_start_never_speaks_to_the_desktop_at_all(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The first instance's shortcuts survive, and this is how that is asserted.

    ``BindShortcuts`` replaces this component's whole shortcut set, so one call
    from a refusing instance would delete all three of the running instance's
    keys (``CLAUDE.md`` § Traps).  Every portal message travels as a
    ``bus.call``, so the assertion is that none was sent — which covers
    ``BindShortcuts`` and everything else the desktop holds.
    """
    desktop = _fake_the_whole_desktop(monkeypatch, reply=RequestNameReply.EXISTS)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        assert asyncio.run(daemon.run()) == daemon.EXIT_ALREADY_RUNNING

    assert desktop.bus.calls == []


def test_the_refusal_is_said_on_screen_as_well_as_in_the_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The usual collision is a hand-started copy beside the autostarted one.

    A terminal line alone would be seen by the hand-started half and by nobody
    else, and a start from the desktop's own menu has no terminal at all.  The
    card is raised with no expiry: the condition outlives the six seconds an
    ordinary card lasts, and the process saying it is gone a moment later.
    """
    desktop = _fake_the_whole_desktop(monkeypatch, reply=RequestNameReply.EXISTS)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        assert asyncio.run(daemon.run()) == daemon.EXIT_ALREADY_RUNNING

    assert desktop.notifier.stayed == [single_instance.ALREADY_RUNNING]
    assert any(
        single_instance.ALREADY_RUNNING in r.getMessage() for r in caplog.records
    ), [r.getMessage() for r in caplog.records]


def test_a_second_start_releases_the_bus_exactly_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The refusal is inside the stretch GitHub issue #80 wrapped.

    ``run`` releases the bus whatever happens and the release is one-shot, so a
    refusal that let the connection go itself must not make that two
    disconnects.
    """
    desktop = _fake_the_whole_desktop(monkeypatch, reply=RequestNameReply.EXISTS)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        assert asyncio.run(daemon.run()) == daemon.EXIT_ALREADY_RUNNING

    assert desktop.bus.disconnects == 1, desktop.bus.disconnects


def test_a_notifier_that_cannot_speak_does_not_stop_the_refusal(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A card that will not go up must not turn an exit into a crash.

    ``Notifier`` promises never to raise, so this is that promise being broken
    rather than a desktop refusing.  The refusal still exits, and the log still
    carries the words.
    """
    desktop = _fake_the_whole_desktop(monkeypatch, reply=RequestNameReply.EXISTS)

    class _MuteNotifier(FakeNotifier):
        async def stay(self, message: str) -> None:
            raise RuntimeError("no notification service")

    monkeypatch.setattr(daemon, "Notifier", lambda _bus: _MuteNotifier())

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        assert asyncio.run(daemon.run()) == daemon.EXIT_ALREADY_RUNNING

    assert desktop.bus.disconnects == 1, desktop.bus.disconnects


# ---------------------------------------------------------------------------
# The first instance, and every ordinary start
# ---------------------------------------------------------------------------

def test_a_start_with_no_other_instance_is_unaffected(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The ordinary start: it claims the name and carries straight on.

    Everything below the claim still happens — both models, the microphone, the
    hotkeys — and the run ends the way it ended before this ticket.
    """
    desktop = _fake_the_whole_desktop(
        monkeypatch, reply=RequestNameReply.PRIMARY_OWNER
    )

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

    assert desktop.models_loaded == 1
    assert [r.closed for r in desktop.recorders] == [True]
    assert [listener.started for listener in SilentListener.built] == [True]
    assert desktop.bus.disconnects == 1, desktop.bus.disconnects


def test_a_bus_that_cannot_answer_the_question_still_starts(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Unknown is not taken, driven all the way through ``run``.

    The unit test above pins the answer; this one pins that the answer is what
    the start-up acts on — a bus that refuses the question leaves Tersio
    starting exactly as it did the day before this ticket.
    """
    desktop = _fake_the_whole_desktop(
        monkeypatch, reply=RequestNameReply.PRIMARY_OWNER
    )

    async def refuses(name: str, flags: object = None) -> RequestNameReply:
        raise OSError("the bus went away")

    monkeypatch.setattr(desktop.bus, "request_name", refuses)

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

    assert desktop.models_loaded == 1
    assert desktop.bus.disconnects == 1, desktop.bus.disconnects


# ---------------------------------------------------------------------------
# No desktop Tersio knows (GitHub issue #98)
# ---------------------------------------------------------------------------

def _no_desktop(monkeypatch: pytest.MonkeyPatch) -> _Desktop:
    """The whole desktop faked, and then a machine that offers none of it."""
    desktop = _fake_the_whole_desktop(monkeypatch, reply=RequestNameReply.PRIMARY_OWNER)

    async def finds_nothing(_bus: object) -> NoReturn:
        raise NoDesktop("Tersio found no desktop it can work with. It looked for: X.")

    monkeypatch.setattr(daemon, "detect", finds_nothing)
    return desktop


def test_a_machine_with_no_known_desktop_stops_and_says_so_on_screen(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A loud failure, never a Tersio that starts and cannot hear a key.

    Said the way the second-instance refusal is said, for its reason: a Tersio
    started at login has no terminal, so the log alone reaches nobody.
    """
    desktop = _no_desktop(monkeypatch)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE

    assert len(desktop.notifier.stayed) == 1
    assert "looked for" in desktop.notifier.stayed[0]
    assert any("looked for" in r.getMessage() for r in caplog.records)
    assert SilentListener.built == []


def test_a_machine_with_no_known_desktop_releases_the_bus_exactly_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    desktop = _no_desktop(monkeypatch)

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        asyncio.run(daemon.run())

    assert desktop.bus.disconnects == 1, desktop.bus.disconnects


def test_a_card_that_cannot_be_raised_still_stops_a_start_with_no_desktop(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    desktop = _no_desktop(monkeypatch)

    class _MuteNotifier(FakeNotifier):
        async def stay(self, message: str) -> None:
            raise RuntimeError("no notification service")

    monkeypatch.setattr(daemon, "Notifier", lambda _bus: _MuteNotifier())

    with caplog.at_level(logging.DEBUG, logger="tersio.daemon"):
        assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE

    assert desktop.bus.disconnects == 1, desktop.bus.disconnects
