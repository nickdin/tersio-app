"""A Whisper model missing at start is fetched and announced (GitHub issue #138).

ADR-0005: the model download is a connection Tersio makes without a key press,
so it is never silent.  (The other is the own-server check, ADR-0005's
2026-11-30 amendment.)  A log line alone reaches nobody when Tersio was
started at login; the card is what reaches the screen.

Nothing here loads or downloads a model.  ``WhisperModel`` is a stand-in that
records how it was asked, the same way ``tests/test_transcribe.py`` does, and
the start-up tests drive ``daemon.run()`` as far as the model load and stop it
there with a refusal — every card in question is raised before that.
"""

from __future__ import annotations

import asyncio
import io
import threading

import pytest

from cleanupsources import always
from tersio import daemon, fetchcard
from tersio.config import Config
from tersio.fetchcard import CardFetchReporter
from tersio.transcribe import (
    FetchReporter,
    LogFetchReporter,
    TerminalFetchReporter,
    Transcriber,
    TranscriberError,
    fetches_reported_to,
)

MODEL = "some/model"


class _NotInTheCache(Exception):
    """Stands in for huggingface_hub's ``LocalEntryNotFoundError``."""


@pytest.fixture(autouse=True)
def _cache_miss_is_recognised(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "huggingface_hub.errors.LocalEntryNotFoundError", _NotInTheCache
    )


class FakeWhisperModel:
    """A ``WhisperModel`` that is cached, or is not and downloads, or fails.

    *events* is shared with whatever else the test records into, so an order
    across two fakes can be asserted.
    """

    def __init__(
        self,
        *,
        cached: bool,
        download_fails: bool = False,
        events: list[str] | None = None,
    ) -> None:
        self.cached = cached
        self.download_fails = download_fails
        self.events = [] if events is None else events

    def __call__(self, model_size: str, **kwargs: object) -> object:
        offline = bool(kwargs.get("local_files_only"))
        self.events.append(f"load {model_size} offline={offline}")
        if offline and not self.cached:
            raise _NotInTheCache("not in the cache")
        if not offline and self.download_fails:
            raise RuntimeError("404 Client Error")
        return object()


class RecordingReporter:
    """A fetch reporter that remembers every call, in order."""

    def __init__(self, events: list[str] | None = None) -> None:
        self.events = [] if events is None else events

    def fetching(self, model_id: str) -> None:
        self.events.append(f"fetching {model_id}")

    def fetched(self, model_id: str) -> None:
        self.events.append(f"fetched {model_id}")

    def failed(self, model_id: str, reason: str) -> None:
        self.events.append(f"failed {model_id}: {reason}")


# ---------------------------------------------------------------------------
# The reporter seam: what the download tells whoever is listening
# ---------------------------------------------------------------------------


def test_a_fake_reporter_sees_the_model_and_the_finished_state() -> None:
    reporter = RecordingReporter()
    with fetches_reported_to(reporter):
        Transcriber._load(FakeWhisperModel(cached=False), MODEL, "cpu", "int8")
    assert reporter.events == [f"fetching {MODEL}", f"fetched {MODEL}"]


def test_a_cached_model_reaches_no_reporter() -> None:
    reporter = RecordingReporter()
    with fetches_reported_to(reporter):
        Transcriber._load(FakeWhisperModel(cached=True), MODEL, "cpu", "int8")
    assert reporter.events == []


def test_a_failed_download_is_reported_with_its_reason_and_still_raises() -> None:
    reporter = RecordingReporter()
    with fetches_reported_to(reporter), pytest.raises(TranscriberError):
        Transcriber._load(
            FakeWhisperModel(cached=False, download_fails=True),
            MODEL,
            "cpu",
            "int8",
        )
    assert reporter.events == [
        f"fetching {MODEL}",
        f"failed {MODEL}: 404 Client Error",
    ]


