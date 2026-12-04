"""Fixes to the model-fetch card found by wave 3's reviews (GitHub issue #138).

Findings #187, #188, #189 and #192 are all against ``tersio/fetchcard.py`` and
the fetch reporter in ``tersio/transcribe.py``; ``tests/test_model_fetch_card.py``
holds the tests of the original ticket and is not edited.
"""

from __future__ import annotations

import asyncio
import threading
import time

import pytest
from test_model_fetch_card import (
    MODEL,
    CardNotifier,
    FakeWhisperModel,
    _cache_miss_is_recognised,  # noqa: F401 — the autouse fixture the fake needs
)

from tersio.fetchcard import CardFetchReporter
from tersio.transcribe import Transcriber, TranscriberError, fetches_reported_to


def _on_a_loop_thread():  # noqa: ANN202
    """A running event loop on its own thread, and how to stop it."""
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()

    def stop() -> None:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=5)
        loop.close()

    return loop, stop


# ---------------------------------------------------------------------------
# Finding #192 — a card that is slow to send is cancelled, never closed
# ---------------------------------------------------------------------------


class SlowNotifier:
    """A notifier whose ``stay`` outlasts the reporter's wait, and says how it ended."""

    def __init__(self) -> None:
        self.ended_with: list[str] = []
        self.started = threading.Event()

    async def start(self) -> None: ...

    async def say(self, message: str) -> None: ...

    async def stay(self, message: str) -> None:
        self.started.set()
        try:
            await asyncio.sleep(30)
        except BaseException as exc:  # noqa: BLE001 — recording how it ended is the test
            self.ended_with.append(type(exc).__name__)
            raise


def test_a_card_that_outlasts_the_wait_is_cancelled_on_the_loop_not_closed_from_the_worker() -> None:
    loop, stop = _on_a_loop_thread()
    try:
        notifier = SlowNotifier()
        reporter = CardFetchReporter(notifier, loop, wait_s=0.2)  # type: ignore[arg-type]
        reporter.fetching("some/model")
        deadline = time.monotonic() + 5
        while not notifier.ended_with and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        stop()
    assert notifier.started.is_set()
    assert notifier.ended_with == ["CancelledError"]


# ---------------------------------------------------------------------------
# Finding #188 — the card is in addition to the log line, never instead of it
# ---------------------------------------------------------------------------


def test_each_step_of_a_download_still_leaves_its_log_line_beside_the_card(
    caplog: pytest.LogCaptureFixture,
) -> None:
    loop, stop = _on_a_loop_thread()
    try:
        reporter = CardFetchReporter(CardNotifier(), loop)  # type: ignore[arg-type]
        with caplog.at_level("INFO"), fetches_reported_to(reporter):
            Transcriber._load(FakeWhisperModel(cached=False), MODEL, "cpu", "int8")
            with pytest.raises(TranscriberError):
                Transcriber._load(
                    FakeWhisperModel(cached=False, download_fails=True),
                    "other/model",
                    "cpu",
                    "int8",
                )
    finally:
        stop()
    lines = [(r.levelname, r.getMessage()) for r in caplog.records]
    assert any(
        level == "WARNING" and MODEL in text and "downloading it" in text
        for level, text in lines
    ), "the start of a download is a WARNING line, as it was before the card existed"
    assert any(
        level == "INFO" and MODEL in text and "is downloaded" in text
        for level, text in lines
    )
    assert any(
        level == "ERROR" and "other/model" in text and "404 Client Error" in text
        for level, text in lines
    )


# ---------------------------------------------------------------------------
# Finding #187 — the downloading card comes down when the download has ended
# ---------------------------------------------------------------------------


class NumberingNotifier:
    """A notifier that hands out card ids the way the real one does."""

    def __init__(self) -> None:
        self.next_id = 10
        self.stayed: list[tuple[int, str]] = []

    async def start(self) -> None: ...

    async def say(self, message: str) -> None: ...

    async def stay(self, message: str) -> int:
        self.next_id += 1
        self.stayed.append((self.next_id, message))
        return self.next_id


class RecordingCloser:
    def __init__(self) -> None:
        self.closed: list[int] = []

    async def close(self, card_id: int) -> None:
        self.closed.append(card_id)


def _reporter(loop, notifier, closer) -> CardFetchReporter:  # noqa: ANN001
    return CardFetchReporter(notifier, loop, close_card=closer.close)  # type: ignore[arg-type]


def test_the_downloading_card_comes_down_when_the_download_is_done() -> None:
    loop, stop = _on_a_loop_thread()
    try:
        notifier, closer = NumberingNotifier(), RecordingCloser()
        reporter = _reporter(loop, notifier, closer)
        reporter.fetching(MODEL)
        downloading_id = notifier.stayed[0][0]
        reporter.fetched(MODEL)
    finally:
        stop()
    assert closer.closed == [downloading_id]
    assert len(notifier.stayed) == 2, "the done card is still raised"


def test_the_downloading_card_comes_down_when_the_download_failed() -> None:
    loop, stop = _on_a_loop_thread()
    try:
        notifier, closer = NumberingNotifier(), RecordingCloser()
        reporter = _reporter(loop, notifier, closer)
        reporter.fetching(MODEL)
        downloading_id = notifier.stayed[0][0]
        reporter.failed(MODEL, "no route to host")
    finally:
        stop()
    assert closer.closed == [downloading_id]


