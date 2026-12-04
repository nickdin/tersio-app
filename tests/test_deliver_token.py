"""Saving the keyboard-permission token, and the permissions around it.

Two separate promises are pinned here.

**The token file must never cost a start.**  It is a convenience: replaying it
skips one permission dialog, and losing it costs exactly that one dialog.  Until
GitHub issue #72 every step of saving it could raise an ``OSError`` straight out
of :meth:`tersio.desktop.kde.deliver.Delivery.start`, which :func:`tersio.daemon.run` does
not catch — so a read-only ``~/.config`` took the whole application down after
the user had already granted the keyboard.

**A tightening never clears setuid, setgid or sticky.**  That is a repo-wide
rule about directories, written down in ``docs/adr/0001-a-tightening-never-clears-setuid-setgid-or-sticky.md``
and decided under GitHub issue #72.  ``os.chmod(directory, 0o700)`` stood here
until then and took those three bits with it, exactly as ``mode & 0o700`` did in
the two ``_tighten`` functions before GitHub issue #63 changed them.

The keystroke half of delivery is not here and is not testable: it needs a
granted RemoteDesktop session and a window to paste into
(``tests/test_deliver_clipboard.py`` says the same about its own half).
"""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

import pytest

from tersio import audiostore, emplog
from tersio.desktop.kde import deliver
from tersio.desktop.kde.deliver import Delivery


async def _never_spawn(argv, **kwargs):  # noqa: ANN001, ANN003, ANN202
    """The spawner seam, refusing. Nothing in this file starts a process.

    Passed rather than left to its real default because the default *is* the
    real ``asyncio.create_subprocess_exec`` (GitHub issue #94's seam), and a
    ``Delivery`` built without one could start a real ``wl-copy`` and take the
    machine's clipboard.  No test here reaches the clipboard today; this makes
    that true by construction rather than by what these tests happen to call,
    and ``tests/test_deliver.py``'s guard is what reads it.
    """
    raise AssertionError(f"a token test tried to start a process: {list(argv)}")


def _delivery(tmp_path: Path) -> Delivery:
    """A Delivery whose token lives under *tmp_path* — no bus, no portal.

    Saving the token needs neither, and the real
    :data:`tersio.desktop.kde.deliver.TOKEN_PATH` is Nicklas's own ``~/.config/tersio``.
    """
    return Delivery(
        bus=None,
        portal=None,
        token_path=tmp_path / "tersio" / "restore-token",
        spawn=_never_spawn,
    )


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# ----------------------------------------------------------------------
# What the tightening does
# ----------------------------------------------------------------------


def test_a_fresh_directory_is_created_reachable_by_this_user_only(tmp_path: Path) -> None:
    """The token holds a grant over the keyboard, so nobody else may walk in."""
    delivery = _delivery(tmp_path)
    delivery._write_token("a-token")

    assert _mode(tmp_path / "tersio") == 0o700
    assert _mode(tmp_path / "tersio" / "restore-token") == 0o600
    assert (tmp_path / "tersio" / "restore-token").read_text(encoding="utf-8") == "a-token"


def test_a_directory_that_was_already_there_is_tightened(tmp_path: Path) -> None:
    """``mkdir`` says nothing about a directory that already exists.

    ``~/.config/tersio`` is shared with ``secrets.env`` and can easily predate
    Tersio or come back from a backup at 0755.
    """
    directory = tmp_path / "tersio"
    directory.mkdir()
    directory.chmod(0o755)

    _delivery(tmp_path)._write_token("a-token")

    assert _mode(directory) == 0o700


def test_tightening_the_token_directory_keeps_setgid_and_sticky(tmp_path: Path) -> None:
    """The decision of GitHub issue #72, pinned.

    Sticky on a directory *restricts* who may delete what is inside it, and
    setgid decides which group new files land in.  Neither lets anyone read
    anything, so neither is a tightening's business — ADR-0001.
    """
    directory = tmp_path / "tersio"
    directory.mkdir()
    directory.chmod(0o3755)

    _delivery(tmp_path)._write_token("a-token")

    assert _mode(directory) == 0o3700


def test_a_directory_already_tight_enough_is_left_alone(tmp_path: Path) -> None:
    """No chmod, and no log line claiming a directory was loose when it was not."""
    directory = tmp_path / "tersio"
    directory.mkdir()
    directory.chmod(0o1700)

    _delivery(tmp_path)._write_token("a-token")

    assert _mode(directory) == 0o1700


