"""Finishing a dictation whose key release the desktop lost, unasked.

GitHub issue #55.  Until this, exactly one thing woke such a dictation: the
user pressing that key again.  Nobody who does not already know that is what is
needed will do it, and until they do the words are not delivered, no line is
written to ``empirics.jsonl`` and no recording is kept.

Two things wake it now, and both are driven here against a fake bus:

* the screen locking, which is a signal on the session bus Tersio is already
  connected to;
* a timer, for the causes that announce themselves somewhere Tersio is not
  listening — a suspend, a session switch, the portal restarting.

Nothing here touches a real bus, a real portal or a real desktop.  The watch is
handed a fake portal whose ``add_match`` records the rule and whose ``bus``
records the handler, and the signal is then delivered to that handler by hand.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import numpy as np
import pytest
from dbus_fast import Message, MessageType

from cleanupsources import FakeCleanupSource
from tersio import audiostore, daemon, emplog, pipeline, bus as busmod
from tersio.audio import MAX_RECORDING_S
from tersio.config import Config
from tersio.shortcuts import default_shortcuts
from tersio.desktop.kde import SCREEN_LOCK_INTERFACES
from tersio.lostrelease import (
    LOST_RELEASE_TIMEOUT_S,
    SCREEN_LOCK_MEMBER,
    LostReleaseWatch,
    overdue,
)
from tersio.present import Delivered, FinishedDictation

CLEANED_KEY = default_shortcuts()[0].id


# ---------------------------------------------------------------------------
# The fakes
# ---------------------------------------------------------------------------

class FakeRecorder:
    def __init__(self, samples: int = 16000) -> None:
        self._samples = samples
        self.starts = 0
        self.stops = 0

    def start(self) -> None:
        self.starts += 1

    #: What the real recorder reports after a stop; the daemon reads it (#271).
    microphone_lost_after_s = None

    def stop(self):  # noqa: ANN201
        self.stops += 1
        return np.zeros(self._samples, dtype=np.float32)

    def close(self) -> None:
        return None


class FakeNotifier:
    """Answers the whole of :class:`~tersio.notify.Notifier`.

    A fake missing a method does not fail a test — the caller catches the
    ``AttributeError`` and the message silently never happens (GitHub issue
    #76).  ``tests/test_notify.py`` is what makes the next omission red.
    """

    def __init__(self) -> None:
        self.said: list[str] = []
        self.stayed: list[str] = []

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.stayed.append(message)


class FakePresenter:
    """Answers the whole of :class:`~tersio.present.Presenter` and draws nothing."""

    def __init__(self) -> None:
        self.states: list[str] = []
        self.presented: list[str] = []
        self.stamps: list[str | None] = []

    async def listening(self) -> None:
        self.states.append("listening")

    async def transcribing(self) -> None:
        self.states.append("transcribing")

    async def cleaning(self) -> None:
        return None

    async def translating(self) -> None:
        return None

    async def present(self, dictation: FinishedDictation) -> Delivered:
        self.presented.append(dictation.text)
        return Delivered(pasted=True)

    async def ended(self) -> None:
        self.states.append("ended")

    async def recorded(self, stamp: str | None) -> None:
        self.stamps.append(stamp)


class FakeListener:
    def __init__(self) -> None:
        self.resets: list[str] = []

    def reset(self, shortcut_id: str) -> None:
        self.resets.append(shortcut_id)


class FakeBus:
    """Collects the message handlers installed on it, and nothing else."""

    def __init__(self) -> None:
        self.handlers: list = []

    def add_message_handler(self, handler) -> None:  # noqa: ANN001
        self.handlers.append(handler)


class FakePortal:
    """A portal that only remembers what it was asked to listen for.

    It carries a bus, because that is the whole point of handing the watch the
    portal rather than a connection of its own: there is one bus in a running
    Tersio and this is how a test proves the watch used it.
    """

    def __init__(self) -> None:
        self.bus = FakeBus()
        self.rules: list[str] = []

    async def add_match(self, rule: str) -> None:
        self.rules.append(rule)

    async def remove_match(self, rule: str) -> None:
        self.rules.remove(rule)


@pytest.fixture(autouse=True)
def _never_the_real_log(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    """Keep this file off ``~/.local/state/tersio/`` (``CLAUDE.md`` § Tests).

    ``Dictation`` builds a default :class:`~tersio.verdict.Marker` when none is
    passed, and a default Marker writes to the real log — the file holding the
    text of things Nicklas said out loud.  ``audiostore.audio_dir`` asks this
    same function on every call, so redirecting the log redirects the kept
    audio with it.
    """
    monkeypatch.setattr(emplog, "log_path", lambda: tmp_path / "empirics.jsonl")
    assert audiostore.audio_dir() == tmp_path / "audio"


def _dictation(**overrides):  # noqa: ANN201
    """A Dictation with everything faked, plus the pipeline calls it made."""
    calls: list[dict] = []

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        calls.append({"audio": audio, "mode": mode, **kwargs})
        return "delivered"

    parts = {
        "cfg": Config._defaults(),
        "recorder": FakeRecorder(),
        "transcriber": object(),
        "cleanup": FakeCleanupSource(lambda _cfg: object()),
        "presenter": FakePresenter(),
        "delivery": object(),
        "notifier": FakeNotifier(),
        "focus": None,
    }
    parts.update(overrides)
    obj = daemon.Dictation(**parts)
    listener = FakeListener()
    obj.attach(listener)
    return obj, parts, listener, calls, fake_process


def _lock_signal(*, locked: bool, interface: str = SCREEN_LOCK_INTERFACES[0]) -> Message:
    """The message KDE's screen locker sends when the screen locks or unlocks."""
    return Message(
        message_type=MessageType.SIGNAL,
        path="/org/freedesktop/ScreenSaver",
        interface=interface,
        member=SCREEN_LOCK_MEMBER,
        signature="b",
        body=[locked],
    )


def _watched(obj, fake_portal, **kwargs):  # noqa: ANN001, ANN003, ANN201
    """A real watch pointed at *obj*, and an event set once it has finished.

    The watch hands each ending over as its own task, because both places it
    hears from — a D-Bus message handler and a timer callback — are
    synchronous while the ending takes a whole pipeline.  So a test that looked
    at the daemon straight after delivering the signal would look too early,
    and one that waited a fixed number of loop turns would be waiting on a
    worker thread it cannot see.  This is what it waits on instead.
    """
    finished = asyncio.Event()

    async def ending(*args: object) -> None:
        try:
            await obj.end_stranded(*args)
        finally:
            finished.set()

    return LostReleaseWatch(fake_portal, interfaces=SCREEN_LOCK_INTERFACES, **kwargs), ending, finished


async def _settle() -> None:
    """Give anything queued a turn, for the tests where nothing should be."""
    for _ in range(20):
        await asyncio.sleep(0.001)


# ---------------------------------------------------------------------------
# The screen lock
# ---------------------------------------------------------------------------

def test_a_screen_lock_finishes_the_dictation_it_stranded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The acceptance criterion, at the daemon seam: nobody presses anything.

    This is the sequence Nicklas hit on 2026-08-24 — he spoke with the hotkey
    held, the screen locked, and the words sat in limbo until he logged back in
    and pressed the key again.
    """
    obj, parts, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch, ending, finished = _watched(obj, fake_portal)
        await watch.start(ending)
        await obj.on_gesture(CLEANED_KEY, "start")
        # The release is never reported; the screen locks instead.
        for handler in fake_portal.bus.handlers:
            handler(_lock_signal(locked=True))
        await asyncio.wait_for(finished.wait(), timeout=5)

    asyncio.run(drive())
    assert len(calls) == 1, "the dictation was left waiting for a keypress"
    assert parts["recorder"].stops == 1


def test_the_screen_unlocking_finishes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """``ActiveChanged`` carries both halves, and only one of them means this.

    Read as "the screen said something", an unlock would end the dictation the
    user started the moment they sat back down.
    """
    obj, parts, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch, ending, finished = _watched(obj, fake_portal)
        await watch.start(ending)
        await obj.on_gesture(CLEANED_KEY, "start")
        for handler in fake_portal.bus.handlers:
            handler(_lock_signal(locked=False))
        await _settle()
        assert not finished.is_set()

    asyncio.run(drive())
    assert calls == []
    assert parts["recorder"].stops == 0


def test_the_kde_spelling_of_the_lock_signal_works_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both names are subscribed to, so either one is enough on its own."""
    obj, _, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch, ending, finished = _watched(obj, fake_portal)
        await watch.start(ending)
        await obj.on_gesture(CLEANED_KEY, "start")
        for handler in fake_portal.bus.handlers:
            handler(_lock_signal(locked=True, interface="org.kde.screensaver"))
        await asyncio.wait_for(finished.wait(), timeout=5)

    asyncio.run(drive())
    assert len(calls) == 1


def test_a_second_copy_of_one_lock_finishes_nothing_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two interfaces on one object can announce the same lock twice.

    The second copy has to be harmless, because there is no way from here to
    tell it from a genuine second lock — and a lock with nothing recording is
    the ordinary case anyway.
    """
    obj, _, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch, ending, finished = _watched(obj, fake_portal)
        await watch.start(ending)
        await obj.on_gesture(CLEANED_KEY, "start")
        for interface in SCREEN_LOCK_INTERFACES:
            for handler in fake_portal.bus.handlers:
                handler(_lock_signal(locked=True, interface=interface))
            await asyncio.wait_for(finished.wait(), timeout=5)
            await _settle()

    asyncio.run(drive())
    assert len(calls) == 1


def test_a_lock_with_nothing_recording_says_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Which is every lock of an ordinary day."""
    obj, parts, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch, ending, _ = _watched(obj, fake_portal)
        await watch.start(ending)
        for handler in fake_portal.bus.handlers:
            handler(_lock_signal(locked=True))
        await _settle()

    asyncio.run(drive())
    assert calls == []
    assert parts["notifier"].said == []


# ---------------------------------------------------------------------------
# What the stranded dictation is, and what it says
# ---------------------------------------------------------------------------

def test_it_goes_to_the_clipboard_and_is_never_pasted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #36's constraint, and #55 does not change it.

    The key that lost its release may still be under a finger, and Tersio
    pastes by sending Ctrl+V — so a paste would land as a keystroke nobody
    asked for while the log recorded a delivery that happened.
    """
    # Pasting is on: with it off a stranded dictation goes to the box instead
    # (GitHub issue #152), and there is no paste for the wrapper to prevent.
    cfg = Config._defaults()
    cfg.paste_into_focused_window = True
    obj, _, _, calls, fake_process = _dictation(cfg=cfg)
    monkeypatch.setattr(pipeline, "process", fake_process)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch, ending, finished = _watched(obj, fake_portal)
        await watch.start(ending)
        await obj.on_gesture(CLEANED_KEY, "start")
        for handler in fake_portal.bus.handlers:
            handler(_lock_signal(locked=True))
        await asyncio.wait_for(finished.wait(), timeout=5)

    asyncio.run(drive())
    presenter = calls[0]["presenter"]
    assert isinstance(presenter, daemon._DeliveryNotingPresenter)  # noqa: SLF001
    assert isinstance(presenter._inner, daemon._ClipboardOnlyPresenter)  # noqa: SLF001


def test_every_card_still_names_which_dictation_it_is_about(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The constraint the ticket says a later session must not get wrong.

    A dictation ended this way finishes while the user's attention is
    elsewhere, possibly on a locked screen.  Its cards therefore arrive after
    the user has started doing something else, and a card that does not say
    which dictation it is about reads as a verdict on whatever that is.

    Both cards are :meth:`Dictation._finish`'s, unchanged — the point of the
    test is that this new road goes through them rather than around them.
    """
    obj, parts, _, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch, ending, finished = _watched(obj, fake_portal)
        await watch.start(ending)
        await obj.on_gesture(CLEANED_KEY, "start")
        for handler in fake_portal.bus.handlers:
            handler(_lock_signal(locked=True))
        await asyncio.wait_for(finished.wait(), timeout=5)

    asyncio.run(drive())
    assert any("never reported a release" in m for m in parts["notifier"].said), (
        parts["notifier"].said
    )


def test_the_pipelines_own_card_wears_the_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second card, seconds later, is the one most likely to be misread."""
    obj, parts, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch, ending, finished = _watched(obj, fake_portal)
        await watch.start(ending)
        await obj.on_gesture(CLEANED_KEY, "start")
        for handler in fake_portal.bus.handlers:
            handler(_lock_signal(locked=True))
        await asyncio.wait_for(finished.wait(), timeout=5)
        await calls[0]["notifier"].say("the text went somewhere")

    asyncio.run(drive())
    assert parts["notifier"].said[-1].startswith(daemon.RESCUED_PREFIX)


def test_the_recording_is_on_the_in_flight_list_while_it_is_being_finished(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """So quitting mid-way names it in the log and drops it, exactly as before.

    The ticket's fourth acceptance criterion asks for that behaviour to be
    unchanged.  It is unchanged because this road is :meth:`Dictation._stop`'s,
    and the note on ``_in_flight`` is what a shutdown reads
    (``tests/test_shutdown_names_what_it_loses.py``).
    """
    obj, _, _, _, _ = _dictation()
    seen: list[int] = []

    async def watching_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        seen.append(len(obj._in_flight))  # noqa: SLF001
        return "delivered"

    monkeypatch.setattr(pipeline, "process", watching_process)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch, ending, finished = _watched(obj, fake_portal)
        await watch.start(ending)
        await obj.on_gesture(CLEANED_KEY, "start")
        for handler in fake_portal.bus.handlers:
            handler(_lock_signal(locked=True))
        await asyncio.wait_for(finished.wait(), timeout=5)

    asyncio.run(drive())
    assert seen == [1]
    assert obj._in_flight == []  # noqa: SLF001


def test_one_press_starts_the_next_dictation_afterwards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The gesture machine still believes it owns a dictation that is over.

    Left believing it, the user's first press after logging back in is spent
    clearing something that ended minutes ago, and only the second one starts
    the dictation they meant.  The reset is what buys that press back — and it
    happens only once nothing is recording for that key, so it is never the
    reset GitHub issue #70 forbids.
    """
    obj, _, listener, _, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch, ending, finished = _watched(obj, fake_portal)
        await watch.start(ending)
        await obj.on_gesture(CLEANED_KEY, "start")
        for handler in fake_portal.bus.handlers:
            handler(_lock_signal(locked=True))
        await asyncio.wait_for(finished.wait(), timeout=5)

    asyncio.run(drive())
    assert listener.resets == [CLEANED_KEY]


# ---------------------------------------------------------------------------
# The timer
# ---------------------------------------------------------------------------

def test_the_timer_finishes_a_dictation_nothing_else_woke(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A suspend and a session switch reach Tersio as nothing at all.

    They are announced by ``systemd-logind`` on the system bus, which this
    ticket deliberately did not connect to.  The timer is what covers them, and
    it is driven here at ``after_s=0`` rather than by waiting ten minutes.
    """
    fake_portal = FakePortal()
    # Built before the Dictation, because the Dictation is what arms it and the
    # watch is what the Dictation is given.
    watch = LostReleaseWatch(fake_portal, interfaces=SCREEN_LOCK_INTERFACES, after_s=0)
    obj, parts, _, calls, fake_process = _dictation(watch=watch)
    monkeypatch.setattr(pipeline, "process", fake_process)
    finished = asyncio.Event()

    async def ending(*args: object) -> None:
        try:
            await obj.end_stranded(*args)
        finally:
            finished.set()

    async def drive() -> None:
        await watch.start(ending)
        await obj.on_gesture(CLEANED_KEY, "start")
        await asyncio.wait_for(finished.wait(), timeout=5)

    asyncio.run(drive())
    assert len(calls) == 1
    assert parts["recorder"].stops == 1


def test_the_timer_leaves_a_later_dictation_on_the_same_key_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reason the timer names the recording it was armed for.

    Its callback fires ten and a half minutes after the recording began, and by
    then the same key may be part-way through a second, perfectly healthy
    dictation.  Ending that one would turn a safety net into a fault nobody
    could explain.
    """
    obj, parts, _, calls, fake_process = _dictation()
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        stale = obj._recording_since  # noqa: SLF001
        await obj.on_gesture(CLEANED_KEY, "stop-hold")
        # The next dictation, on the same key, while the first timer is still
        # pending.
        await obj.on_gesture(CLEANED_KEY, "start")
        await obj.end_stranded(overdue(LOST_RELEASE_TIMEOUT_S), CLEANED_KEY, stale)

    asyncio.run(drive())
    assert len(calls) == 1, "the timer ended the dictation that came after it"
    assert parts["recorder"].stops == 1


def test_a_recording_arms_the_timer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Armed where the recording becomes real, and once per recording."""
    from lostrelease import FakeLostReleaseWatch

    watch = FakeLostReleaseWatch()
    obj, _, _, _, fake_process = _dictation(watch=watch)
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        await obj.on_gesture(CLEANED_KEY, "stop-hold")

    asyncio.run(drive())
    assert [key for key, _ in watch.armed] == [CLEANED_KEY]


def test_arming_a_watch_that_was_never_started_fires_at_nobody() -> None:
    """It has no callback, so a timer would wake up with nothing to tell."""
    async def drive() -> None:
        watch = LostReleaseWatch(FakePortal(), interfaces=SCREEN_LOCK_INTERFACES, after_s=0)
        watch.arm(CLEANED_KEY, 1.0)
        await _settle()

    asyncio.run(drive())  # the assertion is that nothing raises


# ---------------------------------------------------------------------------
# The numbers, and the one connection
# ---------------------------------------------------------------------------

def test_the_timeout_stays_above_the_recording_cap() -> None:
    """The whole argument for the number, made mechanical.

    Shorter than the cap and it cuts off dictations people meant to make:
    tapping a hotkey starts a recording with no key held at all, and speaking
    for five minutes is an ordinary thing to do.  Longer than the cap and it
    costs nothing at all, because the recording stopped growing at the cap —
    every second after that is silence that was never going to be transcribed.

    The two numbers live in different modules on purpose (``tersio.portal``
    talks to D-Bus and knows nothing about microphones), so this is what stops
    them drifting apart.
    """
    assert LOST_RELEASE_TIMEOUT_S > MAX_RECORDING_S, (
        "a timeout at or below the recording cap cuts off long dictations "
        "somebody meant to make"
    )


def test_the_watch_never_opens_a_bus_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One running Tersio, one connection — the ticket's brief says so.

    A second connection is a second thing to keep alive, and a second thing to
    take down at shutdown; the portal already holds one and knows how to
    subscribe on it.
    """
    def refuse() -> None:
        raise AssertionError("the watch opened a second bus connection")

    monkeypatch.setattr(busmod, "session_bus", refuse)
    fake_portal = FakePortal()

    async def drive() -> None:
        watch = LostReleaseWatch(fake_portal, interfaces=SCREEN_LOCK_INTERFACES)
        await watch.start(lambda *_: asyncio.sleep(0))

    asyncio.run(drive())
    assert len(fake_portal.bus.handlers) == 1
    assert len(fake_portal.rules) == len(SCREEN_LOCK_INTERFACES)
    for interface in SCREEN_LOCK_INTERFACES:
        assert any(f"interface='{interface}'" in rule for rule in fake_portal.rules)


def test_the_watch_never_claims_a_message_other_handlers_need() -> None:
    """The portal's own answers and the hotkey signals arrive on this bus too.

    ``dbus_fast`` stops passing a message on as soon as a handler returns
    anything truthy, so a handler that answered ``True`` would take the
    hotkeys with it.
    """
    fake_portal = FakePortal()

    async def drive() -> None:
        watch = LostReleaseWatch(fake_portal, interfaces=SCREEN_LOCK_INTERFACES)
        await watch.start(lambda *_: asyncio.sleep(0))
        handler = fake_portal.bus.handlers[0]
        assert handler(_lock_signal(locked=True)) is None
        assert handler(_lock_signal(locked=False)) is None

    asyncio.run(drive())


# ---------------------------------------------------------------------------
# The guard
# ---------------------------------------------------------------------------

#: The two shapes a test uses to replace the desktop layer, which is the marker
#: for "this test takes ``run()`` as far as the bus collaborators".  Before
#: GitHub issue #98 it was the portal, replaced by the daemon's own name for it.
_REPLACES_THE_DESKTOP = ('daemon.detect', 'daemon, "detect"')

#: The same, for the watch.  Every file above must do one of these too, or the
#: run installs a handler on whatever object stands in for the bus and fails
#: with an ``AttributeError`` nobody expected.
_REPLACES_THE_WATCH = ('daemon.LostReleaseWatch', 'daemon, "LostReleaseWatch"')


def test_every_test_that_starts_the_daemon_replaces_the_watch_too() -> None:
    """The same shape as ``tests/test_box.py``'s guard, for the same reason.

    Six test files take :func:`tersio.daemon.run` far enough to build the
    watch, and all six had to be told about it when it arrived.  The seventh is
    the one this exists for.  Reading the files as text is what lets it check
    them without importing a single one.
    """
    here = Path(__file__).name
    missing: list[str] = []
    for path in sorted(Path(__file__).parent.glob("test_*.py")):
        if path.name == here:
            continue
        source = path.read_text(encoding="utf-8")
        if not any(shape in source for shape in _REPLACES_THE_DESKTOP):
            continue
        if not any(shape in source for shape in _REPLACES_THE_WATCH):
            missing.append(path.name)

    assert missing == []
