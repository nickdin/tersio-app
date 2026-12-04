"""A microphone that sends only exact zeros from its first sample (GitHub issue #398).

Seen once on the laptop (#387).  A stream of exact zeros passes the readiness
gate, so the recording starts normally; when it stops, the recorder used to call
it a microphone "unplugged while recording", drop the fact, and the pipeline
told the user to check the microphone *level*.  Real silence from a real
microphone is never exact zeros: this is a muted or not-yet-linked microphone,
and the user is told so.

The fact travels as ``microphone_lost_after_s == 0.0`` — the seconds the
recorder kept — which no other recording can produce: a recording that had
sound and then went to zeros keeps the seconds up to the zeros, and a
microphone that delivered no blocks at all reports nothing.

Two tests here are guards, not proofs of the change, and say so: they pass on
the code before the ticket.  The ordinary empty transcription keeps its card,
and a recording with sound that then turns to zeros keeps its whole report, held
in ``tests/goldens/398-sound-then-zeros.txt``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import numpy as np
import pytest

from cleanupsources import FakeCleanupSource
from tersio import daemon, emplog, pipeline
from tersio.audio import Recorder
from tersio.box import marks
from tersio.config import Config
from tersio.present import FinishedDictation
from tests.test_audio import (
    FakeSoundDevice,
    _installed,
    fake_sd,  # noqa: F401
)
from tests.test_lost_release import FakeNotifier, _never_the_real_log  # noqa: F401
from tests.test_mic_dropout_fixes import (
    CLEANED_KEY,
    _CapturingPresenter,
)
from tests.test_pipeline import FakeCleaner, FakeDelivery, FakeTranscriber, _run

GOLDEN = Path(__file__).parent / "goldens" / "398-sound-then-zeros.txt"

#: Speech at the fake card's 16 kHz, then a second and a half of exact zeros.
SPEECH = [0.1, -0.2, 0.15, -0.05] * 4_000
ZEROS = [0.0] * 24_000

OLD_CARD = "Nothing was heard — check the microphone level"


def _is_the_no_sound_card(text: str) -> bool:
    """The new card says all three things the brief asks for, in its own words."""
    lowered = text.lower()
    return (
        "no sound" in lowered
        and "muted" in lowered
        and "not connected" in lowered
        and "nothing was recorded" in lowered
    )


def _zeros_only_dictation(fake_sd: FakeSoundDevice, notifier: FakeNotifier):  # noqa: ANN202, F811
    """A dictation with the real recorder through the fake card, and a notifier."""
    presenter = _CapturingPresenter()
    obj = daemon.Dictation(
        cfg=Config._defaults(),
        recorder=Recorder(),
        # Empty text is what the real transcriber returns for no audio at all.
        transcriber=FakeTranscriber(text=""),
        cleanup=FakeCleanupSource(lambda _cfg: FakeCleaner()),
        presenter=presenter,
        delivery=FakeDelivery(),
        notifier=notifier,
        focus=None,
    )

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        _installed(fake_sd).deliver([0.0] * 20_000)
        await obj.on_gesture(CLEANED_KEY, "stop")

    asyncio.run(drive())
    return presenter


def test_the_recorders_warning_names_the_all_zeros_case(
    fake_sd: FakeSoundDevice,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    rec = Recorder()
    rec.start()
    _installed(fake_sd).deliver([0.0] * 20_000)

    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        assert rec.stop() is None

    warnings = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    text = warnings[0].lower()
    assert "exact zeros" in text
    assert "from the start" in text
    assert "muted" in text
    assert "unplugged" not in text
    assert "keeping the 0" not in text


def test_the_recorder_reports_that_nothing_but_zeros_was_kept(
    fake_sd: FakeSoundDevice,  # noqa: F811
) -> None:
    rec = Recorder()
    rec.start()
    _installed(fake_sd).deliver([0.0] * 20_000)

    assert rec.stop() is None
    assert rec.microphone_lost_after_s == 0.0


def test_the_dictation_raises_the_new_card_and_not_the_level_card(
    fake_sd: FakeSoundDevice,  # noqa: F811
    _never_the_real_log: None,  # noqa: F811
) -> None:
    notifier = FakeNotifier()
    _zeros_only_dictation(fake_sd, notifier)

    cards = [text for text in notifier.said if _is_the_no_sound_card(text)]
    assert len(cards) == 1
    assert OLD_CARD not in notifier.said


def test_the_record_line_tells_it_from_a_dictation_nobody_spoke_in(
    fake_sd: FakeSoundDevice,  # noqa: F811
    _never_the_real_log: None,  # noqa: F811
) -> None:
    _zeros_only_dictation(fake_sd, FakeNotifier())

    lines = [json.loads(line) for line in emplog.log_path().read_text().splitlines()]
    entry = [line for line in lines if line.get("kind") != "verdict"][-1]
    assert entry["outcome"] == "empty"
    assert entry["audio_peak"] is None
    assert entry["audio_duration_s"] is None
    assert entry["microphone_lost_after_s"] == 0.0


def test_an_empty_transcription_after_sound_then_zeros_keeps_the_level_card() -> None:
    """Guard: only the all-zeros case changes; seconds kept above zero is another."""
    _, parts, written = _run(
        transcriber=FakeTranscriber(text=""), microphone_lost_after_s=2.5
    )

    assert parts["notifier"].said == [OLD_CARD]
    assert written[-1]["outcome"] == "empty"


def test_an_ordinary_empty_transcription_keeps_the_level_card() -> None:
    """Guard: non-zero audio that transcribes to nothing is the old card, as it was."""
    _, parts, written = _run(transcriber=FakeTranscriber(text=""))

    assert parts["notifier"].said == [OLD_CARD]
    assert written[-1]["outcome"] == "empty"
    assert written[-1].get("microphone_lost_after_s") is None


def test_the_pipeline_says_the_microphone_sent_no_sound() -> None:
    outcome, parts, written = _run(
        audio=None,
        transcriber=FakeTranscriber(text=""),
        microphone_lost_after_s=0.0,
    )

    assert outcome == "empty"
    assert len(parts["notifier"].said) == 1
    assert _is_the_no_sound_card(parts["notifier"].said[0])
    assert written[-1]["microphone_lost_after_s"] == 0.0


def _report_for_sound_then_zeros(
    fake_sd: FakeSoundDevice,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> str:
    """What a recording with sound that then turns to zeros says, whole.

    The recorder's WARNING, the seconds it kept, and the box's caution for it.
    """
    rec = Recorder()
    rec.start()
    stream = _installed(fake_sd)
    stream.deliver(SPEECH)
    stream.deliver(ZEROS)
    with caplog.at_level(logging.WARNING, logger="tersio.audio"):
        kept = rec.stop()
    assert kept is not None
    warnings = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    caution = marks(
        FinishedDictation(
            text="x",
            mode=pipeline.MODE_CLEANED,
            microphone_lost_after_s=rec.microphone_lost_after_s,
        )
    )
    return (
        "\n".join(f"warning: {w}" for w in warnings)
        + f"\nsamples kept: {len(kept)}\n"
        + f"microphone_lost_after_s: {rec.microphone_lost_after_s!r}\n"
        + f"box caution: {caution}\n"
    )


def test_sound_then_zeros_keeps_its_whole_report(
    fake_sd: FakeSoundDevice,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Guard: the report saved from the code before #398, compared whole."""
    assert _report_for_sound_then_zeros(fake_sd, caplog) == GOLDEN.read_text()


