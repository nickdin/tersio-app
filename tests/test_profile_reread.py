"""Profile changes apply from the next dictation, without a restart (issue #350).

``profiles`` and ``active_profile`` are read from ``config.json`` as each
dictation begins (ADR-0012).  Every other key still waits for a restart.

Every test writes its settings file into ``tmp_path`` and loads it by that
path.  A :class:`~tersio.config.Config` re-reads only the file it was loaded
from, so nothing here can reach the real one.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path

import numpy as np
import pytest

from cleanupsources import FakeCleanupSource
from test_daemon import CLEANED_KEY, FakeListener, FakeNotifier, FakePresenter, FakeRecorder
from test_pipeline import FakeCleaner, FakeDelivery, FakeTranscriber
from tersio import daemon, emplog
from tersio.config import Config
from tersio.shortcuts import Gesture

#: Not Standard, and with a dial Standard does not have, so that a fall back to
#: Standard cannot pass for the profiles last read.
TERSE = {"name": "Terse", "polish": 3}
CHATTY = {"name": "Chatty", "polish": 0}


def _write(path: Path, *profiles: dict, active: str, **other: object) -> None:
    path.write_text(
        json.dumps({"profiles": list(profiles), "active_profile": active, **other}),
        encoding="utf-8",
    )


@pytest.fixture
def settings(tmp_path: Path) -> Path:
    path = tmp_path / "config.json"
    _write(path, TERSE, CHATTY, active="Terse")
    return path


class SpeakingRecorder(FakeRecorder):
    """Hands over audio with something in it, so the real pipeline goes on."""

    def stop(self):  # noqa: ANN201
        super().stop()
        return np.full(16000, 0.3, dtype=np.float32)


def _dictating(cfg: Config):  # noqa: ANN202
    """A Dictation over the real pipeline, with everything it touches faked."""
    cleaner = FakeCleaner()
    obj = daemon.Dictation(
        cfg=cfg,
        recorder=SpeakingRecorder(),
        transcriber=FakeTranscriber(),
        cleanup=FakeCleanupSource(lambda _cfg: cleaner),
        presenter=FakePresenter(),
        delivery=FakeDelivery(),
        notifier=FakeNotifier(),
        focus=None,
    )
    obj.attach(FakeListener())
    return obj, cleaner


async def _dictate(obj, while_recording=lambda: None) -> None:  # noqa: ANN001
    await obj.on_gesture(CLEANED_KEY, Gesture.START)
    while_recording()
    await obj.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)


def _recorded_profiles() -> list[dict]:
    """The profile on each dictation's own line in the record, oldest first."""
    lines = emplog.log_path().read_text(encoding="utf-8").splitlines()
    return [entry["profile"] for entry in map(json.loads, lines) if "profile" in entry]


def _not_read_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "tersio.config"
        and record.levelno >= logging.WARNING
        and "was not read" in record.getMessage()
    ]


def test_a_dial_changed_between_two_dictations_is_on_the_second_record_only(
    settings: Path,
) -> None:
    obj, _ = _dictating(Config.load(settings))

    async def drive() -> None:
        await _dictate(obj)
        _write(settings, {**TERSE, "polish": 2}, CHATTY, active="Terse")
        await _dictate(obj)

    asyncio.run(drive())

    assert [profile["polish"] for profile in _recorded_profiles()] == [3, 2]


def test_a_new_active_profile_cleans_the_next_dictation(settings: Path) -> None:
    obj, cleaner = _dictating(Config.load(settings))

    async def drive() -> None:
        await _dictate(obj)
        _write(settings, TERSE, CHATTY, active="Chatty")
        await _dictate(obj)

    asyncio.run(drive())

    assert [name for _, name, _ in cleaner.calls] == ["Terse", "Chatty"]


