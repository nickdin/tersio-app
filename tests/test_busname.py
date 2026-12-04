"""Waiting for a bus name to gain an owner, driven without a message bus.

GitHub issue #212.  At login on Omarchy, Tersio starts before the desktop
shell has claimed the notification service and the tray watcher, so both are
asked once, both are absent, and nothing asks again.  :mod:`tersio.busname`
is the one place that hears a name appear, and both of those use it.

The bus is faked at the message level, and a signal is delivered by calling
the handler the fake bus was given — the way ``dbus_fast`` would.
"""

from __future__ import annotations

import asyncio

from dbus_fast import MessageType

from tersio import busname

NAME = "org.example.Service"


class FakeReply:
    def __init__(self, body: list, message_type=MessageType.METHOD_RETURN) -> None:  # noqa: ANN001
        self.body = body
        self.message_type = message_type
        self.error_name = "org.example.Nope"


class FakeBus:
    """Answers ``AddMatch``, ``RemoveMatch`` and ``NameHasOwner``."""

    def __init__(self, *, owned: bool = False) -> None:
        self.calls: list = []
        self.handlers: list = []
        self.owned = owned

    def add_message_handler(self, handler) -> None:  # noqa: ANN001
        self.handlers.append(handler)

    def remove_message_handler(self, handler) -> None:  # noqa: ANN001
        self.handlers.remove(handler)

    async def call(self, message):  # noqa: ANN001, ANN201
        self.calls.append(message)
        if message.member == "NameHasOwner":
            return FakeReply([self.owned])
        return FakeReply([])

    def deliver(self, message) -> None:  # noqa: ANN001
        for handler in list(self.handlers):
            handler(message)


def owner_changed(name: str, old: str, new: str) -> object:
    class Signal:
        message_type = MessageType.SIGNAL
        sender = "org.freedesktop.DBus"
        interface = "org.freedesktop.DBus"
        member = "NameOwnerChanged"
        body = [name, old, new]

    return Signal()


def test_the_rule_asks_only_for_the_one_names_owner_changes() -> None:
    rule = busname.owner_change_rule(NAME)

    assert "member='NameOwnerChanged'" in rule
    assert f"arg0='{NAME}'" in rule
    assert "sender='org.freedesktop.DBus'" in rule


def test_an_owner_change_for_the_name_gives_the_new_owner() -> None:
    assert busname.new_owner(owner_changed(NAME, "", ":1.7"), NAME) == ":1.7"


def test_the_name_going_away_gives_an_empty_owner() -> None:
    assert busname.new_owner(owner_changed(NAME, ":1.7", ""), NAME) == ""


def test_another_names_owner_change_is_not_news() -> None:
    assert busname.new_owner(owner_changed("org.other", "", ":1.7"), NAME) is None


def test_a_signal_that_is_not_an_owner_change_is_not_news() -> None:
    signal = owner_changed(NAME, "", ":1.7")
    signal.member = "NameAcquired"

    assert busname.new_owner(signal, NAME) is None


def test_a_watch_hands_every_owner_change_to_its_callback() -> None:
    bus = FakeBus()
    seen: list[str] = []
    watch = busname.NameWatch(bus, NAME, seen.append)

    async def scenario() -> None:
        await watch.start()
        bus.deliver(owner_changed(NAME, "", ":1.7"))
        bus.deliver(owner_changed("org.other", "", ":1.8"))
        bus.deliver(owner_changed(NAME, ":1.7", ""))

    asyncio.run(scenario())

    assert seen == [":1.7", ""]
    assert [m.member for m in bus.calls] == ["AddMatch"]
    assert bus.calls[0].body == [busname.owner_change_rule(NAME)]


def test_a_stopped_watch_hears_nothing_and_gives_its_rule_back() -> None:
    bus = FakeBus()
    seen: list[str] = []
    watch = busname.NameWatch(bus, NAME, seen.append)

    async def scenario() -> None:
        await watch.start()
        await watch.stop()
        bus.deliver(owner_changed(NAME, "", ":1.7"))

    asyncio.run(scenario())

    assert seen == []
    assert bus.handlers == []
    assert [m.member for m in bus.calls] == ["AddMatch", "RemoveMatch"]


