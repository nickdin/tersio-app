"""Ticket #323: translations get their own row in Cleanup model and Profile.

The record is built by hand, in the shape :mod:`tersio.emplog` writes, and the
page is read back through the parser ``tests/test_mirror.py`` already has.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from test_mirror import _tables
from tersio import mirror

NOW = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)
GOLDEN = Path(__file__).parent / "goldens" / "323-mirror-no-translations.html"


def _line(n: int, *, language: str, model: str, profile: str, verdict: str,
          target: str | None = None, mode: str = "cleaned",
          outcome: str = "boxed_cleaned", cleanup_model: str | None = "",
          cleaned_text: str | None = "cleaned",
          fallback_reason: str | None = None) -> list[dict]:
    stamp = (NOW - timedelta(days=1, seconds=-n)).isoformat(timespec="milliseconds")
    entry = {
        "timestamp": stamp,
        "mode": mode,
        "outcome": outcome,
        "raw_text": "raw",
        "cleaned_text": cleaned_text,
        "profile": None if not profile else {
            "name": profile, "polish": 3, "written_language": 3, "freedom": 3,
            "structure": 3, "emoji": False, "addition_swedish": "", "addition_english": "",
        },
        "cleanup_provider": "anthropic" if cleanup_model is not None else None,
        "cleanup_model": model if cleanup_model is not None else None,
        "whisper_model": "w",
        "language": language,
        "audio_peak": 0.4,
    }
    if fallback_reason is not None:
        entry["fallback_reason"] = fallback_reason
    if target is not None:
        entry["target_language"] = target
    return [
        entry,
        {"timestamp": stamp, "kind": "verdict", "dictation": stamp, "verdict": verdict,
         "reason": None, "edited_text": None, "took_part": False},
    ]


def _page(tmp_path: Path, lines: list[dict]) -> str:
    path = tmp_path / "empirics.jsonl"
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in lines),
                    encoding="utf-8")
    out = mirror.build_page(record=path, page=tmp_path / "mirror.html", now=NOW)
    # The listing names where each recording would be, under the test's own folder.
    return re.sub(r"<code>[^<]*/audio/", "<code>AUDIO/", out.read_text(encoding="utf-8"))


def _no_translations() -> list[dict]:
    lines: list[dict] = []
    n = 0
    for model in ("model-a", "model-b"):
        for profile in ("standard", "loose"):
            for language in ("sv", "en"):
                for verdict in ("copied", "wrong"):
                    n += 1
                    lines += _line(n, language=language, model=model, profile=profile,
                                   verdict=verdict)
    return lines


WHOLE = "The whole record"


def _rows(page: str, table: str) -> dict[str, list[str]]:
    return _tables(page)[(WHOLE, table)]


def test_a_translation_has_its_own_row_in_cleanup_model_and_in_profile(tmp_path: Path) -> None:
    page = _page(tmp_path, [
        *_line(1, language="sv", model="m", profile="standard", verdict="copied"),
        *_line(2, language="sv", model="m", profile="standard", verdict="wrong", target="en"),
    ])
    copied = ["1", "0", "0", "0", "0", "0", "100% 1 of 1"]
    wrong = ["0", "0", "1", "0", "0", "0", "0% 0 of 1"]
    assert _rows(page, "Cleanup model") == {"m": copied, "m · sv → en": wrong}
    assert _rows(page, "Profile") == {"standard": copied, "standard · sv → en": wrong}


def test_english_heard_on_the_translate_key_stays_in_the_plain_rows(tmp_path: Path) -> None:
    page = _page(tmp_path, [
        *_line(1, language="en", model="m", profile="standard", verdict="copied"),
        *_line(2, language="en", model="m", profile="standard", verdict="wrong"),
    ])
    both = ["1", "0", "1", "0", "0", "0", "50% 1 of 2"]
    assert _rows(page, "Cleanup model") == {"m": both}
    assert _rows(page, "Profile") == {"standard": both}


def test_profile_rows_keep_made_in_order_and_cleanup_model_rows_stay_sorted(
    tmp_path: Path,
) -> None:
    page = _page(tmp_path, [
        *_line(1, language="sv", model="z-model", profile="zeta", verdict="copied"),
        *_line(2, language="sv", model="z-model", profile="zeta", verdict="copied", target="en"),
        *_line(3, language="sv", model="a-model", profile="alpha", verdict="copied"),
    ])
    assert list(_rows(page, "Profile")) == ["zeta", "zeta · sv → en", "alpha"]
    assert list(_rows(page, "Cleanup model")) == ["a-model", "z-model", "z-model · sv → en"]


def test_the_direction_label_is_spelled_in_one_place() -> None:
    source = (Path(mirror.__file__)).read_text(encoding="utf-8")
    spelled_in_code = re.findall(r'^[^#\n]*"[^"\n]*→', source, flags=re.MULTILINE)
    assert len(spelled_in_code) == 1, "the direction label is built once and shared"


def test_a_record_with_no_translations_renders_the_page_it_always_did(tmp_path: Path) -> None:
    """guard: the page for a record with no translations is the same page as before #323."""
    page = _page(tmp_path, _no_translations())
    assert page == GOLDEN.read_text(encoding="utf-8")


def test_english_heard_in_translated_mode_stays_in_the_plain_rows(tmp_path: Path) -> None:
    """#343 (a): the row follows ``target_language``, not the mode."""
    page = _page(tmp_path, [
        *_line(1, language="en", model="m", profile="standard", verdict="copied",
               mode="translated"),
        *_line(2, language="en", model="m", profile="standard", verdict="wrong",
               mode="translated"),
    ])
    both = ["1", "0", "1", "0", "0", "0", "50% 1 of 2"]
    assert _rows(page, "Cleanup model") == {"m": both}
    assert _rows(page, "Profile") == {"standard": both}


def test_swedish_translated_mode_that_fell_back_to_raw_stays_in_the_plain_rows(
    tmp_path: Path,
) -> None:
    """#343 (b): a fallback has no ``target_language``, so it claims no translation."""
    page = _page(tmp_path, [
        *_line(1, language="sv", model="m", profile="standard", verdict="copied",
               mode="translated", outcome="boxed_fallback_raw", cleaned_text="raw",
               fallback_reason="the cleanup timed out"),
        *_line(2, language="sv", model="m", profile="standard", verdict="wrong",
               mode="translated", outcome="boxed_fallback_raw", cleaned_text="raw",
               fallback_reason="the cleanup timed out"),
    ])
    both = ["1", "0", "1", "0", "0", "0", "50% 1 of 2"]
    assert _rows(page, "Cleanup model") == {"m": both}
    assert _rows(page, "Profile") == {"standard": both}


def _other_roads() -> list[dict]:
    """Raw-mode lines, and lines heard as another language and as no language."""
    lines: list[dict] = []
    n = 0
    for language in ("de", None):
        for verdict in ("copied", "wrong"):
            n += 1
            lines += _line(n, language=language, model="model-a", profile="standard",
                           verdict=verdict)
    for language in ("sv", "en"):
        for verdict in ("copied", "wrong"):
            n += 1
            lines += _line(n, language=language, model="", profile="", verdict=verdict,
                           mode="raw", outcome="boxed_raw", cleanup_model=None,
                           cleaned_text=None)
    return lines


def test_raw_and_other_language_lines_render_the_page_they_always_did(tmp_path: Path) -> None:
    """guard: #343 (c) — the golden was rendered by ``a54c15a``'s ``tersio/mirror.py``."""
    page = _page(tmp_path, _other_roads())
    assert page == (GOLDEN.parent / "343-mirror-other-roads.html").read_text(encoding="utf-8")
