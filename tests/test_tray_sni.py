"""The D-Bus shapes behind the tray icon, driven without a message bus.

GitHub issue #39.  A tray icon on this desktop is a *StatusNotifierItem*: two
objects Tersio exports on the session bus, plus one call telling the panel's
watcher they exist.  There is no window and no toolkit in it, which is why this
half can be tested at all — the bus is faked, and every value that goes onto it
is built by a plain function this file drives directly.

**Why the plain functions exist.**  ``dbus_fast`` decorates a service's
methods, and a decorated method called from Python runs its body but throws the
return value away; an ``async`` one is never awaited at all (measured
2026-08-26).  So a method body that computed anything would be a body no test
could check.  Every one of them is therefore a single line handing the work to
something in :mod:`tersio.tray_sni` that is not decorated, and this file drives
that something.

Nothing here connects to the real session bus, and nothing here puts an icon in
anybody's panel.  Whether Plasma actually shows it is a hand-drive on the issue.
"""

from __future__ import annotations

import asyncio
import inspect

import pytest
from dbus_fast import MessageType, Variant
from dbus_fast.service import ServiceInterface

from tersio import tray, tray_sni
from tersio.cleanup import REMEDY_SETUP, CleanupUnavailable
from tersio.tray import PAUSE_ITEM, QUIT_ITEM, Pause, Tray


class FakeBus:
    """Records everything Tersio would have put on the session bus."""

    unique_name = ":1.42"

    def __init__(self, error: Exception | None = None) -> None:
        self.exported: list = []
        self.unexported: list = []
        self.names: list[str] = []
        self.released: list[str] = []
        self.calls: list = []
        self.handlers: list = []
        self._error = error
        #: What the registration is answered with; ``None`` mimics a happy
        #: fire-and-forget.  Every other call — the subscription to the
        #: watcher's comings and goings — is answered with ``None`` too.
        self.reply = None
        #: Answers for the registrations still to come, used before ``reply``.
        self.replies: list = []

    def export(self, path: str, interface: object) -> None:
        self.exported.append((path, interface))

    def unexport(self, path: str, interface: object = None) -> None:  # noqa: ANN001
        self.unexported.append(path)

    async def request_name(self, name: str) -> None:
        self.names.append(name)

    async def release_name(self, name: str) -> None:
        self.released.append(name)

    def add_message_handler(self, handler) -> None:  # noqa: ANN001
        self.handlers.append(handler)

    def remove_message_handler(self, handler) -> None:  # noqa: ANN001
        self.handlers.remove(handler)

    async def call(self, message):  # noqa: ANN001, ANN201
        self.calls.append(message)
        if self._error is not None:
            raise self._error
        if message.member != "RegisterStatusNotifierItem":
            return None
        if self.replies:
            return self.replies.pop(0)
        return self.reply

    def deliver(self, message) -> None:  # noqa: ANN001
        """Hand *message* to every handler, the way ``dbus_fast`` would."""
        for handler in list(self.handlers):
            handler(message)

    def registrations(self) -> list:
        return [m for m in self.calls if m.member == "RegisterStatusNotifierItem"]


def _tray():  # noqa: ANN202
    stopped: list[bool] = []
    return Tray(pause=Pause(), stop=lambda: stopped.append(True)), stopped


# ---------------------------------------------------------------------------
# The name Tersio claims on the bus
# ---------------------------------------------------------------------------


def test_the_bus_name_is_the_one_the_protocol_asks_for() -> None:
    """``org.kde.StatusNotifierItem-<pid>-<n>``.

    The watcher is handed this name and calls back into it, so a name in any
    other shape is an icon the panel registers and can never read.
    """
    assert tray_sni.item_bus_name(4321) == "org.kde.StatusNotifierItem-4321-1"


# ---------------------------------------------------------------------------
# What the panel reads off the menu
# ---------------------------------------------------------------------------


def test_the_layout_lists_every_entry_the_tray_offers() -> None:
    obj, _ = _tray()

    _revision, root = tray_sni.menu_layout(obj.menu())
    _root_id, _root_props, children = root

    assert [child.value[0] for child in children] == [PAUSE_ITEM, QUIT_ITEM]


