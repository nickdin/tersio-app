"""A fallback to the wrong microphone is shown without a terminal (GitHub issue #57).

``Recorder._warn_missing`` used to say "the microphone is not there — recording
from the system default instead" in the log and nowhere else, which a Tersio
started at login never shows anybody.  The fact now lives in one shared object,
:class:`tersio.microphone_fallback.MicrophoneFallback`, handed to the recorder
(which writes it) and to the tray (which reads it), and the daemon puts one
card that stays on screen for each new problem.

Driven here: the recorder against the fake sound card ``tests/test_audio.py``
already uses; the tray against its fake icon; the card through the daemon's own
announcing function, called from a thread of its own the way a worker thread
calls it.  That the daemon hands the recorder and the tray the one object is proved
by a whole start-up run in ``tests/test_card_failure_fixes.py`` (#518).
"""

from __future__ import annotations

import asyncio
import threading

from test_audio import DEVICES, FakeSoundDevice, _installed, fake_sd  # noqa: F401
from test_tray import FakeIcon
from tersio import daemon
from tersio.audio import Recorder
from tersio.microphone_fallback import MicrophoneFallback
from tersio.tray import MICROPHONE_ITEM, Pause, Tray

ABSENT = "Desk microphone"
PLUGGED_IN = [
    *DEVICES,
    {"index": 4, "name": ABSENT, "max_input_channels": 1, "default_samplerate": 48_000.0},
]


def _dictate(rec: Recorder) -> None:
    rec.start()
    rec.stop()


# ---------------------------------------------------------------------------
# The recorder writes the shared state
# ---------------------------------------------------------------------------

def test_a_fallback_is_recorded_once_per_problem_and_never_stops_a_dictation(
    fake_sd: FakeSoundDevice,
) -> None:
    told: list[bool] = []
    shared = MicrophoneFallback()
    shared.listen(told.append)
    rec = Recorder(device_name=ABSENT, fallback=shared)

    rec.start()
    assert _installed(fake_sd).device is None, "the dictation went on, on the default"
    # Some sound: a recording of nothing but the priming zero is the all-zeros
    # case and hands back nothing (GitHub issue #437).
    _installed(fake_sd).deliver([0.1, -0.1])
    assert rec.stop() is not None
    _dictate(rec)
    _dictate(rec)

    assert shared.missing == ABSENT
    assert told == [True], "told once for the problem, not once per dictation"


def test_the_state_goes_when_the_chosen_microphone_opens_and_a_later_fallback_is_new(
    fake_sd: FakeSoundDevice,
) -> None:
    told: list[bool] = []
    shared = MicrophoneFallback()
    shared.listen(told.append)
    rec = Recorder(device_name=ABSENT, fallback=shared)
    _dictate(rec)

    fake_sd._devices = PLUGGED_IN
    _dictate(rec)
    assert shared.missing is None
    assert rec.active_device == ABSENT

    fake_sd._devices = list(DEVICES)
    _dictate(rec)
    assert shared.missing == ABSENT
    assert told == [True, False, True], "new problem, cleared, new problem again"


def test_a_recorder_with_no_name_chosen_reports_nothing(fake_sd: FakeSoundDevice) -> None:
    shared = MicrophoneFallback()
    _dictate(Recorder(fallback=shared))
    assert shared.missing is None


# ---------------------------------------------------------------------------
# The tray reads it
# ---------------------------------------------------------------------------

def _tray_with(shared: MicrophoneFallback) -> tuple[Tray, FakeIcon]:
    icon = FakeIcon()
    obj = Tray(pause=Pause(), stop=lambda: None, microphone=shared)
    obj.attach(icon)
    return obj, icon


def test_the_tooltip_and_a_greyed_menu_line_name_the_microphone_while_it_holds() -> None:
    shared = MicrophoneFallback()
    obj, _ = _tray_with(shared)
    assert ABSENT not in obj.tooltip
    assert all(entry.id != MICROPHONE_ITEM for entry in obj.menu())

    shared.report(ABSENT, "is not there")
    assert ABSENT in obj.tooltip and "system default" in obj.tooltip
    line = [entry for entry in obj.menu() if entry.id == MICROPHONE_ITEM]
    assert len(line) == 1 and not line[0].enabled
    assert ABSENT in line[0].label and "system default" in line[0].label

    shared.clear()
    assert ABSENT not in obj.tooltip
    assert all(entry.id != MICROPHONE_ITEM for entry in obj.menu())


def test_a_change_repaints_the_icon_from_any_thread() -> None:
    async def scenario() -> int:
        shared = MicrophoneFallback()
        _, icon = _tray_with(shared)
        worker = threading.Thread(target=shared.report, args=(ABSENT, "is not there"))
        worker.start()
        worker.join()
        await asyncio.sleep(0.05)
        return icon.refreshes

    assert asyncio.run(scenario()) >= 1


# ---------------------------------------------------------------------------
# The card
# ---------------------------------------------------------------------------

class _Notifier:
    def __init__(self) -> None:
        self.stayed: list[str] = []

    async def stay(self, message: str) -> None:
        self.stayed.append(message)


def test_a_new_problem_raises_one_staying_card_naming_the_microphone() -> None:
    async def scenario() -> list[str]:
        shared = MicrophoneFallback()
        notifier = _Notifier()
        daemon.announce_microphone_fallback(shared, notifier, asyncio.get_running_loop())
        for _ in range(2):  # the second report of the same problem raises none
            worker = threading.Thread(target=shared.report, args=(ABSENT, "is not there"))
            worker.start()
            worker.join()
        await asyncio.sleep(0.05)
        shared.clear()
        shared.report(ABSENT, "is not there")
        await asyncio.sleep(0.05)
        return notifier.stayed

    cards = asyncio.run(scenario())
    assert len(cards) == 2, "one for the first problem, one for the later one"
    assert ABSENT in cards[0] and "system default" in cards[0]