# ---------------------------------------------------------------------------
# #435, #436, #437: the all-zeros fact is told for a microphone that sent
# nothing but zeros, at any card rate and any length, and for no other.
# ---------------------------------------------------------------------------


def _dictation_of(
    module: FakeSoundDevice, blocks: list[list[float]], notifier: FakeNotifier
) -> dict:
    """The real recorder through *module*, the real daemon, the record line."""
    obj = daemon.Dictation(
        cfg=Config._defaults(),
        recorder=Recorder(),
        transcriber=FakeTranscriber(text=""),
        cleanup=FakeCleanupSource(lambda _cfg: FakeCleaner()),
        presenter=_CapturingPresenter(),
        delivery=FakeDelivery(),
        notifier=notifier,
        focus=None,
    )

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        for block in blocks:
            _installed(module).deliver(block)
        await obj.on_gesture(CLEANED_KEY, "stop")

    asyncio.run(drive())
    lines = [json.loads(line) for line in emplog.log_path().read_text().splitlines()]
    return [line for line in lines if line.get("kind") != "verdict"][-1]


def test_a_48k_recording_with_a_few_samples_of_sound_keeps_the_level_card(
    monkeypatch: pytest.MonkeyPatch,
    _never_the_real_log: None,  # noqa: F811
) -> None:
    """#435: sixty samples of sound resample to nothing, and are still sound."""
    module = FakeSoundDevice(refuse_rates=(16_000,))
    monkeypatch.setattr("tersio.audio._import_sounddevice", lambda: module)
    notifier = FakeNotifier()

    entry = _dictation_of(
        module, [[0.1, -0.2, 0.15, -0.05] * 15, [0.0] * 72_000], notifier
    )

    assert not any(_is_the_no_sound_card(t) for t in notifier.said)
    assert OLD_CARD in notifier.said
    assert entry["microphone_lost_after_s"] > 0.0


def test_a_kept_tail_under_half_a_millisecond_is_never_written_as_zero(
    fake_sd: FakeSoundDevice,  # noqa: F811
    _never_the_real_log: None,  # noqa: F811
) -> None:
    """#436: one sound sample at 16 kHz is 62.5 µs, and not the all-zeros value."""
    notifier = FakeNotifier()

    entry = _dictation_of(fake_sd, [[0.3], [0.0] * 32_000], notifier)

    assert OLD_CARD in notifier.said
    assert entry["microphone_lost_after_s"] > 0.0


def test_a_muted_microphone_under_one_second_is_told_as_no_sound(
    fake_sd: FakeSoundDevice,  # noqa: F811
    _never_the_real_log: None,  # noqa: F811
) -> None:
    """#437: 12 000 exact zeros (0.75 s) are the all-zeros case, not a quiet room."""
    notifier = FakeNotifier()

    entry = _dictation_of(fake_sd, [[0.0] * 12_000], notifier)

    assert len([t for t in notifier.said if _is_the_no_sound_card(t)]) == 1
    assert OLD_CARD not in notifier.said
    assert entry["microphone_lost_after_s"] == 0.0