def test_the_root_of_the_layout_says_it_has_a_submenu_under_it() -> None:
    """Without ``children-display`` the panel draws the root and stops."""
    obj, _ = _tray()

    _revision, (root_id, root_props, _children) = tray_sni.menu_layout(obj.menu())

    assert root_id == 0
    assert root_props["children-display"] == Variant("s", "submenu")


def test_every_entry_carries_the_label_the_tray_gave_it() -> None:
    obj, _ = _tray()

    _revision, (_id, _props, children) = tray_sni.menu_layout(obj.menu())
    labels = [child.value[1]["label"].value for child in children]

    assert labels == [tray.PAUSE_LABEL, tray.QUIT_LABEL]


def test_the_labels_follow_the_state_rather_than_being_frozen_at_startup() -> None:
    """The panel re-reads the layout when told to, and this is what it reads."""
    obj, _ = _tray()
    asyncio.run(obj.clicked(PAUSE_ITEM))

    _revision, (_id, _props, children) = tray_sni.menu_layout(obj.menu())

    assert children[0].value[1]["label"] == Variant("s", tray.RESUME_LABEL)


def test_every_entry_is_visible_and_can_be_clicked() -> None:
    """Both default to true in the specification, and Plasma honours that —
    but a panel that reads them and finds nothing has no entry to draw, and
    saying so costs two keys."""
    obj, _ = _tray()

    _revision, (_id, _props, children) = tray_sni.menu_layout(obj.menu())

    for child in children:
        assert child.value[1]["enabled"] == Variant("b", True)
        assert child.value[1]["visible"] == Variant("b", True)


def test_asking_for_one_entrys_properties_gives_that_entrys_properties() -> None:
    """``GetGroupProperties`` is the other way a panel reads the menu."""
    obj, _ = _tray()

    groups = tray_sni.group_properties(obj.menu(), [QUIT_ITEM])

    assert [item_id for item_id, _props in groups] == [QUIT_ITEM]
    assert groups[0][1]["label"] == Variant("s", tray.QUIT_LABEL)


def test_asking_for_no_entries_in_particular_gives_all_of_them() -> None:
    """An empty id list means "everything" in the specification, and Plasma
    sends one."""
    obj, _ = _tray()

    groups = tray_sni.group_properties(obj.menu(), [])

    assert [item_id for item_id, _props in groups] == [PAUSE_ITEM, QUIT_ITEM]


def test_asking_for_an_entry_that_is_not_there_gives_nothing_rather_than_raising(
) -> None:
    """The ids come off the bus, so they are somebody else's numbers."""
    obj, _ = _tray()

    assert tray_sni.group_properties(obj.menu(), [99]) == []


# ---------------------------------------------------------------------------
# A click
# ---------------------------------------------------------------------------


def test_a_clicked_event_reaches_the_tray() -> None:
    obj, stopped = _tray()

    asyncio.run(tray_sni.handle_event(obj, QUIT_ITEM, tray_sni.CLICKED))

    assert stopped == [True]


def test_an_event_that_is_not_a_click_is_ignored() -> None:
    """The panel sends ``hovered`` and ``opened`` too, and a menu that acted on
    a hover would pause Tersio when the pointer crossed the entry."""
    obj, stopped = _tray()

    asyncio.run(tray_sni.handle_event(obj, PAUSE_ITEM, "hovered"))

    assert obj.paused is False
    assert stopped == []


# ---------------------------------------------------------------------------
# The tooltip
# ---------------------------------------------------------------------------


def test_the_tooltip_carries_the_icon_the_title_and_the_words() -> None:
    """Its D-Bus type is ``(sa(iiay)ss)`` — an icon name, an empty list of
    pixmaps we do not supply, a title and a description."""
    icon, pixmaps, title, description = tray_sni.tooltip_value(
        "some-icon", "Tersio", "some words"
    )

    assert icon == "some-icon"
    assert pixmaps == []
    assert title == "Tersio"
    assert description == "some words"


# ---------------------------------------------------------------------------
# Putting it on the panel, and taking it off
# ---------------------------------------------------------------------------


