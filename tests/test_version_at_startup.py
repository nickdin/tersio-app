"""The version read at start-up: once, off the event loop, and never fatal.

GitHub issues #198, #202 and #199, against #137.  ``tests/test_version.py``
decides what each git answer *says*; this file drives what the daemon *does*
with the reader.  Every test that starts the daemon up reuses the
fakes of ``tests/test_tray_in_the_daemon.py``, which replace the desktop, both
``daemon.overlay.wrap``, ``daemon.box.build`` and
``daemon.profile_window.build`` (``CLAUDE.md`` § Tests), so no
window opens and nothing touches the real bus.

The reader is injected where the daemon asks for the version: by replacing
``version.git_description``.  ``running_version`` must look that name up when it
is called, not when it is defined, or the replacement never reaches it.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import pytest

from test_tray_in_the_daemon import _run_until_the_icon_is_up
from tersio import version
from tersio.tray import VERSION_ITEM


def _version_line(started) -> str:  # noqa: ANN001
    (item,) = [i for i in started.trays[0].menu() if i.id == VERSION_ITEM]
    return item.label


def test_the_daemon_reads_the_version_once_however_often_the_menu_opens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []

    def reader() -> str:
        calls.append(1)
        return "v0.1.0"

    monkeypatch.setattr(version, "git_description", reader)

    async def open_the_menu_often(started) -> None:  # noqa: ANN001
        for _ in range(5):
            await started.trays[0].menu_opening()
            started.trays[0].menu()

    started = _run_until_the_icon_is_up(monkeypatch, open_the_menu_often)

    assert len(calls) == 1
    assert _version_line(started) == "Tersio v0.1.0"


def test_the_read_runs_off_the_event_loop_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Git takes as long as the disk makes it; the hotkeys are live by then."""
    seen: list[threading.Thread] = []

    def reader() -> str:
        seen.append(threading.current_thread())
        return "v0.1.0"

    monkeypatch.setattr(version, "git_description", reader)

    async def nothing(_started) -> None:  # noqa: ANN001
        return None

    _run_until_the_icon_is_up(monkeypatch, nothing)

    assert len(seen) == 1
    assert seen[0] is not threading.main_thread()


@pytest.mark.parametrize(
    "error",
    [ValueError("odd"), UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad")],
    ids=["ValueError", "UnicodeDecodeError"],
)
def test_a_reader_that_raises_gives_unversioned_and_tersio_carries_on(
    monkeypatch: pytest.MonkeyPatch, error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    asked: list[int] = []

    def reader() -> str:
        asked.append(1)
        raise error

    monkeypatch.setattr(version, "git_description", reader)

    async def look(started) -> None:  # noqa: ANN001
        assert started.icons[0].starts == 1, "the tray still went up"

    with caplog.at_level("INFO"):
        started = _run_until_the_icon_is_up(monkeypatch, look)

    assert asked == [1], "the injected reader was the one asked"
    assert _version_line(started) == f"Tersio {version.UNVERSIONED}"
    assert "version:" in caplog.text, "unversioned has a reason on record"


# ---------------------------------------------------------------------------
# git_description itself: every way of not knowing is None
# ---------------------------------------------------------------------------


def _stub_run(monkeypatch: pytest.MonkeyPatch, outcome: object) -> None:
    def run(*_args: object, **_kwargs: object) -> object:
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(version.subprocess, "run", run)


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("git"),
        subprocess.TimeoutExpired(["git"], 5.0),
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
    ],
    ids=["git missing", "git too slow", "output not text"],
)
def test_git_that_cannot_be_run_or_read_gives_none(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    _stub_run(monkeypatch, error)

    assert version.git_description(Path("/anywhere")) is None
    assert version.running_version() == version.UNVERSIONED


def test_a_folder_that_is_not_a_checkout_gives_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Git's own answer for it: exit 128 and a complaint on stderr."""
    _stub_run(
        monkeypatch,
        subprocess.CompletedProcess(
            ["git"], 128, stdout="", stderr="fatal: not a git repository"
        ),
    )

    assert version.git_description(Path("/anywhere")) is None


def _git(folder: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(folder), *args],
        check=True,
        capture_output=True,
    )


def test_a_tagged_checkout_gives_its_tag_and_a_bare_folder_gives_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two real answers side by side, so neither fixture can pass by looking alike."""
    # Stop git walking up from the bare folder into whatever tmp_path sits under.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    _git(checkout, "init", "-q")
    _git(checkout, "commit", "-q", "--allow-empty", "-m", "first")
    _git(checkout, "tag", "v9.9.9")
    bare = tmp_path / "bare"
    bare.mkdir()

    assert version.git_description(checkout) == "v9.9.9"
    assert version.git_description(bare) is None
