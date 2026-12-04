"""Fixes to the mirror found by wave 3's reviews (issues #186, #190, #191, #193, #194).

The record-building and page-reading helpers are the ones ``test_mirror.py`` uses.
"""
from __future__ import annotations

import pytest
from test_mirror import NOW, RECENT, WHOLE, _build, _plain, _Record, _row, _tables, record  # noqa: F401

from tersio import mirror  # noqa: F401
from tersio.emplog import VERDICT_UNJUDGED, VERDICT_WRONG


# ---------------------------------------------------------------------------
# #186 — a judgment counts wherever it lands
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("outcome", ["empty", "transcription_error", "no_cleanup_key"])
def test_a_wrong_filed_on_an_ending_with_nothing_to_judge_is_counted(
    record: _Record, outcome: str
) -> None:
    record.dictation()  # one copied
    record.dictation(outcome=outcome, verdict=VERDICT_WRONG)

    page = _build(record)

    assert _row(page, RECENT, "Language", "sv") == ["1", "0", "1", "0", "0", "0", "50% 1 of 2"]
    assert "2 dictation(s), of which 0 ended with nothing to judge" in _plain(page)


# ---------------------------------------------------------------------------
# #190 — a record of only damaged lines is unreadable, not empty
# ---------------------------------------------------------------------------


def test_a_record_of_only_damaged_lines_says_it_could_not_be_read(
    record: _Record, tmp_path
) -> None:
    record.raw_line("this is not json")
    record.raw_line("[1, 2]")

    text = _plain(_build(record))

    assert "Nothing has been dictated yet" not in text
    assert "The record is empty" not in text
    assert "could not be read" in text
    assert "2 line(s) of the record could not be read" in text


# ---------------------------------------------------------------------------
# #193 — profile rows in the order the dictations were made
# ---------------------------------------------------------------------------


def test_profile_versions_appear_in_the_order_made_and_not_sorted_as_text(
    record: _Record,
) -> None:
    for version in range(1, 11):
        record.dictation(addition_swedish=f"addition {version}")

    rows = list(_tables(_build(record))[(WHOLE, "Profile")])

    assert [r.split(" — ")[1].split(",")[0] for r in rows] == [
        f"version {n}" for n in range(1, 11)
    ]


# ---------------------------------------------------------------------------
# #194 — a timestamp with no time zone is damage, not a crash
# ---------------------------------------------------------------------------


def test_a_dictation_line_with_a_naive_timestamp_is_counted_as_damaged(
    record: _Record,
) -> None:
    record.dictation()
    record.raw_line(
        '{"timestamp": "2026-09-30T10:00:00", "mode": "cleaned", "outcome": "boxed_cleaned"}'
    )
    record.dictation()

    page = _build(record)  # used to raise TypeError

    assert _row(page, WHOLE, "Language", "sv")[0] == "2"
    assert "1 line(s) of the record could not be read" in _plain(page)

# ---------------------------------------------------------------------------
# #191 — no judgment line yet is not "unjudged"
# ---------------------------------------------------------------------------


def test_a_dictation_with_no_judgment_line_is_not_judged_yet_and_not_unjudged(
    record: _Record,
) -> None:
    record.dictation()  # copied
    record.dictation(verdict=VERDICT_UNJUDGED)  # a box was shown, nobody answered
    record.dictation(verdict=None)  # the newest one: its box may still be up

    page = _build(record)

    row = _row(page, RECENT, "Language", "sv")
    assert row[3] == "1", "only the explicit unjudged is unjudged"
    assert row[-1] == "100% 1 of 1", "and the rate has not moved"
    assert "1 not judged yet" in _plain(page)


def test_the_count_of_dictations_not_judged_yet_is_zero_when_all_have_a_line(
    record: _Record,
) -> None:
    record.dictation()

    assert "0 not judged yet" in _plain(_build(record))


def test_an_ending_that_delivered_nothing_is_counted_with_the_endings_with_nothing_to_judge(
    record: _Record,
) -> None:
    record.dictation()
    record.dictation(outcome="undelivered", verdict=None)

    page = _build(record)

    assert "2 dictation(s), of which 1 ended with nothing to judge" in _plain(page)
    assert "0 not judged yet" in _plain(page)
    assert _row(page, RECENT, "Language", "sv")[3] == "0"
