"""#515: the microphone message names the running road's PortAudio remedy.

The fake import error is worded so it names neither PortAudio nor a package
manager: every assertion below reads Tersio's own words, never the exception
text the message embeds.
"""

from __future__ import annotations

import builtins
import re
import sys
from pathlib import Path

import pytest

from tersio import audio, road
from tersio.audio import RecorderError
from tests.test_road_commands import _package_road, _script_road

_FAKE_ERROR = "shared object missing"


def _the_message(monkeypatch: pytest.MonkeyPatch) -> str:
    real_import = builtins.__import__

    def fake_import(name: str, *args, **kwargs):  # noqa: ANN001, ANN202
        if name == "sounddevice":
            raise OSError(_FAKE_ERROR)
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "sounddevice", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(RecorderError) as caught:
        audio._import_sounddevice()
    return str(caught.value)


def test_a_clone_is_told_both_distributions_packages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The break: the single ``sudo apt install libportaudio2`` sentence put
    back, which names no Arch package."""
    _script_road(tmp_path, monkeypatch)
    message = _the_message(monkeypatch)
    assert message.startswith(f"the microphone cannot be reached: {_FAKE_ERROR}")
    assert "sudo apt install libportaudio2" in message
    assert "sudo pacman -S portaudio" in message
    assert "PortAudio" in message.replace(_FAKE_ERROR, "")


def test_the_package_is_told_to_rebuild_and_given_no_system_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The break: the single ``sudo apt install libportaudio2`` sentence put
    back, which names ``apt`` and no rebuild on the package road."""
    _package_road(tmp_path, monkeypatch)
    message = _the_message(monkeypatch)
    assert road.PACKAGE_REBUILD_COMMAND in message
    assert not re.search(r"\bapt\b|pacman", message)
    assert "PortAudio" in message.replace(_FAKE_ERROR, "")


def test_an_unreadable_road_gets_the_clones_remedy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The break: an unreadable road answered with the package's sentence."""

    def refuse(self: Path, *args: object, **kwargs: object) -> Path:
        raise OSError("cannot resolve")

    monkeypatch.setattr(Path, "resolve", refuse)
    assert "sudo pacman -S portaudio" in road.portaudio_remedy()
