"""What Tersio says to the desktop, and what it does when the desktop is deaf.

The notification service is faked at the bus, so nothing here puts a card on
anyone's screen.  The two things worth pinning are the ones that would only
show up on a bad day: a notification that replaces the last one rather than
stacking, and a notification service whose failure costs nothing.

This file also owns :class:`~tersio.notify.Notifier`'s **surface** — what a
notifier is, and what anything wrapping one has to answer.  A wrapper missing a
method is the same silent failure a notification service that has died is,
which is why the guard for it lives beside these.
"""

from __future__ import annotations

import asyncio
import inspect
from pathlib import Path

import pytest
import surfaces
from dbus_fast import MessageType

from tersio.daemon import RESCUED_PREFIX, _PrefixedNotifier
from tersio.notify import CRITICAL_URGENCY, NEVER_EXPIRES_MS, Notifier


class FakeReply:
    def __init__(self, body: list, message_type=MessageType.METHOD_RETURN) -> None:  # noqa: ANN001
        self.body = body
        self.message_type = message_type
        self.error_name = "org.example.Nope"


class FakeBus:
    """Answers ``Notify`` with an id, and remembers every call."""

    def __init__(self, replies=None, error: Exception | None = None) -> None:  # noqa: ANN001
        self.calls: list = []
        self.handlers: list = []
        self._replies = list(replies) if replies is not None else None
        self._error = error

    def add_message_handler(self, handler) -> None:  # noqa: ANN001
        self.handlers.append(handler)

    async def call(self, message):  # noqa: ANN001, ANN201
        self.calls.append(message)
        if self._error is not None:
            raise self._error
        if self._replies:
            return self._replies.pop(0)
        return FakeReply([1])


def _body(bus: FakeBus, index: int = 0) -> list:
    return bus.calls[index].body


def test_a_message_reaches_the_notification_service() -> None:
    bus = FakeBus()
    asyncio.run(Notifier(bus).say("Cleanup was skipped"))
    assert len(bus.calls) == 1
    assert bus.calls[0].member == "Notify"
    assert _body(bus)[4] == "Cleanup was skipped"


def test_a_card_still_on_screen_is_replaced_rather_than_stacked_on() -> None:
    """One dictation, one card — never a column the user has to dismiss."""
    bus = FakeBus(replies=[FakeReply([7]), FakeReply([7])])
    notifier = Notifier(bus)
    asyncio.run(notifier.say("first"))
    asyncio.run(notifier.say("second"))
    assert _body(bus, 0)[1] == 0   # nothing to replace yet
    assert _body(bus, 1)[1] == 7   # replaces the card the service just made


# ---------------------------------------------------------------------------
# The defect that made Tersio silent after its first message
# ---------------------------------------------------------------------------
# Found by Nicklas on 2026-08-20, dictating with the network off. KDE keeps a
# notification's id alive after the card has gone, so `replaces_id` pointed at
# it forever and every later message updated a record nobody could see. Six
# dictations in, he was dictating "so the question is whether the notice only
# comes once" into the tool that had stopped speaking to him.


def _closed_signal(notification_id: int) -> object:
    """The signal the service sends when one of its cards goes away."""

    class Signal:
        message_type = MessageType.SIGNAL
        interface = "org.freedesktop.Notifications"
        member = "NotificationClosed"
        body = [notification_id, 1]

    return Signal()


def test_a_message_after_the_card_closed_makes_a_new_card() -> None:
    """The whole defect, in one assertion.

    Replacing a closed card raises nothing at all — measured against the real
    service: three `Notify` calls reusing id 28 showed one card, and only
    `replaces_id=0` produced a second.
    """
    bus = FakeBus(replies=[FakeReply([28]), FakeReply([29])])
    notifier = Notifier(bus)
    asyncio.run(notifier.say("Cleanup was skipped"))
    notifier._on_signal(_closed_signal(28))
    asyncio.run(notifier.say("Cleanup was skipped"))
    assert _body(bus, 1)[1] == 0, "it replaced a card that was no longer there"


def test_someone_else_s_notification_closing_is_ignored() -> None:
    """Otherwise any other program's card expiring would split ours in two."""
    bus = FakeBus(replies=[FakeReply([28]), FakeReply([28])])
    notifier = Notifier(bus)
    asyncio.run(notifier.say("first"))
    notifier._on_signal(_closed_signal(999))
    asyncio.run(notifier.say("second"))
    assert _body(bus, 1)[1] == 28