def test_stopping_a_watch_that_never_started_asks_the_bus_nothing() -> None:
    bus = FakeBus()

    asyncio.run(busname.NameWatch(bus, NAME, lambda _owner: None).stop())

    assert bus.calls == []


def test_a_watch_the_bus_will_not_subscribe_raises_and_leaves_no_handler() -> None:
    bus = FakeBus()

    async def refuse(message):  # noqa: ANN001, ANN202
        return FakeReply([], MessageType.ERROR)

    bus.call = refuse  # type: ignore[method-assign]

    try:
        asyncio.run(busname.NameWatch(bus, NAME, lambda _owner: None).start())
    except busname.BusNameError:
        pass
    else:
        raise AssertionError("a refused subscription was taken for a watch")
    assert bus.handlers == []


def test_waiting_for_a_name_that_is_already_owned_returns_at_once() -> None:
    bus = FakeBus(owned=True)

    assert asyncio.run(busname.wait_for_owner(bus, NAME, timeout=60)) is True
    assert bus.handlers == []


def test_waiting_for_a_name_returns_when_it_appears() -> None:
    bus = FakeBus()

    async def scenario() -> bool:
        waiting = asyncio.ensure_future(busname.wait_for_owner(bus, NAME, timeout=60))
        for _ in range(100):
            if bus.handlers:
                break
            await asyncio.sleep(0)
        await asyncio.sleep(0)
        bus.deliver(owner_changed(NAME, "", ":1.7"))
        return await waiting

    assert asyncio.run(scenario()) is True
    assert bus.handlers == []


def test_the_subscription_comes_before_the_question() -> None:
    """Asked the other way round, a name claimed between the answer *no* and
    the subscription would be missed, and the wait would run out for nothing."""
    bus = FakeBus(owned=True)

    asyncio.run(busname.wait_for_owner(bus, NAME, timeout=60))

    assert [m.member for m in bus.calls][:2] == ["AddMatch", "NameHasOwner"]


def test_a_name_going_away_does_not_end_the_wait() -> None:
    bus = FakeBus()

    async def scenario() -> bool:
        waiting = asyncio.ensure_future(
            busname.wait_for_owner(bus, NAME, timeout=0.05)
        )
        for _ in range(100):
            if bus.handlers:
                break
            await asyncio.sleep(0)
        bus.deliver(owner_changed(NAME, ":1.7", ""))
        return await waiting

    assert asyncio.run(scenario()) is False


def test_a_wait_that_runs_out_says_so_and_unsubscribes() -> None:
    bus = FakeBus()

    assert asyncio.run(busname.wait_for_owner(bus, NAME, timeout=0.01)) is False
    assert bus.handlers == []
    assert [m.member for m in bus.calls][-1] == "RemoveMatch"


def test_the_errors_that_mean_nobody_owns_the_name() -> None:
    assert busname.NO_OWNER_ERRORS == {
        "org.freedesktop.DBus.Error.ServiceUnknown",
        "org.freedesktop.DBus.Error.NameHasNoOwner",
    }


def test_a_slow_subscription_counts_against_the_wait() -> None:
    bus = FakeBus()
    answer = bus.call

    async def call(message):  # noqa: ANN001, ANN202
        if message.member == "AddMatch":
            await asyncio.sleep(1.5)
        return await answer(message)

    bus.call = call  # type: ignore[method-assign]

    async def timed() -> tuple[bool, float]:
        loop = asyncio.get_running_loop()
        began = loop.time()
        appeared = await busname.wait_for_owner(bus, NAME, timeout=0.05)
        return appeared, loop.time() - began

    appeared, took = asyncio.run(timed())
    assert appeared is False
    assert took < 1.0
