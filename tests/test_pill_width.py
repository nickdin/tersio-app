"""The sign's pill changes width smoothly when its state changes (GitHub issue #441).

Two halves, as in ``tests/test_sign_motion.py``, whose stub GTK and fixtures this
file borrows.  ``signgeometry.width_at`` is plain arithmetic and is called
directly.  ``GtkSign`` is driven over the stubs, whose plate answers ``measure``
the way a plate does (a letter is 10 px, so the three words make a plate 170,
200 and 160 px wide) and remembers the width ``set_size_request`` last asked
for: that request is what the plate's allocation follows.  How the easing looks
on a screen is the laptop hand-drive in ``docs/acceptance-queue.md``.
"""

from __future__ import annotations

import math

import pytest

from tersio.desktop import signgeometry as geometry
from tests.test_sign_motion import Anything, sign, sign_module  # noqa: F401  (fixtures)

LISTENING_PLATE = 170   # 44 picture + 9 letters * 10 + 36 padding and edge
TRANSCRIBING_PLATE = 200
CLEANING_PLATE = 160


# ---------------------------------------------------------------------------
# The width over time
# ---------------------------------------------------------------------------


def test_the_width_is_the_old_one_at_the_start_the_new_one_at_the_end_and_between_in_the_middle() -> None:
    span = geometry.CROSSFADE_SECONDS
    assert geometry.width_at(170, 200, 0.0) == 170
    assert geometry.width_at(170, 200, span) == 200
    assert geometry.width_at(170, 200, span * 5) == 200
    assert 170 < geometry.width_at(170, 200, span / 2) < 200
    assert 160 < geometry.width_at(200, 160, span / 2) < 200


def test_the_width_only_travels_one_way_and_eases_out() -> None:
    span = geometry.CROSSFADE_SECONDS
    widths = [geometry.width_at(100, 200, span * step / 20) for step in range(21)]
    assert widths == sorted(widths)
    # ease-out: the first half of the span covers more than half the distance.
    assert geometry.width_at(100, 200, span / 2) > 150


# ---------------------------------------------------------------------------
# The sign
# ---------------------------------------------------------------------------


def _requested(sign) -> int:
    return sign._plate.requested


def test_a_change_of_state_starts_from_the_width_shown_and_the_plate_is_asked_for_it(sign) -> None:
    """The plate's allocation (its size request) follows the width, it does not jump to the new one."""
    sign._show_now("Listening")
    sign.module.clock.now += 1.0
    sign._show_now("Transcribing")
    assert _requested(sign) == LISTENING_PLATE
    assert sign._plate.measure("h", -1)[1] == LISTENING_PLATE


def test_the_plate_grows_frame_by_frame_and_rests_at_the_new_words_width(sign) -> None:
    sign._show_now("Listening")
    sign.module.clock.now += 1.0
    sign._show_now("Transcribing")
    sizes = []
    for _ in range(6):
        sign.module.clock.now += geometry.CROSSFADE_SECONDS / 5
        sign._tick(None, None)
        sizes.append(_requested(sign))
    # Between the two widths on the way, then released to the word's own width.
    assert all(size == -1 or LISTENING_PLATE <= size <= TRANSCRIBING_PLATE for size in sizes)
    assert LISTENING_PLATE < sizes[0] < sizes[1] <= TRANSCRIBING_PLATE
    assert sizes[-1] == -1
    assert sign._plate.measure("h", -1)[1] == TRANSCRIBING_PLATE


def test_the_width_takes_the_cross_fades_own_span(sign) -> None:
    sign._show_now("Transcribing")
    sign.module.clock.now += 1.0
    sign._show_now("Cleaning")
    sign.module.clock.now += geometry.CROSSFADE_SECONDS * 0.9
    sign._tick(None, None)
    assert _requested(sign) != -1       # still easing just short of the span
    sign.module.clock.now += geometry.CROSSFADE_SECONDS * 0.2
    sign._tick(None, None)
    assert _requested(sign) == -1       # and finished just past it
    assert sign._plate.measure("h", -1)[1] == CLEANING_PLATE


def _plate_width(sign) -> int:
    """The plate's natural width, which is what the window follows."""
    return sign._plate.measure("h", -1)[1]


