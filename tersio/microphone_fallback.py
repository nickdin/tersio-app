"""Whether Tersio is recording from a microphone the user did not choose.  One home.

GitHub issue #57.  When ``input_device_name`` names a microphone that is not
there, :class:`tersio.audio.Recorder` records from the system default instead
and never stops a dictation over it.  That fallback is right, but it used to be
said only in the log, which nobody reads once Tersio starts at login.  This
object is the shared fact: the recorder writes it, the tray reads it and paints
it (the tooltip and a greyed menu line), and the daemon raises one card that
stays for each new problem.

Passed to both sides rather than copied into either, the way
:class:`tersio.tray.Pause` and :class:`tersio.tray.CleanupState` are
(``CLAUDE.md`` § Traps): two copies would drift into a tray saying all is well
beside a recorder listening to the wrong room.

**Written from a worker thread.**  The recorder opens its stream inside
``asyncio.to_thread``, so :meth:`report` and :meth:`clear` run there and call
their listeners there.  A listener must do no more than hand the news to the
event loop; :func:`tersio.microphone_fallback_card.announce_microphone_fallback`
and the tray both cross with ``call_soon_threadsafe``.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Callable

from tersio import road

logger = logging.getLogger(__name__)

#: Told on every change.  ``True`` when a *new* problem began (the card's
#: moment), ``False`` when the problem cleared.
Listener = Callable[[bool], object]


#: The ALSA address PortAudio puts at the end of a direct hardware device's
#: name, such as ``Arctis Nova Pro Wireless: USB Audio (hw:2,0)``.
_HARDWARE_ADDRESS = re.compile(r"\(hw:\d+,\d+\)$")

#: Why a hardware name is not opened; the recorder's reason, shown in the log.
HARDWARE_REASON = "is a direct hardware device, which Tersio never opens"


def is_hardware_name(name: str) -> bool:
    """Whether *name* is a direct ALSA hardware device: it ends in ``(hw:<card>,<device>)``.

    GitHub issue #276.  PortAudio's ALSA host API aborts the whole process when
    such a device is unplugged mid-recording, so Tersio never opens one.  The
    pseudo-devices ``default``, ``sysdefault`` and ``pipewire`` and the PipeWire
    sources carry no such address and are not hardware names.
    """
    return _HARDWARE_ADDRESS.search(name) is not None


def fallback_words(name: str) -> str:
    """The words every surface says: what is missing, what is in use.

    An ordinary missing name gets one sentence.  A hardware name is not missing,
    it is refused (issue #276), so it gets three: that Tersio never opens it,
    that the system default is recording instead, and the advice to pick a name
    without ``(hw:…)``.  The reason is read off the name itself, which keeps the
    card, the tooltip and the menu line saying the same thing without a second
    field to carry.
    """
    if is_hardware_name(name):
        return (
            f"Tersio never opens the hardware microphone {name!r}: unplugging it "
            f"while recording would crash Tersio. It is recording from the system "
            f"default microphone instead. Pick a name without (hw:…) from "
            f"{road.module_command('tersio.dictate_cli')} --list-devices."
        )
    return (
        f"The microphone {name!r} is not available — Tersio is recording from "
        f"the system default microphone instead."
    )


class MicrophoneFallback:
    """The chosen microphone that is missing right now, or nothing."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._missing: str | None = None
        self._reason = ""
        self._listeners: list[Listener] = []

    @property
    def missing(self) -> str | None:
        """The name of the chosen microphone that could not be used, or ``None``."""
        return self._missing

    @property
    def reason(self) -> str:
        """Why it could not be used, in the recorder's words; empty when none."""
        return self._reason

    def listen(self, listener: Listener) -> None:
        """Have *listener* told every time the state changes."""
        self._listeners.append(listener)

    def unlisten(self, listener: Listener) -> None:
        """Stop telling *listener*.  Harmless when it was never added (issue #261)."""
        try:
            self._listeners.remove(listener)
        except ValueError:
            pass

    def report(self, name: str, reason: str) -> bool:
        """Say that *name* could not be used.  True when this began a new problem.

        The same name reported again while it holds is not new: that is the
        once-per-problem rule, kept here as well as in the recorder.
        """
        with self._lock:
            is_new = self._missing != name
            self._missing = name
            self._reason = reason
        if is_new:
            self._tell(True)
        return is_new

    def clear(self) -> bool:
        """Say that the chosen microphone opened.  True when something was showing."""
        with self._lock:
            was_showing = self._missing is not None
            self._missing = None
            self._reason = ""
        if was_showing:
            self._tell(False)
        return was_showing

    def _tell(self, is_new: bool) -> None:
        for listener in list(self._listeners):
            try:
                listener(is_new)
            except Exception:  # noqa: BLE001 — a listener never stops a dictation
                logger.exception("a microphone-fallback listener failed")
