"""Tersio never opens a microphone by its direct ALSA hardware name (GitHub issue #276).

A device opened as ``… (hw:2,0)`` goes through PortAudio's ALSA host API, and
pulling its cable mid-recording makes that library assert in its own thread —
SIGABRT for the whole process, with no Python running afterwards.  So a name
ending in ``(hw:<card>,<device>)`` is never opened and never offered; a
configured one records from the system default and says so, once, on a card
that stays and a greyed tray line.

Driven against the fake sound card ``tests/test_audio.py`` already uses.  The
fake records which index each stream was opened on, so "never the hardware
device" is read back from what was opened, not from what the code intended.
"""

from __future__ import annotations

import asyncio

import pytest

from test_audio import FakeSoundDevice, _installed, fake_sd  # noqa: F401
from test_tray import FakeIcon
from tersio import daemon
from tersio.audio import Recorder, list_input_device_names
from tersio.microphone_fallback import MicrophoneFallback
from tersio.tray import MICROPHONE_ITEM, RUNNING_ICON, Pause, Tray

HARDWARE = "Arctis Nova Pro Wireless: USB Audio (hw:2,0)"
PIPEWIRE = "Arctis Nova Pro Wireless Chat"


def _entry(index: int, name: str) -> dict:
    return {
        "index": index,
        "name": name,
        "max_input_channels": 1,
        "default_samplerate": 48_000.0,
    }


#: Index 0 is the hardware device, 5 the PipeWire source for the same headset.
CARD = [
    _entry(0, HARDWARE),
    _entry(1, "Lenovo Performance Camera"),
    _entry(2, "pipewire"),
    _entry(3, "default"),
    _entry(4, "sysdefault"),
    _entry(5, PIPEWIRE),
]


@pytest.fixture
def card(fake_sd: FakeSoundDevice) -> FakeSoundDevice:  # noqa: F811
    fake_sd._devices = CARD
    return fake_sd


def _dictate(rec: Recorder) -> None:
    rec.start()
    rec.stop()


def _opened_indices(card: FakeSoundDevice) -> list[int | None]:
    return [stream.device for stream in card.streams]


# ---------------------------------------------------------------------------
# The listing
# ---------------------------------------------------------------------------

def test_the_listing_leaves_hardware_names_out_and_keeps_the_others(
    card: FakeSoundDevice,
) -> None:
    assert list_input_device_names() == [
        "Lenovo Performance Camera",
        "pipewire",
        "default",
        "sysdefault",
        PIPEWIRE,
    ]


# ---------------------------------------------------------------------------
# The recorder
# ---------------------------------------------------------------------------

def test_a_hardware_name_records_from_the_default_and_never_opens_the_device(
    card: FakeSoundDevice,
) -> None:
    rec = Recorder(device_name=HARDWARE)
    _dictate(rec)
    _dictate(rec)

    assert _opened_indices(card) == [None, None], "the system default, twice"
    assert _installed(card).device is None
    assert rec.active_device is None


def test_a_pipewire_name_on_the_same_card_still_opens_as_chosen_with_no_card(
    card: FakeSoundDevice,
) -> None:
    shared = MicrophoneFallback()
    rec = Recorder(device_name=PIPEWIRE, fallback=shared)
    _dictate(rec)

    assert _opened_indices(card) == [5]
    assert rec.active_device == PIPEWIRE
    assert shared.missing is None


@pytest.mark.parametrize("name", ["default", "sysdefault", "pipewire"])
def test_the_pseudo_devices_are_unaffected(card: FakeSoundDevice, name: str) -> None:
    shared = MicrophoneFallback()
    rec = Recorder(device_name=name, fallback=shared)
    _dictate(rec)

    expected = {"default": 3, "sysdefault": 4, "pipewire": 2}[name]
    assert _opened_indices(card) == [expected]
    assert rec.active_device == name
    assert shared.missing is None


def test_only_a_name_that_ends_in_a_hardware_address_is_a_hardware_name(
    card: FakeSoundDevice,
) -> None:
    """``hw:`` in the middle of a name is not the ALSA address on its end."""
    odd = "Studio hw:2,0 mixer"
    card._devices = [*CARD, _entry(6, odd)]
    rec = Recorder(device_name=odd)
    _dictate(rec)
    assert _opened_indices(card) == [6]
    assert rec.active_device == odd


# ---------------------------------------------------------------------------
# The words, the card, the tray
# ---------------------------------------------------------------------------

def test_the_fallback_names_the_device_and_the_list_devices_advice(
    card: FakeSoundDevice,
) -> None:
    shared = MicrophoneFallback()
    _dictate(Recorder(device_name=HARDWARE, fallback=shared))

    assert shared.missing == HARDWARE
    assert "hardware" in shared.reason
    assert "is not there" not in shared.reason, "a distinct reason from an absent one"


def test_one_staying_card_and_not_a_second_for_the_next_dictation(
    card: FakeSoundDevice,
) -> None:
    class Notifier:
        def __init__(self) -> None:
            self.stayed: list[str] = []

        async def stay(self, message: str) -> None:
            self.stayed.append(message)

    async def scenario() -> list[str]:
        shared = MicrophoneFallback()
        notifier = Notifier()
        daemon.announce_microphone_fallback(shared, notifier, asyncio.get_running_loop())
        rec = Recorder(device_name=HARDWARE, fallback=shared)
        await asyncio.to_thread(_dictate, rec)
        await asyncio.to_thread(_dictate, rec)
        await asyncio.sleep(0.05)
        return notifier.stayed

    cards = asyncio.run(scenario())
    assert len(cards) == 1
    assert HARDWARE in cards[0]
    assert "--list-devices" in cards[0]
    assert "Pick a name without (hw:" in cards[0], "the advice sentence is missing"


def test_the_tray_shows_a_greyed_line_and_the_warning_picture(
    card: FakeSoundDevice,
) -> None:
    shared = MicrophoneFallback()
    tray = Tray(pause=Pause(), stop=lambda: None, microphone=shared)
    tray.attach(FakeIcon())
    assert tray.icon_name == RUNNING_ICON

    _dictate(Recorder(device_name=HARDWARE, fallback=shared))
    _dictate(Recorder(device_name=HARDWARE, fallback=shared))

    assert tray.needs_attention
    assert tray.icon_name != RUNNING_ICON
    lines = [entry for entry in tray.menu() if entry.id == MICROPHONE_ITEM]
    assert len(lines) == 1 and not lines[0].enabled
    assert HARDWARE in lines[0].label and "--list-devices" in lines[0].label
    assert HARDWARE in tray.tooltip and "--list-devices" in tray.tooltip
