"""The sign says *Translating* while a translated dictation is with the cleanup (GitHub issue #560).

Asked for by Nicklas on 2026-12-04 after the #471 hand-drive; the picture was
designed in #561 and approved there.  "Translating" is the *mode*
(``MODE_TRANSLATED``), decided before the cleanup answers, so the sign makes no
claim about the result.  A cleaned dictation still says *Cleaning*; a raw one
says neither.

Driven at three seams: :func:`tersio.pipeline.process` with a presenter that
records the order it was told things in, :class:`tersio.overlay.OverlayPresenter`
over a fake sign, and the sign itself over the stubbed GTK of ``test_sign_motion``.
"""

from __future__ import annotations

import asyncio

import pytest

from test_cleaning_sign import OrderedPresenter
from test_overlay import _dictation, _parts
from test_pipeline import FakeCleaner, FakeTranscriber, _run
from test_sign_motion import (  # noqa: F401  (fixtures: pytest finds them by name)
    FakeCairo,
    _as_strokes,
    _still_frame_strokes,
    sign,
    sign_module,
)
from tersio import overlay, pipeline
from tersio.cleanup import CleanupUnavailable
from tersio.desktop import signgeometry as geometry


# ---------------------------------------------------------------------------
# The pipeline names the state from the mode, and only where the cleanup is reached
# ---------------------------------------------------------------------------


def test_a_translated_dictation_says_translating_not_cleaning_before_the_cleanup_runs() -> None:
    """Turns red when the pipeline still calls ``cleaning()`` for a translation,
    when it calls ``translating()`` after ``cleaner.clean`` has returned, or when
    it says both."""
    presenter = OrderedPresenter()

    class OrderRecordingCleaner(FakeCleaner):
        def clean(self, text, profile, *, language, translate):  # noqa: ANN001, ANN201
            presenter.order.append("clean")
            return super().clean(text, profile, language=language, translate=translate)

    _outcome, _parts_used, _written = _run(
        pipeline.MODE_TRANSLATED, presenter=presenter, cleaner=OrderRecordingCleaner()
    )

    assert presenter.order == ["translating", "clean", "present"]


def test_a_cleaned_dictation_still_says_cleaning_and_never_translating() -> None:
    """Turns red when ``translating()`` is called for a cleaned dictation."""
    presenter = OrderedPresenter()

    _run(pipeline.MODE_CLEANED, presenter=presenter)

    assert "cleaning" in presenter.order
    assert "translating" not in presenter.order


def test_a_raw_dictation_says_neither() -> None:
    """Turns red when a raw dictation, which never reaches the cleanup, shows either state."""
    presenter = OrderedPresenter()

    outcome, _, _ = _run(pipeline.MODE_RAW, presenter=presenter)

    assert outcome == "pasted_raw"
    assert "cleaning" not in presenter.order
    assert "translating" not in presenter.order


@pytest.mark.parametrize(
    "overrides",
    [
        {"cleaner": CleanupUnavailable("no key stored", "Store one.")},
        {"cleaner": None},
        {"transcriber": FakeTranscriber(text="")},
    ],
    ids=["no-key", "no-cleaner", "empty"],
)
def test_a_translation_that_never_reaches_the_cleanup_never_says_translating(overrides) -> None:
    """Turns red when the state is said before the key check, the empty check or
    the cleaner check: the sign would claim work that never started."""
    presenter = OrderedPresenter()

    _run(pipeline.MODE_TRANSLATED, presenter=presenter, **overrides)

    assert "translating" not in presenter.order
    assert "cleaning" not in presenter.order


# ---------------------------------------------------------------------------
# The overlay draws the word
# ---------------------------------------------------------------------------


def test_the_new_word_is_translating() -> None:
    """Checked by value, written from the ticket: the sign is the only place it appears."""
    assert overlay.TRANSLATING == "Translating"
    assert geometry.state_for_words("Translating") == geometry.TRANSLATING


def test_the_overlay_draws_translating_for_a_translation_and_not_cleaning() -> None:
    """Turns red when the overlay draws ``CLEANING`` under the new call."""
    presenter, sign_stub, inner = _parts()

    async def go() -> None:
        await presenter.listening()
        await presenter.transcribing()
        await presenter.translating()
        await presenter.present(_dictation())

    asyncio.run(go())

    assert sign_stub.drawn == [
        overlay.LISTENING, overlay.TRANSCRIBING, "Translating", None
    ]
    assert inner.calls == ["listening", "transcribing", "translating", "present"]


# ---------------------------------------------------------------------------
# The loop, read off docs/design/components/Sign/motion/translating.svg
# ---------------------------------------------------------------------------


def test_the_loop_is_two_point_four_seconds() -> None:
    assert geometry.LOOP_SECONDS[geometry.TRANSLATING] == 2.4


def test_time_zero_is_the_still_file() -> None:
    """Compared with ``assets/sign/translating.svg`` as the file says it, so a
    still frame that is Cleaning's, or one with a stroke missing, turns it red."""
    assert _as_strokes(geometry.shapes(geometry.TRANSLATING, 0.0), "translating") == _still_frame_strokes(
        "translating"
    )
    assert _as_strokes(geometry.still(geometry.TRANSLATING), "translating") == _still_frame_strokes(
        "translating"
    )


def _at(phase: float):  # noqa: ANN202
    return geometry.shapes(geometry.TRANSLATING, phase * 2.4)


def test_the_two_left_hand_lines_are_muted_and_the_turn_is_two_width_two_lines() -> None:
    lines = _at(0.0)
    assert [line.muted for line in lines] == [True, True, False, False, False, False]
    assert [line.width for line in lines[2:4]] == [2.0, 2.0]


def test_each_line_is_gone_and_back_at_full_length_as_the_original_says() -> None:
    """Values from the SVG's ``values``/``keyTimes``: the first left line has
    shortened to x1=13 and vanished by 0.42, and is back at x1=4 by 0.43."""
    shortened = _at(0.42)[0]
    assert (shortened.x1, shortened.opacity) == pytest.approx((13.0, 0.0))
    back = _at(0.43)[0]
    assert (back.x1, back.opacity) == pytest.approx((4.0, 0.0))
    assert _at(0.9)[0].opacity == pytest.approx(geometry.MUTED_ALPHA)


def test_a_right_hand_line_shortens_from_the_right_and_returns_on_the_ease() -> None:
    gone = _at(0.19)[4]
    assert (gone.x2, gone.opacity) == pytest.approx((30.0, 0.0))
    # Halfway through the eased return (0.32 to 0.52) the symmetric curve is at its middle.
    half = _at(0.42)[4]
    assert half.x2 == pytest.approx(33.0, abs=0.01)


# ---------------------------------------------------------------------------
# The sign
# ---------------------------------------------------------------------------


def test_with_animations_off_translating_holds_its_own_still_frame(sign) -> None:  # noqa: F811
    """Turns red when the new state has no still frame, or holds Cleaning's:
    the strokes are compared with ``assets/sign/translating.svg`` as written."""
    sign.module.settings.animations = False
    sign._show_now("Translating")
    sign.module.clock.now += 1.3
    cr = FakeCairo()

    sign._draw(sign._graphic, cr, 44, 20)

    assert sorted(cr.strokes()) == sorted(
        (x1, y1, x2, y2) for (x1, y1, x2, y2, _w, _o) in _still_frame_strokes("translating")
    )
    assert sign._graphic.ticks == {}, "a frame clock ran with animations off"
    assert sign._label.text == "Translating"
