"""Capturing what the microphone hears.

:class:`Recorder` opens a sounddevice input stream on :meth:`Recorder.start`,
buffers every block the microphone delivers, and hands the whole recording back
as one float32 array on :meth:`Recorder.stop`.  16 kHz mono, which is what
Whisper wants (:mod:`tersio.transcribe`).

The rate the microphone runs at
-------------------------------
16 kHz is what comes *out*, not necessarily what goes in.  A great many sound
cards run at 48 kHz and nothing else — this laptop's built-in microphone is one
— and until GitHub issue #6 the two were reconciled outside Tersio, by the
Debian package ``pipewire-alsa`` putting a converting device in front of the
card.  With the package missing, every dictation died at the stream open with
``Invalid sample rate [PaErrorCode -9997]``, before Tersio had any audio to say
anything about.

So the recorder now asks for 16 kHz, and when the card refuses, asks that same
card what rate it would rather run at and opens at that
(:meth:`Recorder._open_at_a_rate_it_accepts`).  :meth:`Recorder.stop` converts
the recording on the way out (:mod:`tersio.resample`), so every caller still
receives 16 kHz and nothing downstream changed.  :attr:`Recorder.capture_rate`
is what the card is really doing; :attr:`Recorder.sample_rate` is what the
caller gets.

Two things that follow, and both were bugs waiting to be written:

* **The retry is on the same device.**  A card that will not run at 16 kHz is
  not a broken microphone, so abandoning the one the user chose over it would be
  the wrong-microphone class all over again.  Only a device that refuses *both*
  rates falls back to the system default.
* **The ten-minute cap counts the card's own samples.**  Counted in 16 kHz
  samples on a 48 kHz card it would cut every long dictation off at three
  minutes and a bit.

Copied from Dikta's ``dikta/audio.py`` and **trimmed hard** — 1,636 lines to
this — because most of that file is a Windows problem that does not exist here.
What was left behind, and why:

* **The afterglow** (the stream kept open for two minutes after a dictation so
  the next one starts instantly).  Out of scope for this plan, and it is the
  reason most of Dikta's locking exists.  The stream here opens on ``start()``
  and closes on ``stop()``, so the microphone light goes out when the user stops
  talking and every dictation pays the cold-start cost (~300 ms on Dikta's
  machine, not yet measured on this one).
* **Windows default-device tracking** (``dikta/audiodevices.py``, the COM
  lookup, and every PortAudio re-initialisation it triggers).  It exists because
  PortAudio snapshots the device list when it is imported and serves that stale
  snapshot for the life of the process — so a long-lived Windows program can
  never see the default microphone move.  Tersio does not have that problem in
  the same shape: it opens a fresh stream per dictation, and the device it opens
  by default is ALSA's ``default``, which is PipeWire, which resolves the
  current default at open time.  ``UNVERIFIED:`` that a default changed
  mid-session is picked up by the next dictation has not been measured here —
  it is what the mechanism implies, not something anyone has watched happen.
* **The device-event queue.**  It fed notification badges, and this plan has
  no such interface (``docs/plans/2026-08-19-tersio-v1-plan.md`` § Out of
  scope).  Level metering was left out for the same reason and has since come
  back in a much smaller form: :class:`tersio.microphone_level.MicrophoneLevel`
  is one number, written by the callback and read by the sign's bars and the
  box's instruction field (GitHub issues #403 and #633).

What was kept, because it is not Windows-specific and each line of it was paid
for by a real failure in Dikta:

* **The device is identified by NAME, never by index.**  Indices are not stable.
  A stale index does not fail — it points at *another live microphone*, so the
  recording succeeds and captures the wrong one, with nothing to detect.
* **A microphone that is named but missing, or present and will not open, does
  not cost the user their dictation.**  It falls back to the system default and
  says so, loudly.  A silent fallback would be the wrong-microphone class again.
* **A microphone that dies mid-recording still yields what was captured up to
  that point**, rather than throwing the sentence away.  Dying has two shapes:
  the stream reports itself inactive, or — a USB microphone unplugged under
  PipeWire, GitHub issue #277 — it stays active and delivers nothing but exact
  zeros until it is closed (:data:`DIGITAL_SILENCE_S`).
* **The two-lock discipline** in the callback, which is what keeps one
  dictation's audio out of the next one's buffer.

The readiness gate
------------------
``start()`` does not return until the sound card has actually delivered a block
of audio.  Opening a stream succeeds long before that, and sometimes instead of
it: a microphone unplugged between the enumeration and the open, or a PipeWire
hiccup, leaves a stream that is open and permanently silent.  Without the gate
the user speaks a whole sentence into it and only finds out when the
transcription comes back empty.

So the wait is bounded and its ending is named — exactly one :class:`Readiness`:
the first block arrived (``READY``), the recording was stopped while the gate was
waiting (``CANCELLED``), the first block was in a format this recorder cannot use
(``FORMAT_INVALIDATED``), or nothing came within :data:`READY_TIMEOUT_S`
(``TIMED_OUT``).  Everything but ``READY`` releases the microphone again and
raises :class:`MicrophoneNotReady`, so the caller says what went wrong instead of
showing a recording that is not happening.

Each start takes the next **generation** number, and a stream's callback carries
the generation its start opened it under.  That is what stops an earlier
attempt's first block from satisfying a later attempt's gate, and it is what lets
the capture flag be raised *before* the stream opens — so the very first block a
working microphone delivers is captured rather than racing the flag, while a
closed stream's late block is still dropped.

Thread-safety and lock order
----------------------------
Two thread families touch a Recorder: whoever calls ``start()``/``stop()``, and
PortAudio's own audio callback thread.

Lock order is ``_state_lock`` → ``_frames_lock``, never the reverse.

* ``start()``/``stop()``/``close()`` hold ``_state_lock`` for the stream
  lifecycle and take ``_frames_lock`` nested inside it for the buffer and the
  capture flag.  Clearing the buffer and raising the flag happen under one
  ``_frames_lock`` hold, and the callback re-checks the flag under the same lock,
  so no block from before ``start()`` can land in this dictation and no block
  racing ``stop()`` can leak into the next one.
* ``start()`` waits for the gate with **no lock held at all**.  Holding
  ``_state_lock`` across that wait would make a shutdown or a stop take as long
  as the timeout, and cancelling the gate is exactly what those two do.
* The audio callback takes ``_frames_lock`` only, **never** ``_state_lock``.
  This is load-bearing: closing a stream joins the running callback while
  ``_state_lock`` is held, so a callback waiting on ``_state_lock`` would
  deadlock the close.  It cannot deadlock on ``_frames_lock`` either, because
  every other taker of that lock holds ``_state_lock`` first — while the closer
  owns ``_state_lock``, nobody else can be parked inside a ``_frames_lock``
  section.
"""

