"""A setting Tersio repaired, or a start it refused, reaches a card (GitHub issues #197, #201, #200).

``Config.load`` repairs what it can and starts on the repaired values; started
at login the only trace used to be a WARNING nobody reads.  These tests write a
real ``config.json`` into ``tmp_path``, read it with the real ``Config.load``
and drive ``daemon.run()`` as ``tests/test_bad_config_card.py`` does, so the
repair and the card are checked together rather than each on its own.

Nothing loads a model: the model load is replaced by a refusal that is not a
setting, so a card that appears is one the repairs raised.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from cleanupsources import always
from test_bad_config_card import _Bus, _Notifier
from tersio import daemon
from tersio.config import Config
from tersio.transcribe import TranscriberError


def _start_up(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    written: object,
    *,
    transcriber: object | None = None,
    stay_fails: bool = False,
) -> tuple[int, _Notifier]:
    """Run ``daemon.run()`` on the config file holding *written* (raw text or JSON)."""
    path = tmp_path / "config.json"
    path.write_text(written if isinstance(written, str) else json.dumps(written))
    notifier = _Notifier([], stay_fails=stay_fails)
    real_load = Config.load.__func__  # type: ignore[attr-defined]

    async def this_bus() -> _Bus:
        return _Bus()

    def cannot_load(**_kwargs: object) -> object:
        raise TranscriberError("stopped here: no model is loaded by this test")

    monkeypatch.setattr(daemon, "session_bus", this_bus)
    monkeypatch.setattr(daemon, "Notifier", lambda _bus: notifier)
    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *_a: real_load(cls, path))
    )
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon.tray, "build", lambda *a, **k: pytest.fail("tray built"))
    monkeypatch.setattr(daemon, "RoutedTranscriber", transcriber or cannot_load)
    return asyncio.run(daemon.run()), notifier


def test_a_clean_config_raises_no_card(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, notifier = _start_up(
        monkeypatch, tmp_path, {"allowed_languages": ["sv"], "sample_rate": 16000}
    )

    assert notifier.stayed == []


def test_a_non_list_allowed_languages_is_named_with_its_value_and_the_replacement(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, notifier = _start_up(monkeypatch, tmp_path, {"allowed_languages": "sv"})

    assert len(notifier.stayed) == 1
    card = notifier.stayed[0]
    assert "allowed_languages" in card
    assert "'sv'" in card, "the value that was refused"
    assert "every language" in card, "what Tersio used instead, and what it means"


@pytest.mark.parametrize(
    ("written", "name", "value"),
    [
        ({"sample_rate": "fast"}, "sample_rate", "'fast'"),
        ({"paste_into_focused_window": "off"}, "paste_into_focused_window", "'off'"),
        (
            {"profiles": [{"name": "Standard", "addition_english": 7}]},
            "addition_english",
            "7",
        ),
        (
            {"hotkey_raw": "LOGO+D", "hotkey_cleaned": "LOGO+D"},
            "hotkey_raw",
            "'LOGO+D'",
        ),
    ],
)
def test_every_kind_of_repair_reaches_the_card(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    written: dict,
    name: str,
    value: str,
) -> None:
    _, notifier = _start_up(monkeypatch, tmp_path, written)

    assert len(notifier.stayed) == 1
    assert name in notifier.stayed[0]
    assert value in notifier.stayed[0]


def test_several_repairs_share_one_card(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, notifier = _start_up(
        monkeypatch, tmp_path, {"sample_rate": "fast", "allowed_languages": "sv"}
    )

    assert len(notifier.stayed) == 1
    assert "sample_rate" in notifier.stayed[0]
    assert "allowed_languages" in notifier.stayed[0]


def test_a_key_tersio_does_not_know_is_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, notifier = _start_up(monkeypatch, tmp_path, {"allowed_langauges": ["sv"]})

    assert len(notifier.stayed) == 1
    assert "allowed_langauges" in notifier.stayed[0]
    assert "ignored" in notifier.stayed[0]


@pytest.mark.parametrize("written", ["{not json", "[1, 2]", "null"])
def test_a_config_file_that_cannot_be_used_is_named_with_where_it_went(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, written: str
) -> None:
    _, notifier = _start_up(monkeypatch, tmp_path, written)

    assert len(notifier.stayed) == 1
    assert "config.json" in notifier.stayed[0]
    assert "config.json.corrupt" in notifier.stayed[0]


def test_tersio_still_starts_on_the_repaired_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[list[str]] = []

    def transcriber(**kwargs: object) -> object:
        seen.append(list(kwargs["allowed_languages"]))  # type: ignore[arg-type]
        raise TranscriberError("stopped here")

    _start_up(
        monkeypatch, tmp_path, {"allowed_languages": "sv"}, transcriber=transcriber
    )

    assert seen == [[]], "the repair was applied, not turned into a refusal"


class _SizeRefusingWhisper:
    """A ``WhisperModel`` that refuses one name the way faster-whisper does."""

    def __init__(self, bad: str) -> None:
        self.bad = bad

    def __call__(self, model_size: str, **_kwargs: object) -> object:
        if model_size == self.bad:
            raise ValueError(
                f"Invalid model size '{model_size}', expected one of: tiny, base"
            )
        return object()


@pytest.mark.parametrize(
    ("setting", "bad"),
    [
        ("whisper_model_detecting", "large-v3-turbox"),
        ("whisper_model_swedish", "smal"),
    ],
)
def test_a_model_size_name_faster_whisper_refuses_raises_a_card_naming_the_setting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, setting: str, bad: str
) -> None:
    monkeypatch.setattr("faster_whisper.WhisperModel", _SizeRefusingWhisper(bad))
    real = daemon.RoutedTranscriber

    status, notifier = _start_up(
        monkeypatch, tmp_path, {setting: bad}, transcriber=real
    )

    assert status == daemon.EXIT_FAILURE
    assert len(notifier.stayed) == 1
    card = notifier.stayed[0]
    assert setting in card, "the card names the setting"
    assert repr(bad) in card, "the card names the value that was refused"
    assert "did not start" in card


def test_a_card_that_cannot_be_raised_never_fails_the_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[str] = []

    def transcriber(**_kwargs: object) -> object:
        seen.append("models loaded")
        raise TranscriberError("stopped here")

    _start_up(
        monkeypatch,
        tmp_path,
        {"allowed_languages": "sv"},
        transcriber=transcriber,
        stay_fails=True,
    )

    assert seen == ["models loaded"], "the start went on past the failed card"
