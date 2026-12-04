"""The Lua set of Hyprland bind lines comments out a shortcut that has no key (#394).

The classic set already did (#383): a trigger with nothing but spaces, ``+`` or
nothing at all is printed as a comment with ``KEY`` for the user to replace.
The Lua set printed ``hl.bind("", …)`` live; it now prints the same comment, in
Lua's own comment marker, ``--``.

Two goldens hold the whole of each set for a config whose shortcuts all have a
key, saved from the code before this change (``ca11aad``); both sets must keep
printing byte for byte as they did.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tersio.desktop.hyprland import hotkeys as hk
from tersio.identity import APP_ID
from tersio.shortcuts import SHORTCUT_ID_TRANSLATE, default_shortcuts

GOLDENS = Path(__file__).parent / "goldens"
NO_KEY = ["", "  ", "+", " + "]
#: The sentence both sets put in front of the line, and where it ends.
SENTENCE_END = ": "


def _translate_line(lines: list[str]) -> str:
    (line,) = [ln for ln in lines if f"{APP_ID}:{SHORTCUT_ID_TRANSLATE}" in ln]
    return line


def _without_the_sentence(line: str) -> str:
    """What the sentence tells the user to do: delete up to and including the first colon."""
    return line.split(SENTENCE_END, 1)[1]


@pytest.mark.parametrize("trigger", NO_KEY)
def test_no_line_of_the_lua_set_has_an_empty_key(trigger: str) -> None:
    lines = hk.bind_lines(default_shortcuts(translate_trigger=trigger))

    assert not [ln for ln in lines if 'hl.bind("",' in ln]


@pytest.mark.parametrize("trigger", NO_KEY)
def test_a_shortcut_with_no_key_is_a_lua_comment_naming_key_and_the_shortcut(trigger: str) -> None:
    line = _translate_line(hk.bind_lines(default_shortcuts(translate_trigger=trigger)))

    assert line.startswith("--")
    assert not line.startswith("-- hl.bind")  # the sentence comes first
    assert "KEY" in line
    assert f"{APP_ID}:{SHORTCUT_ID_TRANSLATE}" in line


@pytest.mark.parametrize("trigger", NO_KEY)
def test_removing_the_sentence_leaves_the_live_line_a_key_of_key_would_print(trigger: str) -> None:
    shortcuts = default_shortcuts(translate_trigger=trigger)
    commented = _translate_line(hk.bind_lines(shortcuts))

    live = _translate_line(hk.bind_lines(default_shortcuts(translate_trigger="KEY")))

    assert _without_the_sentence(commented) == live
    assert live.startswith('hl.bind("KEY", ')


@pytest.mark.parametrize("trigger", NO_KEY)
def test_the_lua_comment_says_what_the_classic_one_says(trigger: str) -> None:
    shortcuts = default_shortcuts(translate_trigger=trigger)
    lua = _translate_line(hk.bind_lines(shortcuts))
    classic = _translate_line(hk.classic_bind_lines(shortcuts))

    sentence = classic.split(SENTENCE_END, 1)[0].removeprefix("#")
    assert lua.split(SENTENCE_END, 1)[0].removeprefix("--") == sentence


def test_guard_the_other_shortcuts_print_as_they_do_with_every_key_set() -> None:
    keyed = hk.bind_lines(default_shortcuts())

    lines = hk.bind_lines(default_shortcuts(translate_trigger=""))

    assert lines[:3] == keyed[:3]
    assert lines[3] != keyed[3]


def test_the_printed_config_comments_the_keyless_shortcut_in_both_sets() -> None:
    printed = hk.config_blocks(default_shortcuts(translate_trigger="")).splitlines()

    assert not [ln for ln in printed if 'hl.bind("",' in ln]
    assert [ln for ln in printed if "hl.bind(" in ln and ln.startswith("--") and "KEY" in ln]
    assert [ln for ln in printed if "bindd =" in ln and ln.startswith("#") and "KEY" in ln]


def test_guard_the_lua_set_with_every_key_prints_byte_for_byte_as_before() -> None:
    golden = (GOLDENS / "394-lua-set-with-keys.txt").read_text()

    assert "\n".join(hk.bind_lines(default_shortcuts())) + "\n" == golden


def test_guard_the_classic_set_with_every_key_prints_byte_for_byte_as_before() -> None:
    golden = (GOLDENS / "394-classic-set-with-keys.txt").read_text()

    assert "\n".join(hk.classic_bind_lines(default_shortcuts())) + "\n" == golden