from __future__ import annotations

import functools
import logging
import threading
import time
from collections.abc import Callable
from enum import Enum
from typing import TYPE_CHECKING, Any

import numpy as np

from tersio import resample, road
from tersio.exception_text import exception_text
from tersio.microphone_fallback import (
    HARDWARE_REASON,
    MicrophoneFallback,
    is_hardware_name,
)
from tersio.microphone_level import MicrophoneLevel

if TYPE_CHECKING:
    # Imported at runtime only, so this module compiles and lints without
    # sounddevice (and without PortAudio) installed.
    import sounddevice as sd  # noqa: F401

logger = logging.getLogger(__name__)

#: Sample format faster-whisper expects.
_DTYPE = "float32"
_CHANNELS = 1

#: What Whisper is trained on, and therefore the rate every recording is handed
#: over at — :meth:`Recorder.stop` converts to it when the microphone could not
#: deliver it directly.
SAMPLE_RATE = 16_000

#: The narrowest and widest rates a sound card may claim to prefer and be
#: believed.  Anything outside them is a device answering nonsense, and a
#: nonsense rate is worse than no answer: the stream would open and every
#: recording would come back the wrong length.  Telephone quality to studio
#: quality, generously.
_MIN_BELIEVABLE_RATE = 4_000
_MAX_BELIEVABLE_RATE = 384_000

#: How long one recording may run before the buffer stops growing.
#:
#: Ten minutes is far beyond any real dictation and about 38 MB of RAM.  The cap
#: is not there for the dictations people mean to make — it is there for the one
#: they forget: tap mode leaves the microphone running until the key is tapped
#: again, so a dictation started and then abandoned (a screen lock, a walk away)
#: otherwise grows at 64 kB per second for as long as the program lives.
#:
#: Dikta has no such cap either, and this is not something the trim dropped —
#: measured 2026-08-19, nothing in ``Dikta/dikta/audio.py`` bounds ``_frames``.
#: The hazard was inherited rather than introduced, and it becomes reachable in
#: Phase 5, where the recorder is driven by a hotkey instead of by the Enter key.
#:
#: **Reaching it ends the dictation, since GitHub issue #241** (decided by
#: Nicklas, 2026-10-02).  Until then the cap stopped the buffer and said so in
#: one log line while the sign went on saying *Listening*; now the recorder
#: tells :class:`CapSignal`, and the daemon ends the dictation there.  The
#: length is unchanged, and nothing said after the cap is recorded.
MAX_RECORDING_S = 600.0

#: How long :meth:`Recorder.start` waits for the microphone's first block of
#: audio before giving up on it.
#:
#: A working device delivers one block time after the stream starts — tens of
#: milliseconds — and a cold PipeWire stream costs a few hundred more.  A second
#: and a half is far beyond both, so the gate is not perceptible on a normal
#: dictation, and it still bounds the wait when the device never delivers at all.
READY_TIMEOUT_S = 1.5

#: How long an unbroken run of exact-zero samples at the end of a recording has
#: to be before :meth:`Recorder.stop` takes it for a microphone that is gone.
#:
#: GitHub issue #277, measured on the laptop on 2026-10-30: a USB headset
#: (SteelSeries Arctis Nova Pro Wireless) reached through PipeWire, unplugged
#: mid-dictation, leaves the stream reporting itself active and delivering
#: blocks — every sample of them exactly zero, until the recording ends, and
#: plugging it back in does not reconnect it.  The same headset in silence sat
#: at 0–5 % exact zeros in every half second, against a noise floor of 0.002.
#: A second is twice the window no live microphone was seen to fill; shorter
#: would risk a microphone with a noise gate going quiet in a pause, longer
#: would let a late unplug go unsaid.  Only that headset was measured, so the
#: second is inferred for every other.  What it cannot tell apart: a
#: microphone muted mid-dictation that also delivers exact zeros — its silent
#: tail is cut and the box says the microphone disappeared, which loses no
#: words, since there were none to lose.
DIGITAL_SILENCE_S = 1.0


class Readiness(Enum):
    """How one :meth:`Recorder.start`'s wait for the first audio ended.

    Exactly one of these, every time.  Only :attr:`READY` means a recording is
    actually running.
    """

    #: The microphone delivered a usable block: it is live.
    READY = "ready"
    #: :meth:`Recorder.stop` or :meth:`Recorder.close` ended the recording while
    #: the gate was still waiting, or a newer start took the recorder over.
    CANCELLED = "cancelled"
    #: The first block arrived in a format this recorder cannot use.
    FORMAT_INVALIDATED = "format-invalidated"
    #: Nothing arrived within the timeout.
    TIMED_OUT = "timed out"


class RecorderError(Exception):
    """The microphone could not be reached or opened."""


class MicrophoneNotReady(RecorderError):
    """A stream opened, and then no usable audio came out of it.

    A :class:`RecorderError` on purpose, so every caller that already handles a
    microphone that would not open handles this too — the user's dictation is
    lost either way and the two need the same answer.  What it adds is
    :attr:`outcome`, which names *which* of the four endings this was, and
    :attr:`headline`, one short sentence fit to put on screen.
    """

    def __init__(self, outcome: Readiness, detail: str, headline: str) -> None:
        super().__init__(detail)
        #: Which ending this was.  Never :attr:`Readiness.READY`.
        self.outcome = outcome
        #: One sentence for the user, where the full detail will not fit.
        self.headline = headline


def _import_sounddevice() -> Any:
    """Import and return the ``sounddevice`` module.

    A module-level function on purpose: the tests replace it with a fake, so
    they exercise the Recorder without PortAudio, without a microphone, and
    without hijacking ``sys.modules``.

    **Importing sounddevice can fail, and not with the error you would expect.**
    It opens the PortAudio shared library at import time, and on Linux a missing
    library raises ``OSError('PortAudio library not found')`` rather than
    ``ImportError`` (``sounddevice.py`` lines 73 and 86 — the Linux branch
    re-raises instead of falling back to a bundled binary the way macOS and
    Windows do).  Both are turned into a :class:`RecorderError` here, once, so
    every caller gets the same failure with the same fix in it — and so an
    absent system package cannot reach the user as a stack trace.
    """
    try:
        import sounddevice  # noqa: PLC0415
    except (ImportError, OSError) as exc:
        raise RecorderError(
            f"the microphone cannot be reached: {exc}. Tersio needs PortAudio, "
            f"the system's sound library. {road.portaudio_remedy()}"
        ) from exc

    return sounddevice


