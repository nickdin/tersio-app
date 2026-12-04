"""One test's reported repairs never silence the next test's WARNING (ticket #430).

``tersio.config`` remembers which repairs it already reported, for the whole
process.  ``conftest.py`` empties that memory before every test, as it empties
the secret store's cache, so a test that asserts a start-up WARNING sees it
whatever ran before.  These two tests are meant to run in this order: the first
leaves a fault in memory, the second needs its own WARNING for the same fault.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from tersio.config import Config

FAULT = {"profiles": [{"name": "A"}]}


def _load_and_count(path: Path, caplog: pytest.LogCaptureFixture) -> int:
    path.write_text(json.dumps(FAULT), encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="tersio.config"):
        Config.load(path)
    return sum("resetting to Standard" in r.getMessage() for r in caplog.records)


def test_a_first_test_leaves_a_fault_in_memory(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert _load_and_count(tmp_path / "config.json", caplog) == 1


def test_the_next_test_still_hears_the_same_fault(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert _load_and_count(tmp_path / "config.json", caplog) == 1