def test_starting_exports_both_objects_claims_a_name_and_tells_the_watcher(
) -> None:
    obj, _ = _tray()
    bus = FakeBus()

    asyncio.run(tray_sni.SniIcon(bus, obj).start())

    assert [path for path, _iface in bus.exported] == [
        tray_sni.ITEM_PATH,
        tray_sni.MENU_PATH,
    ]
    assert bus.names == [tray_sni.item_bus_name(tray_sni.os.getpid())]
    # The subscription comes first, so a watcher that appears while the
    # registration is on its way is still heard (GitHub issue #212).
    assert [message.member for message in bus.calls] == [
        "AddMatch",
        "RegisterStatusNotifierItem",
    ]


def test_the_watcher_is_told_the_name_rather_than_the_object_path() -> None:
    """A watcher handed a path looks for the item on Tersio's unique name and
    finds it, on this desktop, by luck.  The name is what the specification
    says to send."""
    obj, _ = _tray()
    bus = FakeBus()

    asyncio.run(tray_sni.SniIcon(bus, obj).start())

    (registration,) = bus.registrations()
    assert registration.body == [tray_sni.item_bus_name(tray_sni.os.getpid())]
    assert registration.destination == tray_sni.WATCHER_BUS


def test_a_bus_that_fails_the_call_is_a_failure_the_caller_can_see() -> None:
    """:func:`tersio.tray.build` is what turns it into a log line and a Tersio
    that carries on; this half only has to refuse to pretend it worked.

    Until GitHub issue #212 this was also what a missing watcher meant.  It is
    not any more — that is a wait, below — but a connection that cannot carry
    the call at all still is."""
    obj, _ = _tray()
    bus = FakeBus(RuntimeError("no such name"))

    with pytest.raises(RuntimeError):
        asyncio.run(tray_sni.SniIcon(bus, obj).start())


class _ErrorReply:
    """The shape ``MessageBus.call`` answers with when the *watcher* refuses.

    ``call`` only raises for connection trouble; a refusal is an ordinary ERROR
    reply, returned as a value.  This one comes from a watcher that is there
    and said no.
    """

    message_type = MessageType.ERROR
    error_name = "org.freedesktop.DBus.Error.AccessDenied"
    body = ["no"]


class _NoWatcherReply(_ErrorReply):
    """What the bus daemon answers when nobody owns the watcher's name.

    Measured at an Omarchy login on 2026-10-01 (GitHub issue #212).
    """

    error_name = "org.freedesktop.DBus.Error.ServiceUnknown"
    body = ["The name is not activatable"]


def test_a_watcher_that_answers_with_an_error_reply_is_a_failure_too() -> None:
    """The wave review's high finding (2026-08-27): the reply was discarded.

    The registration call *returns* an error rather than raising one.
    Discarding it logged the icon onto a panel that never heard of us, and
    with no icon there is no Pause and no Quit: the only way out of Tersio was
    ``pkill``.  Since GitHub issue #212 that holds for a watcher that is there
    and refuses; a watcher that is not there *yet* is waited for instead.
    """
    obj, _ = _tray()
    bus = FakeBus()
    bus.reply = _ErrorReply()

    with pytest.raises(RuntimeError):
        asyncio.run(tray_sni.SniIcon(bus, obj).start())

    assert bus.unexported == [tray_sni.ITEM_PATH, tray_sni.MENU_PATH], (
        "a start that failed must leave nothing behind on the bus"
    )


def test_a_watcher_that_never_answers_is_given_a_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.md § Traps' portal rule, applied to the tray: never an
    indefinite wait.  A wedged watcher costs the icon, not the start-up."""
    obj, _ = _tray()
    bus = FakeBus()

    async def never(_message):  # noqa: ANN001, ANN202
        bus.calls.append(_message)
        await asyncio.Event().wait()

    bus.call = never  # type: ignore[method-assign]
    monkeypatch.setattr(tray_sni, "REGISTER_TIMEOUT_S", 0.01)

    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(tray_sni.SniIcon(bus, obj).start())

    assert bus.unexported == [tray_sni.ITEM_PATH, tray_sni.MENU_PATH]


# ---------------------------------------------------------------------------
# A watcher that is not there yet, and one that goes away and comes back
# ---------------------------------------------------------------------------
# GitHub issue #212.  At an Omarchy login Tersio starts before the shell has
# claimed the watcher's name, so the first registration is answered with
# ServiceUnknown.  The protocol expects an item to watch for the watcher to
# appear and to register then, and again after every restart of the shell.


class _Registered:
    """A successful registration's reply, from the watcher at *sender*."""

    message_type = MessageType.METHOD_RETURN
    error_name = None
    body: list = []

    def __init__(self, sender: str) -> None:
        self.sender = sender


