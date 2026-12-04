"""The number guard's warning carries no dictated number (GitHub issue #362).

#362's promise is that no log line, at any level, carries dictation text.  The
number-and-time guard (#24) used to log the quantities it saw move — "halv
trea became halv tio" — which are words the user said.  The warning now says
only how many numbers or times changed.  Driven through the real pipeline with
the founding pair from ``tests/test_pipeline.py``.
"""

from __future__ import annotations

import logging
import re

import pytest

from test_pipeline import FakeCleaner, FakePresenter, FakeTranscriber, _run

RAW = "vi ses halv trea på fredag klockan 14.30"
CLEANED = "Vi ses halv tio på fredag klockan 15.45."


def test_the_number_warning_says_how_many_changed_and_no_number(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    _, parts, written = _run(
        transcriber=FakeTranscriber(RAW),
        cleaner=FakeCleaner(CLEANED),
        presenter=FakePresenter(),
    )

    assert written[0]["numbers_changed"] is True
    warnings = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING and "number" in r.getMessage()
    ]
    assert len(warnings) == 1
    assert re.search(r"changed \d+ number\(s\) or time\(s\)", warnings[0])
    for said in ("trea", "tio", "14.30", "15.45", "14:30", "15:45", "halv"):
        for record in caplog.records:
            assert said not in record.getMessage(), (said, record.getMessage())
