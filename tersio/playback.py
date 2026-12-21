"""Plays a kept recording through Tersio's own audio output (#514).

The History's *Play* used to hand the recording to the desktop's default
program, which opened a separate player window.  Nicklas ruled that out on
2026-12-03: a recording plays inside Tersio.  :class:`Playback` is that player.

**One road to the card.**  It reaches ``sounddevice`` through
:func:`tersio.sounds._import_sounddevice`, the seam the start and stop tones
use, so the suite's sound-card wall (``conftest.py``) stands in front of it
too and there is no second copy of how sound reaches the card.

**A stream of its own.**  Two facts shaped it.  Module-level
``sounddevice.play()`` stops whatever the last module-level ``play()`` started,
so a recording played that way would be cut by the next tone and would cut it;
and :class:`tersio.sounds.Sounds` runs everything on one in-order thread, so a
long recording played there would hold up the tones.  Playback therefore owns
an ``OutputStream`` per recording, fed by a callback on the card's own thread.
It never uses the tones' thread.  Reading a recording, opening its stream and
stopping the previous one are done on a thread of the player's own, so
:meth:`Playback.play` and ``Playback.stop(wait=False)`` (the drawing's presses,
on the GTK thread) return at once; only ``Playback.stop()`` with its default
*wait* blocks its caller, until the card has stopped, and the daemon runs that
one off its event loop.

**It says why it did not play.**  A recording that is gone, one that is not a
WAV Tersio wrote, and a card that would not take it each end the playback with
a sentence (the ``ended`` callback's ``words``); nothing is swallowed.
Stopping, on the other hand, is not an ending: a run that was stopped, or
replaced by the next recording, never calls ``ended``.
"""
from __future__ import annotations

import logging
import threading
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from tersio import sounds
from tersio.exception_text import exception_message, exception_text

logger = logging.getLogger(__name__)

#: ``ended(stamp, words)``: *words* is ``None`` when the recording played to its
#: end, and a sentence saying why when it could not be played.
Ended = Callable[[str, "str | None"], None]


#: How long a stop that waits, or a recording about to be opened, waits for each
#: stream still being stopped on a thread of the player's own.
_STOP_WAIT_SECONDS = 5.0


class PlaybackError(Exception):
    """A recording that cannot be played; the message says why, in words."""


def _read(path: Path) -> "tuple[np.ndarray, int]":
    """The samples of the WAV at *path* as ``int16`` rows of one frame, and its rate."""
    try:
        with wave.open(str(path), "rb") as kept:
            channels, width, rate, count = (
                kept.getnchannels(),
                kept.getsampwidth(),
                kept.getframerate(),
                kept.getnframes(),
            )
            raw = kept.readframes(count)
    except FileNotFoundError as exc:
        raise PlaybackError("the recording is no longer there") from exc
    except (wave.Error, EOFError) as exc:
        raise PlaybackError(f"it is not a recording Tersio wrote ({exc})") from exc
    except OSError as exc:
        # The row gets the system's short reason; the error number and the path
        # are for the log, which names the path itself because a read that fails
        # once the file is open does not (#607).
        logger.error("the recording %s could not be read: %s", path, exception_text(exc))
        reason = f" ({exc.strerror})" if exc.strerror else ""
        raise PlaybackError(f"it could not be read{reason}") from exc
    if width != 2 or channels < 1:
        raise PlaybackError(
            f"it is not a recording Tersio wrote ({channels} channels of {width * 8} bits)"
        )
    if not raw:
        raise PlaybackError("it holds no sound")
    samples = np.frombuffer(raw, dtype="<i2")
    return samples[: len(samples) - len(samples) % channels].reshape(-1, channels), rate


def _on_a_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="tersio-playback", daemon=True).start()