def test_the_reporter_is_told_before_the_download_is_asked_for() -> None:
    """*Before* is the ticket's word: the news is out ahead of the first byte."""
    events: list[str] = []
    reporter = RecordingReporter(events)
    with fetches_reported_to(reporter):
        Transcriber._load(
            FakeWhisperModel(cached=False, events=events), MODEL, "cpu", "int8"
        )
    assert events == [
        f"load {MODEL} offline=True",
        f"fetching {MODEL}",
        f"load {MODEL} offline=False",
        f"fetched {MODEL}",
    ]


def test_a_reporter_that_raises_never_costs_the_model(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Broken(RecordingReporter):
        def fetching(self, model_id: str) -> None:
            raise RuntimeError("the card service is down")

    with fetches_reported_to(Broken()), caplog.at_level("ERROR"):
        Transcriber._load(FakeWhisperModel(cached=False), MODEL, "cpu", "int8")
    assert "the card service is down" in caplog.text


def test_outside_any_context_the_log_says_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("INFO"):
        Transcriber._load(FakeWhisperModel(cached=False), MODEL, "cpu", "int8")
    assert "not in the local cache" in caplog.text
    assert "is downloaded" in caplog.text


def test_the_context_ends_when_its_block_does() -> None:
    reporter = RecordingReporter()
    with fetches_reported_to(reporter):
        pass
    Transcriber._load(FakeWhisperModel(cached=False), MODEL, "cpu", "int8")
    assert reporter.events == []


def test_the_terminal_reporter_needs_no_notifier_and_says_each_state() -> None:
    """What #141's install script calls: no loop, no bus, just a stream."""
    stream = io.StringIO()
    with fetches_reported_to(TerminalFetchReporter(stream)):
        Transcriber._load(FakeWhisperModel(cached=False), MODEL, "cpu", "int8")
    lines = stream.getvalue().splitlines()
    assert len(lines) == 2
    assert MODEL in lines[0] and "Downloading" in lines[0]
    assert MODEL in lines[1] and "downloaded" in lines[1]


def test_every_reporter_tersio_ships_answers_the_whole_surface() -> None:
    names = [n for n in vars(FetchReporter) if not n.startswith("_")]
    assert sorted(names) == ["failed", "fetched", "fetching"]
    for cls in (LogFetchReporter, TerminalFetchReporter, CardFetchReporter):
        for name in names:
            assert callable(getattr(cls, name, None)), f"{cls.__name__}.{name}"


# ---------------------------------------------------------------------------
# The card reporter, alone
# ---------------------------------------------------------------------------


class CardNotifier:
    """A notifier that answers the whole surface and remembers every card.

    All three methods, always: callers catch whatever a notifier throws, so a
    fake that lost one would swallow an ``AttributeError`` and report success
    (``CLAUDE.md`` § Tests, issues #61 and #71).
    """

    def __init__(self, events: list[str] | None = None) -> None:
        self.events = [] if events is None else events
        self.starts = 0
        self.said: list[str] = []
        self.stayed: list[str] = []

    async def start(self) -> None:
        self.starts += 1

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.stayed.append(message)
        self.events.append(f"card: {message}")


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


def test_the_card_reporter_puts_each_state_on_a_card_that_stays() -> None:
    loop, stop = _on_a_loop_thread()
    try:
        notifier = CardNotifier()
        reporter = CardFetchReporter(notifier, loop)  # type: ignore[arg-type]
        reporter.fetching(MODEL)
        reporter.fetched(MODEL)
        reporter.failed("other/model", "no route to host")
    finally:
        stop()
    assert notifier.stayed == [
        fetchcard.downloading_card(MODEL),
        fetchcard.downloaded_card(MODEL),
        fetchcard.failed_card("other/model", "no route to host"),
    ]
    assert notifier.said == []
    assert MODEL in notifier.stayed[0] and MODEL in notifier.stayed[1]
    assert "no route to host" in notifier.stayed[2]


def test_a_card_that_cannot_be_raised_is_a_log_line_and_not_an_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    loop = asyncio.new_event_loop()
    loop.close()  # a loop that is gone: the crossing refuses
    reporter = CardFetchReporter(CardNotifier(), loop)  # type: ignore[arg-type]
    with caplog.at_level("WARNING"):
        reporter.fetching(MODEL)
    assert "could not put" in caplog.text


# ---------------------------------------------------------------------------
# Start-up, through daemon.run()
# ---------------------------------------------------------------------------


class _Bus:
    def disconnect(self) -> None:
        pass


def _start_up(
    monkeypatch: pytest.MonkeyPatch, whisper: FakeWhisperModel, notifier: CardNotifier
) -> int:
    """Run start-up to the model load, with *whisper* as the cache's state.

    The stand-in for ``RoutedTranscriber`` loads two models through the real
    ``Transcriber._load`` — so the real decision about *when* to say a download
    runs — and then refuses, which stops start-up there.  Both cards are raised
    before that point.
    """

    def two_models(**_kwargs: object) -> object:
        for model_id in ("detecting/model", "swedish/model"):
            Transcriber._load(whisper, model_id, "cpu", "int8")
        raise TranscriberError("stopping here: nothing after the load is under test")

    async def this_bus() -> _Bus:
        return _Bus()

    monkeypatch.setattr(daemon, "session_bus", this_bus)
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: notifier)
    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", two_models)
    return asyncio.run(daemon.run())