#: One short sentence per ending, for wherever the full detail will not fit.
_HEADLINES = {
    Readiness.TIMED_OUT: "The microphone opened but sent no sound",
    Readiness.FORMAT_INVALIDATED: "The microphone sent sound Tersio cannot use",
    Readiness.CANCELLED: "The recording ended before the microphone woke up",
}


def _format_problem(block: np.ndarray) -> str | None:
    """Why this block of audio cannot be used, or ``None`` if it can.

    Read once per recording, on the block that resolves the gate, because a
    stream's format does not change underneath it.

    What it catches is a device that opened with a format other than the one
    asked for.  That matters because the failure is otherwise silent rather than
    loud: :meth:`Recorder.stop` flattens whatever it buffered, so a two-channel
    block would come back as interleaved samples at twice the rate, and Whisper
    would hear a sentence nobody said instead of hearing nothing.

    Mono is accepted in both the shapes it can arrive in — ``(frames,)`` and
    ``(frames, 1)``.  Both flatten to the same audio, so refusing one would be
    inventing a failure rather than finding one.
    """
    if block.dtype != np.dtype(_DTYPE):
        return f"the samples are {block.dtype}, not {_DTYPE}"
    if block.ndim == 1 or (block.ndim == 2 and block.shape[1] == _CHANNELS):
        return None
    return f"the blocks are shaped {block.shape}, not {_CHANNELS}-channel"


def _start_of_trailing_digital_silence(audio: np.ndarray, rate: int) -> int | None:
    """Where the run of exact zeros ending *audio* begins, if it is long enough.

    ``None`` unless the last :data:`DIGITAL_SILENCE_S` seconds at *rate* are all
    exactly zero.  Only a run that reaches the end counts: an unplugged stream
    stays silent until it is closed (GitHub issue #277), and a run with audio
    after it was never measured — cutting there could throw speech away.

    The tail is checked first, so the ordinary recording costs one second's
    worth of samples rather than a pass over ten minutes of them.
    """
    need = int(DIGITAL_SILENCE_S * rate)
    if len(audio) < need or np.any(audio[len(audio) - need :]):
        return None
    heard = audio[: len(audio) - need][::-1] != 0
    if not heard.any():
        return 0
    return len(heard) - int(heard.argmax())


def _not_ready(
    outcome: Readiness, detail: str, device: str | None, timeout: float
) -> MicrophoneNotReady:
    """Build the failure for an ending that was not :attr:`Readiness.READY`."""
    where = device or "system default"
    if outcome is Readiness.TIMED_OUT:
        message = (
            f"the microphone ({where}) opened but delivered no audio within "
            f"{timeout:.1f} s, so nothing was recorded. Check that the microphone "
            f"in the config is the one you are speaking into (--list-devices lists "
            f"them) and that it is not muted."
        )
    elif outcome is Readiness.FORMAT_INVALIDATED:
        message = (
            f"the microphone ({where}) delivered audio Tersio cannot use "
            f"({detail}), so nothing was recorded"
        )
    else:
        message = (
            f"the recording was ended before the microphone ({where}) delivered "
            f"anything"
        )
    return MicrophoneNotReady(outcome, message, _HEADLINES[outcome])


def _list_input_devices(sd_module: Any) -> list[tuple[int, str]]:
    """Return ``(index, name)`` for every device that can record.

    Ordered by index.  Never raises — an unreadable enumeration yields an empty
    list, which callers read as "resolve nothing" and fall back to the system
    default.
    """
    try:
        devices = sd_module.query_devices()
    except Exception as exc:  # noqa: BLE001 — enumeration must never be fatal
        logger.warning("could not list the audio devices: %s", exception_text(exc))
        return []

    result: list[tuple[int, str]] = []
    for position, info in enumerate(devices):
        try:
            if int(info.get("max_input_channels", 0)) <= 0:
                continue
            name = info.get("name")
            if not isinstance(name, str):
                continue
            index = info.get("index")
            result.append((int(index) if index is not None else position, name))
        except Exception:  # noqa: BLE001, S112 — one odd entry must not kill the list
            continue
    return result


def _device_default_rate(sd_module: Any, device: int | None) -> int | None:
    """The rate this device says it would rather run at, or ``None``.

    ``None`` means "it would not say" — the enumeration failed, the entry has no
    rate in it, or the rate it has is not believable.  **Unknown is not 48 kHz**:
    the caller asks for this only after the rate Whisper wants was refused, and
    a guess there would open a stream at a rate the device is not really at.
    Every recording would then come back the wrong length, silently, which is
    the exact failure the whole rate dance exists to prevent.

    Never raises.  *device* is an index, or ``None`` for the system default.
    """
    try:
        info = sd_module.query_devices(device=device, kind="input")
        rate = int(round(float(info["default_samplerate"])))
    except Exception as exc:  # noqa: BLE001 — asking must never be fatal
        logger.warning(
            "could not ask the microphone (%s) what rate it runs at: %s",
            "system default" if device is None else f"index {device}",
            exception_text(exc),
        )
        return None
    if not _MIN_BELIEVABLE_RATE <= rate <= _MAX_BELIEVABLE_RATE:
        logger.warning(
            "the microphone reports a sample rate of %d Hz, which is not a rate "
            "anything records at — ignoring it",
            rate,
        )
        return None
    return rate


def _match_input_device(devices: list[tuple[int, str]], name: str) -> int | None:
    """Index of the input device called *name*, or ``None`` if there is none.

    Names are not unique — one microphone is often enumerated once per ALSA
    view of it.  The lowest index wins, which is deterministic and lands on the
    same device the system default resolves through.
    """
    matches = [index for index, device_name in devices if device_name == name]
    return min(matches) if matches else None