class _Run:
    """One recording being played: its stream, and whether it is over."""

    def __init__(self, stamp: str, path: Path, ended: Ended) -> None:
        self.stamp = stamp
        self.path = path
        self.ended = ended
        self.stream: Any = None
        self.position = 0
        #: Decided once, under :attr:`lock`, by whichever of stop and the end of
        #: the recording gets there first; the other does nothing.
        self.released = False
        self.lock = threading.Lock()
        #: Set the moment a stop or a replacement is asked for, before the
        #: stream is stopped (which may happen on another thread, later), so a
        #: stream still being opened is never started after that.
        self.cancelled = threading.Event()


class Playback:
    """Plays one recording at a time; starting another stops the first.

    ``background`` is where a recording is read, its stream opened and a stream
    released: a thread of its own by default, and a plain call in tests that want
    to see the work.  :meth:`play` and ``stop(wait=False)`` return at once.
    ``stop()`` returns once the card has stopped sounding what was playing, so a
    caller that waits for it may open the microphone next; a stop that comes
    while a recording is still being read returns before any stream exists, and
    the recording then never starts.
    """

    def __init__(
        self, *, background: "Callable[[Callable[[], None]], None] | None" = None
    ) -> None:
        self._background = background if background is not None else _on_a_thread
        self._current: "_Run | None" = None
        self._lock = threading.Lock()
        self._listeners: "list[Callable[[], None]]" = []
        #: One event per release of a stream that has begun and not finished
        #: (a stop the drawing asked for without waiting); guarded by :attr:`_lock`.
        self._releasing: "list[threading.Event]" = []

    @property
    def playing(self) -> "str | None":
        """The stamp of the recording playing, or ``None``."""
        with self._lock:
            return self._current.stamp if self._current is not None else None

    def watch(self, listener: "Callable[[], None]") -> None:
        """Call *listener*, from the thread that stopped it, whenever :meth:`stop`
        stopped a recording.  A stop is not an ending, so ``ended`` says nothing
        of it; whoever draws :attr:`playing` is told here (#542)."""
        self._listeners.append(listener)

    @property
    def active(self) -> bool:
        """Whether the card may still be sounding a recording: one plays, or the
        stream of one that was stopped has not finished stopping."""
        with self._lock:
            return self._current is not None or bool(self._releasing)

    def play(self, stamp: str, path: Path, ended: Ended) -> None:
        """Play the recording at *path*, stopping any other first.

        *stamp* (the recording's) names it in :attr:`playing` and in
        *ended*, which is called once, from another thread, when it ends or
        cannot be played, and not at all when it is stopped.  Returns at once;
        the rest is done on threads of the player's own.  The recording this one
        replaces is stopped by a piece of work of its own.  This recording's work
        waits for that stop, and for every earlier replacement and
        ``stop(wait=False)`` whose stream was still stopping when this was
        called, and then reads the recording and opens its stream, so it does not
        sound over an earlier one.
        Each wait is bounded: a stop that does not finish is logged as an error
        and the recording is opened anyway.  A recording stopped or replaced
        while it waits is never opened.
        """
        run = _Run(stamp, path, ended)
        with self._lock:
            # Taken under the same hold that makes this run current, so a job
            # only waits for releases older than itself and its own
            # replacement's, and no two jobs can wait for each other.
            waited_for = list(self._releasing)
            before, self._current = self._current, run
            releasing = self._begin_release() if before is not None else None
            if releasing is not None:
                waited_for.append(releasing)

        def work() -> None:
            self._wait_for(waited_for)
            if not run.cancelled.is_set():
                self._open(run)

        if before is not None and releasing is not None:
            before.cancelled.set()
            # A piece of work of its own, handed over first: a stop that never
            # returns costs this recording the bounded wait and no more.
            self._background(lambda: self._release_and_finish(before, releasing))
        self._background(work)

    def stop(self, *, wait: bool = True) -> None:
        """Stop what is playing, if anything, and say nothing about it to its
        ``ended``; the listeners of :meth:`watch` are told.

        With *wait* (the default, the dictation's road) this returns once the
        card has stopped sounding it, however the stop began, so the microphone
        may open next; a stop that comes while a recording is still being read
        has no stream yet, and the recording will never start.  Without it (the
        drawing's presses, on the GTK thread, where a real card's stop waits for
        its buffers) the stop is handed to a thread of the player's own and
        :attr:`playing` is already ``None`` on return; :attr:`active` says when
        the card has finished.
        """
        with self._lock:
            run, self._current = self._current, None
            releasing = self._begin_release() if run is not None and not wait else None
        if run is not None:
            run.cancelled.set()
            self._tell_the_listeners()
            if releasing is None:
                self._release(run)
            else:
                self._background(lambda: self._release_and_finish(run, releasing))
        if wait:
            self._wait_for_the_releases()

    # ------------------------------------------------------------------

    def _tell_the_listeners(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception as exc:  # noqa: BLE001 — one listener's failure is said, not passed on
                logger.error("a playback listener failed: %s", exception_text(exc))

    def _begin_release(self) -> threading.Event:
        """Count a release that is about to run elsewhere.  Call under :attr:`_lock`."""
        done = threading.Event()
        self._releasing.append(done)
        return done

    def _release_and_finish(self, run: _Run, done: threading.Event) -> None:
        try:
            self._release(run)
        finally:
            with self._lock:
                self._releasing.remove(done)
            done.set()

    def _wait_for_the_releases(self) -> None:
        with self._lock:
            waiting = list(self._releasing)
        self._wait_for(waiting)

    @staticmethod
    def _wait_for(releases: "list[threading.Event]") -> None:
        for done in releases:
            if not done.wait(_STOP_WAIT_SECONDS):
                logger.error(
                    "a playback stream was still stopping after %s seconds", _STOP_WAIT_SECONDS
                )

    def _open(self, run: _Run) -> None:
        try:
            samples, rate = _read(run.path)
            card = sounds._import_sounddevice()  # noqa: SLF001 — the shared, walled seam

            def fill(outdata: np.ndarray, frames: int, time: Any, status: Any) -> None:
                chunk = samples[run.position : run.position + frames]
                outdata[: len(chunk)] = chunk
                if len(chunk) < frames:
                    outdata[len(chunk) :] = 0
                    raise card.CallbackStop
                run.position += frames

            stream = card.OutputStream(
                samplerate=rate,
                channels=samples.shape[1],
                dtype="int16",
                callback=fill,
                finished_callback=lambda: self._background(lambda: self._finished(run)),
            )
            late = False
            with run.lock:
                if run.released or run.cancelled.is_set():
                    late = True
                else:
                    run.stream = stream
                    # Started under the lock, so a stop cannot slip in between
                    # its look at the flag and the start.
                    stream.start()
            if late:
                self._close(stream)
        except PlaybackError as exc:
            self._end(run, str(exc))
        except Exception as exc:  # noqa: BLE001 — said on the row, below
            logger.error("a recording could not be played: %s", exception_text(exc))
            self._end(
                run,
                f"Tersio's sound output would not take it ({exception_message(exc)})",
            )

    def _finished(self, run: _Run) -> None:
        """The stream has played the recording out (its own finished callback,
        handed to a thread: a stream cannot be closed from inside it)."""
        self._end(run, None)

    def _end(self, run: _Run, words: "str | None") -> None:
        with self._lock:
            if self._current is run:
                self._current = None
        if self._release(run):
            run.ended(run.stamp, words)

    def _release(self, run: _Run) -> bool:
        """Stop and close *run*'s stream, once.  ``False`` if that was already done."""
        with run.lock:
            if run.released:
                return False
            run.released = True
            stream = run.stream
        if stream is not None:
            self._close(stream)
        return True

    @staticmethod
    def _close(stream: Any) -> None:
        for step in (stream.stop, stream.close):
            try:
                step()
            except Exception as exc:  # noqa: BLE001 — a stream that will not close costs nothing more
                logger.warning(
                    "a playback stream's %s failed: %s", step.__name__, exception_text(exc)
                )


__all__ = ["Ended", "Playback", "PlaybackError"]
