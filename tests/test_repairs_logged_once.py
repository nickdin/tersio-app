"""A repair of ``config.json`` is logged once, not on every read (ticket #392).

``Config.load`` logs what it repairs.  The daemon re-reads the profiles as each
dictation begins, the tray re-reads the names when its menu opens, and the
profile window re-reads on every action.  The same repair is said once; a
different one is said when it appears; one that was fixed and comes back is said
again.  Never moved down to debug: a repair is never silent.

Every file here is in ``tmp_path``.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from tersio import profile_window
from tersio.config import Config, forget_reported_repairs, read_profile_names

RESETTING = "resetting to Standard"
SKIPPING = "skipping unrecognised profile entry"
ADDITION = "which is not text"
ID_NOT_TEXT = "has an id of"


@pytest.fixture(autouse=True)
def _a_fresh_process() -> None:
    """Each test starts as a new process would: nothing reported yet."""
    forget_reported_repairs()


def _write(path: Path, data: object) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def _count(caplog: pytest.LogCaptureFixture, needle: str) -> int:
    return sum(
        1
        for r in caplog.records
        if r.levelno >= logging.WARNING and needle in r.getMessage()
    )


def _read_every_road(cfg: Config, path: Path, times: int = 3) -> None:
    """The three re-read roads of the ticket, *times* each."""
    for _ in range(times):
        cfg.reread_profiles()
    for _ in range(times):
        read_profile_names(path)
    for _ in range(times):
        profile_window._read_once(path)  # noqa: SLF001


@pytest.mark.parametrize(
    ("data", "needle"),
    [
        ({"profiles": [{"name": "A"}]}, RESETTING),
        ({"profiles": [{"name": "Standard"}, 7]}, SKIPPING),
        ({"profiles": [{"name": "Standard", "addition_swedish": 5}]}, ADDITION),
    ],
    ids=["unknown-active-profile", "entry-that-is-not-an-object", "invalid-addition"],
)
def test_a_repair_is_logged_once_across_load_and_every_re_read(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, data: object, needle: str
) -> None:
    path = tmp_path / "config.json"
    _write(path, data)

    with caplog.at_level(logging.DEBUG, logger="tersio.config"):
        cfg = Config.load(path)
        _read_every_road(cfg, path)

    assert _count(caplog, needle) == 1
    assert not [r for r in caplog.records if needle in r.getMessage() and r.levelno < logging.WARNING]


def test_a_profile_id_that_is_not_text_is_logged_once_across_load_and_re_reads(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Ticket #429: the id repair goes through the same memory as the others."""
    path = tmp_path / "config.json"
    _write(path, {"profiles": [{"name": "Standard", "id": 5}]})

    with caplog.at_level(logging.DEBUG, logger="tersio.config"):
        cfg = Config.load(path)
        for _ in range(3):
            cfg.reread_profiles()

    assert _count(caplog, ID_NOT_TEXT) == 1


def test_a_different_fault_is_logged_when_it_replaces_the_first(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "config.json"
    _write(path, {"profiles": [{"name": "A"}]})
    cfg = Config.load(path)
    _read_every_road(cfg, path, times=1)

    _write(path, {"profiles": [{"name": "Standard"}, 7]})
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        _read_every_road(cfg, path, times=3)

    assert _count(caplog, SKIPPING) == 1
    assert _count(caplog, RESETTING) == 0


def test_a_fault_fixed_and_broken_the_same_way_again_is_logged_again(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "config.json"
    broken = {"profiles": [{"name": "A"}]}
    _write(path, broken)
    cfg = Config.load(path)

    _write(path, {"profiles": [{"name": "Standard"}, {"name": "A"}]})
    cfg.reread_profiles()
    read_profile_names(path)
    profile_window._read_once(path)  # noqa: SLF001

    _write(path, broken)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        _read_every_road(cfg, path, times=3)

    assert _count(caplog, RESETTING) == 1


@pytest.mark.parametrize(
    ("first", "second", "needle"),
    [
        (
            {"profiles": [{"name": "Standard"}, {"name": "X"}], "active_profile": "A"},
            {"profiles": [{"name": "Standard"}, {"name": "X"}], "active_profile": "B"},
            "active_profile 'B'",
        ),
        (
            {"profiles": [{"name": "Standard"}, 7]},
            {"profiles": [{"name": "Standard"}, 7, 8]},
            "8",
        ),
        (
            {"profiles": [{"name": "Standard", "addition_swedish": 5}]},
            {"profiles": [{"name": "Standard", "addition_swedish": 6}]},
            "set to 6",
        ),
    ],
    ids=["active-profile", "entries", "additions"],
)
def test_a_change_within_one_kind_logs_the_new_line_once(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    first: object,
    second: object,
    needle: str,
) -> None:
    path = tmp_path / "config.json"
    _write(path, first)
    cfg = Config.load(path)
    _read_every_road(cfg, path, times=1)

    _write(path, second)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        _read_every_road(cfg, path, times=3)

    assert _count(caplog, needle) == 1


@pytest.mark.parametrize(
    ("broken", "needle"),
    [
        ({"profiles": [{"name": "Standard"}, 7]}, SKIPPING),
        ({"profiles": [{"name": "Standard", "addition_swedish": 5}]}, ADDITION),
    ],
    ids=["entries", "additions"],
)
def test_a_fault_fixed_and_broken_again_is_logged_again_for_every_kind(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, broken: object, needle: str
) -> None:
    path = tmp_path / "config.json"
    _write(path, broken)
    cfg = Config.load(path)

    _write(path, {"profiles": [{"name": "Standard"}]})
    _read_every_road(cfg, path, times=1)

    _write(path, broken)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        _read_every_road(cfg, path, times=3)

    assert _count(caplog, needle) == 1


def test_a_list_named_profile_is_logged_once_across_two_loads(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The #374 case as the install commands meet it: ``Config.load`` twice."""
    path = tmp_path / "config.json"
    _write(path, {"profiles": [{"name": "Standard"}, {"name": ["x"]}]})

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        Config.load(path)
        Config.load(path)

    assert _count(caplog, "whose name is not text") == 1


def test_a_profile_whose_name_is_not_text_is_logged_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "config.json"
    _write(path, {"profiles": [{"name": "Standard"}, {"name": ["x"]}]})

    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        cfg = Config.load(path)
        cfg.reread_profiles()
        cfg.reread_profiles()

    assert _count(caplog, "whose name is not text") == 1


def test_the_start_up_card_still_lists_every_repair_after_a_repeat(
    tmp_path: Path,
) -> None:
    """Said once in the log, but the start-up card's list is not shortened."""
    path = tmp_path / "config.json"
    _write(path, {"profiles": [{"name": "A"}]})

    Config.load(path)
    second = Config.load(path)

    assert [r.setting for r in second.repairs] == ["active_profile"]
