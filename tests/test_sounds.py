"""The start and stop sounds (GitHub issue #31).

Two short tones that say, eyes-free, that the microphone really opened and
that the recording really ended.  Nothing here touches a sound card: the
module's import seam is pointed at a stub for the whole suite by
``conftest.py``, and the tests that need to see a play replace it again with
a recorder of calls.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

import numpy as np
import pytest

from tersio import sounds


def _zero_crossings(samples: np.ndarray) -> int:
    """How often the waveform crosses zero — twice per cycle, so a pitch."""
    signs = np.sign(samples)
    signs[signs == 0] = 1
    return int(np.count_nonzero(np.diff(signs)))


def _halves(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    middle = len(samples) // 2
    return samples[:middle], samples[middle:]


# ---------------------------------------------------------------------------
# The tones themselves
# ---------------------------------------------------------------------------

def test_both_tones_are_short_and_quiet() -> None:
    """Criterion 3: under 200 ms each, and quiet enough not to startle.

    The ceiling on loudness is a peak of 0.3 on a scale where 1.0 is the
    loudest a sound card can play — a quarter of full scale is a clearly
    audible click on a laptop speaker and not a jolt in headphones.
    """
    for tone in (sounds.START_TONE, sounds.STOP_TONE):
        assert tone.dtype == np.float32
        assert tone.ndim == 1
        assert len(tone) / sounds.SAMPLE_RATE < 0.2
        assert float(np.abs(tone).max()) <= 0.3


def test_the_start_tone_rises_and_the_stop_tone_falls() -> None:
    """Criterion 3: distinguishable eyes-free.

    Pitch is counted rather than read off a constant, so the test cannot pass
    by construction: the second half of the start tone crosses zero more often
    than its first, and the stop tone the other way round.
    """
    first, second = _halves(sounds.START_TONE)
    assert _zero_crossings(second) > _zero_crossings(first)

    first, second = _halves(sounds.STOP_TONE)
    assert _zero_crossings(second) < _zero_crossings(first)


def test_the_tones_start_and_end_at_silence() -> None:
    """A note that starts or ends at full amplitude clicks; every note is faded.

    Each tone is two notes joined end to end, so each note's first and last
    millisecond is held against a quarter of the peak of its middle half.  (The
    very first sample says nothing: it is ``sin(0)``.)  Red under either break
    in ``sounds._note``: deleting the fade-in line (``envelope[:fade] = ...``)
    or deleting the fade-out line (``envelope[-fade:] = ...``).
    """
    note = int(sounds.SAMPLE_RATE * sounds.NOTE_S)
    edge = int(sounds.SAMPLE_RATE * 0.001)
    for tone in (sounds.START_TONE, sounds.STOP_TONE):
        assert len(tone) == 2 * note
        for start in (0, note):
            samples = np.abs(tone[start:start + note].astype(np.float64))
            middle = samples[note // 4: note - note // 4].max()
            assert middle > 0
            assert samples[:edge].max() < middle / 4
            assert samples[-edge:].max() < middle / 4


# ---------------------------------------------------------------------------
# Playing them
# ---------------------------------------------------------------------------

class _FaintStream:
    """A stand-in for ``sounddevice.OutputStream`` that remembers its life."""

    def __init__(self, card: "_CountingCard", **kwargs: object) -> None:
        self._card = card
        self.kwargs = kwargs
        card.streams.append(self)

    def start(self) -> None:
        self._card.events.append("open")

    def stop(self) -> None:
        pass

    def close(self) -> None:
        self._card.events.append("close")


class _CountingCard:
    """A stand-in for the ``sounddevice`` module that remembers each play,
    and each faint stream opened and closed, in one ordered list."""

    def __init__(
        self, error: Exception | None = None, stream_error: Exception | None = None,
    ) -> None:
        self.plays: list[tuple[np.ndarray, int]] = []
        self.events: list[str] = []
        self.streams: list[_FaintStream] = []
        self._error = error
        self._stream_error = stream_error

    def play(self, data: np.ndarray, samplerate: int) -> None:
        if self._error is not None:
            raise self._error
        self.plays.append((data, samplerate))
        self.events.append("start tone" if data is sounds.START_TONE else "stop tone")

    def OutputStream(self, **kwargs: object) -> _FaintStream:  # noqa: N802 — sounddevice's name
        if self._stream_error is not None:
            raise self._stream_error
        return _FaintStream(self, **kwargs)


def _direct(fn: Callable[[], None]) -> None:
    """The background seam replaced by a plain call, so a test sees the play."""
    fn()


def _sounds(
    monkeypatch: pytest.MonkeyPatch, *, enabled: bool = True,
    error: Exception | None = None,
) -> tuple[sounds.Sounds, _CountingCard]:
    card = _CountingCard(error)
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: card)
    return sounds.Sounds(enabled=enabled, background=_direct), card


def test_start_and_stop_play_their_tones_through_the_seam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, card = _sounds(monkeypatch)

    obj.start()
    obj.stop()

    assert len(card.plays) == 2
    assert card.plays[0][0] is sounds.START_TONE
    assert card.plays[1][0] is sounds.STOP_TONE
    assert {rate for _, rate in card.plays} == {sounds.SAMPLE_RATE}


def test_a_play_is_handed_to_the_background_callable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 5: a sound never delays the dictation.

    Opening an output stream can take tens of milliseconds, so the play is
    handed to whatever runs things in the background — a daemon thread in
    Tersio, a list here — and :meth:`Sounds.start` returns before it runs.
    """
    handed: list[Callable[[], None]] = []
    card = _CountingCard()
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: card)
    obj = sounds.Sounds(enabled=True, background=handed.append)

    obj.start()

    assert len(handed) == 1
    assert card.plays == []
    handed[0]()
    assert len(card.plays) == 1


