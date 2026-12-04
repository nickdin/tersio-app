"""A start that fails on a setting Tersio cannot honour says so on a card (GitHub issue #108).

Started at login there is no terminal to read a log line in, and the tray icon
is the last thing built, so a start refused above it used to leave a Tersio
that was simply not there.  The card is raised on the notifier's *stay* road
after the notifier exists and before the tray.

These tests drive ``daemon.run()`` up to the refusal.  The refusal under test
is the real one — the real ``RoutedTranscriber`` checks ``allowed_languages``
before it loads anything — so no model is read and nothing is downloaded.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from cleanupsources import always
from tersio import daemon
from tersio.config import Config
from tersio.transcribe import TranscriberError


class _Bus:
    def disconnect(self) -> None:
        pass


class _Notifier:
    """A notifier that answers the whole surface and keeps a shared timeline."""

    def __init__(self, events: list[str], stay_fails: bool = False) -> None:
        self.events = events
        self.stayed: list[str] = []
        self._stay_fails = stay_fails

    async def start(self) -> None:
        self.events.append("notifier started")

    async def say(self, message: str) -> None:
        self.events.append(f"said: {message}")

    async def stay(self, message: str) -> None:
        if self._stay_fails:
            raise RuntimeError("the notification service is gone")
        self.stayed.append(message)
        self.events.append(f"card: {message}")


def _start_up(
    monkeypatch: pytest.MonkeyPatch,
    events: list[str],
    *,
    allowed_languages: list[str],
    stay_fails: bool = False,
    transcriber: object | None = None,
) -> tuple[int, _Notifier]:
    """Run ``daemon.run()`` with a config asking for *allowed_languages*.

    *transcriber*, when given, replaces ``RoutedTranscriber``; otherwise the
    real one runs and does its own checking.
    """
    notifier = _Notifier(events, stay_fails=stay_fails)

    async def this_bus() -> _Bus:
        return _Bus()

    def this_config(cls: type, *_args: object) -> Config:  # noqa: ARG001
        cfg = Config._defaults()
        cfg.allowed_languages = allowed_languages
        return cfg

    def tray_built(*_args: object, **_kwargs: object) -> None:
        events.append("tray built")
        raise AssertionError("the tray must not be built by a refused start")

    monkeypatch.setattr(daemon, "session_bus", this_bus)
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: notifier)
    monkeypatch.setattr(daemon.Config, "load", classmethod(this_config))
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon.tray, "build", tray_built)
    if transcriber is not None:
        monkeypatch.setattr(daemon, "RoutedTranscriber", transcriber)
    return asyncio.run(daemon.run()), notifier


def test_a_language_code_whisper_does_not_know_raises_a_card_that_stays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    status, notifier = _start_up(monkeypatch, events, allowed_languages=["sv", "zz"])

    assert status == daemon.EXIT_FAILURE, "the refusal itself is unchanged"
    assert len(notifier.stayed) == 1
    card = notifier.stayed[0]
    assert "allowed_languages" in card, "the card names the setting"
    assert "'zz'" in card, "the card names the value that was refused"
    assert "did not start" in card
    # After the notifier can speak, and the tray was never reached.
    assert events[0] == "notifier started"
    assert events[-1] == f"card: {card}"
    assert "tray built" not in events


def test_a_card_that_cannot_be_raised_never_swallows_the_original_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        status, notifier = _start_up(
            monkeypatch, [], allowed_languages=["zz"], stay_fails=True
        )

    assert status == daemon.EXIT_FAILURE
    assert notifier.stayed == []
    # The refusal is still in the log, in its own words, and the failed card
    # is a second line beside it rather than a replacement.
    assert "allowed_languages names 'zz'" in caplog.text
    assert "could not put the refusal on screen" in caplog.text


def test_a_load_failure_that_is_not_a_setting_raises_no_second_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The boundary of the class: only a refused *setting* gets this card.

    A model that will not download already has its own card (GitHub issue
    #138), and a broken cache is not something the user typed.
    """

    def cannot_load(**_kwargs: object) -> object:
        raise TranscriberError("the Swedish model ('x') could not be loaded: broken")

    status, notifier = _start_up(
        monkeypatch, [], allowed_languages=[], transcriber=cannot_load
    )

    assert status == daemon.EXIT_FAILURE
    assert notifier.stayed == []
