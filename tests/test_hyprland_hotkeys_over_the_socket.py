"""The Hyprland check for unbound hotkeys asks over Hyprland's socket (GitHub issue #583).

The socket served here is the test's own, in a folder of its own; no real
Hyprland is reached.
"""
from __future__ import annotations

import asyncio
import json
import logging
import tempfile
from pathlib import Path

import pytest

from tersio.desktop import MissingHotkeys
from tersio.desktop.hyprland import hotkeys as hk
from tersio.desktop.hyprland import ipc
from tersio.identity import APP_ID
from tersio.shortcuts import default_shortcuts

SHORTCUTS = default_shortcuts()


class _Listener:
    async def start(self) -> None:
        return None

    def reset(self, shortcut_id: str) -> None:
        return None


def test_each_question_goes_to_the_socket_as_hyprctl_spells_it_with_two_seconds() -> None:
    """Red if a command is spelled otherwise (``globalshortcuts`` without ``j/``) or
    the limit drops to the socket module's one-second default."""
    asked: list[tuple[str, float]] = []

    async def request(command: str, *, timeout: float = ipc.IPC_TIMEOUT_S) -> str:
        asked.append((command, timeout))
        return f"answer to {command}"

    async def both() -> list[str]:
        return [
            await hk.run_hyprctl(["-j", "globalshortcuts"], request=request),
            await hk.run_hyprctl(["-j", "binds"], request=request),
        ]

    answers = asyncio.run(both())

    assert asked == [("j/globalshortcuts", 2.0), ("j/binds", 2.0)]
    assert hk.HYPRCTL_TIMEOUT_S == 2.0
    assert answers == ["answer to j/globalshortcuts", "answer to j/binds"]


def test_an_unanswered_question_raises_runtime_error_with_its_text() -> None:
    """Red if ``HyprlandUnanswered`` is let through, or its text is dropped on the way."""

    async def request(command: str, *, timeout: float = ipc.IPC_TIMEOUT_S) -> str:
        raise ipc.HyprlandUnanswered("Hyprland did not answer 'j/binds' within 2.0 s")

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(hk.run_hyprctl(["-j", "binds"], request=request))

    assert str(raised.value) == "Hyprland did not answer 'j/binds' within 2.0 s"


def test_the_start_up_check_asks_over_the_socket_with_no_hyprctl_to_be_found(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Red if the default way of asking starts a ``hyprctl`` process: ``PATH`` is empty."""
    answers = {
        b"j/globalshortcuts": [{"name": f"{APP_ID}:{s.id}"} for s in SHORTCUTS],
        b"j/binds": [{"description": hk.description_for(s)} for s in SHORTCUTS],
    }
    asked: list[bytes] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        command = await reader.read(1024)
        asked.append(command)
        writer.write(json.dumps(answers.get(command, "unknown request")).encode())
        await writer.drain()
        writer.close()

    state = hk.MissingState()

    async def start_against(socket: Path) -> None:
        async with await asyncio.start_unix_server(serve, str(socket)):
            await hk.HyprlandHotkeys(_Listener(), SHORTCUTS, state=state).start()

    # Not ``tmp_path``: a Unix socket's path holds about 107 bytes.
    with tempfile.TemporaryDirectory(prefix="t", dir="/tmp") as runtime:
        socket = Path(runtime) / "hypr" / "s" / ".socket.sock"
        socket.parent.mkdir(parents=True)
        monkeypatch.setenv("XDG_RUNTIME_DIR", runtime)
        monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "s")
        monkeypatch.setenv("PATH", "")
        with caplog.at_level(logging.INFO, logger=hk.__name__):
            asyncio.run(start_against(socket))

    assert state.get() is None
    assert asked == [b"j/globalshortcuts", b"j/binds"]
    assert "Hyprland: every Tersio hotkey has a bind" in caplog.messages


def test_with_no_hyprland_named_the_start_goes_on_and_the_answer_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Red if ``HyprlandUnanswered`` is let through untranslated: ``start()`` raises."""
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.setenv("PATH", "")
    state = hk.MissingState()

    asyncio.run(hk.HyprlandHotkeys(_Listener(), SHORTCUTS, state=state).start())

    assert state.get() == MissingHotkeys.could_not_check(hk.cannot_check_remedy())