def test_a_change_while_recording_waits_for_the_dictation_after(
    settings: Path,
) -> None:
    obj, cleaner = _dictating(Config.load(settings))

    async def drive() -> None:
        await _dictate(
            obj,
            while_recording=lambda: _write(
                settings, {**TERSE, "polish": 2}, CHATTY, active="Chatty"
            ),
        )
        await _dictate(obj)

    asyncio.run(drive())

    assert [name for _, name, _ in cleaner.calls] == ["Terse", "Chatty"]
    assert [profile["polish"] for profile in _recorded_profiles()] == [3, 0]


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(b'{"profiles": [', id="does-not-parse"),
        pytest.param(b'["a", "list"]', id="not-an-object"),
        pytest.param(b"\xff\xfe\x00", id="not-utf-8"),
        # A list for the active name used to be a case here; since #393 a
        # re-read settles it as unknown and reads the file
        # (tests/test_active_profile_not_a_name.py).
        pytest.param(None, id="missing"),
    ],
)
def test_a_file_that_cannot_be_read_keeps_the_last_profiles_and_says_so(
    settings: Path, caplog: pytest.LogCaptureFixture, broken: bytes | None
) -> None:
    obj, cleaner = _dictating(Config.load(settings))

    def break_it() -> None:
        if broken is None:
            settings.unlink()
        else:
            settings.write_bytes(broken)

    async def drive() -> None:
        await _dictate(obj)
        break_it()
        with caplog.at_level(logging.WARNING, logger="tersio.config"):
            await _dictate(obj)

    asyncio.run(drive())

    assert [name for _, name, _ in cleaner.calls] == ["Terse", "Terse"]
    assert [profile["polish"] for profile in _recorded_profiles()] == [3, 3]
    [line] = _not_read_lines(caplog)
    assert str(settings) in line
    assert "'Terse'" in line
    # It only read: nothing written, created or set aside.
    if broken is None:
        assert not settings.exists()
    else:
        assert settings.read_bytes() == broken
    assert not settings.with_name("config.json.corrupt").exists()


@pytest.mark.parametrize(
    "active", [["Terse"], {"x": 1}], ids=["a-list-for-a-name", "an-object-for-a-name"]
)
def test_a_list_or_an_object_for_the_active_name_is_read_with_standard_active(
    settings: Path, caplog: pytest.LogCaptureFixture, active: object
) -> None:
    """Issue #393: this was a refusal case of the test above; it is read now.

    The file is read, Standard is active, and no "was not read" line is logged.
    """
    obj, cleaner = _dictating(Config.load(settings))
    _write(settings, TERSE, CHATTY, active="Terse")
    written = json.loads(settings.read_text(encoding="utf-8"))
    written["active_profile"] = active
    settings.write_text(json.dumps(written), encoding="utf-8")

    async def drive() -> None:
        await _dictate(obj)
        with caplog.at_level(logging.WARNING, logger="tersio.config"):
            await _dictate(obj)

    asyncio.run(drive())

    assert [name for _, name, _ in cleaner.calls] == ["Standard", "Standard"]
    assert _not_read_lines(caplog) == []
    assert json.loads(settings.read_text(encoding="utf-8")) == written


