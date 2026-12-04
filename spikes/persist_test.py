"""Spike 3 — is the permission to type asked for once, or every time?

The portal can hand back a token that means "this program was allowed before".
The program saves it, and on the next run passes it back; if the desktop honours
it, no dialog appears.  This decides something real about the design: a tool
that asks every morning is a different tool from one that asks once.

Run it twice.  The first run may show a dialog; the second must not.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from portal import Portal, make_token, session_bus, v

TOKEN_FILE = Path(__file__).with_name("restore-token.txt")
PERSIST_UNTIL_REVOKED = 2


async def main() -> int:
    saved = TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else ""
    print(f"saved token from a previous run: {'yes' if saved else 'none'}")

    bus = await session_bus()
    portal = Portal(bus)

    ht = make_token("rd")
    code, res = await portal.request(
        "org.freedesktop.portal.RemoteDesktop", "CreateSession", "a{sv}",
        [{"handle_token": v("s", ht), "session_handle_token": v("s", make_token("rdsess"))}],
        handle_token=ht,
    )
    if code != 0:
        print(f"CreateSession refused (code {code})")
        return 1
    session = res["session_handle"].value

    ht = make_token("rd")
    code, _ = await portal.request(
        "org.freedesktop.portal.RemoteDesktop", "SelectDevices", "oa{sv}",
        [session, {"handle_token": v("s", ht), "types": v("u", 1),
                   "persist_mode": v("u", PERSIST_UNTIL_REVOKED),
                   **({"restore_token": v("s", saved)} if saved else {})}],
        handle_token=ht,
    )
    if code != 0:
        print(f"SelectDevices refused (code {code})")
        return 1

    print("asking to start — a dialog here means the permission was NOT remembered")
    ht = make_token("rd")
    code, res = await portal.request(
        "org.freedesktop.portal.RemoteDesktop", "Start", "osa{sv}",
        [session, "", {"handle_token": v("s", ht)}],
        handle_token=ht, timeout=60.0,
    )
    if code != 0:
        print(f"Start refused (code {code})")
        return 1

    token = res.get("restore_token")
    if token is not None:
        TOKEN_FILE.write_text(token.value, encoding="utf-8")
        print(f"granted, and a restore token was returned and saved ({len(token.value)} chars)")
    else:
        print("granted, but NO restore token came back — this desktop will ask every time")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
