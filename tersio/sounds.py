"""The start and stop sounds: the hotkey answers out loud (GitHub issue #31).

Two short tones, one when the microphone really opened and one when the
recording really ended.  They are a diagnostic before they are polish: the
failure Tersio has actually had is a hotkey that dies silently — the launching
identity trap (#5), the lying liveness check (#4) — and every one of those ends
in a press that does nothing and nothing saying so.  A start sound confirms
the press within a fraction of a second, eyes-free, which is how dictation is
used.  The listening sign (#33) says the same thing on screen; the sound is for
when the eyes are elsewhere.

**The start sound fires when the readiness gate passes, never when the hotkey
arrives.**  ``tersio/daemon.py``'s ``Dictation._begin_locked`` plays it on the
line after ``Recorder.start`` returned, which is after the microphone has
delivered its first block (``tersio/audio.py``, "The readiness gate").  Played
on the press it would be a sound that lies — silence after a press would no
longer separate "hotkey dead" from "hotkey alive, microphone dead".  A test
reads the daemon as text to keep it there.

**It is therefore inside the recording**, on a machine whose microphone hears
its speakers.  Accepted on purpose: the alternative, playing before the gate,
is the lie above, and trimming the recording afterwards would throw away
samples (nothing recorded is ever thrown away).  Whether Whisper ever turns
the tone into a word is what the laptop hand-drive measures; the answer, if
it does, is a quieter or shorter tone here, not a trim there.

**The tones are generated, not shipped.**  Two notes each, made from
``numpy`` at import time: no audio asset to license, decode or lose, and
nothing new for a user to install, because playback goes through
``sounddevice``, which the microphone already needs.  The start tone rises,
the stop tone falls, so they are told apart without looking.

**The speaker is woken at the press and kept awake until the stop tone.**
Measured on the laptop (Dell, Intel SoundWire speaker amplifiers, PipeWire) on
2026-10-31, with its own microphone already running: a tone played into an
idle speaker came through at about 4 % of the level the same tone reached a
second later, because the amplifier takes about 170 ms to wake and swallows
what arrives meanwhile — nearly all of a 140 ms tone.  The microphone opens in
about 90 ms, so waking the speaker when the start tone is due is too late.
:meth:`Sounds.wake` therefore opens an output stream when the key is pressed,
before the microphone is asked to open, and :meth:`Sounds.stop` closes it
after handing over the stop tone, so a long dictation's stop tone does not land
on a speaker that went back to sleep.  **The stream carries a faint noise,
never silence**: the same measurement found a stream of zeros woke nothing —
the tone after it was still at 4 % — while noise at a hundred-thousandth of
full scale (:data:`FAINT_LEVEL`) brought the next tone through at full level.
That is about 100 dB below the loudest the card can play, under the noise
of the card itself.  The wake is silent, so it may come before the readiness
gate without lying; the start *tone* still waits for the gate.

**A sound never costs a dictation.**  Every play is handed to a background
thread and every failure is caught: a sound card that will not open an output
stream logs one WARNING naming the reason and the dictation goes on exactly as
it would without sounds.  The same reason is not logged twice in a run —
dozens of dictations a day on a machine with no speakers would otherwise be
dozens of identical lines.  The price of catching everything is that a defect
in the play itself would also surface as one WARNING per run rather than a
failure; ``tests/test_sounds.py`` drives the play through the seam so such a
defect fails there instead.  The background is one thread taking its work in
the order it was handed over, so a close handed over after an open can never
run first and leave the faint stream open for the rest of the run; the price
is that a sound card that hangs a call holds up the later sounds too, never
the dictation.
"""

from __future__ import annotations

import logging
import queue
import threading
from typing import Any, Callable

import numpy as np

logger = logging.getLogger(__name__)

#: The rate the tones are generated at.  Whisper's rate too, but that is a
#: coincidence: any rate a sound card accepts would do for playback.
SAMPLE_RATE = 16_000

#: How long each of a tone's two notes lasts.  Two of these is well under the
#: 200 ms ceiling, and long enough to hear a pitch rather than a click.
NOTE_S = 0.07

#: The fade at each end of a note, so neither starts nor ends with a click.
FADE_S = 0.008

#: Peak amplitude, where 1.0 is the loudest a sound card can play.  It was a
#: quarter at first, and on the laptop's speaker at 80 % volume that was too
#: loud (Nicklas, hand-drive of 2026-10-31); a third of that is the level now
#: (acceptance criterion 3: quiet enough not to startle).
PEAK = 0.08

#: The faint noise that keeps the speaker awake while a recording runs, where
#: 1.0 is full scale: the level measured to wake the laptop's amplifier, about
#: 100 dB down and below the card's own noise.  Zero is not a level that works.
FAINT_LEVEL = 1e-5

_faint_noise = np.random.default_rng()

#: The two notes of each tone, in hertz.  A fifth apart, which is wide enough
#: to hear as a direction.
START_NOTES = (660.0, 990.0)
STOP_NOTES = (990.0, 660.0)


def _note(frequency: float) -> np.ndarray:
    """One faded sine note of :data:`NOTE_S` seconds."""
    count = int(SAMPLE_RATE * NOTE_S)
    t = np.arange(count, dtype=np.float64) / SAMPLE_RATE
    wave = np.sin(2 * np.pi * frequency * t)
    fade = int(SAMPLE_RATE * FADE_S)
    envelope = np.ones(count)
    envelope[:fade] = np.linspace(0.0, 1.0, fade)
    envelope[-fade:] = np.linspace(1.0, 0.0, fade)
    return (PEAK * wave * envelope).astype(np.float32)