def test_the_line_for_a_file_that_was_not_read_says_why(
    settings: Path, caplog: pytest.LogCaptureFixture
) -> None:
    cfg = Config.load(settings)
    settings.write_text('{"profiles": [', encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg.reread_profiles()

    [line] = _not_read_lines(caplog)
    # The parser's own account of what is wrong with the file.
    assert "Expecting value" in line


def test_a_file_mended_after_a_broken_one_is_read_again(settings: Path) -> None:
    obj, cleaner = _dictating(Config.load(settings))

    async def drive() -> None:
        settings.write_text("{", encoding="utf-8")
        await _dictate(obj)
        _write(settings, TERSE, CHATTY, active="Chatty")
        await _dictate(obj)

    asyncio.run(drive())

    assert [name for _, name, _ in cleaner.calls] == ["Terse", "Chatty"]


def test_no_other_key_is_picked_up_without_a_restart(settings: Path) -> None:
    """Pins the boundary ADR-0012 draws: two keys, and not one more."""
    cfg = Config.load(settings)
    obj, cleaner = _dictating(cfg)
    at_start = {
        key: value
        for key, value in vars(cfg).items()
        if key not in ("profiles", "active_profile", "repairs", "source")
    }

    _write(
        settings,
        {**TERSE, "polish": 2},
        active="Terse",
        cleanup_model="another/model",
        cleanup_provider="openrouter",
        cleanup_timeout=99.0,
        sample_rate=8000,
        paste_into_focused_window=True,
        sounds=False,
        allowed_languages=["en"],
        input_device_name="another microphone",
        hotkey_cleaned="CTRL+ALT+J",
    )
    asyncio.run(_dictate(obj))

    # The file was read: the dial moved.
    assert [profile["polish"] for profile in _recorded_profiles()] == [2]
    assert {key: getattr(cfg, key) for key in at_start} == at_start


def test_an_addition_that_is_not_text_is_reset_on_a_reread_too(
    settings: Path, caplog: pytest.LogCaptureFixture
) -> None:
    cfg = Config.load(settings)
    _write(
        settings,
        {**TERSE, "addition_swedish": None, "addition_english": 7},
        active="Terse",
    )

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg.reread_profiles()

    profile = cfg.get_active_profile()
    assert (profile.addition_swedish, profile.addition_english) == ("", "")
    assert "addition_swedish" in caplog.text
    assert "addition_english" in caplog.text
    # The start-up card's list does not grow with every dictation.
    assert cfg.repairs == []


@pytest.mark.parametrize(
    ("contents", "said"),
    [
        pytest.param(
            {"profiles": [TERSE], "active_profile": "Nobody"},
            "active_profile 'Nobody' is not in profiles",
            id="no-such-active-profile",
        ),
        pytest.param(
            {"profiles": "Terse", "active_profile": "Terse"},
            "profiles is 'Terse', which is not a list",
            id="profiles-not-a-list",
        ),
    ],
)
def test_standard_never_takes_over_on_a_reread_without_a_warning(
    settings: Path,
    caplog: pytest.LogCaptureFixture,
    contents: dict,
    said: str,
) -> None:
    cfg = Config.load(settings)
    settings.write_text(json.dumps(contents), encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg.reread_profiles()

    assert cfg.get_active_profile().name == "Standard"
    assert said in caplog.text


def test_a_start_on_an_unreadable_file_reads_it_once_it_is_mended(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.json"
    path.mkdir()  # a directory where the file should be cannot be read
    cfg = Config.load(path)
    path.rmdir()
    _write(path, CHATTY, active="Chatty")

    cfg.reread_profiles()

    assert cfg.get_active_profile().name == "Chatty"


def test_a_config_that_was_never_loaded_reads_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wall between the suite's built-in configs and the real settings file."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "tersio").mkdir()
    _write(tmp_path / "tersio" / "config.json", CHATTY, active="Chatty")
    cfg = Config._defaults()

    cfg.reread_profiles()

    assert cfg.get_active_profile().name == "Standard"


def test_a_release_arriving_while_the_file_is_read_is_not_lost(
    settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The re-read is a wait before the microphone opens, off the event loop.

    A quick double-tap can land inside it, so the loop has to go on serving the
    keys and the second tap has to find the recording the first one starts.
    """
    cfg = Config.load(settings)
    obj, cleaner = _dictating(cfg)
    reading = threading.Event()
    may_finish = threading.Event()
    let_through: list[bool] = []

    def slow_reread() -> None:
        reading.set()
        # Bounded, so a re-read on the event loop fails here instead of hanging.
        let_through.append(may_finish.wait(2))

    monkeypatch.setattr(cfg, "reread_profiles", slow_reread)

    async def drive() -> None:
        press = asyncio.create_task(obj.on_gesture(CLEANED_KEY, Gesture.START))
        assert await asyncio.to_thread(reading.wait, 5)
        release = asyncio.create_task(
            obj.on_gesture(CLEANED_KEY, Gesture.STOP_TOGGLE)
        )
        await asyncio.sleep(0)
        may_finish.set()
        await asyncio.gather(press, release)

    asyncio.run(drive())

    assert let_through == [True], "the event loop was blocked by the re-read"
    assert len(cleaner.calls) == 1, "the double-tap produced no dictation"


def test_where_a_config_came_from_is_not_saved_as_a_setting(settings: Path) -> None:
    cfg = Config.load(settings)

    cfg.save(settings)

    assert "source" not in json.loads(settings.read_text(encoding="utf-8"))