def _watcher_owner(old: str, new: str) -> object:
    """The bus daemon's announcement that the watcher's name changed hands."""

    class Signal:
        message_type = MessageType.SIGNAL
        sender = "org.freedesktop.DBus"
        interface = "org.freedesktop.DBus"
        member = "NameOwnerChanged"
        body = [tray_sni.WATCHER_BUS, old, new]

    return Signal()


async def _settle() -> None:
    """Let a registration the signal scheduled run to its end."""
    for _ in range(10):
        await asyncio.sleep(0)


def test_a_watcher_that_is_not_there_yet_is_waited_for_not_a_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    obj, _ = _tray()
    bus = FakeBus()
    bus.replies = [_NoWatcherReply()]

    with caplog.at_level("INFO"):
        asyncio.run(tray_sni.SniIcon(bus, obj).start())

    assert bus.unexported == [], "the icon has to stay up for the watcher to find"
    assert bus.handlers, "nothing is listening for the watcher to appear"
    assert "no tray watcher" in caplog.text


def test_the_icon_is_registered_when_the_watcher_appears() -> None:
    """Criterion 1: no restart needed."""
    obj, _ = _tray()
    bus = FakeBus()
    bus.replies = [_NoWatcherReply(), _Registered(":1.99")]

    async def scenario() -> None:
        await tray_sni.SniIcon(bus, obj).start()
        bus.deliver(_watcher_owner("", ":1.99"))
        await _settle()

    asyncio.run(scenario())

    assert len(bus.registrations()) == 2
    assert bus.registrations()[1].body == [
        tray_sni.item_bus_name(tray_sni.os.getpid())
    ]


def test_a_watcher_that_goes_away_and_comes_back_is_told_again() -> None:
    """Criterion 2: a shell restart puts the icon back."""
    obj, _ = _tray()
    bus = FakeBus()
    bus.replies = [_Registered(":1.99"), _Registered(":1.140")]

    async def scenario() -> None:
        await tray_sni.SniIcon(bus, obj).start()
        bus.deliver(_watcher_owner(":1.99", ""))
        await _settle()
        bus.deliver(_watcher_owner("", ":1.140"))
        await _settle()

    asyncio.run(scenario())

    assert len(bus.registrations()) == 2


def test_the_watcher_already_registered_with_is_not_told_twice() -> None:
    """The watcher can appear while the first registration is on its way; its
    announcement then arrives after a registration it already answered."""
    obj, _ = _tray()
    bus = FakeBus()
    bus.replies = [_Registered(":1.99")]

    async def scenario() -> None:
        await tray_sni.SniIcon(bus, obj).start()
        bus.deliver(_watcher_owner("", ":1.99"))
        await _settle()

    asyncio.run(scenario())

    assert len(bus.registrations()) == 1


def test_a_watcher_that_appears_and_refuses_is_logged_and_tried_again_next_time(
    caplog: pytest.LogCaptureFixture,
) -> None:
    obj, _ = _tray()
    bus = FakeBus()
    bus.replies = [_NoWatcherReply(), _ErrorReply(), _Registered(":1.140")]

    async def scenario() -> None:
        await tray_sni.SniIcon(bus, obj).start()
        bus.deliver(_watcher_owner("", ":1.99"))
        await _settle()
        bus.deliver(_watcher_owner(":1.99", ""))
        bus.deliver(_watcher_owner("", ":1.140"))
        await _settle()

    with caplog.at_level("ERROR"):
        asyncio.run(scenario())

    assert "AccessDenied" in caplog.text
    assert len(bus.registrations()) == 3
    assert bus.unexported == []