def test_a_card_long_past_its_expiry_is_not_replaced_even_with_no_signal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The backstop: a missed signal costs an extra card, never a lost message.

    That is the direction to be wrong in — the failure this replaces was a
    message the user never saw.
    """
    monkeypatch.setattr("tersio.notify._ASSUME_CLOSED_AFTER_S", 0.0)
    bus = FakeBus(replies=[FakeReply([28]), FakeReply([29])])
    notifier = Notifier(bus)
    asyncio.run(notifier.say("first"))
    asyncio.run(notifier.say("second"))
    assert _body(bus, 1)[1] == 0


def test_subscribing_asks_the_bus_for_the_closed_signal() -> None:
    bus = FakeBus()
    asyncio.run(Notifier(bus).start())
    rule = bus.calls[0].body[0]
    assert "org.freedesktop.Notifications" in rule
    assert "NotificationClosed" in rule


def test_a_bus_that_refuses_the_subscription_still_leaves_a_working_notifier(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Degraded to the clock backstop, and said out loud rather than silently."""
    bus = FakeBus(error=OSError("no"))
    notifier = Notifier(bus)
    with caplog.at_level("WARNING"):
        asyncio.run(notifier.start())
    assert "could not subscribe" in caplog.text


def test_a_notification_service_that_is_not_there_costs_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bus = FakeBus(error=OSError("no such service"))
    with caplog.at_level("WARNING"):
        asyncio.run(Notifier(bus).say("something"))
    assert "could not show" in caplog.text


