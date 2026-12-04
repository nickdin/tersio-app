"""Findings against issue #248's grant-exposure cards: #265, #267 and #270.

* #265 — a grant file that is already private raises no card when its
  ``chmod`` fails.
* #267 — the one line that hands the cards to the KDE desktop is reached by a
  test, and the unreadable-folder case is driven through ``_write_token``.
* #270 — the card's repair is not the very ``chmod`` that just failed.
"""
from __future__ import annotations

import os
import shlex
from pathlib import Path

import pytest

from tersio.desktop import kde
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


def _first_step_of_the_repair(card: str) -> str:
    """The first command the card tells the user to run."""
    command = card.split("run this in a terminal:", 1)[1].strip()
    return command.split("&&")[0].strip()


# ---------------------------------------------------------------------------
# #265
# ---------------------------------------------------------------------------


def test_a_private_file_whose_chmod_fails_raises_no_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = tmp_path / "tersio" / "restore-token"
    token.parent.mkdir()
    token.write_text("old")
    token.chmod(0o600)
    _refuse_chmod_of(monkeypatch, "restore-token")
    delivery = _delivery(tmp_path)

    delivery._write_token("a-token")

    assert delivery.exposure_cards() == []


# ---------------------------------------------------------------------------
# #267
# ---------------------------------------------------------------------------


class _FakeBus:
    unique_name = ":1.42"

    def add_message_handler(self, handler: object) -> None:
        pass


def test_the_kde_desktop_hands_its_deliverys_cards_to_start_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[Delivery] = []

    def delivery_with_a_token_path(bus: object, portal: object) -> Delivery:
        path = tmp_path / "restore-token"
        delivery = Delivery(bus, portal, path, spawn=_never_spawn)  # type: ignore[arg-type]
        delivery._exposures.append("a card")
        made.append(delivery)
        return delivery

    monkeypatch.setattr(kde, "Delivery", delivery_with_a_token_path)

    desktop = kde.build(_FakeBus())  # type: ignore[arg-type]

    assert made
    assert desktop.grant_exposures() == ["a card"]


def test_an_unreadable_folder_raises_its_card_through_write_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Not created beforehand: ``mkdir(exist_ok=True)`` on an existing folder
    # reads its mode itself and would take the could-not-save road first.
    directory = tmp_path / "tersio"
    real_stat = Path.stat

    def refuse(self: Path, *args: object, **kwargs: object) -> os.stat_result:
        if self == directory:
            raise PermissionError("cannot look")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", refuse)
    delivery = _delivery(tmp_path)

    delivery._write_token("a-token")

    (card,) = delivery.exposure_cards()
    assert str(directory) in card
    assert "could not check who can reach it" in card


# ---------------------------------------------------------------------------
# #270
# ---------------------------------------------------------------------------


def test_the_file_cards_repair_is_not_the_chmod_that_was_refused(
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
    first = _first_step_of_the_repair(card)
    assert first != f"chmod 600 {shlex.quote(str(token))}"
    assert first.startswith("sudo chown")


def test_the_folder_cards_repair_is_not_the_chmod_that_was_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "tersio"
    directory.mkdir()
    directory.chmod(0o755)
    _refuse_chmod_of(monkeypatch, "tersio")
    delivery = _delivery(tmp_path)

    delivery._write_token("a-token")

    (card,) = delivery.exposure_cards()
    first = _first_step_of_the_repair(card)
    assert first != f"chmod go-rwx {shlex.quote(str(directory))}"
    assert first.startswith("sudo chown")
