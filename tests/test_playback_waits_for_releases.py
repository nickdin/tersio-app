"""Ticket #590: a recording started from the History waits until every earlier
recording has stopped sounding.

The real :class:`tersio.playback.Playback` runs on its real threads over a card
of this file's own, whose first recording's ``stop()`` waits for an event, as a
real card's waits for its pending buffers.  Each recording has a sample rate of
its own, which is how the card tells them apart.

A "has not happened" is asked of an event with a bounded wait; "never happens" is
asked after every thread of the player's has ended.
"""
from __future__ import annotations

import logging
import threading
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from tersio import playback, sounds
from tersio.playback import Playback

RATES = {"a": 8000, "b": 16000, "c": 22050}

#: The longest a thing that should happen is waited for.
BOUND = 10.0
#: How long a thing that should not happen is given to happen.
NOT_YET = 1.0


class _Stream:
    def __init__(self, card: "_Card", name: str) -> None:
        self._card = card
        self.name = name

    def start(self) -> None:
        self._card.start_order.append(self.name)
        self._card.started[self.name].set()

    def stop(self) -> None:
        if self.name == "a":
            self._card.a_stopping.set()
            self._card.let_a_stop.wait(60)

    def close(self) -> None:
        pass


class _Card:
    """Stands where ``sounddevice`` is."""

    class CallbackStop(Exception):  # noqa: N818 — sounddevice's name
        pass

    def __init__(self) -> None:
        #: The recordings a stream was constructed for, in order.
        self.constructed: "list[str]" = []
        self.start_order: "list[str]" = []
        self.started = {name: threading.Event() for name in RATES}
        self.a_stopping = threading.Event()
        self.let_a_stop = threading.Event()
        #: With ``hold_opening``, ``OutputStream`` waits for ``let_open``.
        self.hold_opening = False
        self.opening = threading.Event()
        self.let_open = threading.Event()

    def OutputStream(self, *, samplerate: int, **_kwargs: object) -> _Stream:  # noqa: N802
        name = next(name for name, rate in RATES.items() if rate == samplerate)
        self.opening.set()
        if self.hold_opening:
            self.let_open.wait(60)
        self.constructed.append(name)
        return _Stream(self, name)


def _join_the_players_threads() -> None:
    for thread in threading.enumerate():
        if thread.name == "tersio-playback":
            thread.join(BOUND)
            assert not thread.is_alive(), "a thread of the player's never ended"


@pytest.fixture
def card(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    made = _Card()
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: made)
    # Longer than any wait in this file, so a busy machine cannot run the bound
    # out under a test that is not about it.
    monkeypatch.setattr(playback, "_STOP_WAIT_SECONDS", 30.0)
    yield made
    made.let_a_stop.set()
    made.let_open.set()
    _join_the_players_threads()


@pytest.fixture
def play(tmp_path: Path) -> "Callable[[Playback, str], None]":
    """``Playback.play`` of recording *name*, on a thread standing for the GTK
    thread; fails if the call itself does not return."""

    def press(player: Playback, name: str) -> None:
        path = tmp_path / f"{name}.wav"
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATES[name])
            out.writeframes(np.arange(100, dtype="<i2").tobytes())
        pressed = threading.Thread(
            target=player.play, args=(name, path, lambda *_: None), daemon=True
        )
        pressed.start()
        pressed.join(BOUND)
        assert not pressed.is_alive(), "play waited on its caller's thread"

    return press


def _play_a_and_stop_it(card: _Card, play, player: Playback) -> None:  # noqa: ANN001
    """A sounds, and the drawing's *Stop* has begun a stop the card is still in."""
    play(player, "a")
    assert card.started["a"].wait(BOUND)
    player.stop(wait=False)
    assert card.a_stopping.wait(BOUND)


def test_play_after_a_stop_starts_only_when_the_stopped_recording_has_stopped(
    card: _Card, play  # noqa: ANN001
) -> None:
    """Break it forbids: a ``play`` that waits only for the recording it replaces
    itself.  After *Stop* there is none, so B would start over A's tail."""
    player = Playback()
    _play_a_and_stop_it(card, play, player)

    play(player, "b")

    assert not card.started["b"].wait(NOT_YET), "B started while A was still stopping"
    card.let_a_stop.set()
    assert card.started["b"].wait(BOUND), "B never started"


