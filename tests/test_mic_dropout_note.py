"""The box says when the microphone dropped mid-dictation (GitHub issue #245).

``Recorder.stop`` has always kept the blocks captured before a device vanished
and logged a warning.  The user saw an ordinary box with a shorter text.  Now
the recorder reports the seconds it kept, the daemon hands them to the
pipeline, and the box carries a note beside the quiet-input one (#135).
"""

from __future__ import annotations

import asyncio

import pytest

from cleanupsources import FakeCleanupSource
from tersio import box, daemon, pipeline
from tersio.audio import Recorder
from tersio.config import Config
from tersio.shortcuts import default_shortcuts
from tests.test_audio import FakeSoundDevice, _installed, fake_sd  # noqa: F401
from tests.test_box import _dictation
from tests.test_lost_release import (
    FakeNotifier,
    FakePresenter,
    FakeRecorder,
    _never_the_real_log,  # noqa: F401
)
from tests.test_pipeline import FakePresenter as PipelinePresenter, _run

CLEANED_KEY = default_shortcuts()[0].id


def _record_with_a_dropout(fake_sd: FakeSoundDevice) -> Recorder:  # noqa: F811
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    stream.deliver([0.1, 0.2])
    stream.active = False  # unplugged mid-sentence
    return rec


def test_the_recorder_reports_a_dropout_after_stop(fake_sd: FakeSoundDevice) -> None:  # noqa: F811
    rec = _record_with_a_dropout(fake_sd)

    audio = rec.stop()

    assert audio is not None
    assert rec.microphone_lost_after_s == pytest.approx(len(audio) / rec.sample_rate)


def test_a_recording_whose_device_stayed_reports_no_dropout(fake_sd: FakeSoundDevice) -> None:  # noqa: F811
    rec = Recorder()
    rec.start()
    _installed(fake_sd).deliver([0.1])
    rec.stop()

    assert rec.microphone_lost_after_s is None


def test_a_dropout_is_not_carried_into_the_next_recording(fake_sd: FakeSoundDevice) -> None:  # noqa: F811
    rec = _record_with_a_dropout(fake_sd)
    rec.stop()
    rec.start()
    _installed(fake_sd).deliver([0.1])
    rec.stop()

    assert rec.microphone_lost_after_s is None


def test_the_pipeline_hands_the_kept_seconds_to_the_presenter() -> None:
    _, parts, _ = _run(presenter=PipelinePresenter(), microphone_lost_after_s=2.5)

    assert parts["presenter"].shown[0].microphone_lost_after_s == 2.5
    assert parts["presenter"].shown[0].text  # the text is delivered as before


def test_a_normal_dictation_carries_no_dropout() -> None:
    _, parts, _ = _run(presenter=PipelinePresenter())

    assert parts["presenter"].shown[0].microphone_lost_after_s is None


def test_the_box_names_the_seconds_kept() -> None:
    marked = box.marks(_dictation()._replace(microphone_lost_after_s=2.5))

    assert marked is not None
    assert "disappeared" in marked
    assert "2.5" in marked


def test_the_dropout_note_and_the_quiet_note_stand_side_by_side() -> None:
    quiet = box.marks(_dictation()._replace(too_quiet=True))
    both = box.marks(_dictation()._replace(too_quiet=True, microphone_lost_after_s=1.0))

    assert quiet == box.TOO_QUIET
    assert box.TOO_QUIET in both.split("\n")
    assert len(both.split("\n")) == 2


def test_a_dictation_with_no_dropout_has_no_note() -> None:
    assert box.marks(_dictation()) is None


def test_the_daemon_hands_the_recorders_dropout_to_the_pipeline(
    monkeypatch: pytest.MonkeyPatch, _never_the_real_log: None  # noqa: F811
) -> None:
    calls: list[dict] = []

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        calls.append(kwargs)
        return "delivered"

    class DroppedRecorder(FakeRecorder):
        microphone_lost_after_s = 1.5

    monkeypatch.setattr(pipeline, "process", fake_process)
    obj = daemon.Dictation(
        cfg=Config._defaults(),
        recorder=DroppedRecorder(),
        transcriber=object(),
        cleanup=FakeCleanupSource(lambda _cfg: object()),
        presenter=FakePresenter(),
        delivery=object(),
        notifier=FakeNotifier(),
        focus=None,
    )

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        await obj.on_gesture(CLEANED_KEY, "stop")

    asyncio.run(drive())

    assert calls[0]["microphone_lost_after_s"] == 1.5