def test_the_default_background_is_a_thread_that_does_not_hold_tersio_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    done = threading.Event()
    seen: list[threading.Thread] = []
    card = _CountingCard()

    def play(data: np.ndarray, samplerate: int) -> None:
        seen.append(threading.current_thread())
        done.set()

    card.play = play  # type: ignore[method-assign]
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: card)

    sounds.Sounds(enabled=True).start()

    assert done.wait(2.0), "the play never ran"
    assert seen[0] is not threading.current_thread()
    assert seen[0].daemon, "a non-daemon thread would hold Tersio open at quit"


def test_disabled_sounds_never_touch_the_seam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``"sounds": false`` plays nothing — and also imports nothing."""
    imported = False

    def seam() -> _CountingCard:
        nonlocal imported
        imported = True
        return _CountingCard()

    monkeypatch.setattr(sounds, "_import_sounddevice", seam)
    obj = sounds.Sounds(enabled=False, background=_direct)

    obj.wake()
    obj.start()
    obj.stop()
    obj.rest()

    assert imported is False


def test_a_play_that_fails_is_logged_once_per_reason_and_never_raises(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """Criterion 5: one WARNING naming the reason, then quiet about repeats.

    The repeat rule is per *reason*, not per run: a card that refuses with a
    different message later in the day is news, the same message is not.
    """
    obj, _ = _sounds(monkeypatch, error=OSError("no output device"))

    with caplog.at_level(logging.WARNING, logger="tersio.sounds"):
        obj.start()
        obj.stop()
        obj.start()

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "no output device" in warnings[0].getMessage()
    assert "sound" in warnings[0].getMessage()


def test_a_second_reason_is_logged_too(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    card = _CountingCard(OSError("first"))
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: card)
    obj = sounds.Sounds(enabled=True, background=_direct)

    with caplog.at_level(logging.WARNING, logger="tersio.sounds"):
        obj.start()
        card._error = OSError("second")  # noqa: SLF001
        obj.stop()
        obj.start()

    messages = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(messages) == 2
    assert "first" in messages[0]
    assert "second" in messages[1]


def test_an_import_that_fails_is_a_reason_like_any_other(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """``sounddevice`` can fail at import when PortAudio is missing
    (``tersio/audio.py``'s seam says how); the sound is simply not played."""
    def seam() -> _CountingCard:
        raise OSError("PortAudio library not found")

    monkeypatch.setattr(sounds, "_import_sounddevice", seam)
    obj = sounds.Sounds(enabled=True, background=_direct)

    with caplog.at_level(logging.WARNING, logger="tersio.sounds"):
        obj.start()

    assert "PortAudio library not found" in caplog.text


# ---------------------------------------------------------------------------
# Keeping the speaker awake
# ---------------------------------------------------------------------------

def test_the_tones_are_no_louder_than_the_laptop_drive_allowed() -> None:
    """A peak of 0.25 was too loud on the laptop's speaker at 80 % volume
    (Nicklas, hand-drive of 2026-10-31); a third of that is the level now."""
    for tone in (sounds.START_TONE, sounds.STOP_TONE):
        assert float(np.abs(tone).max()) <= 0.1


def test_wake_opens_a_faint_stream_and_stop_closes_it_after_the_stop_tone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The speaker is woken at the press and kept awake until the stop tone
    has been handed over, so neither tone lands on a sleeping amplifier."""
    obj, card = _sounds(monkeypatch)

    obj.wake()
    obj.start()
    obj.stop()

    assert card.events == ["open", "start tone", "stop tone", "close"]
    assert card.streams[0].kwargs["samplerate"] == sounds.SAMPLE_RATE


def test_rest_closes_the_faint_stream_without_a_tone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A microphone that never opened gets no start tone, and the speaker is
    let go to sleep again rather than kept awake for ever."""
    obj, card = _sounds(monkeypatch)

    obj.wake()
    obj.rest()

    assert card.events == ["open", "close"]
    assert card.plays == []


def test_stop_and_rest_without_a_wake_close_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, card = _sounds(monkeypatch)

    obj.stop()
    obj.rest()

    assert card.events == ["stop tone"]


def test_a_second_wake_does_not_open_a_second_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, card = _sounds(monkeypatch)

    obj.wake()
    obj.wake()
    obj.stop()

    assert card.events == ["open", "stop tone", "close"]


def test_the_faint_signal_is_never_silence_and_far_below_hearing() -> None:
    """Measured on the laptop, 2026-10-31: a stream of zeros does not wake its
    speaker amplifier at all, and noise at a hundred-thousandth of full scale
    does.  The callback must therefore write something, and nothing near
    audible."""
    out = np.zeros((512, 1), dtype=np.float32)

    sounds._faint_signal(out, 512, None, None)  # noqa: SLF001

    assert np.count_nonzero(out) > 0
    assert float(np.abs(out).max()) <= sounds.FAINT_LEVEL
    assert sounds.FAINT_LEVEL <= 1e-4


def test_the_faint_stream_is_fed_by_the_faint_signal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, card = _sounds(monkeypatch)

    obj.wake()

    assert card.streams[0].kwargs["callback"] is sounds._faint_signal  # noqa: SLF001


def test_a_faint_stream_that_will_not_open_is_logged_once_and_the_tones_still_play(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    card = _CountingCard(stream_error=OSError("device busy"))
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: card)
    obj = sounds.Sounds(enabled=True, background=_direct)

    with caplog.at_level(logging.WARNING, logger="tersio.sounds"):
        obj.wake()
        obj.start()
        obj.stop()
        obj.wake()
        obj.rest()

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "device busy" in warnings[0].getMessage()
    assert card.events == ["start tone", "stop tone"]


def test_the_default_background_keeps_the_order_it_was_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One thread, in order: a close handed over after a slow open must not
    run first, or the stream it was meant to close would stay open for ever."""
    done = threading.Event()
    card = _CountingCard()
    original = card.OutputStream

    def slow_open(**kwargs: object) -> _FaintStream:
        time.sleep(0.05)
        return original(**kwargs)

    card.OutputStream = slow_open  # type: ignore[method-assign]
    monkeypatch.setattr(sounds, "_import_sounddevice", lambda: card)
    obj = sounds.Sounds(enabled=True)

    obj.wake()
    obj.rest()
    obj._background(done.set)  # noqa: SLF001

    assert done.wait(2.0), "the sound thread never got through its work"
    assert card.events == ["open", "close"]


def test_the_suite_wide_stub_is_in_place() -> None:
    """``conftest.py`` points the seam at a card that plays nothing, so no test
    that drives the daemon reaches a real sound card."""
    card = sounds._import_sounddevice()  # noqa: SLF001
    assert type(card).__module__ == "conftest"
    card.play(sounds.START_TONE, sounds.SAMPLE_RATE)  # and it says nothing
    stream = card.OutputStream(samplerate=sounds.SAMPLE_RATE, callback=None)
    stream.start()
    stream.stop()
    stream.close()
