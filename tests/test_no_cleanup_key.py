"""Tersio started without a cleanup key: it runs, and it says so.

One ticket's behaviour, told end to end, because that is the only way it reads
as one thing: GitHub issue #59.  The daemon used to refuse to start on a
missing key, which was the right answer while a terminal was carrying the
message.  A Proton Pass session did not survive a boot (measured 2026-08-24)
and Tersio was about to start at login with no terminal, so the old refusal
would have become an application that silently is not there every morning —
indistinguishable from a dead hotkey, which is the failure the refusal existed
to prevent.

GitHub issue #95 moved the key into the desktop secret store, which removed
that measurement's cause and changed what the cards say — ``setup`` rather
than ``pass-cli login``, and no restart.  The three promises below are
unchanged: "no key stored anywhere yet" is still a real state, and it still
must not be a Tersio that fails to start.

Three promises are pinned here, and they belong together:

* the daemon **starts** without a key, and the models still load after the
  check rather than before it;
* the condition is **discoverable without a terminal** — one notification card
  raised with no expiry, which stays until it is dismissed;
* a cleaned dictation then **delivers nothing** and says what to do.  It never
  falls back to the raw text.  Raw text handed over by the key that was asked
  to clean it is the silent failure the whole credential arrangement exists to
  stop.

Nothing here touches a microphone, a network, Whisper, Proton Pass or the
desktop.  Every collaborator is a fake, and the fakes are this file's own
rather than borrowed from ``tests/test_daemon.py`` and ``tests/test_pipeline.py``
— those two files are being rewritten by other work, and a test that reads
across into them would break on somebody else's edit.
"""

from __future__ import annotations

import asyncio
import inspect

import numpy as np
import pytest

from cleanupsources import always, source_from
from lostrelease import FakeLostReleaseWatch
from desktops import NoProfileWindow, PARTS, fake_detect
from tersio import audiostore, daemon, emplog, pipeline
from tersio.cleanup import (
    REMEDY_SETUP,
    REMEDY_PROVIDER,
    CleanupUnavailable,
    CredentialError,
)
from tersio.config import Config, default_profile
from tersio.desktop.portal import PortalError
from tersio.present import Delivered, FinishedDictation
from tersio.transcribe import Transcription

#: What the fake below calls the model that hears every dictation first.
FIRST_PASS_MODEL = "fake/detecting"

#: The diagnosis a refused key arrives with.  Short and unmistakable, so a test
#: can tell it apart from every other sentence Tersio might say.
REASON = "ANTHROPIC_API_KEY is not set."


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
# The message itself
# ---------------------------------------------------------------------------


def test_the_startup_card_says_what_is_off_what_works_and_what_to_do() -> None:
    """It is the whole of "discoverable without a terminal" until #43 exists.

    So all three have to be in it: nobody reading this card can be left
    thinking Tersio is broken, or that the fix is somewhere else.
    """
    notice = CleanupUnavailable(REASON, REMEDY_SETUP).startup_notice
    assert REASON in notice
    assert "setup" in notice
    assert "raw" in notice.lower()
    # And it no longer sends the reader off to restart Tersio: since GitHub
    # issue #95 the stored key reaches a running process on its own, so telling
    # them to restart would be asking for work that does nothing.
    assert "restart" not in notice.lower()


def test_the_dictation_card_says_nothing_arrived_and_what_to_do() -> None:
    """Short, because it is an ordinary card at the end of a dictation.

    Its reader has just spoken a sentence and is waiting for it. The two things
    they need are that it went nowhere and how to stop that happening again;
    the diagnosis is on the startup card and in the log.
    """
    notice = CleanupUnavailable(REASON, REMEDY_SETUP).dictation_notice
    assert "setup" in notice
    assert "nothing was delivered" in notice


