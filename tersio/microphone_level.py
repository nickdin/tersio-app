"""How loud the microphone is right now.  One home.

GitHub issue #403.  While Tersio is listening the sign's bars, and the bars in a revision's
instruction field (issue #633), follow the voice,
so something has to say how loud the room is at this moment.  This object is
that one fact: the recorder writes it, the sign and the box's instruction field
read it, and each is handed the same object rather than a copy of it, the way
:class:`tersio.microphone_fallback.MicrophoneFallback` is (``CLAUDE.md`` § Traps:
never keep two copies of shared state).

**Written on PortAudio's audio thread, read on the GTK thread, and neither ever
waits for the other.**  The writer computes a number from the block it was just
handed and stores it with one assignment; the reader reads that one attribute.
There is no lock because there is nothing to protect: one float is replaced by
another, and a reader sees the old one or the new one, never half of either.
That is the whole of "never blocks the recorder": a lock here would be a lock
the audio callback could wait on (``tersio/audio.py``, "Thread-safety and lock
order" — the callback takes ``_frames_lock`` and nothing else).

The level is the *block's* loudness, not a smoothed one.  What the bars do with
it — rise at once, fall gently, spread across five bars — is the drawing's
(:class:`tersio.desktop.signgeometry.LevelBars`), so a test can feed the
recorder and read the raw number back.
"""

from __future__ import annotations

import math

import numpy as np

#: A block quieter than this reads as 0.  Measured against full scale, in
#: decibels of the block's RMS.  A first guess, not a measurement: nobody has
#: yet read a quiet room or a speaking voice off this scale, and the laptop
#: hand-drive in ``docs/acceptance-queue.md`` is what tunes it
#: (``docs/internals/recording.md``).
FLOOR_DB = -50.0

#: A block as loud as this reads as 1; anything louder is clipped to 1 rather
#: than drawn off the sign.  Also a first guess, tuned with the floor above.
CEILING_DB = -14.0


def level_of(block: np.ndarray) -> float:
    """The loudness of one block of samples, from 0.0 (quiet) to 1.0 (loud).

    RMS in decibels, mapped linearly between :data:`FLOOR_DB` and
    :data:`CEILING_DB`: decibels because that is how loudness is heard, so a
    voice twice as far away moves the bars by a steady step rather than
    vanishing.  An empty block, and a block whose samples are not numbers, read
    as 0: the level is only ever for the eyes, and a bar that falls to rest is
    the honest picture of audio nobody can measure.
    """
    if block.size == 0:
        return 0.0
    rms = math.sqrt(float(np.mean(np.square(block, dtype=np.float64))))
    if not math.isfinite(rms) or rms <= 0.0:
        return 0.0
    decibels = 20.0 * math.log10(rms)
    return min(max((decibels - FLOOR_DB) / (CEILING_DB - FLOOR_DB), 0.0), 1.0)


class MicrophoneLevel:
    """The loudness of the last block the microphone delivered.

    :meth:`feed` is the writer's (the recorder's audio callback), :attr:`value`
    the readers' (the sign's bars and the instruction field's, on the GTK thread), and :meth:`reset` puts it back
    to quiet when a recording starts or ends, so one dictation's last loud
    block is never what the next one opens with.
    """

    def __init__(self) -> None:
        self._value = 0.0

    @property
    def value(self) -> float:
        """The latest level, 0.0 to 1.0.  One attribute read; it never waits."""
        return self._value

    def feed(self, block: np.ndarray) -> None:
        """Take the loudness of *block* as the level now.  Cheap, and lock-free."""
        self._value = level_of(block)

    def reset(self) -> None:
        """Quiet again."""
        self._value = 0.0


__all__ = ["CEILING_DB", "FLOOR_DB", "MicrophoneLevel", "level_of"]
