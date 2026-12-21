"""Where the tray meets the daemon: the icon goes up, and Quit brings it down.

GitHub issue #39.  ``tests/test_tray.py`` drives the tray on its own and
``tests/test_daemon.py`` drives the pause at the gesture seam; what neither can
show is that :func:`tersio.daemon.run` actually wires the two together — that
the flag the tray writes is the flag the dictations read, and that Quit reaches
the shutdown the daemon already had instead of a second one built for the menu.

So this file starts a real ``run()`` with the whole desktop replaced, lets it
reach the point where it waits, and then uses the menu.  The fakes are this
file's own, in the shape ``tests/test_no_cleanup_key.py`` established and
``tests/test_shutdown_names_what_it_loses.py`` reused: no microphone, no
Whisper, no message bus, no portal, no window, no GTK — and no
StatusNotifierWatcher either.  The icon class is replaced at
:func:`tersio.tray._import_icon`, which is the seam that exists for it, so the
tray itself is the real one.

**What this cannot show**, and what is therefore a hand-drive on the issue:
that Plasma draws the icon, that it draws it in the right-hand always-running
area, and that clicking the real menu produces the events faked here.
"""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from cleanupsources import always, source_from
from lostrelease import FakeLostReleaseWatch
from desktops import NoProfileWindow, PARTS, fake_detect
from tersio import audiostore, daemon, emplog, tray
from tersio.cleanup import CredentialError
from tersio.config import Config
from tersio.shortcuts import Gesture, default_shortcuts
from tersio.present import Delivered, FinishedDictation
from tersio.transcribe import Transcription
from tersio.tray import PAUSE_ITEM, QUIT_ITEM

CLEANED_KEY, RAW_KEY, MARK_KEY, TRANSLATE_KEY, _REVISE_KEY = (s.id for s in default_shortcuts())

#: How long the driver waits for the run to reach a state it needs.  A bound
#: rather than a measurement: nothing here waits for anything real, so spending
#: any of it means the test is failing.
STEP_TIMEOUT_S = 5.0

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


# ---------------------------------------------------------------------------
# The desktop, faked
# ---------------------------------------------------------------------------


class FakeTranscriber:
    first_pass_model = FIRST_PASS_MODEL
    allowed_languages: list[str] = []

    def transcribe(self, audio) -> Transcription:  # noqa: ANN001, ARG002
        return Transcription(
            text="en mening",
            language="sv",
            confidence=None,
            detected=False,
            model=FIRST_PASS_MODEL,
        )


class FakePresenter:
    """The whole presenter surface, so nothing here is silently uncalled.

    ``tersio/pipeline.py`` catches whatever a presenter throws, so a fake
    missing a method is a test that passes while checking nothing — GitHub
    issue #61, and ``tests/test_present.py`` has the guard that keeps it from
    happening again.
    """

    def __init__(self) -> None:
        self.states: list[str] = []
        self.shown: list[FinishedDictation] = []

    def standing_box_to_put_away(self):  # noqa: ANN201
        """The box surface a dictation press asks with pasting off: none stands
        here (GitHub issues #723, #725)."""
        return None

    async def listening(self) -> None:
        self.states.append("listening")

    async def transcribing(self) -> None:
        self.states.append("transcribing")

    async def cleaning(self) -> None:
        return None

    async def translating(self) -> None:
        return None

    async def present(self, dictation: FinishedDictation) -> Delivered:
        self.shown.append(dictation)
        return Delivered(pasted=True)

    async def ended(self) -> None:
        self.states.append("ended")

    async def recorded(self, stamp: str | None) -> None:
        return None


class FakeRecorder:
    def __init__(self, order: list[str]) -> None:
        self._order = order
        self.starts = 0
        self.closed = False

    def start(self) -> None:
        self.starts += 1

    #: What the real recorder reports after a stop; the daemon reads it (#271).
    microphone_lost_after_s = None

    def stop(self):  # noqa: ANN201
        return np.zeros(16000, dtype=np.float32)

    def close(self) -> None:
        self.closed = True
        self._order.append("microphone")


class FakeFocusGuard:
    def __init__(self, order: list[str]) -> None:
        self._order = order
        self.closed = False

    async def start(self) -> bool:
        return False

    async def close(self) -> None:
        self.closed = True
        self._order.append("focus guard")

    async def current(self):  # noqa: ANN202
        return None

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