def test_a_third_play_waits_for_the_first_recordings_stop_and_the_second_never_starts(
    card: _Card, play  # noqa: ANN001
) -> None:
    """Break it forbids: C waiting only for B, which it replaced and which has no
    stream, while B's thread is still stopping A."""
    player = Playback()
    play(player, "a")
    assert card.started["a"].wait(BOUND)
    play(player, "b")
    assert card.a_stopping.wait(BOUND)

    play(player, "c")

    assert not card.started["c"].wait(NOT_YET), "C started while A was still stopping"
    assert card.start_order == ["a"]
    card.let_a_stop.set()
    assert card.started["c"].wait(BOUND), "C never started"
    _join_the_players_threads()
    assert card.start_order == ["a", "c"]


def test_a_recording_the_dictation_stops_while_it_waits_opens_no_stream(
    card: _Card, play  # noqa: ANN001
) -> None:
    """Break it forbids: a run opened after its wait although it was cancelled
    during it, which puts a stream on the card behind the dictation's back."""
    player = Playback()
    _play_a_and_stop_it(card, play, player)
    play(player, "b")
    cancelled = threading.Event()
    player.watch(cancelled.set)  # told once B has been cancelled
    dictation = threading.Thread(target=player.stop, daemon=True)

    dictation.start()
    assert cancelled.wait(BOUND)
    card.let_a_stop.set()

    dictation.join(BOUND)
    assert not dictation.is_alive(), "the dictation's stop never returned"
    _join_the_players_threads()
    assert card.constructed == ["a"], "B's stream was constructed"


def test_a_stop_that_never_finishes_is_waited_for_a_bounded_time_and_said(
    card: _Card,
    play,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Break it forbids: an unbounded wait, so one stuck stop leaves the player
    unable to play anything again; or a bound that runs out without a word."""
    monkeypatch.setattr(playback, "_STOP_WAIT_SECONDS", 0.5)
    player = Playback()
    _play_a_and_stop_it(card, play, player)

    with caplog.at_level(logging.ERROR):
        play(player, "b")
        assert card.started["b"].wait(BOUND), "B never started"

    assert not card.let_a_stop.is_set(), "A's stop was still waiting"
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert any("still stopping after 0.5 seconds" in message for message in errors), errors


def test_the_dictations_stop_does_not_wait_for_a_recording_still_being_opened(
    card: _Card, play  # noqa: ANN001
) -> None:
    """A guard.  Break it forbids: the player's work put in one queue, where the
    release of a stopped recording sits behind its own opening, so a dictation
    key waits for the card to open a stream before the microphone opens."""
    card.hold_opening = True
    player = Playback()
    play(player, "a")
    assert card.opening.wait(BOUND)
    player.stop(wait=False)
    dictation = threading.Thread(target=player.stop, daemon=True)

    dictation.start()
    dictation.join(BOUND)

    assert not dictation.is_alive(), "the dictation's stop waited for the opening"
    assert not card.let_open.is_set()
    assert card.constructed == [], "the opening was still held"


def test_a_replaced_recordings_stop_that_never_finishes_does_not_keep_the_next_from_playing(
    card: _Card,
    play,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Ticket #600.  Break it forbids: the replaced recording stopped on the new
    one's own thread with no limit, so *Play* on B while A plays never starts B
    when the card hangs in A's stop, and nothing is said."""
    monkeypatch.setattr(playback, "_STOP_WAIT_SECONDS", 0.5)
    player = Playback()
    play(player, "a")
    assert card.started["a"].wait(BOUND)

    with caplog.at_level(logging.ERROR):
        play(player, "b")
        assert card.started["b"].wait(BOUND), "B never started"

    assert card.a_stopping.is_set()
    assert not card.let_a_stop.is_set(), "A's stop was still waiting"
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert any("still stopping after 0.5 seconds" in message for message in errors), errors


def test_play_over_a_playing_recording_starts_only_when_that_one_has_stopped(
    card: _Card, play  # noqa: ANN001
) -> None:
    """Ticket #600, a guard.  Break it forbids: the new recording waiting for the
    older releases and not for the one it replaces, so B sounds over A."""
    player = Playback()
    play(player, "a")
    assert card.started["a"].wait(BOUND)

    play(player, "b")
    assert card.a_stopping.wait(BOUND)

    assert not card.started["b"].wait(NOT_YET), "B started while A was still stopping"
    card.let_a_stop.set()
    assert card.started["b"].wait(BOUND), "B never started"
