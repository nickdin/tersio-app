# The secret store

Tersio has no key field anywhere, and no key in any file in this repository. The cleanup API key lives in the desktop's own secret store, `org.freedesktop.secrets`, the service that already holds the rest of your passwords, and Tersio reads it there whenever a cleaned dictation needs one. The decision, and what it rejected, is [ADR-0002](adr/0002-the-cleanup-key-leaves-proton-pass-for-the-desktop-secret-store.md).

## Storing it

`./install.sh` runs this step for you. By hand, once per machine:

```bash
./run.sh setup      # asks for the engine, then the key, shows nothing
```

`setup` is the one thing in Tersio that stores a secret, and `./install.sh --remove` the one that deletes one. It does not echo what you type, it refuses anything that is not shaped like an API key, and it tells you which keyring the key went into so you can find or delete it later. It stores the key under `Tersio cleanup API key (ANTHROPIC_API_KEY)`. The engine, and for `own-server` its address and optional password, are asked for too ([ADR-0007](adr/0007-the-engine-is-the-users-choice-three-roads-one-measured.md), [ADR-0009](adr/0009-tersio-installs-from-its-source-folder-with-one-script-and-never-reaches-past-it.md)).

**A key stored while Tersio is running is used by the next cleaned dictation. There is no restart.** That is the whole reason the key lives here: the secret store answers a running process at any time, which an environment variable cannot.

**`ANTHROPIC_API_KEY` in the environment still wins**, and is checked first. `ANTHROPIC_API_KEY=… ./run.sh clean "…"` works, and a container has an obvious way in.

**Start Tersio through `./run.sh`, never as `python -m tersio` directly.** The package is not installed into the virtual environment, so `python -m tersio` from anywhere else cannot find itself.

## With no key

Raw dictation needs no key and no network, so it works as usual. The cleaned key delivers **nothing** and tells you to run `./run.sh setup`. It never quietly hands you raw text instead: raw text from the key you asked to clean with is the silent failure this arrangement exists to prevent.

Tersio says so in two places, and both are kept. A notification card arrives once at start-up carrying the diagnosis and does not go away by itself. The **tray icon turns into a warning triangle** and stays that way: the card is gone long before you next press the cleaned key, and the icon is what is still there an hour later. Hovering the icon says what to do, and its menu carries the same sentence on a greyed-out line. Store a key and the icon corrects itself on the next cleaned dictation or the next time you open its menu, whichever comes first. The check happens before either Whisper model loads, so a typo costs a second rather than twenty.

**Two ways of having no key need different fixes.** Nothing stored yet is fixed by `./run.sh setup`. A keyring that is locked or absent is fixed on the desktop: `setup` would write into the same locked store and fail the same way, so Tersio tells you to unlock it instead.

## What it costs

On a desktop whose keyring has no password (Omarchy ships one that way on purpose) the key is stored unencrypted on disk, which is less protection than a password manager gave it. That was accepted knowingly, because an API key spends money; it does not read your mail or unlock your machine.

**`~/.config/tersio/secrets.env` is no longer read.** If an older Tersio left one, it does nothing. Deleting it is safe, and so is leaving it.
