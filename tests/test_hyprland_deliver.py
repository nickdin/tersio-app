"""Text into the focused window on Hyprland: the clipboard, then Ctrl+V (GitHub issue #99).

The paste is ``send_shortcut`` over Hyprland's own socket.  What these tests
pin: the text is on the clipboard before any key is sent, only Hyprland's
``ok`` counts as a paste, the Lua spelling is tried first and the legacy one
only when Hyprland said it ran nothing, and no consent is claimed.
"""
from __future__ import annotations

import asyncio
import logging

import pytest

from tersio.desktop import DeliveryError
from tersio.desktop.hyprland.deliver import LEGACY_PASTE, LUA_PASTE, Delivery
from tersio.desktop.hyprland.ipc import HyprlandUnanswered


def _delivery(events: list[str], *answers: str | Exception) -> Delivery:
    queue = list(answers)

    async def never_spawn(argv, **kwargs):  # noqa: ANN001, ANN003, ANN202
        raise AssertionError("a real helper would have been started")

    async def request(command: str) -> str:
        events.append(f"ask {command}")
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    made = Delivery(spawn=never_spawn, request=request)

    async def remember(text: str) -> None:
        events.append(f"clipboard {text}")

    made._clipboard.set = remember  # type: ignore[method-assign]
    return made


def test_the_text_is_on_the_clipboard_before_ctrl_v_is_sent() -> None:
    events: list[str] = []

    asyncio.run(_delivery(events, "ok").deliver("hej"))

    assert events == ["clipboard hej", f"ask {LUA_PASTE}"]


def test_the_paste_is_ctrl_v_sent_to_whatever_has_focus() -> None:
    assert LUA_PASTE == '/dispatch hl.dsp.send_shortcut({ mods = "CTRL", key = "v" })'
    assert LEGACY_PASTE == "/dispatch sendshortcut CTRL, v,"


def test_a_hyprland_on_the_legacy_config_gets_the_legacy_spelling() -> None:
    events: list[str] = []

    asyncio.run(_delivery(events, "Invalid dispatcher", "ok").deliver("hej"))

    assert events == ["clipboard hej", f"ask {LUA_PASTE}", f"ask {LEGACY_PASTE}"]


def test_a_lua_error_is_not_retried_in_the_other_spelling() -> None:
    events: list[str] = []

    with pytest.raises(DeliveryError) as refused:
        asyncio.run(_delivery(events, "error: send_shortcut: no keyboard").deliver("hej"))

    assert events == ["clipboard hej", f"ask {LUA_PASTE}"]
    assert refused.value.text_saved is True
    assert "no keyboard" in str(refused.value)


def test_a_refused_legacy_paste_is_named_with_the_text_saved() -> None:
    with pytest.raises(DeliveryError) as refused:
        asyncio.run(_delivery([], "Invalid dispatcher", "sendshortcut: no kb").deliver("hej"))

    assert refused.value.text_saved is True
    assert "no kb" in str(refused.value)


def test_a_hyprland_that_did_not_answer_leaves_the_text_on_the_clipboard() -> None:
    events: list[str] = []

    with pytest.raises(DeliveryError) as refused:
        asyncio.run(_delivery(events, HyprlandUnanswered("Hyprland did not answer")).deliver("hej"))

    assert events[0] == "clipboard hej"
    assert refused.value.text_saved is True
    assert "did not answer" in str(refused.value)


def test_a_clipboard_that_failed_sends_no_key() -> None:
    events: list[str] = []
    made = _delivery(events)

    async def broken(text: str) -> None:
        raise DeliveryError("wl-copy is missing")

    made._clipboard.set = broken  # type: ignore[method-assign]

    with pytest.raises(DeliveryError) as refused:
        asyncio.run(made.deliver("hej"))

    assert events == []
    assert refused.value.text_saved is False


def test_empty_text_touches_nothing() -> None:
    events: list[str] = []
    asyncio.run(_delivery(events).deliver(""))
    asyncio.run(_delivery(events).copy(""))
    assert events == []


def test_copy_sends_no_key() -> None:
    events: list[str] = []
    asyncio.run(_delivery(events).copy("hej"))
    assert events == ["clipboard hej"]


def test_starting_asks_nobody_anything_and_claims_no_consent(caplog: pytest.LogCaptureFixture) -> None:
    events: list[str] = []
    with caplog.at_level(logging.INFO):
        asyncio.run(_delivery(events).start())
    assert events == []
    assert "no dialog" in caplog.text
    assert "granted" not in caplog.text.lower()
