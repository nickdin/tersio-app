"""A dictation too quiet to hear gets a caution line in the box (GitHub issue #135).

The pipeline decides (``QUIET_PEAK``); the box shows.  No sound setting is ever
touched or named.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import numpy as np
import pytest

from tersio import box, pipeline
from tests.test_box import _dictation, _parts
from tests.test_pipeline import FakePresenter, _run


def _audio(peak: float) -> np.ndarray:
    return np.full(16000, peak, dtype=np.float32)


@pytest.mark.parametrize("mode", [pipeline.MODE_CLEANED, pipeline.MODE_RAW])
def test_a_quiet_recording_reaches_the_presenter_marked_on_both_roads(mode: str) -> None:
    _, parts, _ = _run(mode, audio=_audio(pipeline.QUIET_PEAK / 2), presenter=FakePresenter())

    assert parts["presenter"].shown[0].too_quiet is True


@pytest.mark.parametrize("mode", [pipeline.MODE_CLEANED, pipeline.MODE_RAW])
def test_a_recording_at_or_above_the_threshold_is_not_marked(mode: str) -> None:
    _, parts, _ = _run(mode, audio=_audio(pipeline.QUIET_PEAK), presenter=FakePresenter())

    assert parts["presenter"].shown[0].too_quiet is False


def test_the_once_per_run_quiet_notification_is_gone() -> None:
    _, parts, _ = _run(audio=_audio(0.01), presenter=FakePresenter())

    assert parts["notifier"].said == []


def test_the_box_shows_the_quiet_line_only_for_a_quiet_dictation() -> None:
    presenter, drawing, _, _ = _parts()
    asyncio.run(presenter.present(_dictation()._replace(too_quiet=True)))
    assert drawing.shown[-1][3] == box.TOO_QUIET

    presenter, drawing, _, _ = _parts()
    asyncio.run(presenter.present(_dictation()))
    assert drawing.shown[-1][3] is None


def test_the_quiet_line_sits_beside_the_numbers_line() -> None:
    marked = box.marks(_dictation(numbers_changed=True)._replace(too_quiet=True))

    assert marked == f"{box.NUMBERS_CHANGED}\n{box.TOO_QUIET}"


def test_the_quiet_line_points_at_the_sound_settings_and_names_no_control() -> None:
    assert "sound settings" in box.TOO_QUIET


def test_no_mixer_control_name_or_command_is_in_the_source() -> None:
    pattern = re.compile(
        r"amixer|alsamixer|alsactl|pavucontrol|wpctl|pactl|PGA\d|Capture Volume", re.I
    )
    hits = [
        f"{path}:{n}"
        for path in Path("tersio").rglob("*.py")
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if pattern.search(line)
    ]
    assert hits == []
