"""GitHub issue #278: the tray's warning picture and hover title cover every warning.

Omarchy's bar shows only a tray item's title on hover, never the description
where Tersio puts its state lines.  So whenever the tray has anything to say,
the picture turns to the warning triangle and the tooltip's *title* says to open
the menu.  The five warnings are cleaned dictation off, hotkeys missing, a card
that could not be shown, the chosen microphone missing, and pasting with no
focus guard.  A pause still wins the picture, and a hotkey check that could not
ask (issue #249) is not a warning: unknown is not missing.
"""
from __future__ import annotations

import asyncio

import pytest

from tersio import tray, tray_sni
from tersio.card_failure import CardFailure
from tersio.cleanup import CleanupUnavailable
from tersio.desktop import MissingHotkeys
from tersio.microphone_fallback import MicrophoneFallback

PLAIN_TITLE = "Tersio"


class _Icon:
    """Counts the redraws the panel would have been asked for."""

    def __init__(self) -> None:
        self.refreshes = 0

    async def start(self) -> None:
        pass

    async def refresh(self) -> None:
        self.refreshes += 1

    async def close(self) -> None:
        pass


class _Bus:
    """Enough of a message bus for :class:`tray_sni.SniIcon` to be built on."""

    def __init__(self) -> None:
        self.exported: dict = {}

    def export(self, path: str, obj: object) -> None:
        self.exported[path] = obj

    def unexport(self, path: str) -> None:
        self.exported.pop(path, None)

    def send(self, message: object) -> None:
        pass


def _make(warning: str | None, *, paused: bool = False):  # noqa: ANN202
    """A tray with exactly one warning (or none), plus its shared states."""
    pause = tray.Pause()
    if paused:
        pause.toggle()
    microphone = MicrophoneFallback()
    card_failure = CardFailure()
    cleanup = tray.CleanupState()
    missing = None
    paste_guard = None
    if warning == "hotkeys":
        missing = MissingHotkeys(("Dictate cleaned",), "Run the command.")
    elif warning == "unknown":
        missing = MissingHotkeys.could_not_check("Press a key to find out.")
    elif warning == "paste":
        paste_guard = "Pasting runs without the window check."
    elif warning == "card":
        card_failure.report("Tersio could not show this card")
    elif warning == "microphone":
        microphone.report("Desk mic", "not plugged in")
    elif warning == "cleanup":
        asyncio.run(cleanup.record(CleanupUnavailable("no key", "Store one.")))
    obj = tray.Tray(
        pause=pause,
        stop=lambda: None,
        cleanup=cleanup,
        missing_hotkeys=missing,
        microphone=microphone,
        card_failure=card_failure,
        paste_guard=paste_guard,
    )
    return obj, microphone, card_failure, cleanup


WARNINGS = ["cleanup", "hotkeys", "card", "microphone", "paste"]


@pytest.mark.parametrize("warning", WARNINGS)
def test_each_warning_alone_turns_the_picture_and_the_title(warning: str) -> None:
    obj, *_ = _make(warning)

    assert obj.icon_name == tray.CLEANUP_OFF_ICON
    assert obj.tooltip_title == tray.NEEDS_ATTENTION_TITLE
    assert "menu" in obj.tooltip_title


@pytest.mark.parametrize("warning", WARNINGS)
def test_paused_with_any_warning_shows_paused_and_the_title_still_says_to_look(
    warning: str,
) -> None:
    obj, *_ = _make(warning, paused=True)

    assert obj.icon_name == tray.PAUSED_ICON
    assert obj.tooltip_title == tray.NEEDS_ATTENTION_TITLE


def test_paused_with_nothing_wrong_is_the_paused_picture_and_the_plain_title() -> None:
    obj, *_ = _make(None, paused=True)

    assert obj.icon_name == tray.PAUSED_ICON
    assert obj.tooltip_title == PLAIN_TITLE


def test_nothing_wrong_is_the_running_picture_and_the_plain_title() -> None:
    obj, *_ = _make(None)

    assert obj.icon_name == tray.RUNNING_ICON
    assert obj.tooltip_title == PLAIN_TITLE


def test_a_hotkey_check_that_could_not_ask_leaves_the_picture_and_the_title() -> None:
    obj, *_ = _make("unknown")

    assert obj.icon_name == tray.RUNNING_ICON
    assert obj.tooltip_title == PLAIN_TITLE
    # Its words still reach the tooltip's description, as issue #249 decided.
    assert "Press a key to find out." in obj.tooltip


def test_clearing_the_last_warning_puts_everything_back_and_tells_the_panel() -> None:
    async def scenario() -> None:
        # Built inside the loop, so the shared state's listener can cross to it.
        obj, microphone, _card, _cleanup = _make("microphone")
        icon = _Icon()
        obj.attach(icon)
        assert obj.icon_name == tray.CLEANUP_OFF_ICON

        microphone.clear()
        await asyncio.sleep(0)
        await asyncio.sleep(0)

        assert obj.icon_name == tray.RUNNING_ICON
        assert obj.tooltip_title == PLAIN_TITLE
        assert icon.refreshes == 1

    asyncio.run(scenario())


def test_the_bus_service_carries_the_new_title_in_its_tooltip() -> None:
    obj, *_ = _make("paste")
    item = tray_sni.SniIcon(_Bus(), obj).item

    assert item.ToolTip[0] == tray.CLEANUP_OFF_ICON
    assert item.ToolTip[2] == tray.NEEDS_ATTENTION_TITLE


def test_the_bus_service_keeps_the_plain_title_when_nothing_is_wrong() -> None:
    obj, *_ = _make(None)
    item = tray_sni.SniIcon(_Bus(), obj).item

    assert item.ToolTip[2] == PLAIN_TITLE


def test_the_title_property_the_panel_lists_the_item_under_never_changes() -> None:
    obj, *_ = _make("paste")
    item = tray_sni.SniIcon(_Bus(), obj).item

    assert item.Title == tray.TITLE == PLAIN_TITLE