class FakeNotifier:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.stayed: list[str] = []

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.stayed.append(message)


class _FakeStartable:
    """A Delivery that takes the keyboard without asking anybody."""

    async def start(self) -> None:
        return None


class FakeBus:
    def __init__(self, order: list[str]) -> None:
        self._order = order
        self.disconnected = False

    def disconnect(self) -> None:
        self.disconnected = True
        self._order.append("bus")


class SilentListener:
    """Claims the hotkeys without a portal, and never sends a gesture."""

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        pass

    async def start(self) -> None:
        return None

    def reset(self, shortcut_id: str) -> None:
        return None


class _NoOverlay:
    """Stands in for :mod:`tersio.overlay` so no GTK import can fire."""

    @staticmethod
    def wrap(presenter, **_):  # noqa: ANN001, ANN205
        return presenter


class _NoBox:
    """Stands in for :mod:`tersio.box` so no GTK import can fire.

    ``build`` hands back a presenter with no drawing, which is what the real
    one does on a machine that cannot draw — and which is what every dictation
    in this file needs, since none of them may reach a window.  Without it a
    ``run()`` on this machine builds a real box: all four system packages are
    installed here, so the build succeeds (``docs/internals/box-and-judgments.md``).
    """

    @staticmethod
    def build(**_):  # noqa: ANN003, ANN205
        return FakePresenter()


class _Started:
    """What ``run()`` built while every real collaborator was replaced."""

    def __init__(self) -> None:
        self.order: list[str] = []
        self.dictations: list[daemon.Dictation] = []
        self.recorders: list[FakeRecorder] = []
        self.guards: list[FakeFocusGuard] = []
        self.icons: list[_FakeIcon] = []
        self.trays: list[tray.Tray] = []
        #: One entry per call of a Dictation's ``finish_from_tray`` (#517).
        self.finishes: list[daemon.Dictation] = []
        #: Each stand-in profile window, with what its builder was given.
        self.windows: list[tuple[NoProfileWindow, dict]] = []


class _FakeIcon:
    """The panel, reduced to counting.  Built through the real seam.

    *error* is what a desktop with no StatusNotifierWatcher looks like from
    here: the object builds and putting it on the panel is what fails.
    """

    error: Exception | None = None
    built: _Started | None = None

    def __init__(self, bus: object, tray_obj: tray.Tray) -> None:
        self.bus = bus
        self.starts = 0
        self.refreshes = 0
        self.closes = 0
        if _FakeIcon.built is not None:
            _FakeIcon.built.icons.append(self)
            _FakeIcon.built.trays.append(tray_obj)

    async def start(self) -> None:
        self.starts += 1
        if _FakeIcon.error is not None:
            raise _FakeIcon.error

    async def refresh(self) -> None:
        self.refreshes += 1

    async def close(self) -> None:
        self.closes += 1
        if _FakeIcon.built is not None:
            _FakeIcon.built.order.append("tray icon")


