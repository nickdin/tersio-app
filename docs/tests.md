# Tests

```bash
.venv/bin/python -m pytest
```

A green run prints a count; measure it rather than trusting a number written here. It needs two system packages pip cannot install: `libportaudio2` (without it importing `sounddevice` fails) and `desktop-file-utils` (without it `tests/test_autostart.py` skips one test rather than failing). On Debian: `sudo apt install libportaudio2 desktop-file-utils`.

Nothing in the suite needs a microphone, a network connection, a Whisper model, an API key or a running desktop. The sound card, both Whisper models and all three cleanup roads (Anthropic, OpenRouter and your own server) are replaced with stubs, and the message bus, the portals, KWin and the notification service are faked at the bus. Two walls hold for every test, in `conftest.py`:

- **The secret store is empty.** No test reaches the real `org.freedesktop.secrets`, because that would read your own passwords.
- **The record is redirected.** Every test's log and audio land in its own temporary directory, never in `~/.local/state/tersio/`, which holds the text of what you said out loud and the recordings themselves.

A test that starts the daemon far enough also replaces the desktop detection and both drawing builders, so nothing in the suite imports the GTK drawing. Anything that genuinely needs hardware, a network, a key or a compositor is a hand-drive, not a test: for desktops, the list on [the desktops page](desktops.md).
