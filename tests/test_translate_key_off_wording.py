"""#322: with no cleanup key, every place that says cleaned dictation is off
also says the translate key is off.

The translate key runs the same cleanup engine as the cleaned key, so a Tersio
without a key delivers nothing on either.  Only ``CLEANUP_OFF_TOOLTIP`` said so;
the start-up card, the menu line and the paused tooltip did not.
"""
from __future__ import annotations

import re
from pathlib import Path

from tersio import emplog, tray
from tersio.cleanup import CleanupUnavailable

README = Path(__file__).resolve().parent.parent / "README.md"

REASON = "No cleanup key is stored."
REMEDY = "Run ./run.sh setup"


def _says_translate_key(words: str) -> bool:
    return "translate key" in words.lower()


def test_the_startup_card_says_the_translate_key_is_off_too() -> None:
    card = CleanupUnavailable(REASON, REMEDY).startup_notice
    assert _says_translate_key(card), card


def test_the_menu_label_says_the_translate_key_is_off_too() -> None:
    assert _says_translate_key(tray.CLEANUP_OFF_LABEL), tray.CLEANUP_OFF_LABEL


def test_the_menu_line_built_from_the_label_says_it_and_keeps_the_remedy() -> None:
    line = tray.cleanup_off_label(REMEDY)
    assert _says_translate_key(line), line
    assert line.endswith(REMEDY), line


def test_the_paused_tooltip_says_the_translate_key_is_off_too() -> None:
    words = tray.PAUSED_AND_CLEANUP_OFF_TOOLTIP
    assert _says_translate_key(words), words


def test_the_paused_tooltip_still_says_cleaned_dictation_is_off() -> None:
    """Guard: the new words are added to the old ones, not swapped for them."""
    assert "Cleaned dictation is off" in tray.PAUSED_AND_CLEANUP_OFF_TOOLTIP


def test_the_unpaused_tooltip_already_says_it() -> None:
    """Guard: the wording the other three are made consistent with."""
    assert _says_translate_key(tray.CLEANUP_OFF_TOOLTIP)


def test_the_per_dictation_card_names_no_one_key() -> None:
    """Guard: it is shown after either key, so it must not name just one."""
    notice = CleanupUnavailable(REASON, REMEDY).dictation_notice
    assert "nothing was delivered" in notice, notice
    assert REMEDY in notice, notice
    assert "cleaned" not in notice.lower(), notice
    assert "translate" not in notice.lower(), notice


def test_the_readme_quotes_the_menu_label_exactly() -> None:
    text = README.read_text(encoding="utf-8")
    paragraph = next(p for p in text.split("\n\n") if p.startswith("**The tray icon**"))
    assert f"**{tray.CLEANUP_OFF_LABEL}**" in paragraph


def test_the_readme_warning_triangle_sentence_mentions_the_translate_key() -> None:
    text = README.read_text(encoding="utf-8")
    paragraph = next(p for p in text.split("\n\n") if p.startswith("**The tray icon**"))
    sentence = re.search(r"a warning triangle means[^.;]*", paragraph)
    assert sentence, "the README no longer explains the warning triangle"
    assert "translate" in sentence.group(0).lower(), sentence.group(0)


def test_the_emplog_docstring_says_the_translate_key_chooses_translated_mode() -> None:
    doc = emplog.write_entry.__doc__ or ""
    flat = " ".join(doc.split())
    assert "has no hotkey" not in flat, flat
    assert "tersio-translate" in flat, flat
