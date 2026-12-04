"""A card that could not be shown leaves a line in the tray (GitHub issue #246).

The notifier used to log that a card "never reached the screen" and nothing
else, so a refused start-up card or a lost repair message left Tersio looking
fine.  The fact now lives in one shared object,
:class:`tersio.card_failure.CardFailure`, written by the notifier and read by
the tray, which is the one surface that does not depend on the notification
service.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from dbus_fast import MessageType

from test_notify import FakeBus, FakeReply
from tersio import tray
from tersio.busname import NO_OWNER_ERRORS
from tersio.card_failure import CardFailure
from tersio.notify import Notifier
from tersio.tray import CARD_FAILURE_ITEM, Pause, Tray

LONG = "The microphone Desk microphone would not open so Tersio is using another one"


def _refused() -> FakeReply:
    return FakeReply([], MessageType.ERROR)


def _nobody_home() -> FakeReply:
    reply = FakeReply([], MessageType.ERROR)
    reply.error_name = sorted(NO_OWNER_ERRORS)[0]
    return reply


def _tray(shared: CardFailure) -> Tray:
    return Tray(pause=Pause(), stop=lambda: None, card_failure=shared)


def test_a_refused_card_gives_the_tray_a_line_with_the_first_words() -> None:
    shared = CardFailure()
    asyncio.run(Notifier(FakeBus(replies=[_refused()]), card_failure=shared).stay(LONG))

    line = "Tersio could not show a message: The microphone Desk microphone would not open so Tersio is…"
    assert line in _tray(shared).tooltip
    entry = next(i for i in _tray(shared).menu() if i.id == CARD_FAILURE_ITEM)
    assert entry.label == line
    assert entry.enabled is False


def test_a_card_that_could_not_be_asked_for_also_gives_the_line() -> None:
    shared = CardFailure()
    asyncio.run(
        Notifier(FakeBus(error=OSError("gone")), card_failure=shared).say("Short news")
    )
    assert "Tersio could not show a message: Short news" in _tray(shared).tooltip


def test_a_later_card_that_is_shown_clears_the_line() -> None:
    shared = CardFailure()
    notifier = Notifier(FakeBus(replies=[_refused(), FakeReply([9])]), card_failure=shared)
    asyncio.run(notifier.say("first"))
    assert shared.message is not None
    asyncio.run(notifier.say("second"))
    assert shared.message is None
    assert "could not show" not in _tray(shared).tooltip
    assert all(i.id != CARD_FAILURE_ITEM for i in _tray(shared).menu())


def test_a_card_that_waited_and_then_succeeded_raises_no_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def owner_arrives(*_a, **_k) -> bool:  # noqa: ANN002, ANN003
        return True

    monkeypatch.setattr("tersio.notify.wait_for_owner", owner_arrives)
    shared = CardFailure()
    told: list[bool] = []
    shared.listen(told.append)
    bus = FakeBus(replies=[_nobody_home(), FakeReply([4])])
    assert asyncio.run(Notifier(bus, card_failure=shared).stay("start-up news")) == 4
    assert shared.message is None
    assert told == []


def test_a_card_that_waited_and_then_gave_up_raises_the_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def nobody_comes(*_a, **_k) -> bool:  # noqa: ANN002, ANN003
        return False

    monkeypatch.setattr("tersio.notify.wait_for_owner", nobody_comes)
    shared = CardFailure()
    asyncio.run(Notifier(FakeBus(replies=[_nobody_home()]), card_failure=shared).stay("news"))
    assert shared.message == "news"


def test_the_tray_repaints_when_the_line_appears_and_goes() -> None:
    from test_tray import FakeIcon

    async def scenario() -> int:
        shared = CardFailure()
        t = _tray(shared)
        icon = FakeIcon()
        t.attach(icon)  # type: ignore[arg-type]
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, shared.report, "news")
        await asyncio.sleep(0.05)
        await loop.run_in_executor(None, shared.clear)
        await asyncio.sleep(0.05)
        return icon.refreshes

    assert asyncio.run(scenario()) == 2


def test_no_decorated_bus_method_decides_anything_about_a_card() -> None:
    source = Path(tray.__file__).with_name("tray_sni.py").read_text()
    assert "card_failure" not in source.lower()