def test_the_remedy_travels_with_the_error_rather_than_being_guessed() -> None:
    """A mistyped provider and an unstored key are repaired in different places.

    A single message table would have to pick one of the two and be wrong about
    the other, which is why :class:`~tersio.cleanup.CredentialError` carries its
    own remedy and :class:`~tersio.cleanup.CleanupUnavailable` copies it.
    """
    session = CredentialError("nothing is stored for it")
    provider = CredentialError("no such provider", remedy=REMEDY_PROVIDER)

    assert CleanupUnavailable.from_error(session).remedy == REMEDY_SETUP
    assert CleanupUnavailable.from_error(provider).remedy == REMEDY_PROVIDER
    assert "cleanup_provider" in CleanupUnavailable.from_error(provider).startup_notice


def test_the_stand_in_cannot_be_mistaken_for_a_cleaner() -> None:
    """It has no ``clean``, so nothing can call it and get an empty string."""
    assert not hasattr(CleanupUnavailable(REASON, REMEDY_SETUP), "clean")


# ---------------------------------------------------------------------------
# A cleaned dictation with no key
# ---------------------------------------------------------------------------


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
    """Everything the user would have seen, and nothing drawn.

    It answers the **whole** surface of :class:`tersio.present.Presenter`,
    including :meth:`~tersio.present.Presenter.ended`, and that is not
    housekeeping.  :func:`tersio.pipeline.process` catches everything around
    its call to ``ended()`` so that a presenter falling over cannot cost a
    dictation — so a fake missing the method makes the tests below *pass while
    checking nothing*, with one swallowed ``AttributeError`` per run as the
    only sign.  That is how this file stood until GitHub issue #61.
    """

    def __init__(self) -> None:
        self.shown: list[FinishedDictation] = []
        self.states: list[str] = []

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


class FakeDelivery:
    """The clipboard and the keystroke, so a paste anywhere would be visible."""

    def __init__(self) -> None:
        self.pasted: list[str] = []
        self.copied: list[str] = []

    async def deliver(self, text: str) -> None:
        self.pasted.append(text)

    async def copy(self, text: str) -> None:
        self.copied.append(text)


class FakeNotifier:
    """Collects the ordinary cards and the ones raised to stay, separately."""

    def __init__(self) -> None:
        self.said: list[str] = []
        self.stayed: list[str] = []

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.stayed.append(message)


#: The real writers' signatures, so a pipeline that hands them an argument they
#: do not take fails here rather than at the first real dictation.
_WRITE_ENTRY_SIGNATURE = inspect.signature(emplog.write_entry)
_KEEP_AUDIO_SIGNATURE = inspect.signature(audiostore.keep)


def _run_one_cleaned_dictation(cleaner: object):  # noqa: ANN202
    """One cleaned dictation through the real pipeline, and what it used."""
    written: list[dict] = []
    kept: list[dict] = []

    def write_entry(**entry: object) -> str:
        bound = _WRITE_ENTRY_SIGNATURE.bind(**entry)
        bound.apply_defaults()
        written.append(dict(bound.arguments))
        return "stamp-1"

    def keep_audio(audio, stamp, **rest):  # noqa: ANN001, ANN002, ANN202
        bound = _KEEP_AUDIO_SIGNATURE.bind(audio, stamp, **rest)
        bound.apply_defaults()
        kept.append(dict(bound.arguments))
        return None

    parts = {
        "presenter": FakePresenter(),
        "delivery": FakeDelivery(),
        "notifier": FakeNotifier(),
    }
    outcome = asyncio.run(
        pipeline.process(
            # 0.3 is an ordinary peak for speech into a healthy microphone;
            # zeros would trip the quiet-microphone warning instead.
            np.full(16000, 0.3, dtype=np.float32),
            pipeline.MODE_CLEANED,
            cfg=Config._defaults(),
            profile=default_profile(),
            transcriber=FakeTranscriber(),
            cleaner=cleaner,
            write_entry=write_entry,
            keep_audio=keep_audio,
            **parts,
        )
    )
    return outcome, parts, written


def test_a_cleaned_dictation_with_no_key_delivers_nothing_at_all() -> None:
    """The one cleanup failure that is a refusal rather than a degrade.

    Every other way the cleanup can fail ends in the raw text and a line saying
    so, because the user's sentence is worth more than the tidying. Not this
    one: raw text from the key that was asked to clean it is the silent failure
    the credential arrangement exists to stop, and it stays stopped.
    """
    outcome, parts, _ = _run_one_cleaned_dictation(
        CleanupUnavailable(REASON, REMEDY_SETUP)
    )

    assert outcome == "no_cleanup_key"
    assert parts["presenter"].shown == []
    assert parts["delivery"].pasted == []
    assert parts["delivery"].copied == []