def test_start_up_raises_a_card_naming_the_model_before_the_load_and_one_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    notifier = CardNotifier(events)
    whisper = FakeWhisperModel(cached=False, events=events)

    assert _start_up(monkeypatch, whisper, notifier) == daemon.EXIT_FAILURE

    assert events[:4] == [
        "load detecting/model offline=True",
        f"card: {fetchcard.downloading_card('detecting/model')}",
        "load detecting/model offline=False",
        f"card: {fetchcard.downloaded_card('detecting/model')}",
    ], "the card naming the model must be out before the download is asked for"
    # The second model is missing too and gets its own pair.
    assert notifier.stayed[2:] == [
        fetchcard.downloading_card("swedish/model"),
        fetchcard.downloaded_card("swedish/model"),
    ]


def test_start_up_with_both_models_present_raises_no_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notifier = CardNotifier()

    _start_up(monkeypatch, FakeWhisperModel(cached=True), notifier)

    assert notifier.stayed == []
    assert notifier.said == []


def test_a_download_that_fails_at_start_up_says_so_on_a_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notifier = CardNotifier()
    whisper = FakeWhisperModel(cached=False, download_fails=True)

    def two_models(**_kwargs: object) -> object:
        Transcriber._load(whisper, "detecting/model", "cpu", "int8")
        raise AssertionError("unreachable: the download failed")

    async def this_bus() -> _Bus:
        return _Bus()

    monkeypatch.setattr(daemon, "session_bus", this_bus)
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: notifier)
    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", two_models)

    assert asyncio.run(daemon.run()) == daemon.EXIT_FAILURE

    assert notifier.stayed == [
        fetchcard.downloading_card("detecting/model"),
        fetchcard.failed_card("detecting/model", "404 Client Error"),
    ]


def test_the_models_are_loaded_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A load that blocks the loop could not send the card it is announcing."""
    seen: dict[str, bool] = {}

    def two_models(**_kwargs: object) -> object:
        try:
            asyncio.get_running_loop()
            seen["on_the_loop"] = True
        except RuntimeError:
            seen["on_the_loop"] = False
        raise TranscriberError("stopping here")

    async def this_bus() -> _Bus:
        return _Bus()

    monkeypatch.setattr(daemon, "session_bus", this_bus)
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: CardNotifier())
    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: Config._defaults())  # noqa: ARG005
    )
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon, "RoutedTranscriber", two_models)

    asyncio.run(daemon.run())

    assert seen == {"on_the_loop": False}

