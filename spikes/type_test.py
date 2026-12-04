"""Spike 1 — can a program put text into whatever window is in front?

Route: the text goes on the Wayland clipboard with wl-copy, then Ctrl+V is
injected through the RemoteDesktop portal.  The portal asks KDE for consent
with a dialog, so this needs no root and no permanent permission — and only
two keys have to be synthesised, which keeps Swedish characters out of the
keyboard-layout problem entirely.
"""
from __future__ import annotations

import asyncio
import subprocess
import sys

from dbus_fast import Message
from portal import PORTAL_BUS, PORTAL_PATH, Portal, make_token, session_bus, v

KEYSYM_CONTROL_L = 0xFFE3
KEYSYM_V = 0x0076
PRESSED, RELEASED = 1, 0


async def main() -> int:
    text = sys.argv[1] if len(sys.argv) > 1 else "Dikta Linux spike — åäö ✓"
    delay = float(sys.argv[2]) if len(sys.argv) > 2 else 8.0

    subprocess.run(["wl-copy"], input=text.encode("utf-8"), check=True)
    print(f"clipboard now holds: {text!r}")

    bus = await session_bus()
    portal = Portal(bus)

    # The handle_token in the options must match the one the request path is
    # built from, so build it once and pass it to both.
    ht = make_token("rd")
    code, res = await portal.request(
        "org.freedesktop.portal.RemoteDesktop", "CreateSession", "a{sv}",
        [{"handle_token": v("s", ht),
          "session_handle_token": v("s", make_token("rdsess"))}],
        handle_token=ht,
    )
    if code != 0:
        print(f"CreateSession refused (code {code})")
        return 1
    session = res["session_handle"].value
    print(f"session: {session}")

    ht = make_token("rd")
    code, res = await portal.request(
        "org.freedesktop.portal.RemoteDesktop", "SelectDevices", "oa{sv}",
        [session, {"handle_token": v("s", ht), "types": v("u", 1)}],  # 1 = keyboard
        handle_token=ht,
    )
    if code != 0:
        print(f"SelectDevices refused (code {code})")
        return 1

    print("\n>>> KDE will now ask for permission to control input. Approve it. <<<\n")
    ht = make_token("rd")
    code, res = await portal.request(
        "org.freedesktop.portal.RemoteDesktop", "Start", "osa{sv}",
        [session, "", {"handle_token": v("s", ht)}],
        handle_token=ht,
    )
    if code != 0:
        print(f"Start refused (code {code}) — you cancelled, or KDE said no")
        return 1
    print(f"granted devices: {res.get('devices')}")

    print(f"\nClick into a text field now. Pasting in {delay:.0f} seconds...")
    await asyncio.sleep(delay)

    async def key(sym: int, state: int) -> None:
        reply = await bus.call(
            Message(destination=PORTAL_BUS, path=PORTAL_PATH,
                    interface="org.freedesktop.portal.RemoteDesktop",
                    member="NotifyKeyboardKeysym", signature="oa{sv}iu",
                    body=[session, {}, sym, state])
        )
        if reply.message_type.name == "ERROR":
            raise RuntimeError(f"NotifyKeyboardKeysym: {reply.error_name}: {reply.body}")

    await key(KEYSYM_CONTROL_L, PRESSED)
    await key(KEYSYM_V, PRESSED)
    await asyncio.sleep(0.05)
    await key(KEYSYM_V, RELEASED)
    await key(KEYSYM_CONTROL_L, RELEASED)
    print("Ctrl+V sent. Did the text land in the window you focused?")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
