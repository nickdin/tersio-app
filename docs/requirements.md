# Requirements

`./install.sh` checks the system packages that are installed with the package manager before it writes anything: `wl-clipboard`, PortAudio, GTK's Python bindings and `gtk4-layer-shell`, plus `python3-venv` on Debian. If one is missing it stops and prints the exact command for Arch and for Debian. It does not check `pipewire-alsa` or the secret store, and on a machine with neither `pacman` nor `dpkg-query` it checks no package and only prints what Tersio needs. It does not check that `python3` is 3.11 or newer. The only Python checks it makes are that the environment's own interpreter still runs and matches the version `.venv/pyvenv.cfg` records, and that the environment's version is the system `python3`'s, which is what the GTK bindings it links were built for. It never asks for the administrator's password. Run it again after installing; it changes nothing that is already right. Exit code 3 means a system package is missing or Tersio would dictate without the sign and the box. After a system Python upgrade Tersio says so on screen at login instead of starting, and `./install.sh` repairs it: it moves the old `.venv` aside as `.venv.python<version>`, builds a new one and names the old folder as safe to delete.

- **A Wayland desktop Tersio has a road for.** Which, and how far each is trusted, is [the desktops page](desktops.md).
- **Python 3.11 or newer**, as `python3`: there is no `python` on Debian. The install script builds `.venv` with the system's `python3` and installs `requirements.txt` into it.
- **`wl-clipboard`** (the `wl-copy` command).
- **PortAudio**: `libportaudio2` on Debian, `portaudio` on Arch. It is what `sounddevice` talks to the microphone through.
- **`pipewire-alsa`** is **recommended, and no longer required by Tersio itself.** It puts a converting `default` device in front of the sound card, and it lets more than one program hold the microphone at once.

  The rate half of that used to be a hard requirement: Tersio asked for the 16 000 samples a second Whisper needs, and every dictation on a 48 kHz-only microphone died with `Invalid sample rate [PaErrorCode -9997]`. Since GitHub issue #6, Tersio asks the microphone what rate it will run at, records at that, and converts to 16 000 itself.

  **The sharing half stands.** Without `pipewire-alsa`, PortAudio talks to the bare hardware, and a microphone the hardware has given to a video call is a microphone Tersio cannot open at all: dictation is blocked outright for as long as the call lasts. Check with `arecord -L`: a list with no `default` and no `pipewire` entry means it is missing.

  `UNVERIFIED:` nobody has dictated with the package removed. What is measured is that the conversion works and that a card refusing 16 kHz is opened at its own rate instead, both against a fake sound card in `tests/test_audio.py` and `tests/test_resample.py`. Whether the whole path holds on bare ALSA is a hand-drive nobody has done.
- **A running desktop secret store** (`org.freedesktop.secrets`), for cleaned mode: GNOME Keyring, KWallet or whatever your desktop provides. Almost every desktop already runs one. See [the secret store](secret-store.md).
- **GTK's Python bindings and `gtk4-layer-shell`**, for the sign that appears while a dictation is in flight and for the box the finished text goes into. On Debian: `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-gtk4layershell-1.0` and `libgtk4-layer-shell0`. On Arch: `python-gobject` and `gtk4-layer-shell`. `python3-venv` is on the Debian list too, for the environment itself.

  Without them Tersio still starts and dictates, and every finished dictation goes to the clipboard with a card telling you to press `Ctrl+V`; one line in the log says why. None of them arrives with `pip install`, and the virtual environment has to be able to see them, which a venv built with `python3 -m venv` cannot do by default. `./install.sh` links the system's GTK bindings into the environment and checks that the layer-shell library loads. Why these need a Wayland protocol of their own rather than ordinary windows is in `tersio/desktop/layershell.py`.

To run the test suite you also need `desktop-file-utils`; see [tests](tests.md).
