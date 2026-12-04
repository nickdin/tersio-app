"""Fixes for the review findings against #299 (the translate key).

#315: a missing translate line is said on the card, in the tray tooltip and in
the greyed menu line — driven, not argued.
"""
from __future__ import annotations

import logging

import pytest

import test_missing_hotkey_lines as lines
from tersio import tray
from tersio.config import Config
from tersio.desktop import MissingHotkeys
from tersio.desktop.hyprland import hotkeys as hk

SHORTCUTS = lines.SHORTCUTS
TRANSLATE_DEFAULT = "CTRL+ALT+D"


# --- #314: the newest hotkey gives way -------------------------------------


def _load(tmp_path, text: str) -> Config:  # noqa: ANN001
    path = tmp_path / "config.json"
    path.write_text(text, encoding="utf-8")
    return Config.load(path)


def _translate_errors(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.ERROR and "hotkey_translate" in r.getMessage()
    ]


def test_an_old_mark_key_on_the_translate_default_keeps_its_key(
    tmp_path, caplog: pytest.LogCaptureFixture  # noqa: ANN001
) -> None:
    with caplog.at_level(logging.WARNING):
        cfg = _load(tmp_path, '{"hotkey_mark_wrong": "CTRL+ALT+D"}')

    assert cfg.hotkey_mark_wrong == "CTRL+ALT+D"
    # The translate key gives way to its own default, which collides: reported.
    assert cfg.hotkey_translate == TRANSLATE_DEFAULT
    assert _translate_errors(caplog)


def test_a_raw_key_on_the_translate_default_keeps_its_key(
    tmp_path, caplog: pytest.LogCaptureFixture  # noqa: ANN001
) -> None:
    with caplog.at_level(logging.WARNING):
        cfg = _load(tmp_path, '{"hotkey_raw": "CTRL+ALT+D"}')

    assert cfg.hotkey_raw == "CTRL+ALT+D"
    assert _translate_errors(caplog)


def test_the_default_config_keeps_all_four_keys(tmp_path) -> None:  # noqa: ANN001
    cfg = _load(tmp_path, "{}")

    assert (
        cfg.hotkey_cleaned,
        cfg.hotkey_raw,
        cfg.hotkey_mark_wrong,
        cfg.hotkey_translate,
    ) == ("LOGO+D", "CTRL+SPACE", "CTRL+ALT+B", TRANSLATE_DEFAULT)


# --- #315: the missing translate line is said ------------------------------


def _translate_missing() -> MissingHotkeys:
    state = hk.MissingState()
    lines._check(lines._binds_for(*SHORTCUTS[:3]), state)
    missing = state.get()
    assert missing is not None
    return missing


def test_the_missing_translate_line_is_said_on_the_card_the_tooltip_and_the_menu() -> None:
    missing = _translate_missing()
    translate = SHORTCUTS[3].description
    bound = [s.description for s in SHORTCUTS[:3]]
    t = tray.Tray(pause=tray.Pause(), stop=lambda: None, missing_hotkeys=missing)
    [item] = [i for i in t.menu() if i.id == tray.MISSING_HOTKEYS_ITEM]

    for text in (missing.card_text, t.tooltip, item.label):
        assert translate in text
        # The translate description contains the first one's words, so take it
        # out before asking whether a bound shortcut is named.
        rest = text.replace(translate, "")
        assert not any(name in rest for name in bound)
    assert item.enabled is False
