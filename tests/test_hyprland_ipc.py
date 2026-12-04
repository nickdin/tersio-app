"""Hyprland's IPC socket: one bounded request, and the connection closed on every road out.

GitHub issue #99.  Hyprland answers its socket synchronously and a connection
left open freezes the compositor, so what these tests pin is not the happy
answer but the closing: after a timeout, a failed read, a cancellation.  No
real socket is opened — ``tests/test_bench_cleanup.py`` forbids importing
``socket`` in a test file — so the connection is a fake reader and writer
handed over by the ``connect`` seam.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from tersio.desktop.hyprland import ipc


class _Writer:
    def __init__(self) -> None:
        self.written = b""
        self.closed = False

    def write(self, data: bytes) -> None:
        self.written += data

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


class _Reader:
    def __init__(self, answer: bytes = b"", *, hang: bool = False, fail: Exception | None = None) -> None:
        self._answer = answer
        self._hang = hang
        self._fail = fail

    async def read(self, n: int = -1) -> bytes:  # noqa: ARG002 - the stream's own signature
        if self._fail is not None:
            raise self._fail
        if self._hang:
            await asyncio.sleep(3600)
        answer, self._answer = self._answer, b""
        return answer


def _connect(reader: _Reader, writer: _Writer, seen: list[str] | None = None):  # noqa: ANN202
    async def connect(path: str):  # noqa: ANN202
        if seen is not None:
            seen.append(path)
        return reader, writer

    return connect


def test_the_request_is_written_and_the_whole_answer_read(tmp_path: Path) -> None:
    writer = _Writer()
    seen: list[str] = []

    answer = asyncio.run(
        ipc.request("j/activewindow", path=tmp_path / "s", connect=_connect(_Reader(b"{}"), writer, seen))
    )

    assert answer == "{}"
    assert writer.written == b"j/activewindow"
    assert seen == [str(tmp_path / "s")]
    assert writer.closed


def test_an_answer_that_never_comes_is_given_up_on_and_the_connection_closed(tmp_path: Path) -> None:
    writer = _Writer()

    with pytest.raises(ipc.HyprlandUnanswered, match="did not answer"):
        asyncio.run(
            ipc.request(
                "j/activewindow",
                path=tmp_path / "s",
                connect=_connect(_Reader(hang=True), writer),
                timeout=0.01,
            )
        )

    assert writer.closed


def test_a_failed_read_closes_the_connection_too(tmp_path: Path) -> None:
    writer = _Writer()

    with pytest.raises(ipc.HyprlandUnanswered, match="reset"):
        asyncio.run(
            ipc.request(
                "j/activewindow",
                path=tmp_path / "s",
                connect=_connect(_Reader(fail=ConnectionResetError("reset")), writer),
            )
        )

    assert writer.closed


def test_a_cancelled_request_closes_the_connection(tmp_path: Path) -> None:
    writer = _Writer()

    async def cancel_it() -> None:
        task = asyncio.create_task(
            ipc.request("j/activewindow", path=tmp_path / "s", connect=_connect(_Reader(hang=True), writer))
        )
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_it())

    assert writer.closed


def test_a_socket_that_refuses_the_connection_is_unanswered(tmp_path: Path) -> None:
    async def refuse(path: str):  # noqa: ANN202
        raise ConnectionRefusedError("refused")

    with pytest.raises(ipc.HyprlandUnanswered, match="refused"):
        asyncio.run(ipc.request("j/activewindow", path=tmp_path / "s", connect=refuse))


def test_a_connect_that_hangs_is_bounded_too(tmp_path: Path) -> None:
    async def hang(path: str):  # noqa: ANN202
        await asyncio.sleep(3600)

    with pytest.raises(ipc.HyprlandUnanswered):
        asyncio.run(ipc.request("j/activewindow", path=tmp_path / "s", connect=hang, timeout=0.01))


def test_a_session_with_no_hyprland_named_is_unanswered_without_connecting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)

    async def never(path: str):  # noqa: ANN202
        raise AssertionError("nothing to connect to")

    with pytest.raises(ipc.HyprlandUnanswered, match="HYPRLAND_INSTANCE_SIGNATURE"):
        asyncio.run(ipc.request("j/activewindow", connect=never))


def test_the_timeout_stays_well_inside_hyprlands_own_five_seconds() -> None:
    assert 0 < ipc.IPC_TIMEOUT_S < 5