def test_a_refused_notification_is_logged_and_not_remembered(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A refusal must not be stored as a card id to replace next time."""
    bus = FakeBus(replies=[FakeReply([], MessageType.ERROR), FakeReply([3])])
    notifier = Notifier(bus)
    with caplog.at_level("WARNING"):
        asyncio.run(notifier.say("first"))
    asyncio.run(notifier.say("second"))
    assert "refused" in caplog.text
    assert _body(bus, 1)[1] == 0


def test_a_slow_notification_service_is_given_up_on(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The user is mid-dictation; a slow card must not become a slow dictation."""

    class SlowBus:
        async def call(self, message):  # noqa: ANN001, ANN201, ARG002
            await asyncio.sleep(3600)

    monkeypatch.setattr("tersio.notify._CALL_TIMEOUT_S", 0.01)
    with caplog.at_level("WARNING"):
        asyncio.run(Notifier(SlowBus()).say("something"))
    assert "could not show" in caplog.text


# ---------------------------------------------------------------------------
# A card for news that outlives the dictation
# ---------------------------------------------------------------------------
# Added 2026-08-24 for GitHub issue #59. Tersio started without a cleanup key is
# a condition that lasts the whole run, and a six-second card cannot carry it:
# the news outlives the card by hours. Until the tray icon of issue #43 exists,
# a card raised with no expiry is the only route it has to the screen.


def test_a_card_raised_to_stay_never_expires() -> None:
    bus = FakeBus()
    asyncio.run(Notifier(bus).stay("Cleaned dictation is off"))
    assert _body(bus)[4] == "Cleaned dictation is off"
    assert _body(bus)[7] == NEVER_EXPIRES_MS


def test_a_card_raised_to_stay_is_raised_at_critical_urgency() -> None:
    """A server that clamps expiry keeps only a Critical card (GitHub issue #100).

    Omarchy's own notification server floors an ``expire_timeout`` of 0 to
    eight seconds for Low and Normal cards and never expires a Critical one
    (``shell/plugins/notifications/Service.qml``, ``durationFor``).  So *never
    expires* alone is a card that vanishes there, and the urgency is what makes
    it stay.
    """
    bus = FakeBus()
    asyncio.run(Notifier(bus).stay("Cleaned dictation is off"))
    urgency = _body(bus)[6]["urgency"]
    assert urgency.signature == "y"
    assert urgency.value == CRITICAL_URGENCY == 2


def test_a_dictation_card_is_not_raised_at_critical_urgency() -> None:
    """Critical is for news that outlives the run, never for one dictation's.

    A Critical card never expires on a server that honours urgency, so a
    dictation notice raised that way would pile up on screen one per sentence.
    """
    bus = FakeBus()
    asyncio.run(Notifier(bus).say("Nothing was heard"))
    assert "urgency" not in _body(bus)[6]


def test_nothing_but_the_notifier_raises_a_card() -> None:
    """Any card meant to last goes through :meth:`Notifier.stay`, or it vanishes.

    A second road to the notification service would be a second place to
    forget the urgency, and on a server that clamps expiry the card it raised
    would be gone in eight seconds with nothing said.  This reads ``tersio/`` as
    text and names every module other than ``tersio/notify.py`` that speaks to
    the service itself.
    """
    package = Path(__file__).resolve().parents[1] / "tersio"
    speaking = sorted(
        str(path.relative_to(package.parent))
        for path in package.rglob("*.py")
        if path.name != "notify.py" or path.parent != package
        if "org.freedesktop.Notifications" in path.read_text(encoding="utf-8")
    )
    assert speaking == [], (
        "these modules raise notification cards themselves rather than through "
        "tersio.notify.Notifier, so a card they mean to keep up can be clamped "
        f"away by the server: {speaking}"
    )


def test_a_card_raised_to_stay_replaces_nothing() -> None:
    """Replacing a dictation's card with this one would erase news it carried."""
    bus = FakeBus(replies=[FakeReply([7]), FakeReply([9])])
    notifier = Notifier(bus)
    asyncio.run(notifier.say("the text is on the clipboard"))
    asyncio.run(notifier.stay("Cleaned dictation is off"))
    assert _body(bus, 1)[1] == 0


def test_a_dictation_card_never_replaces_the_one_raised_to_stay() -> None:
    """The failure this prevents is the message vanishing with nothing in its place.

    :meth:`Notifier.say` replaces whatever card it raised last, which is right
    for one dictation's news and wrong for the run's. So the standing card's id
    is never remembered, and the next dictation makes a card of its own.
    """
    bus = FakeBus(replies=[FakeReply([11]), FakeReply([12])])
    notifier = Notifier(bus)
    asyncio.run(notifier.stay("Cleaned dictation is off"))
    asyncio.run(notifier.say("Nothing was heard"))
    assert _body(bus, 1)[1] == 0, "the standing card was replaced and is gone"


def test_a_notification_service_that_is_deaf_costs_a_standing_card_and_no_more(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Same rule as every other card: it is logged, and nothing raises."""
    bus = FakeBus(error=RuntimeError("no service here"))
    with caplog.at_level("WARNING"):
        asyncio.run(Notifier(bus).stay("Cleaned dictation is off"))
    assert "could not show" in caplog.text


# ---------------------------------------------------------------------------
# A card raised before the notification service is there
# ---------------------------------------------------------------------------
# GitHub issue #212.  At an Omarchy login Tersio starts before the shell has
# claimed org.freedesktop.Notifications, and a card raised during start-up —
# #108's refusal card was the one measured — was answered ServiceUnknown and
# lost.  Such a card now waits for the service, within one bounded window.

NO_OWNER = "org.freedesktop.DBus.Error.ServiceUnknown"


class NoServiceYetBus:
    """No notification service until :meth:`appear`, which announces it."""

    def __init__(self, *, owned_when_asked: bool = False) -> None:
        self.calls: list = []
        self.handlers: list = []
        self.present = False
        self._owned_when_asked = owned_when_asked

    def add_message_handler(self, handler) -> None:  # noqa: ANN001
        self.handlers.append(handler)

    def remove_message_handler(self, handler) -> None:  # noqa: ANN001
        self.handlers.remove(handler)

    async def call(self, message):  # noqa: ANN001, ANN201
        self.calls.append(message)
        if message.member == "Notify":
            if self.present:
                return FakeReply([7])
            reply = FakeReply([], MessageType.ERROR)
            reply.error_name = NO_OWNER
            return reply
        if message.member == "NameHasOwner":
            self.present = self.present or self._owned_when_asked
            return FakeReply([self.present])
        return FakeReply([])

    def appear(self) -> None:
        self.present = True

        class Signal:
            message_type = MessageType.SIGNAL
            sender = "org.freedesktop.DBus"
            interface = "org.freedesktop.DBus"
            member = "NameOwnerChanged"
            body = ["org.freedesktop.Notifications", "", ":1.77"]

        for handler in list(self.handlers):
            handler(Signal())

    def members(self) -> list[str]:
        return [m.member for m in self.calls]


def test_a_card_raised_before_the_service_is_there_is_shown_when_it_appears() -> None:
    """Criterion 3: the card reaches the screen once the service does."""
    bus = NoServiceYetBus()

    async def scenario() -> int | None:
        raising = asyncio.ensure_future(Notifier(bus).stay("Tersio did not start."))
        for _ in range(100):
            if "NameHasOwner" in bus.members():
                break
            await asyncio.sleep(0)
        await asyncio.sleep(0)
        bus.appear()
        return await raising

    assert asyncio.run(scenario()) == 7
    assert bus.members().count("Notify") == 2
    assert bus.calls[-1].body[4] == "Tersio did not start."


def test_a_service_that_appeared_before_the_question_is_used_at_once() -> None:
    bus = NoServiceYetBus(owned_when_asked=True)

    assert asyncio.run(Notifier(bus).stay("Tersio did not start.")) == 7


def test_a_card_whose_service_never_appears_is_logged_as_never_shown(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("tersio.notify.SERVICE_WAIT_S", 0.02)
    bus = NoServiceYetBus()

    with caplog.at_level("WARNING"):
        shown = asyncio.run(Notifier(bus).stay("Tersio did not start."))

    assert shown is None
    assert "never reached the screen" in caplog.text
    assert "Tersio did not start." in caplog.text
    assert bus.handlers == [], "the wait left its subscription behind"


def test_past_the_start_up_window_a_missing_service_is_not_waited_for(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A notifier long into its run does not hold a dictation up for a service
    that is gone; it says the card never arrived."""
    monkeypatch.setattr("tersio.notify.SERVICE_WAIT_S", 0.0)
    bus = NoServiceYetBus()

    with caplog.at_level("WARNING"):
        asyncio.run(Notifier(bus).say("Nothing was heard"))

    assert bus.members() == ["Notify"]
    assert "never reached the screen" in caplog.text


def test_a_dictation_card_never_waits_for_the_service(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """``say`` ends a dictation and is awaited before its log line is written;
    a wait there would hold the record of a dictation the user already has."""
    bus = NoServiceYetBus()

    with caplog.at_level("WARNING"):
        asyncio.run(Notifier(bus).say("Nothing was heard"))

    assert bus.members() == ["Notify"]
    assert "never reached the screen" in caplog.text


def test_a_card_that_fails_again_once_the_service_came_is_logged_as_never_shown(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bus = NoServiceYetBus(owned_when_asked=True)
    answer = bus.call

    async def call(message):  # noqa: ANN001, ANN202
        if message.member == "Notify" and bus.members().count("Notify") >= 1:
            bus.calls.append(message)
            return FakeReply([], MessageType.ERROR)
        return await answer(message)

    bus.call = call  # type: ignore[method-assign]

    with caplog.at_level("WARNING"):
        shown = asyncio.run(Notifier(bus).stay("Tersio did not start."))

    assert shown is None
    assert "never reached the screen" in caplog.text


def test_the_wait_keeps_to_the_window_even_when_the_bus_is_slow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Subscribing and asking count against the window too."""
    monkeypatch.setattr("tersio.notify.SERVICE_WAIT_S", 0.05)
    bus = NoServiceYetBus()
    answer = bus.call

    async def call(message):  # noqa: ANN001, ANN202
        if message.member == "AddMatch":
            await asyncio.sleep(1.5)
        return await answer(message)

    bus.call = call  # type: ignore[method-assign]

    async def timed() -> float:
        loop = asyncio.get_running_loop()
        began = loop.time()
        await Notifier(bus).stay("Tersio did not start.")
        return loop.time() - began

    assert asyncio.run(timed()) < 1.0


def test_one_window_covers_every_card_so_a_desktop_with_no_service_waits_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Start-up raises several cards in a row; each waiting the whole window
    would multiply what a desktop with no notification service costs."""
    monkeypatch.setattr("tersio.notify.SERVICE_WAIT_S", 0.02)
    bus = NoServiceYetBus()
    notifier = Notifier(bus)

    async def scenario() -> None:
        await notifier.stay("first")
        await notifier.stay("second")

    asyncio.run(scenario())

    assert bus.members().count("AddMatch") == 1


def test_a_refusal_from_a_service_that_is_there_is_never_waited_on() -> None:
    bus = FakeBus(replies=[FakeReply([], MessageType.ERROR)])

    asyncio.run(Notifier(bus).stay("Tersio did not start."))

    assert [m.member for m in bus.calls] == ["Notify"]


#: The notifier's surface, read off :class:`~tersio.notify.Notifier` rather
#: than typed out a second time.  A third method added there is covered by
#: the guard below the moment it exists, with nothing here to update.
NOTIFIER_SURFACE = {
    name
    for name in dir(Notifier)
    if not name.startswith("_") and inspect.isfunction(getattr(Notifier, name))
}


class RememberingNotifier:
    """A notifier that only writes down what it was asked to show."""

    def __init__(self) -> None:
        self.started = 0
        self.said: list[str] = []
        self.stayed: list[str] = []

    async def start(self) -> None:
        self.started += 1

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.stayed.append(message)


def test_the_notifier_surface_is_starting_saying_and_staying() -> None:
    """Named one by one, so removing one has to be a decision.

    Everything below asks :data:`NOTIFIER_SURFACE` what the names are; this is
    the one place that pins what they should be.
    """
    assert NOTIFIER_SURFACE == {"start", "say", "stay"}


def test_the_stranded_dictations_wrapper_labels_a_standing_card_too() -> None:
    """A card that never expires is exactly the one that must say whose it is.

    :meth:`~tersio.notify.Notifier.stay` is for news that outlives the
    dictation it belongs to, so it sits on screen while the user speaks the
    next one — the very confusion :data:`~tersio.daemon.RESCUED_PREFIX` exists
    to prevent.  Until GitHub issue #71 the wrapper had no ``stay`` at all, and
    both callers catch what a notifier throws, so such a card was swallowed
    whole rather than shown unlabelled.
    """
    inner = RememberingNotifier()
    notifier = _PrefixedNotifier(inner, RESCUED_PREFIX)

    asyncio.run(notifier.stay("Cleaned dictation is off"))

    assert inner.stayed == [f"{RESCUED_PREFIX}Cleaned dictation is off"]


def test_the_stranded_dictations_wrapper_invents_no_label_for_starting() -> None:
    """Starting carries no message, so there is nothing to put a prefix on.

    The wrapper answers :meth:`~tersio.notify.Notifier.start` because it
    answers the whole surface, and answering it means handing it to the
    notifier underneath unchanged.
    """
    inner = RememberingNotifier()

    asyncio.run(_PrefixedNotifier(inner, RESCUED_PREFIX).start())

    assert inner.started == 1
    assert inner.said == []
    assert inner.stayed == []


def test_every_production_wrapper_of_the_notifier_answers_the_whole_surface() -> None:
    """A wrapper missing a method is a message nobody ever sees.

    Both callers catch whatever the notifier throws, so a wrapper that has lost
    a method does not fail — it swallows one ``AttributeError`` and the message
    silently never appears.  That is the trap ``CLAUDE.md`` records for fake
    presenters (GitHub issue #61), and :class:`~tersio.daemon._PrefixedNotifier`
    was shipping it: it answered ``say`` only, while being the sole notifier on
    the stranded-dictation path (GitHub issue #71).

    **This lives here, in the notify tests, and not beside the presenter
    guard**, because what it guards is :class:`~tersio.notify.Notifier`'s
    surface, and this file is the one that owns that surface.  The presenter
    guard sits in the presenter's own tests for the same reason.  What the two
    share is :mod:`surfaces`, the reading — not the surfaces themselves.

    **The surface is read from the real class; the wrappers are found by
    reading the package's files.**  Those are two different mechanisms on
    purpose, and :mod:`surfaces` says why.
    """
    assert surfaces.incomplete(surfaces.package_files(), "say", NOTIFIER_SURFACE) == {}


def test_every_fake_notifier_in_the_suite_answers_the_whole_surface() -> None:
    """The other half of the same trap, and it had no guard at all until #76.

    A fake notifier missing a method is a test that passes while checking
    nothing: the caller catches the ``AttributeError``, so the message the test
    believes it is watching for is never made and never missed.  Three fakes in
    this suite answered ``say`` only on the day this was written — in
    ``tests/test_daemon.py``, ``tests/test_pipeline.py`` and
    ``tests/test_what_the_user_sees.py`` — and the reason none of them had gone
    wrong yet is that their tests happen to await the daemon directly.  That is
    the call path being lucky, not the fake being right.

    The production wrappers were guarded here and the fakes were not; the fakes
    were guarded in ``tests/test_present.py`` and the wrappers were not.  Each
    guard had the other's hole (GitHub issue #76), and both roots are read now.
    """
    assert surfaces.incomplete(surfaces.test_files(), "say", NOTIFIER_SURFACE) == {}
