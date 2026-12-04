"""What the sign's small picture looks like at a given moment (GitHub issue #402).

Pure arithmetic, no GTK: ``shapes(state, seconds)`` answers the strokes of one
state at one moment, and ``layershell.py`` only paints them.  Keeping the two
apart is what lets a test call the geometry without a screen, and it means the
drawing callback computes nothing: it asks for the strokes and draws them.

The strokes' numbers are read off the animated originals in
``docs/design/components/Sign/motion/`` (44 by 20 units; strokes 3 wide with
round ends).  The module also holds a piece of motion that is *not* read off
an original, whose constants were chosen: the smoother that moves Listening's
bars with the microphone level (:class:`LevelBars`, GitHub issue #403).  Time zero is the originals' time zero.  For Listening and
Cleaning that is exactly the still frame in ``docs/design/assets/sign/``.  For
Transcribing the bars are the still frame's and the two written strokes have
not been written yet, as in the original (its dash offset starts at the full
length), so they are absent at time zero; the still frame is :func:`still`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: The picture's size in units; one unit is one pixel.
WIDTH = 44
HEIGHT = 20

LISTENING = "listening"
TRANSCRIBING = "transcribing"
CLEANING = "cleaning"

#: The loop lengths, in seconds, from the originals.
LOOP_SECONDS = {LISTENING: 1.4, TRANSCRIBING: 1.8, CLEANING: 2.0}

#: The sign's words, which are fixed (``docs/design/components/Sign/README.md``).
_STATE_OF_WORDS = {
    "Listening": LISTENING,
    "Transcribing": TRANSCRIBING,
    "Cleaning": CLEANING,
}

#: How long the graphic and the word take to cross-fade (token ``duration-state``).
CROSSFADE_SECONDS = 0.14

#: The muted stroke's opacity (``on-plate-muted``).
MUTED_ALPHA = 0.66

_STROKE = 3.0
_EASE = ((0.45, 0.0), (0.55, 1.0))


def state_for_words(words: str) -> str | None:
    """The state a sign word belongs to, or ``None`` for a word that is none of them."""
    return _STATE_OF_WORDS.get(words)


@dataclass(frozen=True)
class Line:
    """One round-ended stroke.  *muted* marks a stroke the design draws muted; its
    *opacity* already carries :data:`MUTED_ALPHA`, and the sign paints every
    stroke in one colour at that opacity."""

    x1: float
    y1: float
    x2: float
    y2: float
    width: float = _STROKE
    opacity: float = 1.0
    muted: bool = False


# --------------------------------------------------------------------------
# Keyframes, the way SVG animation reads them
# --------------------------------------------------------------------------


def _bezier_ease(progress: float, control: tuple[tuple[float, float], tuple[float, float]]) -> float:
    """CSS-style cubic-bezier easing: the y of the curve at the x of *progress*."""
    (x1, y1), (x2, y2) = control

    def coordinate(a: float, b: float, s: float) -> float:
        return 3 * a * s * (1 - s) ** 2 + 3 * b * s**2 * (1 - s) + s**3

    low, high = 0.0, 1.0
    for _ in range(40):
        mid = (low + high) / 2
        if coordinate(x1, x2, mid) < progress:
            low = mid
        else:
            high = mid
    return coordinate(y1, y2, (low + high) / 2)


def _keyframes(
    values: tuple[float, ...],
    phase: float,
    *,
    times: tuple[float, ...] | None = None,
    splines=None,
) -> float:
    """The value at *phase* (0 to 1 of a loop) between evenly or explicitly timed keys.

    *splines* is one easing curve for every segment, or ``None`` for a straight line.
    """
    if times is None:
        count = len(values) - 1
        times = tuple(index / count for index in range(len(values)))
    for index in range(len(values) - 1):
        start, end = times[index], times[index + 1]
        if phase <= end or index == len(values) - 2:
            span = end - start
            progress = 0.0 if span == 0 else min(max((phase - start) / span, 0.0), 1.0)
            if splines is not None:
                progress = _bezier_ease(progress, splines)
            return values[index] + (values[index + 1] - values[index]) * progress
    return values[-1]


# --------------------------------------------------------------------------
# The three states
# --------------------------------------------------------------------------

#: Listening's five bars: x, then the y1 and y2 keyframes (keyTimes 0, .2, .4, .6, .8, 1).
_LISTENING_BARS = (
    (4, (8, 5, 4, 5, 5, 8), (12, 15, 16, 15, 15, 12)),
    (13, (5, 4, 4, 8, 8, 5), (15, 16, 16, 12, 12, 15)),
    (22, (3, 4, 5, 3, 4, 3), (17, 16, 15, 17, 16, 17)),
    (31, (6, 8, 9, 5, 6, 6), (14, 12, 11, 15, 14, 14)),
    (40, (8, 8, 9, 4, 3, 8), (12, 12, 11, 16, 17, 12)),
)
_LISTENING_TIMES = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)


def _listening(phase: float) -> tuple[Line, ...]:
    return tuple(
        Line(
            x, _keyframes(top, phase, times=_LISTENING_TIMES, splines=_EASE),
            x, _keyframes(bottom, phase, times=_LISTENING_TIMES, splines=_EASE),
        )
        for x, top, bottom in _LISTENING_BARS
    )


def _written(start: float, length: float, offset: float, y: float = 10.0) -> tuple[Line, ...]:
    """A stroke whose *offset* of its length is still unwritten, from the left."""
    visible = length - offset
    if visible <= 0:
        return ()
    return (Line(start, y, start + visible, y),)


def _transcribing(phase: float) -> tuple[Line, ...]:
    shrink = _keyframes((0, 1, 0), phase, splines=_EASE)
    bars = (
        Line(4, 3 + 3 * shrink, 4, 17 - 3 * shrink),
        Line(11, 6 + 2 * shrink, 11, 14 - 2 * shrink),
    )
    opacity = _keyframes((1, 1, 0, 0), phase, times=(0.0, 0.8, 0.94, 1.0))
    first = _keyframes((9, 9, 0, 0), phase, times=(0.0, 0.05, 0.28, 1.0))
    second = _keyframes((6, 6, 0, 0), phase, times=(0.0, 0.34, 0.55, 1.0))
    strokes = _written(19, 9, first) + _written(34, 6, second)
    return bars + tuple(
        Line(s.x1, s.y1, s.x2, s.y2, opacity=opacity) for s in strokes
    )


def _cleaning(phase: float) -> tuple[Line, ...]:
    lines = (Line(4, 6, 28, 6), Line(4, 14, 20, 14))
    first_bit = _keyframes((1, 1, 0, 0, 1), phase, times=(0.0, 0.59, 0.65, 0.92, 1.0))
    second_bit = _keyframes((1, 1, 0, 0, 1), phase, times=(0.0, 0.45, 0.51, 0.92, 1.0))
    bits = (
        Line(34, 6, 40, 6, opacity=first_bit * MUTED_ALPHA, muted=True),
        Line(26, 14, 30, 14, opacity=second_bit * MUTED_ALPHA, muted=True),
    )
    sweep_opacity = _keyframes((0, 0.9, 0.9, 0, 0), phase, times=(0.0, 0.05, 0.66, 0.74, 1.0))
    # Two segments with two curves: ease to 40 by 72 % of the loop, then hold.
    if phase <= 0.72:
        shift = 40 * _bezier_ease(phase / 0.72, _EASE)
    else:
        shift = 40.0
    sweep = Line(2 + shift, 2, 2 + shift, 18, width=2.0, opacity=sweep_opacity)
    return lines + bits + (sweep,)


# --------------------------------------------------------------------------
# Listening from the microphone (GitHub issue #403)
# --------------------------------------------------------------------------

#: The five bars' x, the same as the stand-in loop's (``_LISTENING_BARS``).
_BAR_XS = (4, 13, 22, 31, 40)

#: A bar at rest, and at full level, as its half-length from the picture's
#: middle.  Full is the tallest bar of the still frame (3 to 17); at rest the
#: round ends of a 3-wide stroke make a dot, so the sign never shows nothing.
_REST_HALF = 1.0
_FULL_HALF = 7.0

#: How fast the drawn level answers the microphone: a rise is followed almost
#: at once, a fall is let down gently so a pause between words does not make the
#: bars flicker.  Time constants in seconds.
LEVEL_RISE_SECONDS = 0.03
LEVEL_FALL_SECONDS = 0.15

#: How often the middle bar's level moves one place outwards, so the voice
#: appears to travel from the middle to the sides.
LEVEL_STEP_SECONDS = 0.07


class LevelBars:
    """Listening's five bars drawn from the microphone's level, not from a loop.

    Plain state and arithmetic, no GTK: :meth:`step` is told the level and how
    long it has been since the last step, and :meth:`strokes` answers the bars.
    The middle bar shows the smoothed level now, the two beside it what it was
    one :data:`LEVEL_STEP_SECONDS` ago, and the outer two two steps ago, so a
    word spreads outwards and settles.  Silence settles every bar to a dot.

    It belongs to the sign's one GTK thread and is stepped from the frame clock;
    the level it is given has already been read from the shared
    :class:`tersio.microphone_level.MicrophoneLevel` by the caller.
    """

    def __init__(self) -> None:
        self._now = 0.0
        self._history = [0.0, 0.0]
        self._since_step = 0.0

    def step(self, level: float, seconds: float) -> None:
        """Move on *seconds* towards *level* (0.0 to 1.0)."""
        seconds = max(seconds, 0.0)
        level = min(max(level, 0.0), 1.0)
        constant = LEVEL_RISE_SECONDS if level > self._now else LEVEL_FALL_SECONDS
        self._now = level + (self._now - level) * math.exp(-seconds / constant)
        self._since_step += seconds
        while self._since_step >= LEVEL_STEP_SECONDS:
            self._since_step -= LEVEL_STEP_SECONDS
            self._history = [self._now, self._history[0]]

    @property
    def now(self) -> float:
        """The smoothed level the middle bar shows."""
        return self._now

    def strokes(self) -> tuple[Line, ...]:
        """The five bars at this level."""
        levels = (self._history[1], self._history[0], self._now, self._history[0], self._history[1])
        bars = []
        for x, level in zip(_BAR_XS, levels):
            half = _REST_HALF + (_FULL_HALF - _REST_HALF) * level
            bars.append(Line(x, 10.0 - half, x, 10.0 + half))
        return tuple(bars)


_MOMENTS = {LISTENING: _listening, TRANSCRIBING: _transcribing, CLEANING: _cleaning}


def shapes(state: str, seconds: float) -> tuple[Line, ...]:
    """The strokes of *state* *seconds* into its loop, which repeats.

    Raises ``KeyError`` for a state that is none of the three.
    """
    moment = _MOMENTS[state]
    loop = LOOP_SECONDS[state]
    return moment((seconds % loop) / loop)


def still(state: str) -> tuple[Line, ...]:
    """The state's still frame: what it shows with GTK's animation setting off.

    Identical to ``docs/design/assets/sign/<state>.svg``.
    """
    if state == TRANSCRIBING:
        return (
            Line(4, 3, 4, 17),
            Line(11, 6, 11, 14),
            Line(19, 10, 28, 10),
            Line(34, 10, 40, 10),
        )
    return shapes(state, 0.0)


# --------------------------------------------------------------------------
# The cross-fade between two states
# --------------------------------------------------------------------------


def crossfade(elapsed: float) -> tuple[float, bool]:
    """How a change of state shows *elapsed* seconds after it began.

    Returns the opacity of the graphic and the word, and whether the new state
    is the one to show.  The old state fades out over the first half of
    :data:`CROSSFADE_SECONDS`, the new one in over the second half.  After the
    whole span it is ``(1.0, True)`` for ever.
    """
    half = CROSSFADE_SECONDS / 2
    if elapsed >= CROSSFADE_SECONDS:
        return 1.0, True
    if elapsed < half:
        return 1.0 - max(elapsed, 0.0) / half, False
    return (elapsed - half) / half, True


# --------------------------------------------------------------------------
# The pill's width across a change of state (GitHub issue #441)
# --------------------------------------------------------------------------

#: The design system's ``ease-out`` (``cubic-bezier(0.2, 0, 0, 1)``): the width
#: leaves fast and settles gently on the new word's width.
_WIDTH_EASE = ((0.2, 0.0), (0.0, 1.0))


def width_at(
    start: float, end: float, elapsed: float, span: float = CROSSFADE_SECONDS
) -> float:
    """The pill's width *elapsed* seconds after a change of state began.

    It is *start* at the beginning and *end* once *span* has passed, and eases
    between them.  *span* is :data:`CROSSFADE_SECONDS` (token ``duration-state``)
    for a fresh change, and what the cross-fade has left when the change arrived
    while one was running, so the width and the fade end together.  *start* is the width on screen at the moment the change
    arrived, which is not the old word's width when the change arrived while an
    earlier one was still easing.
    """
    if elapsed >= span:
        return end
    progress = max(elapsed, 0.0) / span
    return start + (end - start) * _bezier_ease(progress, _WIDTH_EASE)
