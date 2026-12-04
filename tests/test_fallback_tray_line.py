"""The tray's fallback line follows a real recorder through a refusing default.

GitHub issue #269, against #256 and #260.  #260's criterion is "the tray has no
fallback line" once the system default also refuses.  The recorder's own tests
assert the shared state only; this one builds the real tray beside the real
recorder and reads what the tray would show: its tooltip and its menu.
"""

from __future__ import annotations

import pytest

from test_fallback_only_while_recording import (
    ABSENT,
    _recorder,
    _SwitchableSoundDevice,
    card_sd,  # noqa: F401 — a fixture, used by name below
)
from test_tray import FakeIcon
from tersio.audio import RecorderError
from tersio.microphone_fallback import MicrophoneFallback
from tersio.tray import MICROPHONE_ITEM, Pause, Tray


def _has_fallback_line(tray: Tray) -> bool:
    return any(entry.id == MICROPHONE_ITEM for entry in tray.menu())


def test_the_tray_drops_its_fallback_line_when_the_default_refuses_later(
    card_sd: _SwitchableSoundDevice,  # noqa: F811
) -> None:
    shared = MicrophoneFallback()
    tray = Tray(pause=Pause(), stop=lambda: None, microphone=shared)
    tray.attach(FakeIcon())
    rec = _recorder(shared)

    rec.start()
    rec.stop()
    assert ABSENT in tray.tooltip and "system default" in tray.tooltip
    assert _has_fallback_line(tray)

    card_sd.refuse_default = True
    with pytest.raises(RecorderError):
        rec.start()

    assert ABSENT not in tray.tooltip
    assert "system default" not in tray.tooltip
    assert not _has_fallback_line(tray)