def _fake_the_whole_desktop(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception | None = None,
    cleanup=None,  # noqa: ANN001
) -> _Started:
    """Replace everything ``run()`` would otherwise ask the machine for.

    *cleanup* stands where :class:`tersio.cleanup.CleanupSource` goes, for the
    tests that start a Tersio with no key (GitHub issue #43).  The default is a
    key that is always there, which is the ordinary start every other test in
    this file means.
    """
    started = _Started()
    real_dictation = daemon.Dictation

    def recording_dictation(**kwargs):  # noqa: ANN003, ANN202
        obj = real_dictation(**kwargs)
        started.dictations.append(obj)
        real_finish = obj.finish_from_tray

        async def noting_finish() -> None:
            # Read by the daemon when it calls ``tray.build(...)``, so the
            # tray holds this wrapper, not the bound method (#517).
            started.finishes.append(obj)
            await real_finish()

        obj.finish_from_tray = noting_finish  # type: ignore[method-assign]
        return obj

    def recording_recorder(**_):  # noqa: ANN003, ANN202
        made = FakeRecorder(started.order)
        started.recorders.append(made)
        return made

    def recording_guard(_bus):  # noqa: ANN001, ANN202
        made = FakeFocusGuard(started.order)
        started.guards.append(made)
        return made

    async def fake_session_bus():  # noqa: ANN202
        return FakeBus(started.order)

    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(
        daemon, "CleanupSource", always() if cleanup is None else cleanup
    )
    monkeypatch.setattr(daemon, "RoutedTranscriber", lambda **_: FakeTranscriber())
    monkeypatch.setattr(daemon, "Recorder", recording_recorder)
    monkeypatch.setattr(daemon, "session_bus", fake_session_bus)
    monkeypatch.setattr(daemon, "detect", fake_detect)
    monkeypatch.setattr(PARTS, "portal", lambda _bus: object())
    # The watch that ends a dictation whose key release the desktop lost
    # (GitHub issue #55). It listens on the bus, so it is replaced here for
    # the same reason the portal above is.
    monkeypatch.setattr(daemon, "LostReleaseWatch", FakeLostReleaseWatch)
    monkeypatch.setattr(PARTS, "delivery", lambda _bus, _portal: _FakeStartable())
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: FakeNotifier())
    monkeypatch.setattr(PARTS, "focus", recording_guard)
    monkeypatch.setattr(daemon, "PastingPresenter", lambda **_: FakePresenter())
    monkeypatch.setattr(daemon, "overlay", _NoOverlay())
    monkeypatch.setattr(daemon, "box", _NoBox())
    def recording_window(**given):  # noqa: ANN003, ANN202
        made = NoProfileWindow()
        started.windows.append((made, given))
        return made

    monkeypatch.setattr(daemon.profile_window, "build", recording_window)
    monkeypatch.setattr(PARTS, "listener", SilentListener)
    monkeypatch.setattr(daemon, "Dictation", recording_dictation)

    # The one seam that is NOT replaced wholesale: the tray itself is the real
    # one, and only the object that would talk to the panel is faked.  That is
    # the point of this file — a stand-in tray would test the stand-in.
    monkeypatch.setattr(_FakeIcon, "built", started)
    monkeypatch.setattr(_FakeIcon, "error", error)
    monkeypatch.setattr(tray, "_import_icon", lambda: _FakeIcon)
    return started


async def _wait_until(predicate, what: str) -> None:  # noqa: ANN001
    """Give the loop something small to do until *predicate* answers True."""
    deadline = asyncio.get_running_loop().time() + STEP_TIMEOUT_S
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"{what} never happened")
        await asyncio.sleep(0.001)


def _run_until_the_icon_is_up(  # noqa: ANN202
    monkeypatch: pytest.MonkeyPatch,
    use_the_menu,  # noqa: ANN001
    *,
    quits: bool = False,
    error: Exception | None = None,
    cleanup=None,  # noqa: ANN001
):
    """Start a real ``run()``, wait for the tray, then use it.

    *use_the_menu* is awaited with what the run built.  Whatever it does —
    clicking Quit, clicking Pause, pressing a hotkey — happens against the
    daemon that is genuinely running, which is the only way the wiring between
    the two can be checked at all.

    *quits* says whether the run is expected to end by itself.  It is stated
    rather than discovered, because "wait and see whether it ended" would put a
    real timeout into every test that does not quit.  A run that was supposed
    to end and did not fails on the wait; one that was not supposed to is
    cancelled, which is what ``Ctrl+C`` does to it.
    """
    started = _fake_the_whole_desktop(monkeypatch, error, cleanup)
    started.exits: list[int] = []  # type: ignore[attr-defined]

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        try:
            await _wait_until(lambda: bool(started.trays), "the tray was built")
            await use_the_menu(started)
            if quits:
                started.exits.append(  # type: ignore[attr-defined]
                    await asyncio.wait_for(run, STEP_TIMEOUT_S)
                )
                return
        finally:
            if not run.done():
                run.cancel()
                try:
                    await run
                except asyncio.CancelledError:
                    pass

    asyncio.run(drive())
    return started


# ---------------------------------------------------------------------------
# The icon goes up
# ---------------------------------------------------------------------------


