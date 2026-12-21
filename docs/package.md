# The package's layout

What the Arch package puts on a machine, where, and how the two scripts that run Tersio find it. Written for the recipe (#469) and for the messages that name a road's command (#467). The decision behind it is [ADR-0013](adr/0013-a-package-in-the-arch-user-repository-beside-the-script-carrying-its-own-sealed-libraries.md); the command is #468.

## The layout

Arch's convention: a program's private files under `/usr/lib/<name>`, its command in `/usr/bin`.

```
/usr/bin/tersio                  the command: a copy of packaging/tersio, executable
/usr/lib/tersio/
    PACKAGE                      the marker (see below); the recipe writes the version into it
    venv/                        the sealed copy: the libraries requirements.txt names
    app/                         the program, a copy of the release's files:
        tersio/                      the Python package (python -m tersio runs from here)
        run.sh  install.sh           the two scripts, unchanged
        autostart/                   the login-entry template and autostart/earlier/
        docs/design/assets/logos/tersio-app-icon.svg    the app icon install.sh copies
        requirements.txt             what the sealed copy was built from
/usr/share/applications/io.github.nickdin.Tersio.desktop    the menu entry, Exec=tersio
/usr/share/icons/hicolor/scalable/apps/io.github.nickdin.Tersio.svg    the app icon, for the menu and the portal
/usr/share/licenses/tersio/LICENSE    the licence, where Arch keeps them
```

The `docs/` folder, `tests/`, `tools/` and the rest of the repository are not shipped. The recipe copies exactly the entries above (the app icon keeps its path inside `app/`, because `install.sh` reads it there).

**The sealed copy lives at `/usr/lib/tersio/venv`.** A virtual environment records its own path, so the recipe builds it in `$srcdir/venv` and, in `package()`, rewrites that path to the final one in every text file of the copy, `site-packages` included, then fails the build if the build folder is still named anywhere in the package. It is built from a copy of `requirements.txt` without `pytest` (what `app/requirements.txt` holds is the file as released) with the system's `python3`, and the recipe links the system's `gi` and `cairo` into it the way `install.sh` step 3 does, because `python-gobject` and `python-cairo` come from Arch and the sealed copy keeps `include-system-site-packages = false`. `tersio install` checks that the sign and the box can draw (the `gtk4-layer-shell` and `cairo` probes of `install.sh`) and stops with exit 3 naming `yay -S tersio` when they cannot.

System packages the recipe must depend on (from `install.sh`'s `ARCH_PACKAGES`): `python-gobject python-cairo gtk4-layer-shell wl-clipboard portaudio`.

## What each file does

**`/usr/bin/tersio`** holds no logic. It names the sealed copy, then hands over:

- `tersio install` first asks `run.sh` whether the sealed copy still runs, then runs `install.sh`.
- every other word (`setup`, `clean`, `prompt`, or none) runs `run.sh`, which checks the same thing and starts Tersio.

`TERSIO_LIB_DIR` moves `/usr/lib/tersio` for one run; the tests set it, nothing else does.

**The check** is the one `./run.sh` already makes (#330): the sealed copy is stale when its interpreter does not run, or runs a major.minor other than the one `venv/pyvenv.cfg` records. Arch replaces the system Python in place about once a year. Then nothing starts, a card is raised on the desktop and a line is printed, both saying `Run yay -S tersio to rebuild it.` The code exists once, in `run.sh`; the command reaches it through three environment variables:

| variable | set by | meaning |
|---|---|---|
| `TERSIO_SEALED_ENVIRONMENT` | `tersio` | the package's environment; its presence is what makes `run.sh` and `install.sh` take the package road |
| `TERSIO_REBUILD_COMMAND` | `tersio` | what to tell the user to run: `yay -S tersio` |
| `TERSIO_CHECK_ONLY` | `tersio`, for `install` only | `run.sh` makes its checks and stops with the answer |

`install.sh` also reads `TERSIO_COMMAND`, the absolute path of the `tersio` that ran it, which it uses to run setup and to start Tersio. None of the four is set on the script road, and then both scripts behave exactly as before.

**On the package road `install.sh` skips three steps** that are the package's own work (the system packages, the environment, the GTK links), and keeps the rest: the login entry and the applications-directory copy, both named `io.github.nickdin.Tersio.desktop` and both with `Exec=tersio`; the models; setup unless done; the hotkey lines; the start unless one is running. It refuses a login entry another road wrote (one whose `Exec` is a clone's `run.sh`) and names `--force`. `--remove` takes out the entries, the icon and the stored secrets and keeps the record and the settings.

## How a running Tersio tells it came from the package

**By where its code sits** (`tersio/road.py`): the Python package is at `<root>/app/tersio/`, and `<root>/PACKAGE` exists. `tersio.road.package_root()` returns `<root>` then, and `started_from_package()` is the question.

**Unknown is not package.** Any reading that does not find both the `app` folder and the marker answers *not the package*, and the messages then name the script road's commands. It is decided from the code's own location, never from an environment variable or the name Tersio was started by: a variable can be inherited into a clone's session, and a login entry's `Exec` is not what the user typed. `tersio/road.py` is the only place that knows the layout above; #467 asks it, and no message repeats it.

`tersio/road.py` also holds the road's other words: the sentence the sign, the box and the profile window end on when they cannot draw (on this road `yay -S tersio`, never a promise that `tersio install` links anything), the remedy a "library not installed" message ends on (`missing_library_remedy`: on a clone the `pip install -r requirements.txt` line, on this road the rebuild `yay -S tersio`), and the way to run a Tersio module (`cd /usr/lib/tersio/app && /usr/lib/tersio/venv/bin/python -m <module>`, where a clone says `.venv/bin/python -m <module>`).

The recipe writes the marker; without it a package install is read as a clone, and every message names `./run.sh setup`. Finding the marker is all the road check needs, so it may hold any content; its text is also the version the tray shows, `v` followed by the text (`tersio.road.package_version`, `tersio.version.installed_description`). An empty or unreadable marker gives `unversioned` in the tray and a line in the log.

## What the package does not do

It never starts Tersio at login for every user (nothing in the system's autostart folder), never asks for an administrator password beyond the package manager's own, never writes into the Hyprland configuration, never checks for a new version, and never deletes the record (ADR-0009's four lines, which ADR-0013 keeps).
