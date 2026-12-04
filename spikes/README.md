# Spikes

Throwaway programs written to answer one question each, kept because the answer
is load-bearing and the code is the evidence for it. They are not part of
Tersio and nothing imports them.

Run them from this directory with a virtual environment that has `dbus-fast`
installed. Each one interacts with you — a permission dialog, a key to press —
so none of them can run unattended.

| File | Question it answered | Answer |
|---|---|---|
| `portal.py` | — | shared helper: the portals answer asynchronously, and this waits for the answer |
| `type_test.py` | Can a program put text into whatever window is in front? | yes, via clipboard + Ctrl+V through the RemoteDesktop portal |
| `hotkey_test.py` | Can a program claim Ctrl+Space system-wide, and does it see the release? | yes to both, via the GlobalShortcuts portal |
| `persist_test.py` | Is the permission to type asked for once, or every time? | once — the desktop hands back a token that re-grants it silently |

`docs/wayland-input.md` records what they measured, and is the document to read
first — these are here so the measurements can be repeated, not so they can be
read instead.