def list_input_device_names(sd_module: Any = None) -> list[str]:
    """Distinct recordable device names, in index order.

    Duplicates collapse to their first occurrence, matching
    :func:`_match_input_device`: a name that appears several times is one
    microphone as far as Tersio is concerned.

    **Never raises**, and that promise has to hold for the import as well as for
    the enumeration.  Its caller is the ``--list-devices`` flag, whose whole job
    is to help someone whose microphone is not working — the one situation where
    the sound stack is most likely to be the thing that is broken.  A traceback
    there answers the question with a stack trace instead of an answer, so a
    missing PortAudio comes back as an empty list and a warning, the same as an
    unreadable enumeration.

    The list includes the pseudo-devices ``default`` and ``sysdefault``, which
    mean "whatever the system picks" — the same thing as passing no name at all.

    **It leaves out the direct hardware devices** — names ending in
    ``(hw:<card>,<device>)`` — because Tersio never opens one (GitHub issue
    #276), and a list offering them would steer people to a name that cannot work.
    """
    if sd_module is None:
        try:
            sd_module = _import_sounddevice()
        except RecorderError as exc:
            logger.warning("%s", exception_text(exc))
            return []
    module = sd_module
    names: list[str] = []
    seen: set[str] = set()
    for _index, name in _list_input_devices(module):
        if name not in seen and not is_hardware_name(name):
            seen.add(name)
            names.append(name)
    return names


class CapSignal:
    """The moment a recording reaches :data:`MAX_RECORDING_S`, passed on.

    GitHub issue #241.  The recorder notices the cap and the daemon's
    ``Dictation`` ends the dictation, and the two are built at different
    moments — the recorder first, because the dictation needs it.  This is the
    one object both are handed: the recorder calls :meth:`fire`, and the
    dictation registers itself with :meth:`listen`.

    :meth:`fire` runs **on the audio thread**, outside ``_frames_lock``
    (:meth:`Recorder._callback`), so a listener must do no more than hand the
    news to wherever it belongs — the daemon's crosses to its event loop with
    ``call_soon_threadsafe``.  Nothing listening is a recorder used without a
    daemon (``python -m tersio dictate``), which only logs.
    """

    def __init__(self) -> None:
        self._listener: Callable[[], None] | None = None

    def listen(self, listener: Callable[[], None]) -> None:
        """Have *listener* told every time a recording reaches the cap."""
        self._listener = listener

    def fire(self) -> None:
        """Tell the listener a recording has just reached the cap."""
        listener = self._listener
        if listener is None:
            logger.debug("a recording reached the cap with nobody listening")
            return
        listener()


