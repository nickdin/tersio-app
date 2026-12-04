"""The focus guard's decisions, with KWin faked.

The route itself — loading a script into KWin and having it call back — was
measured by hand on this machine (the plan's Phase 5 Build notes) and cannot be
tested without a compositor.  What is tested here is everything around it, and
in particular the one rule that decides whether the guard is safe: **an unknown
window is never treated as a different window.**  A guard that got that
backwards would refuse to paste into the very window the user dictated into.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from dbus_fast import MessageType, RequestNameReply

from tersio.desktop.kde import focus
from tersio.desktop.kde.focus import FocusGuard
from tersio.desktop import Window


class FakeReply:
    def __init__(self, body=None, message_type=MessageType.METHOD_RETURN) -> None:  # noqa: ANN001
        self.body = body if body is not None else [0]
        self.message_type = message_type
        self.error_name = "org.kde.KWin.Error"


class FakeBus:
    """A KWin that runs the script by reporting whatever the test says.

    *report* is the ``(uuid, class, caption)`` the script would call back with,
    or ``None`` for a KWin that loads the script and never answers.
    """

    def __init__(self, guard_holder: dict, report=("uuid-a", "kate", "Kate"),  # noqa: ANN001
                 refuse: set[str] | None = None, name_error: Exception | None = None,
                 name_reply: RequestNameReply = RequestNameReply.PRIMARY_OWNER) -> None:
        self._holder = guard_holder
        self._report = report
        self._refuse = refuse or set()
        self._name_error = name_error
        self._name_reply = name_reply
        self.exported: list[str] = []
        self.members: list[str] = []
        self.name_flags = None

    def export(self, path: str, _interface) -> None:  # noqa: ANN001
        self.exported.append(path)

    async def request_name(self, name: str, flags=None) -> RequestNameReply:  # noqa: ANN001, ARG002
        # The signature matters: `request_name` answers with an enum and does
        # not raise when the name is taken, which is the whole of finding 3.
        self.name_flags = flags
        if self._name_error is not None:
            raise self._name_error
        return self._name_reply

    async def call(self, message):  # noqa: ANN001, ANN201
        self.members.append(message.member)
        if message.member in self._refuse:
            return FakeReply(message_type=MessageType.ERROR)
        if message.member == "start" and self._report is not None:
            # KWin runs the script, which calls straight back into us.
            self._holder["guard"]._callback.Report(*self._report)  # noqa: SLF001
        return FakeReply()


def _guard(**kwargs) -> tuple[FocusGuard, FakeBus]:  # noqa: ANN003
    holder: dict = {}
    bus = FakeBus(holder, **kwargs)
    guard = FocusGuard(bus)
    holder["guard"] = guard
    return guard, bus


# ---------------------------------------------------------------------------
# Window, which is what everything downstream compares
# ---------------------------------------------------------------------------

def test_two_readings_of_the_same_window_are_equal_whatever_the_title_says() -> None:
    """Typing in a window changes its caption.  The guard must not fire on that."""
    assert Window("uuid-a", "kate", "notes.md — Kate") == Window(
        "uuid-a", "kate", "notes.md [modified] — Kate"
    )


def test_two_different_windows_are_not_equal() -> None:
    assert Window("uuid-a", "kate", "Kate") != Window("uuid-b", "kate", "Kate")


def test_a_window_describes_itself_by_something_a_person_can_read() -> None:
    assert Window("uuid-a", "org.kde.kate", "notes.md — Kate").describe() == "notes.md — Kate"
    assert Window("uuid-a", "org.kde.kate", "").describe() == "org.kde.kate"
    assert Window("uuid-a", "", "").describe() == "uuid-a"


# ---------------------------------------------------------------------------
# Starting up
# ---------------------------------------------------------------------------

def test_the_guard_turns_on_when_kwin_answers() -> None:
    guard, bus = _guard()
    assert asyncio.run(guard.start()) is True
    assert guard.enabled
    assert focus.SERVICE_PATH in bus.exported


def test_a_bus_name_that_cannot_be_claimed_leaves_the_guard_off(
    caplog: pytest.LogCaptureFixture,
) -> None:
    guard, _ = _guard(name_error=RuntimeError("name taken"))
    with caplog.at_level("WARNING"):
        assert asyncio.run(guard.start()) is False
    assert not guard.enabled
    assert "focus guard is OFF" in caplog.text


def test_a_name_already_owned_is_detected_from_the_reply_not_from_an_exception(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """``request_name`` does not raise when the name is taken — it answers.

    With the reply discarded, a second Tersio believed it owned the name and
    turned its guard on. Its first act as a "working" guard is
    ``unloadScript(PLUGIN_NAME)`` — the same plugin name the FIRST Tersio uses
    — so it would pull the script out from under a reading in flight there.
    Its own reading then goes to the other process and never comes back, and it
    reports that KWin did not answer, blaming the compositor for a collision it
    caused. Found by the Phase 5 review.
    """
    # EXISTS is what the real bus answered when this was driven with two
    # Tersios running (measured 2026-08-20) — DO_NOT_QUEUE turns what would
    # have been IN_QUEUE into a flat refusal.  Both are checked, because the
    # flag and the reply have to stay consistent with each other.
    guard, bus = _guard(name_reply=RequestNameReply.EXISTS)
    with caplog.at_level("WARNING"):
        assert asyncio.run(guard.start()) is False
    assert not guard.enabled
    assert "another Tersio is running" in caplog.text
    assert bus.members == [], "it asked KWin for a reading it had no right to take"

    guard, bus = _guard(name_reply=RequestNameReply.IN_QUEUE)
    assert asyncio.run(guard.start()) is False


def test_the_name_is_requested_without_queueing_behind_the_other_tersio() -> None:
    """Queued, this process could silently inherit the name later — while its
    own guard is off and nothing would ever turn it back on."""
    from dbus_fast import NameFlag

    _, bus = _guard()
    asyncio.run(_guard()[0].start())
    guard, bus = _guard()
    asyncio.run(guard.start())
    assert bus.name_flags == NameFlag.DO_NOT_QUEUE


def test_a_kwin_that_will_not_load_the_script_leaves_the_guard_off(
    caplog: pytest.LogCaptureFixture,
) -> None:
    guard, _ = _guard(refuse={"loadScript"})
    with caplog.at_level("WARNING"):
        assert asyncio.run(guard.start()) is False
    assert not guard.enabled


def test_a_missing_script_file_leaves_the_guard_off(caplog: pytest.LogCaptureFixture) -> None:
    holder: dict = {}
    bus = FakeBus(holder)
    guard = FocusGuard(bus, script_path=Path("/nonexistent/kwin_focus.js"))
    holder["guard"] = guard
    with caplog.at_level("WARNING"):
        assert asyncio.run(guard.start()) is False


def test_the_script_ships_beside_the_module() -> None:
    """It is loaded by absolute path, so it has to actually be there."""
    assert focus.SCRIPT_PATH.is_file()
    assert focus.SERVICE_NAME in focus.SCRIPT_PATH.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Taking a reading
# ---------------------------------------------------------------------------

def test_a_reading_returns_the_window_kwin_reported() -> None:
    guard, _ = _guard(report=("uuid-x", "org.kde.konsole", "Tersio — Konsole"))
    asyncio.run(guard.start())
    window = asyncio.run(guard.current())
    assert window == "uuid-x"
    assert window.describe() == "Tersio — Konsole"


def test_a_disabled_guard_reads_nothing_and_asks_kwin_nothing() -> None:
    guard, bus = _guard(name_error=RuntimeError("taken"))
    asyncio.run(guard.start())
    before = len(bus.members)
    assert asyncio.run(guard.current()) is None
    assert len(bus.members) == before


def test_no_window_focused_at_all_reads_as_unknown_not_as_different() -> None:
    """A real state, and a brief one during any window switch."""
    guard, _ = _guard(report=("", "", ""))
    guard._enabled = True  # noqa: SLF001 — the reading is what is under test
    assert asyncio.run(guard.current()) is None


def test_starting_while_nothing_has_focus_still_turns_the_guard_on() -> None:
    """The trial reading asks whether KWin answers, not what it answered.

    An answer naming no window means nothing had focus at that instant.  Reading
    it as a broken route would leave a Tersio started at exactly the wrong
    moment unguarded for the rest of the day — which this test exists because
    the first version of ``start()`` did.
    """
    guard, _ = _guard(report=("", "", ""))
    assert asyncio.run(guard.start()) is True
    assert guard.enabled


def test_a_kwin_that_never_calls_back_gives_up_rather_than_waiting(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(focus, "_READING_TIMEOUT_S", 0.01)
    guard, _ = _guard(report=None)
    guard._enabled = True  # noqa: SLF001 — skip start(), which this would fail
    with caplog.at_level("WARNING"):
        assert asyncio.run(guard.current()) is None
    assert "without the focus guard" in caplog.text


def test_every_reading_unloads_the_script_afterwards() -> None:
    """A script left in KWin outlives the Tersio that loaded it."""
    guard, bus = _guard()
    asyncio.run(guard.start())
    bus.members.clear()
    asyncio.run(guard.current())
    assert bus.members == ["unloadScript", "loadScript", "start", "unloadScript"]


def test_closing_unloads_the_script_and_turns_the_guard_off() -> None:
    guard, bus = _guard()
    asyncio.run(guard.start())
    bus.members.clear()
    asyncio.run(guard.close())
    assert bus.members == ["unloadScript"]
    assert not guard.enabled


def test_closing_a_guard_that_never_started_does_nothing() -> None:
    guard, bus = _guard(name_error=RuntimeError("taken"))
    asyncio.run(guard.start())
    bus.members.clear()
    asyncio.run(guard.close())
    assert bus.members == []


def test_a_report_with_nobody_waiting_is_dropped_rather_than_kept() -> None:
    """Otherwise the next reading would be served the last one's window."""
    guard, _ = _guard()
    guard._callback.Report("uuid-stale", "kate", "Kate")  # noqa: SLF001
    assert guard._callback.pending is None  # noqa: SLF001
