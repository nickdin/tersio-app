"""Spike 2 — can a program claim a key combination system-wide?

Route: the GlobalShortcuts portal.  The program asks KDE for a shortcut by
name, KDE shows the user what is being asked for, and from then on the key
combination is delivered to this program no matter which window has focus.
No config file is edited and no session restart is needed.

The combination asked for is Ctrl+Space, which is Dikta's own gesture on
Windows -- so this also answers whether KDE will hand that particular
combination over, and whether it stops reaching the focused application.
"""
from __future__ import annotations

import asyncio
import sys

from dbus_fast import Message, MessageType
from portal import Portal, make_token, session_bus, v

INTERFACE = "org.freedesktop.portal.GlobalShortcuts"
SHORTCUT_ID = "start-dictation"


async def main() -> int:
    trigger = sys.argv[1] if len(sys.argv) > 1 else "CTRL+SPACE"

    bus = await session_bus()
    portal = Portal(bus)

    presses = 0

    def on_signal(msg: Message):
        nonlocal presses
        if msg.message_type is MessageType.SIGNAL and msg.interface == INTERFACE:
            if msg.member == "Activated":
                presses += 1
                print(f"  [{presses}] pressed   (shortcut {msg.body[1]!r})", flush=True)
            elif msg.member == "Deactivated":
                print(f"      released  (shortcut {msg.body[1]!r})", flush=True)
        return None

    bus.add_message_handler(on_signal)
    await bus.call(
        Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus", member="AddMatch", signature="s",
                body=[f"type='signal',interface='{INTERFACE}'"])
    )

    ht = make_token("gs")
    code, res = await portal.request(
        INTERFACE, "CreateSession", "a{sv}",
        [{"handle_token": v("s", ht), "session_handle_token": v("s", make_token("gssess"))}],
        handle_token=ht,
    )
    if code != 0:
        print(f"CreateSession refused (code {code})")
        return 1
    session = res["session_handle"].value
    print(f"session: {session}")

    print(f"\n>>> KDE may ask you to confirm the shortcut {trigger}. Approve it. <<<\n")
    ht = make_token("gs")
    code, res = await portal.request(
        INTERFACE, "BindShortcuts", "oa(sa{sv})sa{sv}",
        [session,
         [(SHORTCUT_ID, {"description": v("s", "Start dictation (spike)"),
                         "preferred_trigger": v("s", trigger)})],
         "",
         {"handle_token": v("s", ht)}],
        handle_token=ht,
    )
    if code != 0:
        print(f"BindShortcuts refused (code {code})")
        return 1
    for sid, meta in res.get("shortcuts", v("a(sa{sv})", [])).value:
        got = meta.get("trigger_description")
        print(f"bound: {sid!r} -> {got.value if got else '(no trigger reported)'}")

    print(f"\nPress {trigger} in any window. 60 seconds. Ctrl+C to stop early.")
    await asyncio.sleep(60)
    print(f"\n--- {presses} press(es) received ---")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