class Recorder:
    """Records from the microphone between :meth:`start` and :meth:`stop`.

    Parameters
    ----------
    sample_rate:
        Hz.  Leave it at :data:`SAMPLE_RATE` — it has to match what Whisper
        expects.
    device_name:
        Which microphone to record from.  ``""`` (the default) means "whatever
        the system is using", which is what follows the desktop's own choice.  A
        name that is absent, or present and refuses to open, falls back to the
        system default and logs a warning.
    max_seconds:
        How much audio one recording may buffer before it stops adding more.
        See :data:`MAX_RECORDING_S`.
    ready_timeout:
        How long :meth:`start` waits for the microphone's first block before it
        gives up and raises.  See :data:`READY_TIMEOUT_S`.
    on_cap:
        Called once per recording, the moment it reaches *max_seconds* — on
        the audio thread, outside every lock this class holds.  The daemon
        passes :meth:`CapSignal.fire`, and ends the dictation there (GitHub
        issue #241).  ``None`` only logs.

    Example
    -------
    ::

        rec = Recorder()
        rec.start()
        # ... the user is speaking ...
        audio = rec.stop()   # np.ndarray, shape (N,), dtype float32
    """

    def __init__(
        self,
        sample_rate: int = SAMPLE_RATE,
        device_name: str = "",
        max_seconds: float = MAX_RECORDING_S,
        ready_timeout: float = READY_TIMEOUT_S,
        on_cap: Callable[[], None] | None = None,
        fallback: MicrophoneFallback | None = None,
        level: MicrophoneLevel | None = None,
    ) -> None:
        self._sample_rate = sample_rate
        self._on_cap = on_cap
        # Shared with the sign (GitHub issue #403): written here, on the audio
        # thread, read by the drawing on the GTK thread.  A recorder built
        # without one measures into a private object nobody reads.
        self._level = level if level is not None else MicrophoneLevel()
        # Whether this recording's level has already failed to be measured, so a
        # broken block is said once rather than once per block.
        self._level_failed = False
        # Shared with the tray and the daemon (GitHub issue #57); a recorder
        # built without one keeps the log line as its only sign.
        self._fallback = fallback if fallback is not None else MicrophoneFallback()
        self._selected_name = device_name or ""
        self._max_seconds = max_seconds
        # Recomputed against the capture rate every time a stream opens: the cap
        # counts what the sound card delivers, and the card may not be delivering
        # at the rate the recording is handed over at.
        self._max_samples = int(max_seconds * sample_rate)
        self._ready_timeout = ready_timeout
        self._frames: list[np.ndarray] = []
        # Samples buffered for the current recording, so the cap can be checked
        # without walking the list on every block.
        self._samples = 0
        # True once this recording hit the cap, so it is reported once rather
        # than once per block, and again when the recording is handed over.
        self._capped = False
        # Seconds the last recording's stop() kept of a microphone that
        # disappeared (GitHub issues #245, #271); None when the device stayed.
        # 0.0 is a microphone that sent only exact zeros from its first sample
        # (GitHub issue #398): muted or not linked, never unplugged mid-way.
        # Set by that case alone: a kept tail too short to convert is still
        # above zero (GitHub issue #435).
        # Replaced when the next recording ends, not by a stop() that had
        # nothing to stop.
        self.microphone_lost_after_s: float | None = None
        # Lock order: _state_lock -> _frames_lock (see the module docstring).
        self._state_lock = threading.Lock()
        self._frames_lock = threading.Lock()
        self._stream: sd.InputStream | None = None
        self._capturing = threading.Event()
        # The name Tersio is actually recording from, once a stream is open, or
        # None for "the system default".  Reported by :attr:`active_device`.
        self._active_name: str | None = None
        # The rate the open stream is really running at, which is not always the
        # one asked for.  Reported by :attr:`capture_rate`, and what
        # :meth:`stop` converts from.
        self._capture_rate: int | None = None
        # Which absent selection has already been complained about, so a
        # microphone left unplugged does not nag once per dictation.
        self._reported_missing: str | None = None
        #: A fallback the open found but ``start`` has not yet told the shared
        #: state about: (generation, chosen name, why).  Told once audio really
        #: arrives (GitHub issue #256).  A start that fails leaves it unsaid and
        #: still held; the next start's open clears it and a start of a newer
        #: generation never tells it.
        self._fallback_pending: tuple[int, str, str] | None = None
        # The readiness gate, all of it guarded by _frames_lock.  Every start
        # takes the next generation, and a stream's callback carries the one it
        # was opened under: a block from any other generation is neither
        # buffered nor allowed to settle this gate.
        self._generation = 0
        self._ready = threading.Event()
        self._ready_outcome: Readiness | None = None
        self._ready_detail = ""

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    @property
    def sample_rate(self) -> int:
        """Hz the recording is **handed over** at — what turns samples into seconds.

        Always the rate asked for, whatever the sound card managed:
        :meth:`stop` converts before it returns.  :attr:`capture_rate` is the
        other one — what the card is actually running at.
        """
        return self._sample_rate

    @property
    def capture_rate(self) -> int | None:
        """Hz the microphone is really delivering at, or ``None``.

        Equal to :attr:`sample_rate` on a sound card that could give Tersio what
        it asked for, and higher on one that could not — this laptop's built-in
        microphone runs at 48 kHz and nothing else (GitHub issue #6).

        ``None`` until the first stream opens.  Like :attr:`active_device`, this
        reports what the last open bound to rather than whether a stream is
        currently running.
        """
        return self._capture_rate

    @property
    def active_device(self) -> str | None:
        """The microphone currently open, or ``None`` for the system default.

        ``None`` also while nothing is open at all — this reports what the last
        open bound to, not whether a stream exists.
        """
        return self._active_name

    def start(self) -> None:
        """Open the microphone and begin buffering, once audio is really arriving.

        Returns only after the sound card has delivered its first block, so
        whoever called it can tell the user that Tersio is listening and be
        telling the truth.  See the module docstring, "The readiness gate".

        Raises
        ------
        RecorderError
            No microphone could be opened at all.
        MicrophoneNotReady
            One opened and then delivered nothing usable — nothing at all within
            ``ready_timeout``, audio in a format that cannot be used, or the
            recording was ended while the gate was still waiting.  The microphone
            is released again before this is raised, so the next start is free to
            take it.

        Calling it while already recording logs a warning and does nothing.
        """
        started = time.monotonic()
        with self._state_lock:
            if self._capturing.is_set():
                logger.warning("start() called while already recording — ignoring")
                return

            # Claim the recording BEFORE the stream opens, not after, so that the
            # first block a working microphone delivers is captured instead of
            # racing the flag being raised.  What makes that safe is the
            # generation: the stream just closed carries the previous one, so its
            # late blocks are dropped rather than landing in this buffer.
            with self._frames_lock:
                self._frames.clear()
                self._samples = 0
                self._capped = False
                self._level.reset()
                self._level_failed = False
                self._generation += 1
                generation = self._generation
                self._ready.clear()
                self._ready_outcome = None
                self._ready_detail = ""
                self._capturing.set()

            # Never reuse a stream across dictations: it may belong to a device
            # that has since gone away, and re-resolving is what keeps a
            # reshuffled index from pointing at the wrong microphone.
            self._close_stream_locked()
            try:
                self._open_stream_locked(generation)  # raises RecorderError
            except RecorderError:
                # Nothing is recording after all — put the claim back down, or
                # every later start would refuse as "already recording".
                with self._frames_lock:
                    self._capturing.clear()
                raise

        # Waited for outside _state_lock on purpose: a stop() or close() arriving
        # now has to be able to take that lock and cancel this gate.
        outcome, detail = self._wait_for_first_audio(generation, started)
        if outcome is not Readiness.READY:
            self._abandon_start(generation)
            raise _not_ready(outcome, detail, self._active_name, self._ready_timeout)
        self._fallback_tell_if_recording(generation)

        logger.debug("recording started (%d Hz)", self._sample_rate)

    def _fallback_tell_if_recording(self, generation: int) -> None:
        """Say the fallback to the shared state now that audio is arriving.

        GitHub issue #256: the default opening is not the default recording.  A
        default that opened and never delivered ends the start in
        :class:`MicrophoneNotReady` and must leave the shared state as it was,
        so the report waits for the readiness gate.  A start a newer one has
        overtaken tells nothing; the newer one decides.
        """
        with self._frames_lock:
            pending = self._fallback_pending
            if pending is None or pending[0] != generation or self._generation != generation:
                return
            self._fallback_pending = None
        _, name, why = pending
        self._fallback.report(name, why)

    def _wait_for_first_audio(
        self, generation: int, started: float
    ) -> tuple[Readiness, str]:
        """Block until this start's gate settles, and say how it settled.

        Holds no lock.  *started* is when :meth:`start` was called, so the time
        reported is the whole delay the user waits — opening the stream included,
        which is most of it on a cold microphone.
        """
        self._ready.wait(self._ready_timeout)
        elapsed_ms = (time.monotonic() - started) * 1000.0

        with self._frames_lock:
            if self._generation != generation:
                # A newer start owns the recorder.  Whatever the gate says now
                # belongs to that one, and this start is over either way.
                return (
                    Readiness.CANCELLED,
                    "a newer recording took the microphone over while this one waited",
                )
            # Settle it here if nothing else has.  The point is that the gate
            # then has one outcome for good: a block arriving a moment after the
            # wait ran out cannot turn a start that has already given up back
            # into a recording nobody is holding.
            self._settle_gate_locked(Readiness.TIMED_OUT, "")
            outcome = self._ready_outcome or Readiness.TIMED_OUT
            detail = self._ready_detail

        if outcome is Readiness.READY:
            logger.info("the microphone was live %.0f ms after the key", elapsed_ms)
        else:
            logger.warning(
                "the microphone did not deliver audio (%s) after %.0f ms",
                outcome.value,
                elapsed_ms,
            )
        return outcome, detail

    def _abandon_start(self, generation: int) -> None:
        """Put the microphone back down after a start that never became ready."""
        with self._state_lock:
            with self._frames_lock:
                if self._generation != generation:
                    # A newer start owns the stream now, and closing it would
                    # take the microphone from a recording that is perfectly fine.
                    return
                self._capturing.clear()
                self._frames.clear()
                self._samples = 0
            self._close_stream_locked()

    def stop(self) -> np.ndarray | None:
        """Stop recording, close the microphone, and return the audio.

        Returns
        -------
        np.ndarray | None
            Shape ``(N,)``, dtype float32, at :attr:`sample_rate` — converted
            from :attr:`capture_rate` on the way out when the sound card could
            not deliver that rate itself.  ``None`` when nothing was captured —
            called without a ``start()``, the microphone delivered no blocks
            at all, or every sample it delivered was exactly zero.

        Raises
        ------
        RecorderError
            The recording was made at another rate and could not be converted.
            Loud on purpose: audio handed over at a rate it is not actually at
            is the same sentence at the wrong speed, and Whisper transcribes
            that into words nobody said (:mod:`tersio.resample`).

        If the microphone died while the user was speaking, whatever was
        captured up to that point is still returned; the loss is logged, never
        raised, and :attr:`microphone_lost_after_s` names the seconds kept.  A
        microphone that went on delivering exact zeros instead of dying counts
        the same, from where the zeros began, and the zeros are cut off
        (:data:`DIGITAL_SILENCE_S`).  One that delivered exact zeros from its
        very first sample was never dying but silent (muted, or not yet
        linked), at any length: the recording is ``None`` and
        :attr:`microphone_lost_after_s` is ``0.0``, which only that case sets
        (GitHub issues #398, #437).  A tail of a few samples, too short to
        convert to 16 kHz, keeps the seconds it had at the card's rate, above
        zero (GitHub issue #435).  Safe to call from a different thread than
        :meth:`start`.
        """
        with self._state_lock:
            if not self._capturing.is_set():
                logger.warning("stop() called while not recording — returning None")
                return None

            # Atomic against the callback thread: lower the flag and drain under
            # one hold.  A callback racing this drops its block on the re-check
            # rather than leaking it into the next dictation's buffer.
            with self._frames_lock:
                self._capturing.clear()
                self._settle_gate_locked(Readiness.CANCELLED, "")
                frames = list(self._frames)
                capped = self._capped
                self._frames.clear()
                self._samples = 0
                self._level.reset()
            # Read before the stream is closed, because that is what it belongs
            # to — and it is what the audio below has to be converted from.
            captured_at = self._capture_rate
            # This recording's own dropout fact replaces the last one only now
            # that a recording is really ending; a stray stop() with nothing
            # recording returned above and left the last one for the daemon.
            self.microphone_lost_after_s = None
            _dropout_lost = False

            if self._stream is not None and not self._stream_alive_locked():
                _dropout_lost = True
                # The audio above is already safe — only the stream is lost.
                logger.warning(
                    "the microphone (%s) disappeared while recording — keeping the "
                    "%d block(s) captured before it went",
                    self._active_name or "system default",
                    len(frames),
                )
            self._close_stream_locked()

        if not frames:
            logger.debug("no audio was captured")
            return None

        audio = np.concatenate(frames, axis=0).flatten()
        if not audio.any():
            # Not one sample of this recording was ever non-zero, at any length
            # (GitHub issues #398, #437).  A real microphone's silence is never
            # exact zeros, and the stream was alive, so this was not unplugged
            # mid-dictation: it is a muted microphone, or one PipeWire has not
            # linked yet.  Told in its own words, and by this test alone — the
            # one-second threshold below belongs to the trailing run of an
            # unplug, not to this.
            logger.warning(
                "the microphone (%s) delivered nothing but exact zeros from "
                "the start of the recording (%d sample(s)) — it is probably "
                "muted, or not connected yet; nothing was recorded",
                self._active_name or "system default",
                len(audio),
            )
            self.microphone_lost_after_s = 0.0
            # Nothing was kept, and no block of it was a sound: the recording is
            # told as absent, as for a microphone that delivered no blocks.
            logger.debug("no audio was captured")
            return None
        # Looked for at the card's own rate, before the conversion: resampling
        # smears the edge of the run, and the threshold is the card's seconds.
        silence_from = _start_of_trailing_digital_silence(
            audio, captured_at if captured_at is not None else self._sample_rate
        )
        # Seconds of the card's own audio that are kept, counted before any
        # conversion: a handful of samples at 48 kHz convert to nothing, and
        # that must not read as the all-zeros 0.0 (GitHub issue #435).
        kept_s = len(audio) / (
            captured_at if captured_at is not None else self._sample_rate
        )
        if silence_from is not None:
            # The stream above reported itself alive, so this is the only sign
            # the microphone went (GitHub issue #277).  The run is cut off
            # rather than handed to Whisper, which invents words into silence.
            _dropout_lost = True
            logger.warning(
                "the microphone (%s) delivered nothing but exact zeros for the "
                "last %d sample(s) — it was unplugged or unlinked while "
                "recording; keeping the %d sample(s) before that",
                self._active_name or "system default",
                len(audio) - silence_from,
                silence_from,
            )
            audio = audio[:silence_from]
            kept_s = silence_from / (
                captured_at if captured_at is not None else self._sample_rate
            )
        if captured_at is not None and captured_at != self._sample_rate:
            try:
                audio = resample.to_rate(audio, captured_at, self._sample_rate)
            except resample.ResampleError as exc:
                # A RecorderError so that both callers' existing "the recording
                # could not be closed" handling covers it — the dictation is
                # lost the same way it is when the microphone dies, and it must
                # never be handed over at the rate it was recorded at.
                raise RecorderError(
                    f"the recording was made at {captured_at} Hz and could not be "
                    f"converted to the {self._sample_rate} Hz Whisper needs: {exc}"
                ) from exc

        if _dropout_lost:
            # Read by the daemon right after this returns, to put a note in the
            # box (GitHub issue #245); the log warning above stays.
            self.microphone_lost_after_s = len(audio) / self._sample_rate
            if self.microphone_lost_after_s == 0.0:
                # A tail too short to convert is empty after the conversion; its
                # seconds are still above zero, which is what keeps it apart
                # from a microphone that sent only zeros (GitHub issue #435).
                self.microphone_lost_after_s = kept_s

        if capped:
            # Said again here, not only where the cap was hit: the speaking half
            # of a capped recording is over by then, and this is the message
            # that arrives alongside the text, where it can be connected to it.
            logger.warning(
                "this recording was cut off at the %.0f-minute limit — everything "
                "said after that was not captured",
                self._max_seconds / 60.0,
            )
        logger.debug(
            "recording stopped: %.2f s (%d samples)",
            len(audio) / self._sample_rate,
            len(audio),
        )
        return audio

    def audio_so_far(self) -> np.ndarray | None:
        """A copy of what has been recorded so far, without stopping anything.

        GitHub issue #694: a short hold of a dictating key is checked for speech
        before it is allowed to end the recording, and the check must not stop
        the microphone, change the readiness gate, or touch the buffer the audio
        thread is filling.  Takes ``_frames_lock`` and nothing else — never
        ``_state_lock``, which :meth:`stop` may be holding — and only to copy the
        list of blocks; the joining and the conversion run outside it.

        Returns
        -------
        np.ndarray | None
            Shape ``(N,)``, dtype float32, at :attr:`sample_rate`, converted
            from :attr:`capture_rate` as :meth:`stop` does.  ``None`` when
            nothing is recording or no block has arrived yet.  Unlike
            :meth:`stop` it does not look for a microphone that died or for
            exact zeros: a run of zeros is silence to the check, which is the
            answer it would give.

        Raises
        ------
        RecorderError
            The audio was captured at another rate and could not be converted
            (:mod:`tersio.resample`); the caller ends the press as an ordinary
            hold.
        """
        with self._frames_lock:
            if not self._capturing.is_set() or not self._frames:
                return None
            frames = list(self._frames)
            captured_at = self._capture_rate
        audio = np.concatenate(frames, axis=0).flatten()
        if captured_at is not None and captured_at != self._sample_rate:
            try:
                audio = resample.to_rate(audio, captured_at, self._sample_rate)
            except resample.ResampleError as exc:
                raise RecorderError(
                    f"the recording so far was made at {captured_at} Hz and could "
                    f"not be converted to {self._sample_rate} Hz: {exc}"
                ) from exc
        return audio

    def close(self) -> None:
        """Release the microphone immediately.  Idempotent."""
        with self._state_lock:
            with self._frames_lock:
                self._capturing.clear()
                self._settle_gate_locked(Readiness.CANCELLED, "")
                self._frames.clear()
            self._close_stream_locked()

    # ------------------------------------------------------------------
    # Audio callback (PortAudio's own thread)
    # ------------------------------------------------------------------

    def _callback(
        self,
        generation: int,
        indata: np.ndarray,
        frames: int,  # noqa: ARG002 — PortAudio's signature
        time_info: object,  # noqa: ARG002 — PortAudio's signature
        status: object,
    ) -> None:
        """Buffer one block while capturing; discard it otherwise.

        *generation* is bound to the stream when it is opened
        (:meth:`_open_with_device`), so this is a block from a known recording
        rather than from whichever one happens to be current.

        Takes ``_frames_lock`` and nothing else — never ``_state_lock``, see the
        module docstring's deadlock note.
        """
        if status:
            logger.debug("sounddevice callback status: %s", status)
        if not self._capturing.is_set():
            # A stop() racing us: consumed and discarded.
            return

        just_capped = False
        level_failure: Exception | None = None
        with self._frames_lock:
            if generation != self._generation:
                # A block from a stream this recorder has moved on from.  It must
                # not be buffered into the current dictation, and it must not tell
                # the current dictation's gate that its own microphone is alive.
                return
            # Re-check under the lock: a concurrent stop() lowers the flag and
            # drains atomically, and a block losing that race is dropped rather
            # than leaked into the next dictation.
            if self._capturing.is_set():
                if self._ready_outcome is None:
                    # The gate.  This is the first block of this recording, and
                    # it is what proves the microphone is really delivering.
                    problem = _format_problem(indata)
                    if problem is not None:
                        # Not buffered: flattening it later would hand Whisper a
                        # sentence nobody said.  See :func:`_format_problem`.
                        self._settle_gate_locked(
                            Readiness.FORMAT_INVALIDATED, problem
                        )
                        return
                    self._settle_gate_locked(Readiness.READY, "")
                if self._samples >= self._max_samples:
                    # The cap. Stop growing, but keep consuming — the stream has
                    # to stay drained, and what was already captured is still a
                    # dictation the user is owed.
                    just_capped = not self._capped
                    self._capped = True
                else:
                    # indata is a view into PortAudio's buffer, which is reused
                    # the moment this returns.  Copy or lose it.
                    self._frames.append(indata.copy())
                    self._samples += indata.shape[0]
                # The sign's level (GitHub issue #403), from the block just
                # accepted and under the lock the buffer is under, so a stop()
                # resetting the level cannot be followed by a stale block.  It
                # takes no lock of its own: see :mod:`tersio.microphone_level`.
                try:
                    self._level.feed(indata)
                except Exception as exc:  # noqa: BLE001
                    # An exception out of this callback stops the stream, and
                    # the level is only for the eyes: said below, outside the
                    # lock, and the dictation goes on.  Whether it is the first
                    # for this recording is decided here, under the lock
                    # start() resets the flag under (GitHub issue #465): a
                    # late block of the last recording cannot set the flag
                    # after the next recording's start has cleared it.
                    if not self._level_failed:
                        self._level_failed = True
                        level_failure = exc

        # Logged outside the lock: start() takes _frames_lock, so a log write
        # inside it would be latency charged to the next dictation's start.
        if level_failure is not None:
            logger.error(
                "the microphone's level could not be measured, so the sign's bars "
                "will not follow the voice for this recording: %s",
                exception_text(level_failure),
                exc_info=level_failure,
            )
        if just_capped:
            logger.warning(
                "this recording has reached the %.0f-minute limit and is no longer "
                "capturing. %s",
                self._max_seconds / 60.0,
                "Tersio will end the dictation here if one is running; nothing "
                "said after this is recorded."
                if self._on_cap is not None
                else "Everything said from now on is lost. Stop the dictation "
                "and start a new one.",
            )
            if self._on_cap is not None:
                try:
                    self._on_cap()
                except Exception as exc:  # noqa: BLE001
                    # This runs inside PortAudio's callback, where an exception
                    # stops the stream: the microphone would go dead under a
                    # dictation that has not been handed over yet.  Said loudly
                    # instead, and the dictation is still ended by its key or by
                    # the lost-release timer (``tersio/lostrelease.py``).
                    logger.error(
                        "the recording reached the cap and nothing could be told "
                        "to end the dictation: %s",
                        exception_text(exc),
                        exc_info=exc,
                    )

    def _settle_gate_locked(self, outcome: Readiness, detail: str) -> None:
        """Settle this recording's readiness gate.  Caller holds ``_frames_lock``.

        Only the first settling counts: a stop() arriving after the microphone
        went live must not turn a recording that happened into a cancellation.
        The outcome is stored before the event is set, so a waiter that sees the
        event always finds one.
        """
        if self._ready_outcome is not None:
            return
        self._ready_outcome = outcome
        self._ready_detail = detail
        self._ready.set()

    # ------------------------------------------------------------------
    # Stream lifecycle (every *_locked helper needs _state_lock held)
    # ------------------------------------------------------------------

    def _stream_alive_locked(self) -> bool:
        """Whether the open stream still reports itself active."""
        try:
            return bool(self._stream is not None and self._stream.active)
        except Exception:  # noqa: BLE001 — a dead stream may raise anything
            return False

    def _open_stream_locked(self, generation: int) -> None:
        """Open the input stream, falling back audibly rather than failing.

        The selection is a *name*, so it is resolved against a fresh enumeration
        every time — that is what stops a reshuffled index from opening another
        live microphone by mistake.  A name that is absent, or present and
        refuses to open, falls back to the system default with a warning; only a
        default that also refuses raises.  A direct hardware name (``…(hw:2,0)``)
        is not looked up at all: it falls back the same way, with a reason of its
        own (GitHub issue #276).

        **The rate is retried on the same device before another device is
        taken** (:meth:`_open_at_a_rate_it_accepts`).  A sound card that will not
        run at 16 kHz is not a broken microphone, and abandoning the one the user
        chose over it would be the wrong-microphone class all over again.
        """
        sd_module = _import_sounddevice()
        index: int | None = None
        why_not_chosen: str | None = None
        self._fallback_pending = None

        if self._selected_name and is_hardware_name(self._selected_name):
            # Never opened (GitHub issue #276): unplugging a device opened through
            # PortAudio's ALSA host API aborts the whole process.  Not "absent" —
            # the device may be right there — so the reason is its own, and the
            # system default is what records.
            why_not_chosen = HARDWARE_REASON
            self._warn_missing(why_not_chosen)
        elif self._selected_name:
            index = _match_input_device(_list_input_devices(sd_module), self._selected_name)
            if index is None:
                why_not_chosen = "is not there"
                self._warn_missing(why_not_chosen)
            else:
                try:
                    self._open_at_a_rate_it_accepts(sd_module, index, generation)
                except Exception as exc:  # noqa: BLE001 — any open failure falls back
                    why_not_chosen = f"would not open ({exc})"
                    self._warn_missing(why_not_chosen)
                else:
                    self._active_name = self._selected_name
                    self._reported_missing = None
                    self._fallback.clear()
                    logger.debug("recording from %r (index %d)", self._selected_name, index)
                    return

        # Either no name was asked for, or the one that was could not be used.
        try:
            self._open_at_a_rate_it_accepts(sd_module, None, generation)
        except Exception as exc:
            self._stream = None
            # No microphone opened at all, so an earlier "recording from the
            # default" is false now (GitHub issue #260, Nicklas 2026-10-03):
            # clear it, the tray drops its line and the card comes down.  When
            # nothing is showing this tells nobody.
            self._fallback.clear()
            raise RecorderError(f"could not open a microphone: {exc}") from exc
        self._active_name = None
        if why_not_chosen is not None:
            # Not said to the shared state yet: the default has opened, which
            # is not the default recording (GitHub issues #251 and #256).
            # :meth:`start` tells it once the readiness gate has passed; every
            # dictation that falls back refreshes it, only a new problem is
            # news (the card), the rest keeps the tray's lines standing.
            self._fallback_pending = (generation, self._selected_name, why_not_chosen)
        logger.debug("recording from the system default microphone")

    def _open_at_a_rate_it_accepts(
        self, sd_module: Any, device: int | None, generation: int
    ) -> None:
        """Open *device*, at the rate wanted if it will, at its own rate if not.

        Sets :attr:`_stream`, :attr:`_capture_rate` and the recording cap on
        success; raises on failure, leaving both untouched.

        Two attempts at most, and the second one only happens when the device
        names a rate of its own (:func:`_device_default_rate`).  The device is
        asked *after* the refusal rather than before, because the open is the
        only honest answer to "will you run at this?" — ``check_input_settings``
        and the enumeration are both reports about the device, and the failure
        this exists for (GitHub issue #6) was a report saying one thing and the
        open doing another.
        """
        wanted = self._sample_rate
        try:
            stream = self._open_with_device(sd_module, device, generation, wanted)
        except Exception as refused:  # noqa: BLE001 — the rate fallback is the point
            fallback = _device_default_rate(sd_module, device)
            if fallback is None or fallback == wanted:
                raise
            logger.info(
                "the microphone would not record at %d Hz (%s) — recording at the "
                "%d Hz it offers and converting to %d Hz instead",
                wanted,
                exception_text(refused),
                fallback,
                wanted,
            )
            try:
                stream = self._open_with_device(sd_module, device, generation, fallback)
            except Exception as also_refused:
                raise RecorderError(
                    f"{wanted} Hz was refused ({refused}) and so was the "
                    f"{fallback} Hz the microphone says it prefers ({also_refused})"
                ) from also_refused
            rate = fallback
        else:
            rate = wanted

        self._stream = stream
        self._capture_rate = rate
        # The cap counts the card's own samples, so it has to be recomputed
        # whenever the card's rate changes.  Left in output-rate samples it would
        # cut a 48 kHz dictation off after three and a bit minutes of the ten.
        self._max_samples = int(self._max_seconds * rate)

    def _warn_missing(self, reason: str) -> None:
        """Complain about the selected microphone, but only once in a row.

        A microphone left unplugged would otherwise produce the same warning on
        every dictation, which trains the user to ignore it.  The state is reset
        as soon as the selection opens again, so the complaint returns if the
        problem does.

        This only logs.  The shared :class:`MicrophoneFallback` is written by
        :meth:`_open_stream_locked` once the default has opened.
        """
        if self._reported_missing != self._selected_name:
            logger.warning(
                "the microphone %r %s — recording from the system default instead",
                self._selected_name,
                reason,
            )
            self._reported_missing = self._selected_name

    def _open_with_device(
        self, sd_module: Any, device: int | None, generation: int, rate: int
    ) -> Any:
        """Construct and start one InputStream; close it again if start fails.

        The callback is bound to *generation* here, which is the only place a
        stream and a recording are tied together: whatever this stream delivers,
        it is delivering it for that recording and no other.
        """
        stream = sd_module.InputStream(
            samplerate=rate,
            channels=_CHANNELS,
            dtype=_DTYPE,
            device=device,
            callback=functools.partial(self._callback, generation),
        )
        try:
            stream.start()
        except Exception:
            try:
                stream.close()
            except Exception:  # noqa: BLE001, S110 — the real error is the one below
                pass
            raise
        return stream

    def _close_stream_locked(self) -> None:
        """Stop and close the stream.  Idempotent."""
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
            stream.close()
        except Exception as exc:  # noqa: BLE001 — a dead device may refuse to close
            logger.warning(
                "error while closing the microphone: %s", exception_text(exc)
            )


__all__ = [
    "READY_TIMEOUT_S",
    "SAMPLE_RATE",
    "MicrophoneNotReady",
    "Readiness",
    "Recorder",
    "RecorderError",
    "list_input_device_names",
]
