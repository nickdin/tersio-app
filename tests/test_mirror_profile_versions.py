"""The mirror starts a new profile row at any change to the profile (issue #351).

The record-building and page-reading helpers are the ones ``test_mirror.py`` uses.
"""
from __future__ import annotations

import pytest
from test_mirror import (  # noqa: F401
    _DIALS, RECENT, WHOLE, _build, _Record, _stamp, _tables, record,
)

from tersio.config import Profile
from tersio.emplog import VERDICT_EDITED, _profile_dict

DIAL_NAMES = ("polish", "written_language", "freedom", "structure", "emoji")


def _labels(record: _Record, section: str = WHOLE) -> list[str]:
    return list(_tables(_build(record))[(section, "Profile")])


def _day(days_ago: float) -> str:
    return _stamp(days_ago)[:10]


def _standard_dials() -> dict:
    """Standard's own five dials, as the real record writes them."""
    written = _profile_dict(Profile(name="standard"))
    return {name: written[name] for name in DIAL_NAMES}


def test_one_change_of_polish_gives_two_rows_with_version_and_start_date(
    record: _Record,
) -> None:
    record.dictation(days_ago=20, profile="mine", verdict=VERDICT_EDITED)
    record.dictation(days_ago=19, profile="mine", verdict=VERDICT_EDITED)
    changed = {**_DIALS, "polish": 1}
    record.dictation(days_ago=5, profile="mine", dials=changed)
    record.dictation(days_ago=4, profile="mine", dials=changed)

    rows = _tables(_build(record))[(WHOLE, "Profile")]

    assert list(rows) == [
        f"mine — version 1, from {_day(20)}",
        f"mine — version 2, from {_day(5)}",
    ]
    before, after = rows.values()
    assert before[:3] == ["0", "2", "0"]
    assert after[:3] == ["2", "0", "0"]


@pytest.mark.parametrize("dial", DIAL_NAMES)
def test_each_of_the_five_dials_alone_starts_a_new_row(record: _Record, dial: str) -> None:
    record.dictation(days_ago=9, profile="mine")
    record.dictation(days_ago=8, profile="mine", dials={**_DIALS, dial: 1})

    assert len(_labels(record)) == 2


def test_an_addition_and_a_dial_changed_at_different_times_give_three_rows(
    record: _Record,
) -> None:
    record.dictation(days_ago=9, profile="mine")
    record.dictation(days_ago=8, profile="mine", addition_swedish="Stavning: Tersio")
    record.dictation(
        days_ago=7, profile="mine", addition_swedish="Stavning: Tersio",
        dials={**_DIALS, "freedom": 0},
    )

    assert _labels(record) == [
        f"mine — version 1, from {_day(9)}",
        f"mine — version 2, from {_day(8)}",
        f"mine — version 3, from {_day(7)}",
    ]


def test_a_profile_that_never_changed_is_one_row_under_its_plain_name(
    record: _Record,
) -> None:
    for days_ago in (9, 8, 7):
        record.dictation(days_ago=days_ago, profile="mine", addition_swedish="Ett ord")

    assert _labels(record) == ["mine"]


def test_a_renamed_profile_keeps_its_old_dictations_under_the_old_name(
    record: _Record,
) -> None:
    record.dictation(days_ago=9, profile="formal")
    record.dictation(days_ago=8, profile="formell")

    assert _labels(record) == ["formal", "formell"]


def test_a_line_without_dials_is_unknown_and_never_joins_a_standard_row(
    record: _Record,
) -> None:
    record.dictation(days_ago=9, profile="standard", dials={})
    record.dictation(days_ago=8, profile="standard", dials=_standard_dials())

    assert _labels(record) == [
        f"standard — version 1, from {_day(9)}, dials unknown",
        f"standard — version 2, from {_day(8)}",
    ]


def test_a_profile_with_only_lines_without_dials_says_dials_unknown(
    record: _Record,
) -> None:
    record.dictation(days_ago=9, profile="standard", dials={})
    record.dictation(days_ago=8, profile="standard", dials={})

    assert _labels(record) == ["standard — dials unknown"]


def test_a_dial_the_settings_file_held_as_text_still_splits_when_it_changes(
    record: _Record,
) -> None:
    """The dials are not checked when read from ``config.json``, so a line may hold text."""
    record.dictation(days_ago=9, profile="mine", dials={**_DIALS, "polish": "2"})
    record.dictation(days_ago=8, profile="mine", dials={**_DIALS, "polish": "3"})

    assert _labels(record) == [
        f"mine — version 1, from {_day(9)}",
        f"mine — version 2, from {_day(8)}",
    ]


def test_the_recent_stretch_names_a_version_as_the_whole_record_does(
    record: _Record,
) -> None:
    record.dictation(days_ago=90, profile="mine")
    record.dictation(days_ago=2, profile="mine", dials={**_DIALS, "structure": 0})

    assert _labels(record, RECENT) == [f"mine — version 2, from {_day(2)}"]
