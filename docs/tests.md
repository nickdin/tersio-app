# Tests

```bash
.venv/bin/python -m pytest
```

A green run prints a count; measure it rather than trusting a number written here. It needs two system packages pip cannot install: `libportaudio2` (without it importing `sounddevice` fails) and `desktop-file-utils` (without it `tests/test_autostart.py` skips one test rather than failing). On Debian: `sudo apt install libportaudio2 desktop-file-utils`.

Two files, `tests/test_history_play_failure_width.py` and `tests/test_history_recording_gone_width.py`, measure the History's rows with the real GTK 4 on a virtual display. They need `xvfb-run` (Debian's `xvfb`, Arch's `xorg-server-xvfb`), the GTK, Cairo and layer-shell packages on [the requirements page](requirements.md), and a `/usr/bin/python3` of the same version as the environment's. Where one is missing the two files' tests are skipped, and the reason names it.

Nothing in the suite needs a microphone, a network connection, a Whisper model, an API key or a running desktop. The sound card, both Whisper models and all three cleanup roads (Anthropic, OpenRouter and your own server) are replaced with stubs, and the message bus, the portals, KWin and the notification service are faked at the bus. Two walls hold for every test, in `conftest.py`:

- **The secret store is empty.** No test reaches the real `org.freedesktop.secrets`, because that would read your own passwords.
- **The record is redirected.** Every test's log and audio land in its own temporary directory, never in `~/.local/state/tersio/`, which holds the text of what you said out loud and the recordings themselves.

A test that starts the daemon far enough also replaces the desktop detection and both drawing builders, so nothing in the test process imports the GTK drawing. The one file that uses the real GTK does it in a process of its own, on the virtual display, with no window and no way to your own display or message bus. Anything that genuinely needs hardware, a network, a key or a compositor is a hand-drive, not a test: for desktops, the list on [the desktops page](desktops.md).
