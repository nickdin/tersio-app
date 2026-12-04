"""The default cleaned-dictation key is SUPER+D (GitHub issue #240).

Windows+Space is Omarchy's app-launcher key, so a new Hyprland user who pasted
the printed bind line would get a launcher and a dictation from one press.  The
choice of SUPER+D is Nicklas's, 2026-10-01; these tests pin where it must show.
"""
from __future__ import annotations

from tersio.config import Config
from tersio.desktop.hyprland.hotkeys import bind_lines
from tersio.shortcuts import DEFAULT_TRIGGER, SHORTCUT_ID, default_shortcuts


def test_the_shared_default_for_cleaned_dictation_is_logo_d() -> None:
    assert DEFAULT_TRIGGER == "LOGO+D"


def test_a_config_that_names_no_key_asks_for_logo_d() -> None:
    assert Config().hotkey_cleaned == "LOGO+D"


def test_the_hyprland_lines_for_a_config_with_no_keys_carry_super_d_for_the_cleaned_shortcut() -> None:
    cfg = Config()
    shortcuts = default_shortcuts(cfg.hotkey_cleaned, cfg.hotkey_raw, cfg.hotkey_mark_wrong)

    lines = bind_lines(shortcuts)

    cleaned = [line for line in lines if f':{SHORTCUT_ID}"' in line]
    assert len(cleaned) == 1
    assert 'SUPER + D"' in cleaned[0]
    assert "SPACE" not in cleaned[0]


def test_the_raw_and_mark_keys_did_not_move() -> None:
    cfg = Config()
    assert (cfg.hotkey_raw, cfg.hotkey_mark_wrong) == ("CTRL+SPACE", "CTRL+ALT+B")
