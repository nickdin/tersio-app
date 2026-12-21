"""The translate hotkey, a fourth shortcut and a third dictation key (GitHub issue #299).

ADR-0011: ``tersio-translate`` starts a dictation in translated mode with the
same hold-or-tap gesture as the cleaned and raw keys.  Pressed while another
key's recording runs it finishes that recording in the *recording's* mode
(#279), and a recording on the translate key is finished the same way by the
other two.  A pause refuses its start.  Driven with the real gesture machines,
as ``test_other_key_finishes_the_recording.py`` does for two keys.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from test_cap_ends_dictation import _capped_dictation, _settle, _until
from test_cap_swallow_ends_with_box import TwoKeyListener
from test_daemon import (  # noqa: F401
    _dictation,
    _never_the_real_log,
    _paused,
)
from test_lost_release import CLEANED_KEY
from tersio import daemon, pipeline, shortcuts
from tersio.shortcuts import (
    SHORTCUT_ID_RAW,
    SHORTCUT_ID_TRANSLATE,
    START_GENERATION,
    FinishedElsewhere,
    Gesture,
    default_shortcuts,
)

RAW_KEY = SHORTCUT_ID_RAW
TRANSLATE_KEY = SHORTCUT_ID_TRANSLATE


class ThreeKeyListener(TwoKeyListener):
    """The two-key listener with the translate key's gesture machine as well."""

    def __init__(self) -> None:
        super().__init__()
        self.gestures[TRANSLATE_KEY] = Gesture()


def _driven(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN202
    obj, parts, cap, calls = _capped_dictation(monkeypatch)
    listener = ThreeKeyListener()
    obj.attach(listener)

    async def deliver(key: str, action: "str | None") -> None:
        if action is None:
            return
        token = START_GENERATION.set(listener.gestures[key].generation)
        try:
            await obj.on_gesture(key, action)
        finally:
            START_GENERATION.reset(token)

    return obj, parts, calls, listener, deliver


async def _tap(listener, deliver, key: str, at: float) -> "str | None":  # noqa: ANN001
    seen = listener.gestures[key].pressed(at)
    await deliver(key, seen)
    await deliver(key, listener.gestures[key].released(at + 0.05))
    return seen


# --- the set -----------------------------------------------------------------

def test_the_set_has_five_ids_and_the_translate_key_is_a_dictation_key() -> None:
    ids = [s.id for s in default_shortcuts()]

    assert ids == [
        "tersio-dictate",
        "tersio-dictate-raw",
        "tersio-mark-wrong",
        "tersio-translate",
        "tersio-revise",
    ]
    translate = default_shortcuts()[3]
    assert translate.holdable, "a dictation key gets the tap-and-hold machine"
    assert daemon.MODE_BY_SHORTCUT[TRANSLATE_KEY] == pipeline.MODE_TRANSLATED
    assert shortcuts.DEFAULT_TRIGGER_TRANSLATE not in (
        shortcuts.DEFAULT_TRIGGER,
        shortcuts.DEFAULT_TRIGGER_RAW,
        shortcuts.DEFAULT_TRIGGER_MARK,
    )


def test_a_dictation_on_the_translate_key_runs_the_pipeline_in_translated_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, calls, listener, deliver = _driven(monkeypatch)

    async def drive() -> None:
        await _tap(listener, deliver, TRANSLATE_KEY, 0.0)
        await _tap(listener, deliver, TRANSLATE_KEY, 5.0)
        await _until(lambda: calls)
        await _settle()

    asyncio.run(drive())

    assert [c["mode"] for c in calls] == [pipeline.MODE_TRANSLATED]


def test_the_translate_trigger_is_a_config_field_that_cannot_collide(tmp_path) -> None:  # noqa: ANN001
    from tersio.config import Config

    assert Config._defaults().hotkey_translate == shortcuts.DEFAULT_TRIGGER_TRANSLATE
    path = tmp_path / "config.json"
    path.write_text(
        '{"hotkey_cleaned": "META+D", "hotkey_translate": "META+D"}', encoding="utf-8"
    )

    cfg = Config.load(path)

    assert cfg.hotkey_cleaned == "META+D"
    assert cfg.hotkey_translate == shortcuts.DEFAULT_TRIGGER_TRANSLATE


# --- paused ---------------------------------------------------------------

def test_a_paused_translate_start_is_refused_and_taken_off_the_machine() -> None:
    obj, parts, listener, calls, _ = _dictation(pause=_paused())

    asyncio.run(obj.on_gesture(TRANSLATE_KEY, Gesture.START))

    assert parts["recorder"].starts == 0, "a paused translate START opened the microphone"
    assert listener.resets == [TRANSLATE_KEY]
    assert calls == []


# --- finishing from the other key ---------------------------------------------

@pytest.mark.parametrize(
    ("recording_key", "pressed_key", "mode"),
    [
        (CLEANED_KEY, TRANSLATE_KEY, pipeline.MODE_CLEANED),
        (RAW_KEY, TRANSLATE_KEY, pipeline.MODE_RAW),
        (TRANSLATE_KEY, CLEANED_KEY, pipeline.MODE_TRANSLATED),
        (TRANSLATE_KEY, RAW_KEY, pipeline.MODE_TRANSLATED),
    ],
)
def test_a_press_on_another_dictation_key_finishes_in_the_recordings_own_mode(
    monkeypatch: pytest.MonkeyPatch, recording_key: str, pressed_key: str, mode: str
) -> None:
    obj, parts, calls, listener, deliver = _driven(monkeypatch)

    async def drive() -> None:
        await _tap(listener, deliver, recording_key, 0.0)
        await _tap(listener, deliver, pressed_key, 5.0)
        await _until(lambda: calls)
        await _settle()

    asyncio.run(drive())

    assert [c["mode"] for c in calls] == [mode]
    assert parts["recorder"].starts == 1, "the press started a second recording"
    assert parts["notifier"].said == []


def test_finishing_resets_both_machines_with_finished_elsewhere(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    obj, _, calls, listener, deliver = _driven(monkeypatch)

    async def drive() -> None:
        await _tap(listener, deliver, CLEANED_KEY, 0.0)
        await _tap(listener, deliver, TRANSLATE_KEY, 5.0)
        await _until(lambda: calls)
        await _settle()

    with caplog.at_level(logging.INFO, logger="tersio.daemon"):
        asyncio.run(drive())

    elsewhere = {k for k, g in listener.resets if isinstance(g, FinishedElsewhere)}
    assert elsewhere == {CLEANED_KEY, TRANSLATE_KEY}
    lines = [r.getMessage() for r in caplog.records if TRANSLATE_KEY in r.getMessage()]
    assert any(CLEANED_KEY in line and pipeline.MODE_CLEANED in line for line in lines), lines


def test_the_translate_keys_own_release_after_finishing_does_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obj, parts, calls, listener, deliver = _driven(monkeypatch)
    translate = listener.gestures[TRANSLATE_KEY]

    async def drive() -> None:
        await _tap(listener, deliver, CLEANED_KEY, 0.0)
        seen = translate.pressed(5.0)
        await deliver(TRANSLATE_KEY, seen)
        await _until(lambda: calls)
        await _settle()
        assert translate.released(8.0) is None
        assert await _tap(listener, deliver, TRANSLATE_KEY, 20.0) == Gesture.START
        await _settle()

    asyncio.run(drive())

    assert parts["recorder"].starts == 2
