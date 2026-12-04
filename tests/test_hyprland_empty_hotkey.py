"""A hotkey left empty in ``config.json`` still gets its Hyprland lines printed.

Nothing here reaches a compositor: the listener and ``hyprctl`` are stubs.
"""
from __future__ import annotations

import asyncio
import logging

import pytest

from tersio.desktop.hyprland import hotkeys as hk
from tersio.identity import APP_ID
from tersio.shortcuts import SHORTCUT_ID_TRANSLATE, default_shortcuts

#: Values ``config.json`` can hold that name no key at all.
NO_KEY = ["", "  ", "+"]


def _shortcuts(trigger: str):  # noqa: ANN202
    return default_shortcuts(translate_trigger=trigger)


def _check_the_classic_set(text: str, shortcuts) -> None:  # noqa: ANN001
    lines = text.splitlines()
    # With no modifier there is no space after the ``=``, hence the bare prefix.
    working = [line for line in lines if line.startswith("bindd =")]
    # The three shortcuts with a key keep their lines, and no live line lacks one.
    assert [line.rsplit(", ", 1)[1] for line in working] == [
        f"{APP_ID}:{s.id}" for s in shortcuts if s.id != SHORTCUT_ID_TRANSLATE
    ]
    # The one without a key is still there, as a comment the user can fill in.
    (comment,) = [
        line for line in lines
        if line.startswith("#") and f"{APP_ID}:{SHORTCUT_ID_TRANSLATE}" in line
    ]
    assert "config.json" in comment
    template = comment[comment.index("bindd ="):]
    assert template.count("KEY") == 1
    fields = [f.strip() for f in template.partition("=")[2].split(",", 4)]
    assert fields[1] == "KEY"
    assert f"[{APP_ID}:{SHORTCUT_ID_TRANSLATE}]" in fields[2]
    assert fields[3:] == ["global", f"{APP_ID}:{SHORTCUT_ID_TRANSLATE}"]
    assert "#" not in template


@pytest.mark.parametrize("trigger", NO_KEY)
def test_both_sets_are_printed_when_one_hotkey_names_no_key(trigger: str) -> None:
    shortcuts = _shortcuts(trigger)

    printed = hk.config_blocks(shortcuts)

    for line in hk.bind_lines(shortcuts):
        assert line in printed.splitlines()
    _check_the_classic_set(printed, shortcuts)


@pytest.mark.parametrize("trigger", NO_KEY)
def test_start_up_goes_on_when_one_hotkey_names_no_key(
    trigger: str, caplog: pytest.LogCaptureFixture
) -> None:
    class _Listener:
        started = False

        async def start(self) -> None:
            self.started = True

    async def hyprctl(args) -> str:  # noqa: ANN001
        return "[]"

    shortcuts = _shortcuts(trigger)
    listener = _Listener()
    state = hk.MissingState()

    with caplog.at_level(logging.DEBUG, logger="tersio.desktop.hyprland.hotkeys"):
        asyncio.run(hk.HyprlandHotkeys(listener, shortcuts, hyprctl, state=state).start())  # type: ignore[arg-type]

    assert listener.started
    missing = state.get()
    assert missing is not None
    assert shortcuts[-1].description in repr(missing)
    _check_the_classic_set(caplog.text, shortcuts)