def test_that_dictation_takes_the_sign_down_on_its_way_out(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The one place the overlay and the missing key meet (GitHub issue #61).

    A cleaned dictation refused for want of a key ends with nothing delivered,
    so it leaves through the branch that tells the presenter the dictation
    ended — and the sign saying *Transcribing* comes down.  Nobody designed
    that meeting; it fell out of #59 and #33 landing together, and #33's
    closing comment records it as correct so a later reader does not remove it
    as an accident.

    Nothing tested it.  :func:`tersio.pipeline.process` catches everything
    around that call, deliberately, so that a presenter falling over cannot
    cost a dictation — which means dropping the call would leave every test
    green and the sign up for ever on a dictation refused seconds earlier.
    This is the test that goes red instead.
    """
    with caplog.at_level("ERROR", logger="tersio.pipeline"):
        outcome, parts, _ = _run_one_cleaned_dictation(
            CleanupUnavailable(REASON, REMEDY_SETUP)
        )

    assert outcome == "no_cleanup_key"
    assert parts["presenter"].states == ["ended"]
    assert parts["presenter"].shown == [], "nothing was delivered, so nothing was shown"
    # The catch is what hid the hole for as long as it was there, so the test
    # watches it as well as the call: a fake that loses a method again is a
    # swallowed line in the log rather than a failure of its own.
    assert "could not be told the dictation ended" not in caplog.text


def test_that_dictation_says_what_is_wrong_and_what_to_do_exactly_once() -> None:
    outcome, parts, _ = _run_one_cleaned_dictation(
        CleanupUnavailable(REASON, REMEDY_SETUP)
    )

    assert outcome == "no_cleanup_key"
    assert parts["notifier"].said == [
        CleanupUnavailable(REASON, REMEDY_SETUP).dictation_notice
    ]


def test_the_log_keeps_the_reason_the_card_had_no_room_for() -> None:
    """The card is one line; the diagnosis goes where a reading can find it."""
    _, _, written = _run_one_cleaned_dictation(
        CleanupUnavailable(REASON, REMEDY_SETUP)
    )

    assert written[0]["outcome"] == "no_cleanup_key"
    assert written[0]["fallback_reason"] == REASON
    assert written[0]["cleaned_text"] is None
    # The transcription is kept even though nothing was delivered: the words
    # were spoken, and the audio beside them is what makes the dictation
    # recoverable rather than something the user has to say again from memory.
    assert written[0]["raw_text"] == "öh det här är en mening"


def test_raw_mode_is_untouched_by_a_missing_key() -> None:
    """It needs no key and no network, and that is the whole point of #59."""
    written: list[dict] = []

    def write_entry(**entry: object) -> str:
        _WRITE_ENTRY_SIGNATURE.bind(**entry)
        written.append(dict(entry))
        return "stamp-1"

    presenter = FakePresenter()
    notifier = FakeNotifier()
    outcome = asyncio.run(
        pipeline.process(
            np.full(16000, 0.3, dtype=np.float32),
            pipeline.MODE_RAW,
            cfg=Config._defaults(),
            profile=default_profile(),
            transcriber=FakeTranscriber(),
            cleaner=CleanupUnavailable(REASON, REMEDY_SETUP),
            presenter=presenter,
            delivery=FakeDelivery(),
            notifier=notifier,
            write_entry=write_entry,
            keep_audio=lambda *a, **k: None,  # noqa: ARG005
        )
    )

    assert outcome == "pasted_raw"
    assert [d.text for d in presenter.shown] == ["öh det här är en mening"]
    assert notifier.said == [], "a working raw dictation says nothing"


# ---------------------------------------------------------------------------
# Starting up without a key
# ---------------------------------------------------------------------------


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


class _FakeStartable:
    """A Delivery that takes the keyboard without asking anybody."""

    async def start(self) -> None:
        return None


class FakeBus:
    def __init__(self) -> None:
        self.disconnected = False

    def disconnect(self) -> None:
        self.disconnected = True

    async def request_name(self, name, flags=0):  # noqa: ANN001, ANN201
        """Answer the single-instance claim as the only Tersio (issue #11).

        Without this the run took the unknown-answer road through
        ``single_instance.claim`` and logged a warning nothing asserted on
        (wave review of c021483..HEAD, 2026-08-27) — the ordinary road is what
        these tests mean to drive.
        """
        from dbus_fast import RequestNameReply

        return RequestNameReply.PRIMARY_OWNER


def _start_up_with_no_key(monkeypatch: pytest.MonkeyPatch) -> FakeNotifier:
    """Take :func:`tersio.daemon.run` as far as the hotkeys, then stop it.

    Everything the desktop supplies is replaced.  The hotkey listener is what
    fails, because it is the last step of the start-up — so the run passes the
    point where the card is raised and then ends on its own, rather than
    waiting on the event that keeps the real Tersio alive.  (The notifier
    itself exists much earlier since GitHub issue #54 moved it above the
    startup prune.)
    """
    notifier = FakeNotifier()

    def refuse(_cfg):  # noqa: ANN001, ANN202
        raise CredentialError(REASON)

    class FailingListener:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        async def start(self) -> None:
            raise PortalError("no shortcuts here")

    async def fake_session_bus():  # noqa: ANN202
        return FakeBus()

    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(daemon, "CleanupSource", source_from(refuse))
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
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: notifier)
    monkeypatch.setattr(PARTS, "focus", lambda _bus: FakeFocusGuard())
    monkeypatch.setattr(daemon, "PastingPresenter", lambda **_: FakePresenter())
    # `run()` wraps the presenter in the overlay, and building the overlay
    # imports GTK and starts a thread to hold a real window.  Every other
    # collaborator above is replaced for the same reason: no test in this
    # repository reaches the desktop, and this is the first test that takes
    # `run()` past the line where the wrapping happens.  Handing the inner
    # presenter straight back is what `tersio.overlay.wrap` does anyway on a
    # machine that cannot draw, so nothing about the start-up under test
    # changes.
    monkeypatch.setattr(daemon.overlay, "wrap", lambda inner, **_: inner)
    # And the box, for exactly the same reason (GitHub issue #41). It is the
    # presenter `run()` builds by default now, and building it opens a second
    # GTK window — on this machine successfully, because all three system
    # packages are installed. `tests/test_box.py` is what makes forgetting this
    # a failure rather than a window.
    monkeypatch.setattr(daemon.box, "build", lambda **_: FakePresenter())
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )
    monkeypatch.setattr(PARTS, "listener", FailingListener)
    return notifier