def test_only_the_downloading_card_comes_down_never_another_stay_card() -> None:
    """The missing-key card and the missing-hotkey card are ``stay`` cards too."""
    loop, stop = _on_a_loop_thread()
    try:
        notifier, closer = NumberingNotifier(), RecordingCloser()
        asyncio.run_coroutine_threadsafe(notifier.stay("no cleanup key"), loop).result(5)
        unrelated_id = notifier.stayed[0][0]
        reporter = _reporter(loop, notifier, closer)
        reporter.fetching(MODEL)
        downloading_id = notifier.stayed[1][0]
        reporter.fetched(MODEL)
        reporter.fetched(MODEL)  # nothing left of ours to close
    finally:
        stop()
    assert closer.closed == [downloading_id]
    assert unrelated_id not in closer.closed


def test_a_second_download_closes_its_own_card_and_not_the_first_ones_twice() -> None:
    loop, stop = _on_a_loop_thread()
    try:
        notifier, closer = NumberingNotifier(), RecordingCloser()
        reporter = _reporter(loop, notifier, closer)
        reporter.fetching("first/model")
        first = notifier.stayed[-1][0]
        reporter.fetched("first/model")
        reporter.fetching("second/model")
        second = notifier.stayed[-1][0]
        reporter.fetched("second/model")
    finally:
        stop()
    assert closer.closed == [first, second]


def test_a_card_that_would_not_send_leaves_nothing_to_close_and_costs_nothing() -> None:
    """A notifier answering no id (the service refused) means no close, no error."""
    loop, stop = _on_a_loop_thread()
    try:
        notifier, closer = CardNotifier(), RecordingCloser()  # its ``stay`` returns None
        reporter = _reporter(loop, notifier, closer)
        reporter.fetching(MODEL)
        reporter.fetched(MODEL)
    finally:
        stop()
    assert closer.closed == []


def test_the_real_notifier_hands_back_the_id_and_the_closer_closes_that_card() -> None:
    from test_notify import FakeBus, FakeReply

    from tersio.notify import CardCloser, Notifier

    bus = FakeBus(replies=[FakeReply([42]), FakeReply([])])
    card_id = asyncio.run(Notifier(bus).stay("Downloading"))
    assert card_id == 42
    asyncio.run(CardCloser(bus).close(card_id))
    assert bus.calls[1].member == "CloseNotification"
    assert bus.calls[1].body == [42]


def test_a_closer_that_fails_never_raises(caplog: pytest.LogCaptureFixture) -> None:
    from test_notify import FakeBus

    from tersio.notify import CardCloser

    with caplog.at_level("WARNING"):
        asyncio.run(CardCloser(FakeBus(error=OSError("bus gone"))).close(5))
    assert "bus gone" in caplog.text


# ---------------------------------------------------------------------------
# Finding #189 — start-up tests that can fail
# ---------------------------------------------------------------------------
#
# The two start-up tests of ``test_model_fetch_card.py`` replace
# ``RoutedTranscriber`` with a stub that calls ``Transcriber._load`` itself, so
# they would pass if the real chain loaded on a thread the reporter does not
# reach, and the no-card one would pass if the daemon never installed the
# reporter.  These keep the real ``RoutedTranscriber`` and the real
# ``Transcriber``, fake only ``WhisperModel`` — the point where the download
# happens — and run start-up on to the hotkeys, where it ends.


def _start_up_through_the_real_transcribers(
    monkeypatch: pytest.MonkeyPatch, whisper: FakeWhisperModel
) -> CardNotifier:
    from cleanupsources import always
    from test_no_cleanup_key import _start_up_with_no_key

    from tersio import daemon
    from tersio.route import RoutedTranscriber

    _start_up_with_no_key(monkeypatch)  # replaces every desktop collaborator
    notifier = CardNotifier()
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: notifier)
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", RoutedTranscriber)
    monkeypatch.setattr("faster_whisper.WhisperModel", whisper)
    asyncio.run(daemon.run())
    return notifier


def test_a_missing_model_raises_its_cards_through_the_real_transcribers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The control: the same fixture as the no-card run, with the cache empty."""
    from tersio import fetchcard
    from tersio.config import Config

    cfg = Config._defaults()
    notifier = _start_up_through_the_real_transcribers(
        monkeypatch, FakeWhisperModel(cached=False)
    )
    assert notifier.stayed == [
        fetchcard.downloading_card(cfg.whisper_model_detecting),
        fetchcard.downloaded_card(cfg.whisper_model_detecting),
        fetchcard.downloading_card(cfg.whisper_model_swedish),
        fetchcard.downloaded_card(cfg.whisper_model_swedish),
    ]


def test_models_on_disk_raise_no_card_through_the_real_transcribers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    whisper = FakeWhisperModel(cached=True)
    notifier = _start_up_through_the_real_transcribers(monkeypatch, whisper)
    assert notifier.stayed == []
    assert notifier.said == []
    assert len(whisper.events) == 2, "both models were loaded, from the cache"
    assert all(event.endswith("offline=True") for event in whisper.events)
