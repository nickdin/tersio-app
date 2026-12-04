"""What a translated dictation looks like in the record, the mirror and the box.

GitHub issue #298, ADR-0011.  The pipeline decides which dictations are
translations (``tests/test_translated_pipeline.py``); this file holds what the
three places that show the answer do with it: the log line, the mirror's row,
and the box's line under the text.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from tersio import box, emplog, mirror
from tersio.config import Profile
from tersio.emplog import VERDICT_COPIED, VERDICT_WRONG
from tersio.present import FinishedDictation

from test_box import FakeBox, FakeDelivery, FakeNotifier
from test_mirror import WHOLE, _row, _tables


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_translation_writes_the_target_beside_the_language_heard(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="translated",
        outcome="boxed_cleaned",
        raw_text="hej",
        cleaned_text="Hello.",
        whisper_model="w",
        language="sv",
        target_language="en",
        path=path,
    )

    (line,) = _lines(path)
    assert line["language"] == "sv"
    assert line["target_language"] == "en"
    assert line["mode"] == "translated"


def test_a_line_that_names_no_target_writes_the_field_as_null(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="cleaned", outcome="boxed_cleaned", raw_text="hej", whisper_model="w",
        language="sv", path=path,
    )

    (line,) = _lines(path)
    assert "target_language" in line, "present and null, not absent: the field is part of the line"
    assert line["target_language"] is None


# ---------------------------------------------------------------------------
# The mirror
# ---------------------------------------------------------------------------


def _write(path: Path, *, target: str | None, language: str = "sv", mode: str = "cleaned",
           verdict: str = VERDICT_COPIED) -> None:
    stamp = emplog.write_entry(
        mode=mode,
        outcome="boxed_cleaned",
        raw_text="raw",
        cleaned_text="cleaned",
        profile=Profile(name="standard"),
        cleanup_provider="anthropic",
        cleanup_model="claude-haiku-4-5",
        whisper_model="w",
        language=language,
        target_language=target,
        audio_peak=0.5,
        path=path,
    )
    emplog.write_verdict(dictation=stamp, verdict=verdict, path=path)
    # A verdict points at its dictation by the line's millisecond timestamp, so
    # two lines written inside one millisecond would share a judgment.
    time.sleep(0.003)


def _page(path: Path) -> str:
    return mirror.build_page(record=path, page=path.with_name("mirror.html")).read_text(
        encoding="utf-8"
    )


def test_translations_get_a_language_row_of_their_own(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    _write(path, target=None)
    _write(path, target="en", mode="translated")
    _write(path, target="en", mode="translated", verdict=VERDICT_WRONG)

    page = _page(path)

    assert _row(page, WHOLE, "Language", "sv → en")[:4] == ["1", "0", "1", "0"]
    assert _row(page, WHOLE, "Language", "sv")[:4] == ["1", "0", "0", "0"]


def test_the_swedish_cleaned_row_is_the_same_with_and_without_translations(
    tmp_path: Path,
) -> None:
    alone = tmp_path / "alone" / "empirics.jsonl"
    alone.parent.mkdir()
    _write(alone, target=None)
    _write(alone, target=None, verdict=VERDICT_WRONG)
    mixed = tmp_path / "mixed" / "empirics.jsonl"
    mixed.parent.mkdir()
    _write(mixed, target=None)
    _write(mixed, target=None, verdict=VERDICT_WRONG)
    for _ in range(3):
        _write(mixed, target="en", mode="translated")

    assert _row(_page(mixed), WHOLE, "Language", "sv") == _row(
        _page(alone), WHOLE, "Language", "sv"
    )
    assert "sv → en" not in _tables(_page(alone))[(WHOLE, "Language")]


def test_english_spoken_on_the_translate_key_counts_as_english_not_as_a_translation(
    tmp_path: Path,
) -> None:
    path = tmp_path / "empirics.jsonl"
    _write(path, target=None, language="en", mode="translated")

    rows = _tables(_page(path))[(WHOLE, "Language")]

    assert list(rows) == ["en"]
    assert _row(_page(path), WHOLE, "Mode", "translated")[:4] == ["1", "0", "0", "0"]


def test_a_line_written_before_the_field_existed_is_still_read(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    stamp = emplog.write_entry(
        mode="cleaned", outcome="boxed_cleaned", raw_text="a", cleaned_text="A.",
        profile=Profile(name="standard"), cleanup_provider="anthropic",
        cleanup_model="m", whisper_model="w", language="sv", path=path,
    )
    emplog.write_verdict(dictation=stamp, verdict=VERDICT_COPIED, path=path)
    old = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    del old["target_language"]
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[0] = json.dumps(old, ensure_ascii=False)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    assert _row(_page(path), WHOLE, "Language", "sv")[:4] == ["1", "0", "0", "0"]


# ---------------------------------------------------------------------------
# The box
# ---------------------------------------------------------------------------


def test_the_line_under_a_translated_text_reads_swedish_to_english() -> None:
    assert box.describe_language("sv", None, "en") == "Swedish → English"


def test_the_score_of_the_language_heard_still_follows_the_arrow() -> None:
    assert box.describe_language("sv", 0.97, "en") == "Swedish → English · 97% sure"


def test_a_text_that_is_not_a_translation_says_only_the_language_as_before() -> None:
    assert box.describe_language("sv", None) == "Swedish"
    assert box.describe_language("sv", None, None) == "Swedish"
    assert box.describe_language("en", 0.9, None) == "English · 90% sure"


def test_the_box_is_shown_with_the_arrow_for_a_translated_dictation() -> None:
    drawing = FakeBox()
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing
    )
    asyncio.run(
        presenter.present(
            FinishedDictation(
                text="I was thinking we could meet.",
                mode="translated",
                language="sv",
                confidence=None,
                target_language="en",
            )
        )
    )

    (text, note, _buttons, _mark) = drawing.shown[0]
    assert text == "I was thinking we could meet."
    assert note == "Swedish → English"


def test_the_box_does_not_claim_a_translation_for_a_dictation_that_fell_back() -> None:
    drawing = FakeBox()
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing
    )
    asyncio.run(
        presenter.present(
            FinishedDictation(
                text="jag tänkte att vi kunde ses",
                mode="translated",
                language="sv",
                confidence=None,
            )
        )
    )

    assert drawing.shown[0][1] == "Swedish"


def test_a_finished_dictation_built_without_a_target_still_works() -> None:
    """The presenter's surface did not change: the new field has a default."""
    assert FinishedDictation(text="a", mode="cleaned").target_language is None