def test_the_daemon_starts_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reversal itself: a missing key no longer ends the program.

    Start-up gets past the credential check, past both model loads and all the
    way to the hotkeys — which is where this test stops it, on a portal that
    refuses.  Before #59 it never got past the first of those.
    """
    _start_up_with_no_key(monkeypatch)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE


def test_starting_without_a_key_raises_a_card_that_does_not_expire(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The route this condition has to the screen while there is no tray icon.

    An ordinary card is gone in six seconds and the condition lasts the whole
    run, so it has to be one that stays — ``stay`` rather than ``say``.  The
    tray icon that will carry it properly is GitHub issue #43, which waits on
    #39; this is what works with neither.
    """
    notifier = _start_up_with_no_key(monkeypatch)

    asyncio.run(daemon.run())

    assert notifier.stayed == [
        CleanupUnavailable(REASON, REMEDY_SETUP).startup_notice
    ]
    assert notifier.said == [], "an ordinary card would be gone before it is read"


def test_a_key_that_is_present_raises_no_card_at_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing changes for the ordinary start.  Tersio says nothing at all."""
    notifier = _start_up_with_no_key(monkeypatch)
    monkeypatch.setattr(daemon, "CleanupSource", always())

    asyncio.run(daemon.run())

    assert notifier.stayed == []
    assert notifier.said == []
