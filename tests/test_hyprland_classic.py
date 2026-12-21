"""Hotkey lines for Hyprland's classic ``hyprland.conf`` (GitHub issue #361).

How a classic line is read is copied from Hyprland v0.56.2's source and from
the two libraries it parses with, so a line Hyprland would reject fails here:

* hyprlang ``src/config.cpp``, ``CConfig::parseLine``: a ``#`` cuts the line,
  and the rest splits at the first ``=``;
* ``src/config/legacy/ConfigManager.cpp``, ``handleBind``: the ``d`` flag takes
  five comma-separated fields (modifiers, key, description, dispatcher,
  argument), and a dispatcher that does not exist is refused;
* hyprutils ``src/string/VarList.cpp``, ``CVarList``: only the last field keeps
  its commas, and every field is trimmed;
* ``src/debug/HyprCtl.cpp``: ``hyprctl -j binds`` reports the handler as
  ``dispatcher``, with ``arg`` and ``description`` beside it.

Nothing here reaches a compositor.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path

import pytest

import installsandbox
from installsandbox import Sandbox
from tersio.config import Config
from tersio.desktop.hyprland import __main__ as printer
from tersio.desktop.hyprland import hotkeys as hk
from tersio.identity import APP_ID
from tersio.shortcuts import default_shortcuts, registered_shortcuts

REPO = Path(__file__).resolve().parent.parent
SHORTCUTS = default_shortcuts()
OTHER = "org.other.App"

#: Where each format's lines go.  A Hyprland of its own reads only the first
#: and the last; the middle one is read because Omarchy's ``hyprland.lua``
#: loads it.
DESTINATIONS = (
    "~/.config/hypr/hyprland.lua",
    "~/.config/hypr/bindings.lua",
    "~/.config/hypr/hyprland.conf",
)


def _read_classic(line: str) -> dict[str, str]:
    """One line of ``hyprland.conf``, as ``hyprctl -j binds`` would report it."""
    line = line.split("#", 1)[0].strip()
    keyword, _, value = line.partition("=")
    assert keyword.strip() == "bindd"
    fields = [f.strip() for f in value.strip().split(",", 4)]
    assert len(fields) == 5, line
    mods, key, description, dispatcher, arg = fields
    assert dispatcher == "global", f"Hyprland would refuse the dispatcher {dispatcher!r}: {line}"
    return {"mods": mods, "key": key, "description": description, "dispatcher": dispatcher, "arg": arg}


@pytest.mark.parametrize("app_id", [APP_ID, OTHER])
def test_the_check_finds_every_classic_line_tersio_prints(app_id: str) -> None:
    binds = [_read_classic(line) for line in hk.classic_bind_lines(SHORTCUTS, app_id)]

    assert [b["arg"] for b in binds] == [f"{app_id}:{s.id}" for s in SHORTCUTS]
    assert hk.missing_binds(json.dumps(binds), SHORTCUTS, app_id) == []


def test_a_classic_line_dropped_from_the_config_is_the_one_reported_missing() -> None:
    binds = [_read_classic(line) for line in hk.classic_bind_lines(SHORTCUTS)]

    without_the_second = json.dumps(binds[:1] + binds[2:])

    assert hk.missing_binds(without_the_second, SHORTCUTS) == [SHORTCUTS[1]]


def test_nothing_in_a_classic_line_is_a_comment_or_a_variable_to_hyprlang() -> None:
    lines = hk.classic_bind_lines(SHORTCUTS)

    assert len(lines) == len(SHORTCUTS)
    for line in lines:
        assert "#" not in line and "$" not in line and "{{" not in line


@pytest.mark.parametrize(
    "trigger, mods, key",
    [
        ("LOGO+D", "SUPER", "D"),
        ("CTRL+SPACE", "CTRL", "SPACE"),
        ("CTRL+ALT+B", "CTRL ALT", "B"),
        ("F9", "", "F9"),
    ],
)
def test_a_classic_line_names_modifiers_and_key_apart(trigger: str, mods: str, key: str) -> None:
    (first, *_) = hk.classic_bind_lines(default_shortcuts(cleaned_trigger=trigger))

    bind = _read_classic(first)

    assert (bind["mods"], bind["key"]) == (mods, key)


def _printed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *argv: str
) -> str:
    monkeypatch.setattr(printer.Config, "load", classmethod(lambda cls, *a: Config._defaults()))  # noqa: ARG005
    assert printer.main(list(argv)) == 0
    return capsys.readouterr().out


def _blocks(printed: str) -> tuple[list[str], list[str]]:
    """The printed text as its Lua block and its classic block, blank lines left out."""
    lines = [line for line in printed.splitlines() if line.strip()]
    start = next(i for i, line in enumerate(lines) if line.startswith("#"))
    return lines[:start], lines[start:]


@pytest.mark.parametrize("app_id", [APP_ID, OTHER])
def test_the_command_prints_both_sets_each_under_a_header_its_own_config_can_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], app_id: str
) -> None:
    lua, classic = _blocks(_printed(monkeypatch, capsys, "--app-id", app_id))
    # The keys the daemon claims under the same config: the printer prints
    # exactly those (the revision key only while `revision_key` is on, #629).
    shortcuts = registered_shortcuts(Config._defaults())

    lua_comments = [line for line in lua if line.startswith("--")]
    classic_comments = [line for line in classic if line.startswith("#")]
    assert lua == lua_comments + hk.bind_lines(shortcuts, app_id)
    assert classic == classic_comments + hk.classic_bind_lines(shortcuts, app_id)
    # One format per block, one line per shortcut: neither config reads the other's.
    lua_binds, classic_binds = lua[len(lua_comments):], classic[len(classic_comments):]
    assert [line.startswith("hl.bind(") for line in lua_binds] == [True] * len(shortcuts)
    assert [line.startswith("bindd = ") for line in classic_binds] == [True] * len(shortcuts)
    lua_header = " ".join(lua_comments)
    classic_header = " ".join(classic_comments)
    assert DESTINATIONS[0] in lua_header and DESTINATIONS[1] in lua_header
    assert DESTINATIONS[2] in classic_header
    assert "0.55 and newer" in lua_header
    assert "0.56 and older" in classic_header


def test_the_log_gives_both_sets_for_the_lines_still_missing(caplog: pytest.LogCaptureFixture) -> None:
    async def hyprctl(args) -> str:  # noqa: ANN001
        return "[]"

    class _Listener:
        async def start(self) -> None:
            return None

    with caplog.at_level(logging.DEBUG, logger="tersio.desktop.hyprland.hotkeys"):
        asyncio.run(hk.HyprlandHotkeys(_Listener(), SHORTCUTS, hyprctl).start())  # type: ignore[arg-type]

    lua, classic = ("\n".join(block) for block in _blocks(caplog.text))
    for line in hk.bind_lines(SHORTCUTS):
        assert line in lua
    for line in hk.classic_bind_lines(SHORTCUTS):
        assert line in classic
    _check_each_part_names_its_own_files(lua, classic)


def _check_each_part_names_its_own_files(lua: str, classic: str) -> None:
    """The Lua part names the two Lua files and the classic part ``hyprland.conf``.

    Only whole paths are ruled out: the classic text rightly names a bare
    ``hyprland.lua``, as the file whose presence stops the classic one being read.
    """
    *lua_paths, classic_path = DESTINATIONS
    for path in lua_paths:
        assert path in lua and path not in classic
    assert classic_path in classic and classic_path not in lua


@pytest.mark.parametrize("app_id", [APP_ID, OTHER])
def test_the_card_and_tray_remedy_names_every_destination(app_id: str) -> None:
    remedy = hk.remedy_for(app_id)

    lua, marker, classic = remedy.partition("classic:")
    assert marker and "Lua:" in lua
    _check_each_part_names_its_own_files(lua, classic)


@pytest.fixture(scope="module")
def tools(tmp_path_factory) -> Path:  # noqa: ANN001
    return installsandbox.system_tools(tmp_path_factory.mktemp("system-bin"))


def test_the_install_script_names_every_destination(tmp_path: Path, tools: Path) -> None:
    result = Sandbox(tmp_path, tools).run(HYPRLAND_INSTANCE_SIGNATURE="0123abcd")

    # The script's own two lines, not the headers the module prints below them.
    (lua,) = [line for line in result.stdout.splitlines() if line.startswith("Lua config (")]
    (classic,) = [
        line for line in result.stdout.splitlines() if line.startswith("Classic config (")
    ]
    _check_each_part_names_its_own_files(lua, classic)
    assert "never edits that file" in result.stdout


def _readme_paragraph() -> str:
    paragraphs = (REPO / "README.md").read_text(encoding="utf-8").split("\n\n")
    (found,) = [p for p in paragraphs if p.startswith("**On Hyprland, the keys need")]
    return found


def test_the_readme_names_every_destination_and_which_hyprland_reads_it() -> None:
    sentences = re.split(r"(?<=\.)\s+", _readme_paragraph())

    (lua,) = [s for s in sentences if "Lua config" in s]
    (classic,) = [s for s in sentences if "classic config" in s]

    _check_each_part_names_its_own_files(lua, classic)
    assert "0.55 and newer" in lua
    assert "0.56 and older" in classic


def test_the_readme_says_where_the_classic_hold_claim_comes_from() -> None:
    """A classic ``global`` bind sends the release too, read in source and never driven."""
    sentences = re.split(r"(?<=\.)\s+", _readme_paragraph())

    (claim,) = [s for s in sentences if "holding a key works" in s]

    assert "source" in claim
    assert "both formats" in claim
    assert "classic lines have not been tried on a running Hyprland" in _readme_paragraph()
