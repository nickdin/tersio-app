"""Putting Tersio's icon in the panel, over D-Bus and with no toolkit at all.

The half of :mod:`tersio.tray` that talks to the desktop.  Kept apart for the
reason :mod:`tersio.desktop.layershell` is kept apart from :mod:`tersio.overlay`:
everything worth deciding is in the other file, and nothing there needs a
desktop to run.

What a tray icon actually is
----------------------------
Not a window.  On every desktop panel that speaks the protocol, a tray icon
is *StatusNotifierItem*: the program exports two objects on the session bus
and tells a watcher they are there, and the panel then reads
the picture, the tooltip and the menu off them and calls back when the user
clicks.  Tersio draws nothing and owns no pixels.

Two objects, two protocols:

* ``org.kde.StatusNotifierItem`` at :data:`ITEM_PATH` — the picture, the
  tooltip, the status, and a pointer to the menu.
* ``com.canonical.dbusmenu`` at :data:`MENU_PATH` — the menu itself.  It is a
  *remote* menu: the panel asks for its layout, draws it with its own widgets,
  and sends back the number of whichever entry was chosen.

Tersio already holds a session bus connection for the portals and the
notifications, so this costs one more object on it and no new dependency —
which is the same argument :mod:`tersio.notify` makes for speaking the
notification protocol directly rather than shelling out to ``notify-send``.

Why every method body here is one line
--------------------------------------
``dbus_fast`` decorates a service's methods, and a decorated method **called
from Python runs its body and throws the return value away**; an ``async`` one
is never awaited at all.  Measured 2026-08-26 against the installed version.  A
method body that computed anything would therefore be a body no test in this
repository could check, because no test may connect to the real session bus to
call it the way the panel does.

So every ``@method`` below hands its work straight to something in this module
that is *not* decorated — :func:`menu_layout`, :func:`group_properties`,
:func:`handle_event`, :func:`handle_about_to_show` — and those are what
``tests/test_tray_sni.py`` drives.  Adding logic to a decorated body is how this
file would quietly stop being tested.

The revision number
-------------------
A panel caches the menu layout and ignores an announcement whose revision it
already holds.  So every change to a label has to arrive with a number the
panel has not seen, or the menu on screen keeps saying *Pause* about a Tersio
that is already paused.  :attr:`SniIcon.revision` only ever goes up.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import TYPE_CHECKING

from dbus_fast import Message, MessageType, PropertyAccess, Variant
from dbus_fast.service import ServiceInterface, dbus_property, method, signal

from tersio.busname import NO_OWNER_ERRORS, NameWatch
from tersio.exception_text import exception_text

if TYPE_CHECKING:
    from collections.abc import Sequence

    from tersio.tray import MenuItem, Tray

logger = logging.getLogger(__name__)

#: Where the two objects live on Tersio's bus connection.  The paths are
#: Tersio's own choice — nothing reads them but the panel, which is told both:
#: the item's path when the watcher is given Tersio's bus name, and the menu's
#: through the item's ``Menu`` property.
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/StatusNotifierItem/menu"

ITEM_INTERFACE = "org.kde.StatusNotifierItem"
MENU_INTERFACE = "com.canonical.dbusmenu"

#: The panel's registry of tray icons, and where to tell it about a new one.
WATCHER_BUS = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
#: How long registration with the watcher may take before start-up gives up on
#: the icon.  A live panel answers in milliseconds; the deadline exists for a
#: wedged one, and hitting it costs the icon, never the dictation.
REGISTER_TIMEOUT_S = 2.0

#: What the item calls itself.  ``Category`` puts it with the always-running
#: programs rather than with hardware or communications, which is the
#: right-hand always-running area GitHub issue #39 asks for.
CATEGORY = "ApplicationStatus"
ITEM_ID = "tersio"

#: ``Active`` and never ``Passive``.  Passive is the protocol's way of saying
#: "hide me unless the user has asked to see everything", and a Tersio the
#: panel is entitled to hide is a Tersio that is invisible again — which is the
#: whole failure this icon exists to remove.
STATUS_ACTIVE = "Active"

#: The dbusmenu revision the protocol calls current at version 3.
MENU_VERSION = 3

#: The one menu event that means the user chose an entry.  The panel also sends
#: ``hovered`` and ``opened``; acting on a hover would pause Tersio when the
#: pointer crossed the entry.
CLICKED = "clicked"


def item_bus_name(pid: int) -> str:
    """The well-known name this process claims for its tray icon.

    The shape is the protocol's: a watcher is handed this name and calls back
    into it, so a name in any other shape is an icon the panel registers and
    then cannot read.  The trailing number distinguishes several items in one
    process; Tersio has exactly one, for ever, so it is always ``1``.
    """
    return f"{ITEM_INTERFACE}-{pid}-1"


def tooltip_value(icon: str, title: str, description: str) -> list:
    """The tooltip, in the shape its D-Bus type ``(sa(iiay)ss)`` wants.

    The empty list is the pixmap array: an icon supplied as raw pixels rather
    than as a theme name.  Tersio supplies a theme name, so it stays empty.
    """
    return [icon, [], title, description]


def item_properties(item: "MenuItem") -> dict[str, Variant]:
    """One menu entry's properties, as the panel asks for them.

    ``enabled`` and ``visible`` both default to true in the specification, and
    the panel it was measured on honours the default — they are sent anyway because a panel that
    reads them and finds nothing has no entry to draw, and saying so costs two
    keys.

    ``enabled`` is read off the entry since GitHub issue #43, because one of
    them is a statement rather than a move: the line naming a missing key is
    greyed out, and the panel is what greys it.
    """
    return {
        # A single underscore in a dbusmenu label marks the next letter as a
        # keyboard shortcut and is not shown; two show one.
        "label": Variant("s", item.label.replace("_", "__")),
        "enabled": Variant("b", item.enabled),
        "visible": Variant("b", True),
    }


def menu_layout(items: "Sequence[MenuItem]") -> tuple[int, list]:
    """The whole menu, in the recursive shape ``GetLayout`` answers with.

    ``(id, properties, children)``, where every child is a variant of that same
    shape.  Tersio's menu is one level deep, so the children have none of their
    own.

    The revision is returned as ``0`` here and replaced by
    :meth:`SniIcon.revision` at the point of the call — this function knows what
    the menu looks like, not how many times it has changed.
    """
    children = [
        Variant("(ia{sv}av)", [item.id, item_properties(item), []]) for item in items
    ]
    root = [0, {"children-display": Variant("s", "submenu")}, children]
    return 0, root


def layout_reply(icon: "SniIcon", tray: "Tray") -> list:
    """The full ``GetLayout`` answer: the *live* revision paired with the menu.

    This pairing is the point — :func:`menu_layout` deliberately answers ``0``
    for the revision, and a panel handed that placeholder would never accept a
    later ``LayoutUpdated`` as news (the revision only ever goes up).  It lives
    here rather than in the decorated body because a decorated body cannot be
    driven by a test (the module docstring says why), and this pairing is
    exactly the thing that has to stay tested.
    """
    return [icon.revision, menu_layout(tray.menu())[1]]


def group_properties(
    items: "Sequence[MenuItem]", ids: "Sequence[int]"
) -> list[list]:
    """The properties of the entries named by *ids*, for ``GetGroupProperties``.

    An empty *ids* means every entry, which is what the specification says and
    what the panel it was measured on sends.  An id this menu does not have is left out rather than
    raising: the numbers arrive off the message bus, so they are somebody
    else's.
    """
    wanted = set(ids)
    return [
        [item.id, item_properties(item)]
        for item in items
        if not wanted or item.id in wanted
    ]


def one_property(
    items: "Sequence[MenuItem]", item_id: int, name: str
) -> Variant:
    """One property of one entry, for ``GetProperty``.

    An entry or a property this menu does not have answers with an empty
    string rather than raising — both numbers and names arrive off the message
    bus, and there is no "no such property" in the protocol to answer with.
    """
    for found, props in group_properties(items, [item_id]):
        if found == item_id and name in props:
            return props[name]
    return Variant("s", "")


async def handle_about_to_show(tray: "Tray") -> bool:
    """The panel is opening the menu; answer whether it has to be re-read.

    The plain half of :meth:`_Menu.AboutToShow` — see the module docstring for
    why it is not in the method itself.

    **It used to be a flat ``False``**, on the argument that Tersio announces
    every change with ``LayoutUpdated`` the moment it happens and the panel is
    therefore already holding the current menu.  That is still true of the two
    things Tersio changes by itself, the pause and a key a dictation noticed.
    It is not true of the one thing the *user* changes elsewhere: running
    the running road's setup command (``./run.sh setup`` or ``tersio setup``) in a terminal stores a key that nothing in this
    process has been told about (GitHub issue #43).  Opening the menu is the
    moment to look again, and :meth:`tersio.tray.Tray.menu_opening` is what
    bounds how long the panel is kept waiting for the answer.

    The item id is not read.  Tersio's menu is one level deep, so the only
    submenu that can be about to show is the root, and a panel that named some
    other id would still be asking the question this answers.
    """
    return await tray.menu_opening()


async def handle_event(tray: "Tray", item_id: int, event_id: str) -> None:
    """One menu event from the panel, acted on only if it is a click.

    The plain half of :meth:`_Menu.Event` — see the module docstring for why it
    is not in the method itself.
    """
    if event_id != CLICKED:
        logger.debug("ignoring a %r event on menu item %d", event_id, item_id)
        return
    await tray.clicked(item_id)


class _Item(ServiceInterface):
    """``org.kde.StatusNotifierItem``: the picture, the words and the menu.

    Every property is read through the tray rather than copied at construction,
    so there is one home for "is Tersio paused" and this object is not a second
    one.
    """

    def __init__(self, tray: "Tray") -> None:
        super().__init__(ITEM_INTERFACE)
        self._tray = tray

    @dbus_property(access=PropertyAccess.READ)
    def Category(self) -> "s":  # noqa: N802, F821
        return CATEGORY

    @dbus_property(access=PropertyAccess.READ)
    def Id(self) -> "s":  # noqa: N802, F821
        return ITEM_ID

    @dbus_property(access=PropertyAccess.READ)
    def Title(self) -> "s":  # noqa: N802, F821
        from tersio.tray import TITLE  # noqa: PLC0415

        return TITLE

    @dbus_property(access=PropertyAccess.READ)
    def Status(self) -> "s":  # noqa: N802, F821
        return STATUS_ACTIVE

    @dbus_property(access=PropertyAccess.READ)
    def IconName(self) -> "s":  # noqa: N802, F821
        return self._tray.icon_name

    @dbus_property(access=PropertyAccess.READ)
    def IconThemePath(self) -> "s":  # noqa: N802, F821
        """The folder holding Tersio's own icons; the name is decided in the tray."""
        from tersio.tray import ICON_THEME_PATH  # noqa: PLC0415

        return str(ICON_THEME_PATH)

    @dbus_property(access=PropertyAccess.READ)
    def ToolTip(self) -> "(sa(iiay)ss)":  # noqa: N802, F821
        return tooltip_value(
            self._tray.icon_name, self._tray.tooltip_title, self._tray.tooltip
        )

    @dbus_property(access=PropertyAccess.READ)
    def Menu(self) -> "o":  # noqa: N802, F821
        return MENU_PATH

    @dbus_property(access=PropertyAccess.READ)
    def ItemIsMenu(self) -> "b":  # noqa: N802, F821
        """True, so a left click opens the menu instead of doing something.

        There is nothing sensible for a left click to *do*: Tersio has no
        window to raise and no state a single click could change safely.  The
        menu is the whole interface, so the panel is told to show it however
        the icon is clicked.
        """
        return True

    @signal()
    def NewIcon(self) -> "":  # noqa: N802
        """The picture changed; re-read ``IconName``."""
        return None

    @signal()
    def NewToolTip(self) -> "":  # noqa: N802
        """The hover text changed; re-read ``ToolTip``."""
        return None

    @method()
    def Activate(self, x: "i", y: "i") -> "":  # noqa: N802, ARG002, F821
        """A left click, on a panel that ignores ``ItemIsMenu``.

        Nothing: see :meth:`ItemIsMenu`.  It is answered rather than left out
        because a panel that calls a method the item does not have logs an
        error every time the user clicks.
        """
        return None

    @method()
    def SecondaryActivate(self, x: "i", y: "i") -> "":  # noqa: N802, ARG002, F821
        """A middle click.  Nothing, for the same reason."""
        return None

    @method()
    def Scroll(self, delta: "i", orientation: "s") -> "":  # noqa: N802, ARG002, F821
        """The wheel over the icon.  Nothing, for the same reason."""
        return None


class _Menu(ServiceInterface):
    """``com.canonical.dbusmenu``: the menu the panel draws for us.

    Every method body is one line by rule — see the module docstring.
    """

    def __init__(self, icon: "SniIcon", tray: "Tray") -> None:
        super().__init__(MENU_INTERFACE)
        self._icon = icon
        self._tray = tray

    @dbus_property(access=PropertyAccess.READ)
    def Version(self) -> "u":  # noqa: N802, F821
        return MENU_VERSION

    @dbus_property(access=PropertyAccess.READ)
    def Status(self) -> "s":  # noqa: N802, F821
        return "normal"

    @dbus_property(access=PropertyAccess.READ)
    def TextDirection(self) -> "s":  # noqa: N802, F821
        return "ltr"

    @dbus_property(access=PropertyAccess.READ)
    def IconThemePath(self) -> "as":  # noqa: N802, F821
        return []

    @method()
    def GetLayout(  # noqa: N802
        self, parent_id: "i", recursion_depth: "i", property_names: "as"  # noqa: ARG002, F821
    ) -> "u(ia{sv}av)":  # noqa: F821
        return layout_reply(self._icon, self._tray)

    @method()
    def GetGroupProperties(  # noqa: N802
        self, ids: "ai", property_names: "as"  # noqa: ARG002, F821
    ) -> "a(ia{sv})":  # noqa: F821
        return group_properties(self._tray.menu(), ids)

    @method()
    def GetProperty(self, item_id: "i", name: "s") -> "v":  # noqa: N802, F821
        return one_property(self._tray.menu(), item_id, name)

    @method()
    async def Event(  # noqa: N802
        self, item_id: "i", event_id: "s", data: "v", timestamp: "u"  # noqa: ARG002, F821
    ) -> "":
        await handle_event(self._tray, item_id, event_id)

    @method()
    async def AboutToShow(self, item_id: "i") -> "b":  # noqa: N802, ARG002, F821
        return await handle_about_to_show(self._tray)

    @signal()
    def LayoutUpdated(self, revision: "u", parent: "i") -> "ui":  # noqa: N802, F821
        """The menu changed; re-read it, and here is its new revision."""
        return [revision, parent]


class SniIcon:
    """Tersio's tray icon: two objects on the bus and one name to reach them.

    Parameters
    ----------
    bus:
        The session bus Tersio already holds for the portals and the
        notifications.  Reused rather than opened again: one connection is one
        thing to disconnect cleanly.
    tray:
        Where every value on screen comes from, and where a click goes.
    """

    def __init__(self, bus: object, tray: "Tray") -> None:
        self._bus = bus
        self._tray = tray
        self._name = item_bus_name(os.getpid())
        self._started = False
        #: Follows the watcher's name from :meth:`start` to :meth:`close`.
        self._watch: NameWatch | None = None
        #: The unique name of the watcher that last took the icon.
        self._registered_with: str | None = None
        #: One registration at a time — see :meth:`_register`.
        self._registering = asyncio.Lock()
        #: Registrations scheduled by a watcher appearing, not yet finished.
        self._pending: set[asyncio.Future] = set()
        #: Only ever goes up — see the module docstring.  It starts at 1 rather
        #: than 0 so that the first layout the panel reads is already newer than
        #: the nothing it holds.
        self.revision = 1
        self.item = _Item(tray)
        self.menu = _Menu(self, tray)

    async def start(self) -> None:
        """Put the icon on the panel, now or as soon as there is a panel.

        **Raises** whatever the bus raises.  :func:`tersio.tray.build` is what
        turns that into a log line and a Tersio that carries on without an
        icon; this half only has to refuse to pretend it worked.

        **A watcher that is not there yet is not a failure** (GitHub issue
        #212).  At an Omarchy login Tersio starts before the shell has claimed
        the watcher's name, and the registration is answered with
        ``ServiceUnknown``.  The icon then stays exported and is registered the
        moment the name gains an owner — and again whenever the shell restarts
        and a new watcher takes the name, which is what the protocol expects
        an item to do.  Before this, a Tersio started at login had no icon all
        day.

        **A failure here leaves nothing behind.**  By the last step two objects
        are exported and a bus name is claimed.  Left there they would sit on
        Tersio's connection for the whole run with nothing pointing at them,
        and :meth:`close` would skip them, because a start that failed is not a
        start.  So the failure undoes its own half-finished work and then
        re-raises unchanged.
        """
        try:
            self._bus.export(ITEM_PATH, self.item)  # type: ignore[attr-defined]
            self._bus.export(MENU_PATH, self.menu)  # type: ignore[attr-defined]
            await self._bus.request_name(self._name)  # type: ignore[attr-defined]
            # Subscribed before registering, so a watcher that appears while
            # the registration is on its way is still heard.
            following = await self._follow_the_watcher()
            async with self._registering:
                registered = await self._register()
            if not registered and not following:
                raise RuntimeError(
                    "there is no tray watcher, and Tersio could not ask to be "
                    "told when one appears"
                )
        except Exception:
            await self._take_down()
            raise
        self._started = True
        if not registered:
            logger.info(
                "there is no tray watcher yet — Tersio's icon will go on the panel "
                "the moment one appears"
            )

    async def _follow_the_watcher(self) -> bool:
        """Start hearing the watcher come and go.  ``False`` if the bus refused.

        A watch that cannot be set up costs the icon after a shell restart and,
        when there is no watcher yet, the icon itself — which :meth:`start`
        decides — but never an icon a watcher that is already there will take.
        """
        watch = NameWatch(self._bus, WATCHER_BUS, self._on_watcher_owner)
        try:
            await watch.start(timeout=REGISTER_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 — what it costs is said here
            logger.warning(
                "could not ask to be told when the tray watcher comes and goes "
                "(%s) — if the panel restarts, Tersio's icon will not come back "
                "until Tersio does",
                exception_text(exc),
            )
            return False
        self._watch = watch
        return True

    async def _register(self) -> bool:
        """Tell the watcher the icon is here.

        ``True`` once a watcher has taken it, ``False`` when nobody owns the
        watcher's name — a wait, not a failure.  **Raises** for every other
        answer.  Called with :attr:`_registering` held, so two announcements
        arriving together cannot register twice at once.

        The watcher is handed the *name*, not the object path.  A watcher given
        a path finds the item on Tersio's unique bus name and works anyway on
        the panel it was measured on, by luck rather than by contract.

        The reply is checked, because ``call`` only raises for connection
        trouble: a watcher that refuses answers with an ordinary ERROR reply,
        and discarding it would log an icon onto a panel that never heard of
        us.  And the call has a deadline, because a wedged watcher that accepts
        and never answers would otherwise park start-up for ever — the portal
        rule in CLAUDE.md § Traps, applied here.
        """
        reply = await asyncio.wait_for(
            self._bus.call(  # type: ignore[attr-defined]
                Message(
                    destination=WATCHER_BUS,
                    path=WATCHER_PATH,
                    interface=WATCHER_BUS,
                    member="RegisterStatusNotifierItem",
                    signature="s",
                    body=[self._name],
                )
            ),
            timeout=REGISTER_TIMEOUT_S,
        )
        if reply is not None and reply.message_type is MessageType.ERROR:
            if reply.error_name in NO_OWNER_ERRORS:
                return False
            raise RuntimeError(
                "the tray watcher refused the icon "
                f"({reply.error_name}: {reply.body})"
            )
        # Which watcher took it, so its own announcement — which can arrive
        # after the reply when it appeared mid-call — is not a second one.
        self._registered_with = reply.sender if reply is not None else None
        logger.info("Tersio's tray icon is on the panel as %s", self._name)
        return True

    def _on_watcher_owner(self, owner: str) -> None:
        """The watcher's name changed hands; register with a new owner.

        Called inside ``dbus_fast``'s message dispatch, which must not block,
        so the registration itself is scheduled.  The task is kept until it
        ends, both so it is not collected mid-call and so :meth:`close` can
        cancel one still waiting.
        """
        if not owner:
            self._registered_with = None
            logger.info(
                "the tray watcher has gone — Tersio's icon will go back on the "
                "panel when a new one appears"
            )
            return
        task = asyncio.ensure_future(self._register_with(owner))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _register_with(self, owner: str) -> None:
        """Register with the watcher that just appeared.  Never raises.

        Nothing above this is waiting for it, so a failure is said here, and
        the next watcher to appear is tried again.
        """
        async with self._registering:
            if owner == self._registered_with:
                return
            try:
                registered = await self._register()
            except Exception as exc:  # noqa: BLE001 — said here, tried again later
                logger.error(
                    "a tray watcher appeared but the icon could not be put on the "
                    "panel (%s) — Tersio will try again when the panel next "
                    "restarts. The hotkeys are unaffected.",
                    exception_text(exc),
                )
                return
            if not registered:
                logger.info(
                    "the tray watcher was gone again before it could take the icon"
                )

    async def refresh(self) -> None:
        """Tell the panel that the picture, the tooltip and the menu changed.

        Three announcements, because the panel caches all three separately: the
        picture, the hover text, and the layout it drew the menu from.  Sending
        only ``NewIcon`` leaves *Pause* on a menu belonging to a Tersio that is
        already paused.
        """
        self.revision += 1
        self.item.NewIcon()
        self.item.NewToolTip()
        self.menu.LayoutUpdated(self.revision, 0)

    async def close(self) -> None:
        """Take the icon off the panel and give the name back.

        Best effort, like every other step of the daemon's teardown: this runs
        while Tersio is already on its way out, and a tidy-up that raised would
        leave the rest of the tidying undone.
        """
        if not self._started:
            logger.debug("the tray icon was never put on the panel; nothing to take off")
            return
        await self._take_down()

    async def _take_down(self) -> None:
        """Give back everything :meth:`start` claims, in the order it claimed it.

        Shared with the failure path inside :meth:`start`, so a half-finished
        start and a finished one are undone by the same code rather than by two
        that can disagree.  Every step announces its own failure and none of
        them stops the next.
        """
        for task in list(self._pending):
            task.cancel()
        watch, self._watch = self._watch, None
        if watch is not None:
            await watch.stop()
        for path in (ITEM_PATH, MENU_PATH):
            try:
                self._bus.unexport(path)  # type: ignore[attr-defined]
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "could not unexport %s cleanly: %s", path, exception_text(exc)
                )
        try:
            await self._bus.release_name(self._name)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "could not give up the tray icon's bus name: %s", exception_text(exc)
            )
        self._started = False


__all__ = [
    "CATEGORY",
    "CLICKED",
    "ITEM_INTERFACE",
    "ITEM_PATH",
    "MENU_INTERFACE",
    "MENU_PATH",
    "WATCHER_BUS",
    "WATCHER_PATH",
    "SniIcon",
    "group_properties",
    "handle_about_to_show",
    "handle_event",
    "item_bus_name",
    "item_properties",
    "menu_layout",
    "one_property",
    "tooltip_value",
]