def _tone(notes: tuple[float, float]) -> np.ndarray:
    return np.concatenate([_note(f) for f in notes])


#: The microphone is open and delivering: a rising pair of notes.
START_TONE = _tone(START_NOTES)
#: The recording has ended and the text is on its way: a falling pair.
STOP_TONE = _tone(STOP_NOTES)


def _import_sounddevice() -> Any:
    """Import and return the ``sounddevice`` module.

    A seam of its own rather than :func:`tersio.audio._import_sounddevice`,
    for the wall's sake: ``conftest.py`` stubs *this* name for every test in
    the suite so nothing under ``tests/`` opens an output stream, while
    ``tests/test_audio.py`` replaces the recorder's seam with fakes that have
    no ``play`` at all.  One shared seam would make every daemon test's sound
    wall depend on the recorder's fakes.  A second, smaller reason: that seam
    turns a failed import into a :class:`~tersio.audio.RecorderError` carrying
    the microphone's remedy, and here a failed import is only a reason like any
    other — logged once, never raised (``Sounds._play``).
    """
    import sounddevice  # noqa: PLC0415

    return sounddevice


def _faint_signal(outdata: np.ndarray, frames: int, time: Any, status: Any) -> None:
    """The faint stream's callback: noise at :data:`FAINT_LEVEL`, never zeros.

    Runs on the sound card's own thread, once per block, for as long as a
    recording runs.
    """
    outdata[:] = _faint_noise.uniform(-FAINT_LEVEL, FAINT_LEVEL, outdata.shape)


class _InOrder:
    """Runs what it is handed on one daemon thread, in the order handed over.

    A daemon thread, so a sound card stuck in a call never holds Tersio open
    at quit; one thread, so a close never overtakes the open it closes.  The
    thread is started on the first piece of work, so a ``Sounds`` that is
    never asked for anything never makes one.
    """

    def __init__(self) -> None:
        self._work: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def __call__(self, fn: Callable[[], None]) -> None:
        self._work.put(fn)
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._serve, name="tersio-sound", daemon=True
                )
                self._thread.start()

    def _serve(self) -> None:
        while True:
            # Each piece of work catches its own failures (Sounds._attempt).
            self._work.get()()


class Sounds:
    """Wakes the speaker, plays the start and the stop tone — or does nothing.

    ``enabled`` is ``config.json``'s ``sounds``.  ``background`` is where the
    work runs — one daemon thread, in order, so every method returns at once
    whatever the sound card does, and the tests hand in a plain call to see
    the work.  Disabled, no method imports or touches anything.

    A dictation calls :meth:`wake` at the press, :meth:`start` once the
    microphone is open, and :meth:`stop` when the recording ends; a microphone
    that never opened gets :meth:`rest` instead of the two tones.
    """

    def __init__(
        self,
        *,
        enabled: bool,
        background: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self._enabled = enabled
        self._background = background if background is not None else _InOrder()
        # Only ever touched on the background, which runs one thing at a time.
        self._faint: Any = None
        # The reasons already logged this run, so a card that refuses every
        # play says so once rather than once per dictation.
        self._reported: set[str] = set()
        self._reported_lock = threading.Lock()

    def wake(self) -> None:
        """A key was pressed: wake the speaker before a tone is due."""
        self._schedule(self._open_faint)

    def start(self) -> None:
        """The microphone is open and delivering (the readiness gate passed)."""
        self._schedule(lambda: self._play("start", START_TONE))

    def stop(self) -> None:
        """The recording ended and processing begins; the speaker may sleep."""
        self._schedule(lambda: self._play("stop", STOP_TONE))
        self._schedule(self._close_faint)

    def rest(self) -> None:
        """No recording began after all: let the speaker sleep, without a tone."""
        self._schedule(self._close_faint)

    def _schedule(self, work: Callable[[], None]) -> None:
        if not self._enabled:
            return
        self._background(work)

    def _play(self, which: str, tone: np.ndarray) -> None:
        self._attempt(
            f"the {which} sound could not be played",
            lambda: _import_sounddevice().play(tone, SAMPLE_RATE),
        )

    def _open_faint(self) -> None:
        if self._faint is not None:
            return

        def open_() -> None:
            stream = _import_sounddevice().OutputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                callback=_faint_signal,
            )
            stream.start()
            self._faint = stream

        self._attempt("the speaker could not be woken before the start sound", open_)

    def _close_faint(self) -> None:
        stream, self._faint = self._faint, None
        if stream is None:
            return

        def close() -> None:
            stream.stop()
            stream.close()

        self._attempt("the stream keeping the speaker awake could not be closed", close)

    def _attempt(self, failure: str, work: Callable[[], None]) -> None:
        try:
            work()
        except Exception as exc:  # noqa: BLE001 — a sound never costs a dictation
            reason = f"{type(exc).__name__}: {exc}"
            with self._reported_lock:
                if reason in self._reported:
                    return
                self._reported.add(reason)
            logger.warning(
                "%s (%s) — dictation goes on without it; this reason is not "
                "logged again this run",
                failure,
                reason,
            )