def test_on_a_shrink_the_plate_itself_eases_down_while_the_old_word_still_shows(sign) -> None:
    """The plate's natural width, not only the size request, lies between the two words (#445, #446)."""
    sign._show_now("Transcribing")
    sign.module.clock.now += 1.0
    sign._show_now("Cleaning")
    assert _plate_width(sign) == TRANSCRIBING_PLATE
    seen = []
    for _ in range(2):    # the first half of the span: the old word still holds the label
        sign.module.clock.now += geometry.CROSSFADE_SECONDS / 5
        sign._tick(None, None)
        assert sign._label.text == "Transcribing"
        seen.append(_plate_width(sign))
    assert all(CLEANING_PLATE < width < TRANSCRIBING_PLATE for width in seen)
    assert seen[0] > seen[1]


def test_a_change_mid_ease_starts_from_the_width_shown_at_that_moment(sign) -> None:
    sign._show_now("Listening")
    sign.module.clock.now += 1.0
    sign._show_now("Transcribing")
    sign.module.clock.now += geometry.CROSSFADE_SECONDS / 4
    sign._tick(None, None)
    shown = geometry.width_at(LISTENING_PLATE, TRANSCRIBING_PLATE, geometry.CROSSFADE_SECONDS / 4)
    assert LISTENING_PLATE < shown < TRANSCRIBING_PLATE

    sign._show_now("Cleaning")

    start, end, *_rest = sign._width
    assert start == pytest.approx(shown)
    assert start != LISTENING_PLATE     # not the old word's width
    assert end == CLEANING_PLATE
    assert _requested(sign) == math.ceil(shown)


def test_a_change_mid_shrink_starts_from_the_width_on_screen_not_the_arithmetic_one(sign) -> None:
    """The width on screen is what the plate measures, and the new ease begins there (#445)."""
    sign._show_now("Transcribing")
    sign.module.clock.now += 1.0
    sign._show_now("Cleaning")
    sign.module.clock.now += geometry.CROSSFADE_SECONDS * 0.3
    sign._tick(None, None)
    on_screen = _plate_width(sign)
    assert CLEANING_PLATE < on_screen < TRANSCRIBING_PLATE

    sign._show_now("Listening")

    assert sign._width[0] == pytest.approx(on_screen, abs=1.0)


@pytest.mark.parametrize("second_change_at", [0.45, 0.8], ids=["before-the-swap", "after-the-swap"])
def test_after_a_change_mid_fade_the_width_ends_no_later_than_the_fade(sign, second_change_at) -> None:
    """The width runs on the fade's clock, so it never moves after the word has faded in (#448)."""
    span = geometry.CROSSFADE_SECONDS
    sign._show_now("Listening")
    sign.module.clock.now += 1.0
    sign._show_now("Transcribing")
    sign.module.clock.now += span * second_change_at
    sign._tick(None, None)
    sign._show_now("Cleaning")

    for _ in range(400):
        sign.module.clock.now += span / 100
        sign._tick(None, None)
        if sign._fade is None:
            break
    assert sign._fade is None
    assert sign._width is None
    assert _requested(sign) == -1
    assert _plate_width(sign) == CLEANING_PLATE


def test_with_animations_off_the_width_is_the_new_words_at_once_and_no_frame_is_scheduled(sign) -> None:
    sign.module.settings.animations = False
    sign._show_now("Listening")
    sign._show_now("Transcribing")
    assert _requested(sign) == -1
    assert sign._plate.measure("h", -1)[1] == TRANSCRIBING_PLATE
    assert sign._width is None
    assert sign._graphic.ticks_added == 0
    assert sign._graphic.ticks == {}


def test_a_sign_that_appears_takes_its_words_width_with_no_ease(sign) -> None:
    sign._show_now("Cleaning")
    assert sign._width is None
    assert _requested(sign) == -1
    assert sign._plate.measure("h", -1)[1] == CLEANING_PLATE


def test_hiding_drops_a_width_in_progress(sign) -> None:
    sign._show_now("Listening")
    sign.module.clock.now += 1.0
    sign._show_now("Transcribing")
    sign._hide_now()
    assert sign._width is None
    assert _requested(sign) == -1


def test_the_label_keeps_its_word_while_the_width_is_measured(sign) -> None:
    sign._show_now("Listening")
    sign.module.clock.now += 1.0
    sign._show_now("Transcribing")
    assert sign._label.text == "Listening"   # the word swaps half-way through the fade, not before
