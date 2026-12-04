"""A saved keyboard permission open to other accounts says so on a card (GitHub issue #248).

The saved permission can take control of the keyboard without asking.  When
Tersio could not make its file or folder private it logged a warning, and a
Tersio started at login has no terminal to read a log in.  Three cases, one per
warning in ``tersio/desktop/kde/deliver.py``:

* the file could not be set to mode 600;
* the folder around it could not be tightened;
* the folder's mode could not even be read.

Each raises **one card that stays**, naming the file or folder, who can reach
it and the one command that fixes it.  A private grant raises none, and neither
does a folder that was loose but *was* tightened — the exposure is over.

The words are driven here; the card appearing on a real screen is not.
"""
from __future__ import annotations

import dataclasses
import os
import shlex
import stat
from pathlib import Path

import pytest

import test_tray_in_the_daemon as harness
from desktops import fake_detect
from tersio import daemon
from tersio.desktop.kde import deliver
from tersio.desktop.kde.deliver import Delivery


async def _never_spawn(argv, **kwargs):  # noqa: ANN001, ANN003, ANN202
    raise AssertionError(f"a grant-exposure test tried to start a process: {list(argv)}")


def _delivery(tmp_path: Path) -> Delivery:
    token_path = tmp_path / "tersio" / "restore-token"
    return Delivery(bus=None, portal=None, token_path=token_path, spawn=_never_spawn)


def _refuse_chmod_of(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """``os.chmod`` refuses the path called *name*, as a foreign owner would."""
    real_chmod = os.chmod

    def refuse(path: object, mode: int, *args: object, **kwargs: object) -> None:
        if Path(str(path)).name == name:
            raise PermissionError("not yours to chmod")
        real_chmod(path, mode, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "chmod", refuse)


# ---------------------------------------------------------------------------
# The three warning cases
# ---------------------------------------------------------------------------


def test_a_file_that_would_not_be_made_private_raises_one_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = tmp_path / "tersio" / "restore-token"
    token.parent.mkdir()
    token.write_text("old")
    token.chmod(0o640)
    _refuse_chmod_of(monkeypatch, "restore-token")
    delivery = _delivery(tmp_path)

    delivery._write_token("a-token")

    (card,) = delivery.exposure_cards()
    assert str(token) in card
    assert "anyone in its group" in card
    assert f"chmod 600 {shlex.quote(str(token))}" in card


def test_a_file_open_to_everyone_says_everyone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = tmp_path / "tersio" / "restore-token"
    token.parent.mkdir()
    token.write_text("old")
    token.chmod(0o644)
    _refuse_chmod_of(monkeypatch, "restore-token")
    delivery = _delivery(tmp_path)

    delivery._write_token("a-token")

    (card,) = delivery.exposure_cards()
    assert "anyone with an account on this machine" in card


def test_a_folder_that_would_not_be_tightened_raises_one_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "tersio"
    directory.mkdir()
    directory.chmod(0o755)
    _refuse_chmod_of(monkeypatch, "tersio")
    delivery = _delivery(tmp_path)

    delivery._write_token("a-token")

    (card,) = delivery.exposure_cards()
    assert str(directory) in card
    assert "anyone with an account on this machine" in card
    assert f"chmod go-rwx {shlex.quote(str(directory))}" in card


def test_a_folder_whose_mode_could_not_be_read_raises_one_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "tersio"
    directory.mkdir()
    real_stat = Path.stat

    def refuse(self: Path, *args: object, **kwargs: object) -> os.stat_result:
        if self == directory:
            raise PermissionError("cannot look")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", refuse)
    cards: list[str] = []

    deliver._tighten(directory, cards.append)

    assert len(cards) == 1
    assert str(directory) in cards[0]
    assert "anyone with an account on this machine" in cards[0]
    assert f"chmod go-rwx {shlex.quote(str(directory))}" in cards[0]


def test_the_cards_are_plain_words_without_an_errno_or_a_mode_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "tersio"
    directory.mkdir()
    directory.chmod(0o755)
    _refuse_chmod_of(monkeypatch, "tersio")
    delivery = _delivery(tmp_path)

    delivery._write_token("a-token")

    (card,) = delivery.exposure_cards()
    assert "PermissionError" not in card
    assert "755" not in card
    assert "keyboard" in card


# ---------------------------------------------------------------------------
# A private grant says nothing
# ---------------------------------------------------------------------------


def test_a_private_grant_raises_no_card(tmp_path: Path) -> None:
    delivery = _delivery(tmp_path)

    delivery._write_token("a-token")

    assert delivery.exposure_cards() == []
    assert stat.S_IMODE((tmp_path / "tersio" / "restore-token").stat().st_mode) == 0o600


def test_a_folder_that_was_loose_and_got_tightened_raises_no_card(tmp_path: Path) -> None:
    directory = tmp_path / "tersio"
    directory.mkdir()
    directory.chmod(0o755)
    delivery = _delivery(tmp_path)

    delivery._write_token("a-token")

    assert delivery.exposure_cards() == []


def test_the_module_level_tightener_still_works_without_a_callback(tmp_path: Path) -> None:
    """``tests/test_deliver_token.py`` calls it with the folder alone."""
    directory = tmp_path / "d"
    directory.mkdir()
    directory.chmod(0o755)

    deliver._tighten(directory)

    assert stat.S_IMODE(directory.stat().st_mode) == 0o700


# ---------------------------------------------------------------------------
# The daemon puts each on a card that stays
# ---------------------------------------------------------------------------


def _start(monkeypatch: pytest.MonkeyPatch, cards: list[str]) -> list[str]:
    """A real ``run()`` on a desktop whose delivery reports *cards*; what stayed."""
    made: list[harness.FakeNotifier] = []

    class Recording(harness.FakeNotifier):
        def __init__(self, _bus: object) -> None:
            super().__init__()
            made.append(self)

    real = harness._fake_the_whole_desktop

    def fake(monkeypatch, error=None, cleanup=None):  # noqa: ANN001, ANN202
        async def with_exposures(bus: object):  # noqa: ANN202
            return dataclasses.replace(await fake_detect(bus), grant_exposures=lambda: cards)

        # The harness installs its ``fake_detect`` on the daemon; handing it
        # this one first keeps every other part of the faked desktop.
        monkeypatch.setattr(harness, "fake_detect", with_exposures)
        started = real(monkeypatch, error, cleanup)
        monkeypatch.setattr(daemon, "Notifier", Recording)
        return started

    monkeypatch.setattr(harness, "_fake_the_whole_desktop", fake)

    async def look(started: harness._Started) -> None:
        return None

    harness._run_until_the_icon_is_up(monkeypatch, look)
    return made[0].stayed


def test_start_up_puts_each_exposure_on_its_own_card_that_stays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stayed = _start(monkeypatch, ["first card", "second card"])

    assert [s for s in stayed if s in ("first card", "second card")] == [
        "first card",
        "second card",
    ]


def test_start_up_with_nothing_exposed_raises_none(monkeypatch: pytest.MonkeyPatch) -> None:
    stayed = _start(monkeypatch, [])

    assert not any("chmod" in s for s in stayed)
    assert stayed == []