def test_the_icon_is_put_on_the_panel_once_tersio_is_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After the hotkeys, not before.

    The icon's whole meaning is "Tersio is here and it will answer" — so it
    goes up when that is true.  An icon raised at the top of start-up would say
    it about a Tersio that was still loading two Whisper models, and about one
    whose hotkeys were about to be refused by the portal.
    """
    async def look(started: _Started) -> None:
        assert started.icons[0].starts == 1

    started = _run_until_the_icon_is_up(monkeypatch, look)

    assert len(started.icons) == 1


def test_the_icon_is_given_the_bus_tersio_already_holds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One connection is one thing to disconnect cleanly, which is the same
    argument :mod:`tersio.notify` makes."""
    async def look(started: _Started) -> None:
        assert isinstance(started.icons[0].bus, FakeBus)

    _run_until_the_icon_is_up(monkeypatch, look)


def test_a_tray_that_cannot_be_put_on_the_panel_leaves_tersio_dictating(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """A desktop with no watcher is a Tersio with no icon and every hotkey.

    Said out loud, because with no terminal a log line is the only sign — and
    then Tersio carries on, because refusing to start over a missing picture
    would be the "silently not there" failure GitHub issue #59 exists to stop.

    Turns red when ``daemon.run()`` returns ``EXIT_FAILURE`` because the icon
    could not be put on the panel, instead of waiting for Quit: the run must
    still be alive after the failure, take a dictation, and end only when Quit
    is clicked, with ``EXIT_OK``.
    """
    async def use(started: _Started) -> None:
        assert started.dictations[0].paused is False
        # Let a run that is about to give up do so before looking.
        for _ in range(50):
            await asyncio.sleep(0.001)
        await started.dictations[0].on_gesture(RAW_KEY, Gesture.START)
        # Only the start is checked: the recorder was asked to begin.
        assert started.recorders[0].starts == 1, "a dictation did not go through"
        await started.trays[0].clicked(QUIT_ITEM)

    with caplog.at_level("ERROR", logger="tersio.tray"):
        started = _run_until_the_icon_is_up(
            monkeypatch,
            use,
            quits=True,
            error=RuntimeError("no StatusNotifierWatcher"),
        )

    assert started.exits == [daemon.EXIT_OK], "the run did not wait for Quit"
    assert "no StatusNotifierWatcher" in caplog.text
    assert started.dictations, "Tersio started anyway"
    assert started.icons[0].closes == 0, "an icon that never went up was taken down"


# ---------------------------------------------------------------------------
# Pause, from the menu, all the way to the microphone
# ---------------------------------------------------------------------------


def test_pausing_from_the_menu_stops_the_running_daemon_dictating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The wiring this file exists for: one flag, both halves.

    The tray writes it and the dictations read it, and nothing copies it — so a
    click on the menu reaches the microphone with no message passing in
    between.
    """
    async def use(started: _Started) -> None:
        await started.trays[0].clicked(PAUSE_ITEM)
        await started.dictations[0].on_gesture(RAW_KEY, Gesture.START)

    started = _run_until_the_icon_is_up(monkeypatch, use)

    assert started.recorders[0].starts == 0
    assert started.icons[0].refreshes == 1


def test_resuming_from_the_menu_lets_the_same_daemon_dictate_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing is restarted: the same recorder opens on the next press."""
    async def use(started: _Started) -> None:
        await started.trays[0].clicked(PAUSE_ITEM)
        await started.trays[0].clicked(PAUSE_ITEM)
        await started.dictations[0].on_gesture(RAW_KEY, Gesture.START)

    started = _run_until_the_icon_is_up(monkeypatch, use)

    assert started.recorders[0].starts == 1


# ---------------------------------------------------------------------------
# The recording state and Finish, from the dictation to the tray
# ---------------------------------------------------------------------------


def test_the_tray_shares_the_dictations_recording_state_and_its_finish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tray ``run()`` builds sees the running ``Dictation``'s recording and
    finishes that ``Dictation``.

    Turns red on either of two breaks in ``tray.build(...)`` in
    ``tersio/daemon.py``: deleting ``recording=recording,`` (the tray gets a
    private state, so its tooltip never says recording and its menu never
    offers *Finish the dictation*), or deleting ``finish=dictation.finish_from_tray,``
    (the menu entry is not offered, and a click reaches nothing).
    """
    seen: dict[str, object] = {}

    async def use(started: _Started) -> None:
        the_tray = started.trays[0]
        dictation = started.dictations[0]
        before = (the_tray.tooltip_title, [i.id for i in the_tray.menu()])
        dictation.recording.set_running(True)
        seen["before"] = before
        seen["title"] = the_tray.tooltip_title
        seen["ids"] = [i.id for i in the_tray.menu()]
        await the_tray.clicked(tray.FINISH_ITEM)
        await _wait_until(lambda: bool(started.finishes), "the finish call")

    started = _run_until_the_icon_is_up(monkeypatch, use)

    assert seen["before"][0] != tray.RECORDING_TITLE  # type: ignore[index]
    assert tray.FINISH_ITEM not in seen["before"][1]  # type: ignore[index]
    assert seen["title"] == tray.RECORDING_TITLE
    assert tray.FINISH_ITEM in seen["ids"]  # type: ignore[operator]
    assert started.finishes == [started.dictations[0]]


# ---------------------------------------------------------------------------
# Quit
# ---------------------------------------------------------------------------


def test_quit_from_the_menu_ends_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    async def use(started: _Started) -> None:
        await started.trays[0].clicked(QUIT_ITEM)

    started = _run_until_the_icon_is_up(monkeypatch, use, quits=True)

    assert started.exits == [daemon.EXIT_OK]


def test_quit_goes_out_through_the_shutdown_the_daemon_already_had(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Not a second one written for the menu.

    That teardown is where the focus guard's KWin script is removed, the
    microphone released and the bus disconnected — and, since GitHub issue #69,
    where a dictation the shutdown is taking with it gets named.  A quit with
    its own path would be a second thing to keep correct and the first to fall
    behind.
    """
    async def use(started: _Started) -> None:
        await started.trays[0].clicked(QUIT_ITEM)

    started = _run_until_the_icon_is_up(monkeypatch, use, quits=True)

    assert started.guards[0].closed is True
    assert started.recorders[0].closed is True
    assert started.order[-1] == "bus"


def test_the_icon_comes_off_the_panel_before_the_bus_is_disconnected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The icon lives on that bus, so the order is not a preference.

    Disconnecting first leaves the panel holding a registration for a name that
    has gone, which on Plasma is an icon that stays on screen doing nothing
    until the panel notices.
    """
    async def use(started: _Started) -> None:
        await started.trays[0].clicked(QUIT_ITEM)

    started = _run_until_the_icon_is_up(monkeypatch, use, quits=True)

    assert started.order.index("tray icon") < started.order.index("bus")


def test_an_interrupted_run_also_takes_the_icon_off_the_panel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``Ctrl+C`` reaches the same ``finally``, and always did.

    Quit sets the event the run waits on; a cancellation raises through the
    wait.  Both leave by the same door, which is the whole reason Quit was
    built as an event rather than as a shutdown of its own.
    """
    async def use(started: _Started) -> None:
        return None  # the driver cancels the run

    started = _run_until_the_icon_is_up(monkeypatch, use)

    assert started.icons[0].closes == 1


# ---------------------------------------------------------------------------
# The icon as the place Tersio says it has no cleanup key (GitHub issue #43)
# ---------------------------------------------------------------------------


def _no_key():  # noqa: ANN202
    """A cleanup source that finds nothing, however often it is asked."""
    def refuse(_cfg):  # noqa: ANN001, ANN202
        raise CredentialError("ANTHROPIC_API_KEY is not set")

    return source_from(refuse)


def test_starting_with_no_key_puts_the_broken_picture_in_the_panel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ticket's first criterion, from a real start-up.

    Tersio comes up — a missing key stopped being a refusal in GitHub issue #59
    — and the icon says so in a picture that is neither the ordinary one nor
    the paused one.
    """
    async def look(started: _Started) -> None:
        assert started.trays[0].icon_name == tray.CLEANUP_OFF_ICON

    started = _run_until_the_icon_is_up(monkeypatch, look, cleanup=_no_key())

    assert started.icons[0].starts == 1, "Tersio came up without an icon at all"


def test_the_menu_then_names_the_command_that_fixes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """"Says what is wrong and what to do", and a left click opens the menu.

    The fix is the running road's setup command — the one thing in Tersio that
    ever writes a key (GitHub issue #95).  Since issue #699 the menu line is a
    clickable *Set up cleanup…* that starts it in a terminal (the click itself
    is ``tests/test_tray_set_up_cleanup.py``); the command's own words are in
    the tooltip.
    """
    async def look(started: _Started) -> None:
        first = started.trays[0].menu()[0]
        assert first.id == tray.CLEANUP_ITEM
        assert first.label == tray.SET_UP_CLEANUP_LABEL
        assert first.enabled is True
        assert "setup" in started.trays[0].tooltip

    _run_until_the_icon_is_up(monkeypatch, look, cleanup=_no_key())


def test_the_raw_hotkey_still_dictates_with_no_key_and_no_icon_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Raw dictation needs no key and no network, and the picture says so:
    "cleaned dictation is off" is not "Tersio is off"."""
    async def dictate(started: _Started) -> None:
        obj = started.dictations[0]
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_HOLD)
        assert started.trays[0].icon_name == tray.CLEANUP_OFF_ICON

    started = _run_until_the_icon_is_up(monkeypatch, dictate, cleanup=_no_key())

    assert started.recorders[0].starts == 1, "the raw hotkey opened no microphone"


def test_a_cleaned_dictation_with_no_key_leaves_the_icon_saying_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The dictation and the icon are asking one question, so they cannot
    disagree — which is the whole reason there is one shared flag."""
    async def dictate(started: _Started) -> None:
        obj = started.dictations[0]
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)
        assert started.trays[0].icon_name == tray.CLEANUP_OFF_ICON
        assert started.trays[0].cleanup_available is False

    _run_until_the_icon_is_up(monkeypatch, dictate, cleanup=_no_key())


def test_a_key_stored_while_tersio_runs_reaches_the_icon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The criterion GitHub issue #95 changed the answer to, driven here.

    It used to read "or the ticket records that it is not and why", because the
    key arrived as an environment variable and nothing can add one of those to a
    running process.  The key now lives in the desktop secret store, which
    answers a running process at any moment — so the answer is yes, and this is
    where it is kept true.  A dictation is what asks; the icon follows it with
    no restart, no log-out and nothing killed.
    """
    stored: list[object] = []

    def build(_cfg):  # noqa: ANN001, ANN202
        if not stored:
            raise CredentialError("ANTHROPIC_API_KEY is not set")
        return object()

    async def dictate(started: _Started) -> None:
        obj = started.dictations[0]
        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)
        assert started.trays[0].icon_name == tray.CLEANUP_OFF_ICON

        stored.append("./run.sh setup was run in a terminal")

        await obj.on_gesture(CLEANED_KEY, Gesture.START)
        await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)
        assert started.trays[0].icon_name == tray.RUNNING_ICON

    _run_until_the_icon_is_up(
        monkeypatch, dictate, cleanup=source_from(build)
    )


