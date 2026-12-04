"""A muted microphone on a dictation Tersio finishes itself (GitHub issue #438).

#398 taught the key-stopped road to say "the microphone sent no sound at all"
when the recorder reports ``microphone_lost_after_s == 0.0``.  A dictation that
Tersio ends on its own — a lost key release (``end_stranded``) or the ten-minute
cap (``end_at_cap``) — takes a different branch of ``Dictation._stop``, which
used to report any recording with no audio as "The microphone failed — this
dictation is lost" and return before the pipeline, so the fact was read and then
dropped and no record line was written.

The first two tests drive the real recorder through the fake sound card, the real
daemon, the real pipeline and the real record writer, and end the dictation the
two ways the key does not.  The last two are guards: a stranded dictation with no
audio that is *not* the all-zeros case keeps the old message, as before.
"""

from __future__ import annotations

import asyncio
import json

import numpy as np
import pytest

from cleanupsources import FakeCleanupSource
from tersio import daemon, emplog, pipeline
from tersio.audio import Recorder
from tersio.config import Config
from tests.test_all_zeros_microphone import OLD_CARD, _is_the_no_sound_card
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
from tests.test_pipeline import FakeCleaner, FakeDelivery, FakeTranscriber

LOST = "The microphone failed — this dictation is lost"


def _dictation(recorder: object, notifier: FakeNotifier) -> daemon.Dictation:
    return daemon.Dictation(
        cfg=Config._defaults(),
        recorder=recorder,
        transcriber=FakeTranscriber(text=""),
        cleanup=FakeCleanupSource(lambda _cfg: FakeCleaner()),
        presenter=_CapturingPresenter(),
        delivery=FakeDelivery(),
        notifier=notifier,
        focus=None,
    )


def _entry() -> dict:
    lines = [json.loads(line) for line in emplog.log_path().read_text().splitlines()]
    return [line for line in lines if line.get("kind") != "verdict"][-1]


def _drive_zeros_ended_by(how: str, fake_sd: FakeSoundDevice, notifier: FakeNotifier) -> None:  # noqa: F811
    """The real recorder hears 1.25 s of exact zeros; Tersio ends it itself."""
    obj = _dictation(Recorder(), notifier)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        _installed(fake_sd).deliver([0.0] * 20_000)
        started_at = obj._recording_since  # noqa: SLF001
        assert started_at is not None
        if how == "lost release":
            await obj.end_stranded("a test", CLEANED_KEY, started_at)
        else:
            await obj.end_at_cap(CLEANED_KEY, started_at)

    asyncio.run(drive())


@pytest.mark.parametrize("how", ["lost release", "cap"])
def test_a_muted_microphone_on_a_dictation_tersio_ends_itself_is_told_as_no_sound(
    how: str,
    fake_sd: FakeSoundDevice,  # noqa: F811
    _never_the_real_log: None,  # noqa: F811
) -> None:
    notifier = FakeNotifier()

    _drive_zeros_ended_by(how, fake_sd, notifier)

    cards = [t for t in notifier.said if _is_the_no_sound_card(t)]
    assert len(cards) == 1
    # Tersio finished this dictation for the user, so its card says so (#449).
    assert cards[0].startswith(daemon.RESCUED_PREFIX)
    assert LOST not in notifier.said
    assert OLD_CARD not in notifier.said
    entry = _entry()
    assert entry["outcome"] == "empty"
    assert entry["microphone_lost_after_s"] == 0.0


class _NoAudioRecorder:
    """A recorder whose ``stop`` hands back nothing and says why (or does not)."""

    def __init__(self, microphone_lost_after_s: float | None) -> None:
        self.microphone_lost_after_s = microphone_lost_after_s

    def start(self) -> None:
        pass

    def stop(self) -> "np.ndarray | None":
        # The shapes the recorder gives (``tersio/audio.py``): ``None`` when no
        # block ever arrived (``microphone_lost_after_s`` stays ``None``), and
        # an empty array when a tail of sound was too short to convert (the
        # time is above zero, issue #435).
        if self.microphone_lost_after_s is None:
            return None
        return np.zeros(0, dtype=np.float32)

    def close(self) -> None:
        pass


@pytest.mark.parametrize("lost_after", [None, 3.5])
@pytest.mark.parametrize("how", ["lost release", "cap"])
def test_guard_a_stranded_dictation_with_no_audio_for_another_reason_keeps_the_old_message(
    how: str,
    lost_after: float | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``None`` (the recorder did not say) and a time above zero (sound, then a
    dropout) are not the all-zeros fact; they are still a microphone that failed."""
    calls: list[dict] = []

    async def fake_process(**kwargs: object) -> str:  # noqa: RUF029
        calls.append(kwargs)
        return "empty"

    monkeypatch.setattr(pipeline, "process", fake_process)
    notifier = FakeNotifier()
    obj = _dictation(_NoAudioRecorder(lost_after), notifier)

    async def drive() -> None:
        await obj.on_gesture(CLEANED_KEY, "start")
        started_at = obj._recording_since  # noqa: SLF001
        assert started_at is not None
        if how == "lost release":
            await obj.end_stranded("a test", CLEANED_KEY, started_at)
        else:
            await obj.end_at_cap(CLEANED_KEY, started_at)

    asyncio.run(drive())

    assert calls == [], "a recording with nothing in it was sent through the pipeline"
    assert notifier.said == [LOST]