#: Every starting mode the three tighteners are driven over below.  0o700 and
#: 0o500 are already tight enough to be left alone; the last three carry
#: setuid, setgid and sticky.  The same set ``tests/test_audiostore.py`` uses
#: for the pair of state-directory tighteners.
_STARTING_MODES = (0o755, 0o750, 0o777, 0o700, 0o500, 0o4755, 0o2750, 0o1755)


@pytest.mark.parametrize("requested", _STARTING_MODES)
def test_the_three_tighteners_agree_about_which_bits_go(
    tmp_path: Path, requested: int
) -> None:
    """Three copies of eight lines are one answer, and this is what says so.

    :func:`tersio.emplog._tighten`, :func:`tersio.audiostore._tighten` and
    :func:`tersio.desktop.kde.deliver._tighten` are separate on purpose — ADR-0001 § What
    was rejected has the argument, and the three announcements differ.  What
    may not differ is which bits they take, so all three are driven over the
    same mode and compared.
    """
    for_log = tmp_path / "log"
    for_audio = tmp_path / "audio"
    for_token = tmp_path / "token"
    for directory in (for_log, for_audio, for_token):
        directory.mkdir()
        directory.chmod(requested)

    emplog._tighten(for_log, None)
    audiostore._tighten(for_audio, None)
    deliver._tighten(for_token)

    assert _mode(for_log) == _mode(for_audio) == _mode(for_token), (
        f"the three tighteners disagree about mode {requested:o}"
    )

    # Leave nothing pytest cannot clear up.
    for directory in (for_log, for_audio, for_token):
        directory.chmod(0o700)


# ----------------------------------------------------------------------
# What happens when a permission change cannot happen
# ----------------------------------------------------------------------


def _refuse(monkeypatch: pytest.MonkeyPatch, target: object, name: str) -> None:
    """Make *target*'s *name* raise, the way a read-only filesystem would."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise PermissionError(f"not yours to {name}")

    monkeypatch.setattr(target, name, refuse)


def test_a_directory_that_cannot_be_tightened_still_saves_the_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Refusing would protect nothing — the directory is loose either way."""
    directory = tmp_path / "tersio"
    directory.mkdir()
    directory.chmod(0o755)
    _refuse(monkeypatch, Path, "chmod")

    with caplog.at_level(logging.WARNING, logger="tersio.deliver"):
        _delivery(tmp_path)._write_token("a-token")

    assert (directory / "restore-token").read_text(encoding="utf-8") == "a-token"
    assert any("could not be tightened" in r.message for r in caplog.records)


def test_a_token_that_cannot_be_written_never_takes_the_daemon_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """`daemon.run` catches PortalTimeout and PortalError, and nothing else.

    So an ``OSError`` from here reached the top of the application and killed
    it, after the keyboard had already been granted — GitHub issue #72.
    """
    _refuse(monkeypatch, os, "open")

    with caplog.at_level(logging.WARNING, logger="tersio.deliver"):
        _delivery(tmp_path)._write_token("a-token")

    assert any("ask again on every start" in r.message for r in caplog.records)


def test_a_directory_that_cannot_be_made_never_takes_the_daemon_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A read-only ``~/.config`` is the ordinary way this one happens."""
    _refuse(monkeypatch, Path, "mkdir")

    with caplog.at_level(logging.WARNING, logger="tersio.deliver"):
        _delivery(tmp_path)._write_token("a-token")

    assert any("ask again on every start" in r.message for r in caplog.records)


def test_a_saved_token_whose_mode_will_not_change_is_announced_as_a_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Losing this string costs one dialog; leaking it costs the machine.

    So the one failure that is not "the desktop will ask again" is the file
    sitting there at a mode anyone can read.  It is said in those words, not
    as a mode number.
    """
    real_chmod = os.chmod

    def refuse(path: object, mode: int, *args: object, **kwargs: object) -> None:
        if Path(str(path)).name == "restore-token":
            raise PermissionError("not yours to chmod")
        real_chmod(path, mode, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "chmod", refuse)

    with caplog.at_level(logging.WARNING, logger="tersio.deliver"):
        _delivery(tmp_path)._write_token("a-token")

    assert (tmp_path / "tersio" / "restore-token").read_text(encoding="utf-8") == "a-token"
    assert any("take control of the keyboard" in r.message for r in caplog.records)