def test_opening_the_menu_finds_a_key_stored_since_the_last_dictation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other of the two moments that ask, and the one that needs no
    dictation: run ``./run.sh setup``, look at the panel, and the icon has
    already put itself right.
    """
    stored: list[object] = []

    def build(_cfg):  # noqa: ANN001, ANN202
        if not stored:
            raise CredentialError("ANTHROPIC_API_KEY is not set")
        return object()

    async def use_the_menu(started: _Started) -> None:
        assert started.trays[0].icon_name == tray.CLEANUP_OFF_ICON

        stored.append("./run.sh setup was run in a terminal")

        assert await started.trays[0].menu_opening() is True
        assert started.trays[0].icon_name == tray.RUNNING_ICON
        assert started.trays[0].menu()[0].id == PAUSE_ITEM

    _run_until_the_icon_is_up(
        monkeypatch, use_the_menu, cleanup=source_from(build)
    )


def test_a_paused_tersio_with_no_key_still_shows_the_pause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A forgotten pause looking like a fault is what this icon exists to stop,
    so nothing hides it — the tooltip and the menu carry both."""
    async def use(started: _Started) -> None:
        await started.trays[0].clicked(PAUSE_ITEM)
        assert started.trays[0].icon_name == tray.PAUSED_ICON
        assert "setup" in started.trays[0].tooltip

    _run_until_the_icon_is_up(monkeypatch, use, cleanup=_no_key())
