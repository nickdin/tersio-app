"""Drive one press of a dictating key through the real daemon and say what the user saw.

Shared by ``tests/test_silent_short_hold.py`` and by the script that wrote
``tests/goldens/694-hold-as-today.json`` on the base the ticket began from
(``91db160``).  The driver is the listener's half, done by hand: a real gesture
machine per key, the press and the release fed with timestamps, and the held
length handed to the daemon the way the real listener hands it
(:data:`tersio.shortcuts.HOLD_SECONDS`).

The silence check is the daemon's one seam, ``tersio.daemon.audio_has_speech``;
a scenario says whether the audio so far has speech in it.  A base that does not
have the seam yet has nothing to read it, and the scenario runs the same.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np

from test_cap_ends_dictation import _settle, _until
from test_revision_key import CLEANED, REVISE, SPOKEN, FakeTranscriber, Listener, Parts
from test_revision_typed_instruction import HeldListener
from tersio import daemon, shortcuts
from tersio.shortcuts import (
    HOLD_SECONDS,
    SHORTCUT_ID_RAW,
    SHORTCUT_ID_TRANSLATE,
    START_GENERATION,
    Gesture,
)

RAW = SHORTCUT_ID_RAW
TRANSLATE = SHORTCUT_ID_TRANSLATE
DICTATING_KEYS = (CLEANED, RAW, TRANSLATE)


class FiveKeys(HeldListener):
    """:class:`HeldListener` with a gesture machine for every dictating key."""

    def __init__(self) -> None:
        super().__init__()
        self.gestures[RAW] = Gesture(shortcut_id=RAW)
        self.gestures[TRANSLATE] = Gesture(shortcut_id=TRANSLATE)

    def reset(self, shortcut_id: str, generation: "int | None" = None) -> bool:
        """Say whether the gesture applied the reset, as the real listener does (#733)."""
        return self.gestures[shortcut_id].reset(generation)


def build(**kwargs: object) -> Parts:
    """The parts of ``test_revision_key``, with a gesture machine for every key."""
    parts = Parts(**kwargs)  # type: ignore[arg-type]
    parts.listener = FiveKeys()
    parts.dictation.attach(parts.listener)
    return parts


def stub_the_check(monkeypatch, *, speech: bool, fail: Exception | None = None) -> list[int]:  # noqa: ANN001
    """Put the silence check's answer where the daemon asks for it.

    Returns the lengths (in samples) of the audio it was asked about, so a test
    can say what was checked and how often.
    """
    asked: list[int] = []

    def check(audio):  # noqa: ANN001, ANN202
        asked.append(len(audio))
        if fail is not None:
            raise fail
        return speech

    monkeypatch.setattr(daemon, "audio_has_speech", check, raising=False)
    return asked


async def press(parts: Parts, key: str, at: float) -> None:
    gesture = parts.listener.gestures[key]
    await parts.deliver(key, gesture.pressed(at))


async def release(parts: Parts, key: str, at: float) -> "str | None":
    """Let the key go.  A hold's release carries its length, as the listener's does."""
    gesture = parts.listener.gestures[key]
    pressed_at = gesture._pressed_at  # noqa: SLF001 — the driver is the clock
    action = gesture.released(at)
    if action is None:
        return None
    hold = HOLD_SECONDS.set(at - pressed_at if action == Gesture.STOP_HOLD else None)
    token = START_GENERATION.set(None)
    try:
        await parts.dictation.on_gesture(key, action)
    finally:
        START_GENERATION.reset(token)
        HOLD_SECONDS.reset(hold)
    return action


async def hold(parts: Parts, key: str, seconds: float, *, start: float = 1.0) -> "str | None":
    """Press *key*, keep it down *seconds*, let go."""
    await press(parts, key, start)
    return await release(parts, key, start + seconds)


# --- what the user saw, as a plain record ------------------------------------


def _record_lines(tmp_path: Path) -> list[dict]:
    path = tmp_path / "empirics.jsonl"
    if not path.exists():
        return []
    lines = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]
    return [
        {k: ln.get(k) for k in ("kind", "mode", "outcome", "instruction_by") if k in ln}
        for ln in lines
    ]


def what_the_user_saw(parts: Parts, tmp_path: Path, caplog) -> dict:  # noqa: ANN001
    """Everything a press showed, in order: the box, the sign, the cards, the record, the log."""
    return {
        "box_texts_shown": [shown[0] for shown in parts.drawing.shown],
        "box_messages": [
            ly.message for ly in parts.drawing.layouts if ly is not None and ly.message
        ],
        "sign_states": list(parts.sign.states),
        "sign_presented": list(parts.sign.presented),
        "cards": list(parts.notifier.said),
        "recorder_starts_and_stops": [parts.recorder.starts, parts.recorder.stops],
        "sent_to_the_engine": [list(pair) for pair in parts.engine.sent],
        "heard_by_whisper": parts.transcriber.heard,
        "record": _record_lines(tmp_path),
        "log": [
            f"{r.levelname} {r.getMessage()}"
            for r in caplog.records
            if r.name.startswith("tersio") and r.levelno >= logging.INFO
        ],
    }


def a_recording_of(seconds: float) -> np.ndarray:
    return np.zeros(int(16000 * seconds), dtype=np.float32)


async def finish(parts: Parts) -> None:
    """Let every task the press started run to its end."""
    await _settle()
    await _settle()


# --- the scenarios whose answer must stay what it was (the golden) ------------

#: Each row: name, key, seconds held, whether the audio has speech, and what the
#: transcriber hears.  A press under 1.0 s whose audio has speech, and a press of
#: 1.0 s or longer whose audio is silent, end as they always did (ticket #694).
#: The rows at 0.3 s and at 1.0 s sit on the two edges of the check's window.
GOLDEN_ROWS = (
    ("revise-0.5s-speech", REVISE, 0.5, True, SPOKEN),
    ("revise-0.3s-speech", REVISE, 0.3, True, SPOKEN),
    ("revise-1.2s-silent", REVISE, 1.2, False, ""),
    ("revise-1.0s-silent", REVISE, 1.0, False, ""),
    ("raw-0.5s-speech", RAW, 0.5, True, "hello there"),
    ("raw-1.2s-silent", RAW, 1.2, False, ""),
    ("raw-1.0s-silent", RAW, 1.0, False, ""),
)

#: The row for the ending the check is never asked about: a second tap.
TOGGLE_ROW = ("raw-tap-tap-silent", RAW, None, False, "")


async def run_golden_row(parts: Parts, key: str, seconds: "float | None") -> None:
    """One row: hold *key* (or tap it twice), then wait for everything it sets going."""
    if seconds is None:
        await hold(parts, key, 0.1)
        await press(parts, key, 3.0)
        await _until(lambda: parts.recorder.stops == 1)
    else:
        await hold(parts, key, seconds)
        if key == REVISE:
            await _until(lambda: parts.drawing.layouts or parts.drawing.shown)
        else:
            await _until(lambda: parts.recorder.stops == 1)
    await finish(parts)


__all__ = [
    "CLEANED", "DICTATING_KEYS", "GOLDEN_ROWS", "RAW", "REVISE", "SPOKEN",
    "TOGGLE_ROW", "TRANSLATE", "FakeTranscriber", "FiveKeys", "Listener",
    "_until", "a_recording_of", "build", "finish", "hold", "press", "release",
    "run_golden_row", "shortcuts", "stub_the_check", "what_the_user_saw",
]