def test_closing_stops_following_the_watcher() -> None:
    obj, _ = _tray()
    bus = FakeBus()
    bus.replies = [_NoWatcherReply()]

    async def scenario() -> None:
        icon = tray_sni.SniIcon(bus, obj)
        await icon.start()
        await icon.close()
        bus.deliver(_watcher_owner("", ":1.99"))
        await _settle()

    asyncio.run(scenario())

    assert bus.handlers == []
    assert "RemoveMatch" in [m.member for m in bus.calls]
    assert len(bus.registrations()) == 1


def _refusing_subscriptions(bus: FakeBus) -> None:
    answer = bus.call

    async def call(message):  # noqa: ANN001, ANN202
        if message.member == "AddMatch":
            bus.calls.append(message)
            return _ErrorReply()
        return await answer(message)

    bus.call = call  # type: ignore[method-assign]


def test_a_watch_that_cannot_be_set_up_still_registers_with_a_watcher_that_is_there(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Losing the watch costs the icon after a shell restart, not the icon."""
    obj, _ = _tray()
    bus = FakeBus()
    _refusing_subscriptions(bus)

    with caplog.at_level("WARNING"):
        asyncio.run(tray_sni.SniIcon(bus, obj).start())

    assert len(bus.registrations()) == 1
    assert bus.unexported == []
    assert "restart" in caplog.text


def test_with_no_watch_and_no_watcher_the_start_is_a_failure() -> None:
    """Nothing would ever register the icon, so waiting would be pretending."""
    obj, _ = _tray()
    bus = FakeBus()
    bus.replies = [_NoWatcherReply()]
    _refusing_subscriptions(bus)

    with pytest.raises(RuntimeError):
        asyncio.run(tray_sni.SniIcon(bus, obj).start())

    assert bus.unexported == [tray_sni.ITEM_PATH, tray_sni.MENU_PATH]


def test_the_panel_is_handed_the_live_revision_not_the_placeholder() -> None:
    """:func:`tersio.tray_sni.layout_reply` pairs the live revision with the
    layout.  :func:`menu_layout` deliberately answers ``0`` for it, and a panel
    handed that placeholder would never accept a later ``LayoutUpdated`` as
    news — the menu would say *Pause* about a Tersio already paused."""
    obj, _ = _tray()
    icon = tray_sni.SniIcon(FakeBus(), obj)
    icon.revision = 7

    reply = tray_sni.layout_reply(icon, obj)

    assert reply[0] == 7


def test_closing_takes_both_objects_back_off_the_bus() -> None:
    obj, _ = _tray()
    bus = FakeBus()
    icon = tray_sni.SniIcon(bus, obj)
    asyncio.run(icon.start())

    asyncio.run(icon.close())

    assert bus.unexported == [tray_sni.ITEM_PATH, tray_sni.MENU_PATH]
    assert bus.released == [tray_sni.item_bus_name(tray_sni.os.getpid())]


def test_closing_a_tray_that_never_started_says_so_rather_than_raising(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The daemon's teardown closes the tray whatever happened on the way up."""
    obj, _ = _tray()
    icon = tray_sni.SniIcon(FakeBus(), obj)

    with caplog.at_level("DEBUG", logger="tersio.tray_sni"):
        asyncio.run(icon.close())

    assert "never" in caplog.text.lower()


def _hear_the_signals(icon: tray_sni.SniIcon) -> list[tuple[str, tuple]]:
    """Replace the three signal methods, on the instances, with recorders.

    Each call is kept with its arguments, in the order it was made, so a test
    reads what ``refresh()`` really sent and not a list the code keeps itself.
    """
    heard: list[tuple[str, tuple]] = []

    def recorder(name: str):  # noqa: ANN202
        return lambda *args: heard.append((name, args))

    icon.item.NewIcon = recorder("NewIcon")  # type: ignore[method-assign]
    icon.item.NewToolTip = recorder("NewToolTip")  # type: ignore[method-assign]
    icon.menu.LayoutUpdated = recorder("LayoutUpdated")  # type: ignore[method-assign]
    return heard


def test_a_refresh_tells_the_panel_the_icon_the_tooltip_and_the_menu_changed(
) -> None:
    """Three separate announcements, because the panel caches all three
    separately: the picture, the hover text, and the layout it drew the menu
    from.  Sending only ``NewIcon`` leaves "Pause" on a menu that should say
    "Resume".

    Turns red when ``SniIcon.refresh()`` stops sending ``NewToolTip`` or
    ``LayoutUpdated``: the signals are recorded on the item and the menu
    themselves, so a refresh that sends fewer is heard as fewer (#526).
    """
    obj, _ = _tray()
    icon = tray_sni.SniIcon(FakeBus(), obj)
    asyncio.run(icon.start())
    heard = _hear_the_signals(icon)

    asyncio.run(icon.refresh())

    assert [name for name, _args in heard] == [
        "NewIcon",
        "NewToolTip",
        "LayoutUpdated",
    ]


def test_every_layout_announcement_carries_a_number_the_panel_has_not_seen(
) -> None:
    """A panel ignores a revision it already holds, so a menu announced twice
    with the same number is a menu that never changes on screen.

    Turns red when ``LayoutUpdated`` is sent with a constant revision
    (``self.menu.LayoutUpdated(1, 0)``): the numbers read here are the ones the
    signal was called with, not the counter kept beside it (#526).
    """
    obj, _ = _tray()
    icon = tray_sni.SniIcon(FakeBus(), obj)
    asyncio.run(icon.start())
    heard = _hear_the_signals(icon)

    asyncio.run(icon.refresh())
    asyncio.run(icon.refresh())

    revisions = [args[0] for name, args in heard if name == "LayoutUpdated"]
    assert len(revisions) == 2
    assert revisions[1] > revisions[0]


def test_the_item_answers_the_properties_a_panel_reads_before_drawing() -> None:
    """Read off the live object, so a property that stops answering is caught
    here rather than by an icon that never appears."""
    obj, _ = _tray()
    item = tray_sni.SniIcon(FakeBus(), obj).item

    assert item.Category == "ApplicationStatus"
    assert item.Status == "Active"
    assert item.Title == tray.TITLE
    assert item.IconName == tray.RUNNING_ICON
    assert item.Menu == tray_sni.MENU_PATH
    assert item.ItemIsMenu is True


def test_both_objects_describe_themselves_in_the_types_the_panel_expects() -> None:
    """The one check that catches a malformed D-Bus signature here.

    ``dbus_fast`` builds each interface's description from the annotations, and
    a signature that is wrong in a way Python cannot see — ``a(ia{sv})`` typed
    as ``ai``, say — produces an object the panel reads once and abandons.  A
    real bus would answer that question and no test may reach one, so the
    description is asked for instead, and the four types the protocol actually
    turns on are named here.
    """
    obj, _ = _tray()
    icon = tray_sni.SniIcon(FakeBus(), obj)

    item = {
        prop.name: prop.signature
        for prop in ServiceInterface.introspect(icon.item).properties
    }
    menu = {
        m.name: [arg.signature for arg in m.out_args]
        for m in ServiceInterface.introspect(icon.menu).methods
    }

    assert item["ToolTip"] == "(sa(iiay)ss)"
    assert item["Menu"] == "o"
    assert menu["GetLayout"] == ["u", "(ia{sv}av)"]
    assert menu["GetGroupProperties"] == ["a(ia{sv})"]


def test_the_item_reports_the_paused_picture_once_tersio_is_paused() -> None:
    """The property is read through the tray rather than copied at startup —
    which is what makes one flag the only home of "is Tersio paused"."""
    obj, _ = _tray()
    item = tray_sni.SniIcon(FakeBus(), obj).item
    asyncio.run(obj.clicked(PAUSE_ITEM))

    assert item.IconName == tray.PAUSED_ICON
    assert item.ToolTip[3] == tray.PAUSED_TOOLTIP


def test_one_property_answers_from_the_entry_that_has_it() -> None:
    obj, _ = _tray()

    assert tray_sni.one_property(obj.menu(), QUIT_ITEM, "label") == Variant(
        "s", tray.QUIT_LABEL
    )


def test_asking_for_a_property_nothing_has_answers_with_nothing() -> None:
    """Both the number and the name come off the bus, and the protocol has no
    "no such property" to answer with."""
    obj, _ = _tray()

    assert tray_sni.one_property(obj.menu(), QUIT_ITEM, "shortcut") == Variant("s", "")
    assert tray_sni.one_property(obj.menu(), 99, "label") == Variant("s", "")


def test_a_start_that_fails_leaves_nothing_behind_on_the_bus() -> None:
    """The likely failure is the last step, and by then two objects are up.

    Left there they would sit on Tersio's connection for the whole run with
    nothing pointing at them, and :meth:`~tersio.tray_sni.SniIcon.close` would
    skip them — a start that failed is not a start.
    """
    obj, _ = _tray()
    bus = FakeBus(RuntimeError("no such name"))

    with pytest.raises(RuntimeError):
        asyncio.run(tray_sni.SniIcon(bus, obj).start())

    assert bus.unexported == [tray_sni.ITEM_PATH, tray_sni.MENU_PATH]
    assert bus.released == [tray_sni.item_bus_name(tray_sni.os.getpid())]


# ---------------------------------------------------------------------------
# The line about a missing key
# ---------------------------------------------------------------------------


def _tray_with_no_key():  # noqa: ANN202
    """A tray whose cleaned dictation has nowhere to get a key from."""
    state = tray.CleanupState()
    obj = Tray(pause=Pause(), stop=lambda: None, cleanup=state)
    asyncio.run(state.record(CleanupUnavailable("no key stored", REMEDY_SETUP)))
    return obj


def test_the_panel_is_told_to_grey_out_the_line_about_a_missing_key() -> None:
    """It is a statement, not a move: there is nothing for a click to do, and
    an entry that looked clickable and did nothing would be worse than a label
    (GitHub issue #43)."""
    obj = _tray_with_no_key()

    _revision, (_id, _props, children) = tray_sni.menu_layout(obj.menu())

    assert children[0].value[1]["enabled"] == Variant("b", False)
    assert children[0].value[1]["visible"] == Variant("b", True)
    assert children[1].value[1]["enabled"] == Variant("b", True)


def test_that_line_carries_the_fix_all_the_way_to_the_panel() -> None:
    obj = _tray_with_no_key()

    _revision, (_id, _props, children) = tray_sni.menu_layout(obj.menu())

    assert REMEDY_SETUP in children[0].value[1]["label"].value


def test_asking_for_that_line_on_its_own_finds_it() -> None:
    """``GetGroupProperties`` is the other way a panel reads the menu, and a
    panel that used it would otherwise never see this entry."""
    obj = _tray_with_no_key()

    groups = tray_sni.group_properties(obj.menu(), [tray.CLEANUP_ITEM])

    assert [item_id for item_id, _props in groups] == [tray.CLEANUP_ITEM]
    assert groups[0][1]["enabled"] == Variant("b", False)


# ---------------------------------------------------------------------------
# Opening the menu
# ---------------------------------------------------------------------------


def test_opening_the_menu_asks_the_tray_to_look_again() -> None:
    """``AboutToShow`` used to be a flat ``False``.

    It is not any more, and the reason is the one thing Tersio cannot announce
    to itself: a key stored by ``./run.sh setup`` in a terminal is a change
    nothing in this process was told about (GitHub issue #43).
    """
    state = tray.CleanupState()
    asyncio.run(state.record(CleanupUnavailable("no key stored", REMEDY_SETUP)))
    obj = Tray(
        pause=Pause(), stop=lambda: None, cleanup=state, ask=lambda: object()
    )

    answered = asyncio.run(tray_sni.handle_about_to_show(obj))

    assert answered is True, "the panel was not told to re-read the menu"
    assert obj.cleanup_available is True


def test_opening_the_menu_when_nothing_changed_leaves_the_panel_alone() -> None:
    """Answering ``True`` for nothing makes the panel re-read the layout on
    every single opening."""
    obj = Tray(pause=Pause(), stop=lambda: None, ask=lambda: object())

    assert asyncio.run(tray_sni.handle_about_to_show(obj)) is False


def test_about_to_show_hands_its_whole_body_to_the_plain_function() -> None:
    """The rule this file exists for, applied to the one method that gained a
    body: ``dbus_fast`` runs a decorated method's body and throws the return
    value away when it is called from Python, so nothing computed inside one
    can be checked by any test here.
    """
    source = inspect.getsource(tray_sni._Menu.AboutToShow)  # noqa: SLF001

    assert "handle_about_to_show" in source
    assert len([line for line in source.splitlines() if line.strip()]) == 3
