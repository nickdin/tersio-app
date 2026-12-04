# ADR-0009 — Tersio installs from its source folder with one script, and the script never reaches past it

- **Status:** accepted
- **Date:** 2026-09-25
- **Decided under:** the wayfinder map #116, ticket *How Tersio gets onto a machine and set up* (#124). Answers the question [ADR-0005](0005-tersio-connects-out-for-two-reasons-only.md) left open (how a user gets new versions with no update check), the one [ADR-0007](0007-the-engine-is-the-users-choice-three-roads-one-measured.md) handed over (how a stranger picks an engine and types an address), and inherits [ADR-0008](0008-desktops-are-named-by-who-drives-them.md)'s Hyprland as the one road written for a stranger.

## The question

Getting Tersio onto a machine on 2026-09-25 was seven hand steps: clone the repository, run `./setup-venv.sh`, install four system packages by name, run `./install-autostart.sh --applications`, paste one hotkey line per shortcut into `~/.config/hypr/bindings.lua`, run `./run.sh set-key` in a terminal, and edit `~/.config/tersio/config.json` by hand for everything else. The first start then downloaded about 2 GB of Whisper models with no terminal to watch it in, and on Omarchy with a log that goes nowhere (issue #114). Omarchy's own dictation tool is one click from a menu and a system service. Tersio is published for strangers ([ADR-0004](0004-tersio-is-published-under-mit-for-strangers.md)), so the install had to be decided rather than inherited: a package, a script, a first-run screen, a settings window, and which of the hand steps must go.

## The decision

**A stranger clones the repository and runs one script, `./install.sh`, which takes them from download to a running Tersio in one sitting.** It builds the Python environment, checks the system packages, registers Tersio with the desktop where the session starts it and where the hotkey portal looks it up, downloads the Whisper models the configuration names while the user watches, runs the setup command, prints the hotkey lines for the user to paste, and starts Tersio. From the next login the desktop entry starts it. **The script is also the check**: run again at any time it prints what it found and what it did, and changes nothing that is already right. Run with `--remove` it undoes the login entry, the portal registration and the stored secrets, and leaves the record and the settings on disk, saying where they are.

**Engine, key, address and password are set by one terminal command that asks questions, `./run.sh setup`**, which stores each answer where it belongs — the engine and model in the configuration file, the key or the own-server password in the desktop secret store. It replaces `./run.sh set-key`, and the tray's *cleanup off* line names it. It asks about the engine and its secret and nothing more: the language list defaults to *every language allowed*, which works for everyone, and the rest — languages, Whisper models, microphone, profile dials, pasting, hotkey names — stays a documented hand edit in `config.json` until Tersio has a window of its own.

**The script stops at four lines it does not cross.**

1. **It never asks for the administrator password.** The graphics packages come from the operating system, so when one is missing the script stops, prints the exact install command for Arch and for Debian, and asks to be run again afterwards.
2. **It never writes into the user's Hyprland configuration.** The hotkey lines are printed and the user pastes them, the way Omarchy itself binds keys. What makes the hand step honest is that a Tersio starting without them says so where the user can see it — a card and the tray, not only the log.
3. **It never checks for a new version, and neither does Tersio.** Every version is a numbered git tag, the README says the two commands (pull, then run the script again), and the tray menu shows the version that is running. To learn a new one exists the user watches the repository on GitHub.
4. **It never deletes the user's dictations.** `~/.local/state/tersio/` is the mirror's data and the one thing that cannot be re-made.

**No package at 0.x.** The user Tersio is for already lives in a terminal, the source folder is what lets them read what leaves their machine, and a source folder plus one script costs nothing that is not already built. A package for Omarchy's repositories is fog on the map, for the day someone other than Nicklas wants it. *Reversed 2026-12-02 by [ADR-0013](0013-a-package-in-the-arch-user-repository-beside-the-script-carrying-its-own-sealed-libraries.md): a package in the Arch User Repository now stands beside the script.*

## What was rejected

- **A package the system installs** (the Arch user repository, the way Omarchy installs Voxtype). One command and system updates, for packaging work up front, a maintainer keeping it current, and a Python program with pinned libraries that the packaging convention fights. Deferred, not refused.
- **A one-line install from the web** (`curl … | sh`). The road people distrust most, and it still ends in a source folder.
- **A first-run window or the settings window** for the engine and key. Nicest, and it is the window Nicklas called *later, not a priority* on 2026-09-19; the terminal command costs nothing the stranger does not already have open.
- **Editing the configuration file for the engine and keeping `set-key` for secrets.** Two places to touch, and the file is where a typo already makes Tersio silently absent at login (issue #108).
- **Appending the hotkey lines to the user's bindings file.** One step less, and a program editing the file that holds every keyboard shortcut is what a careful stranger will not want.
- **Running the package install with `sudo` inside the script.** One step less; a script from a downloaded folder asking for root is where trust stops.
- **A tray line saying a newer version exists.** A connection Tersio makes on its own, which ADR-0005 forbids.
- **Two commands, install then setup.** Cleaner to explain, one more thing to forget; a stranger who dictates once before closing the terminal is a stranger who comes back.
- **A separate read-only check command.** A second name to remember for what the rerunnable script already does.
- **Asking about languages, or about everything, in setup.** The default language list already works; fewer questions is what makes people finish.
- **Removal that takes everything.** The record is the user's.

## Consequences

- `setup-venv.sh` and `install-autostart.sh` fold into `install.sh`; `run.sh` stays, because the autostart entry names it and its file name decides the desktop identity (issue #5). `set-key` becomes `setup`, and every message that names `set-key` — the tray menu, the *cleanup off* card, `CleanupUnavailable.remedy` — names `setup` instead.
- Setup writes the engine and model fields of `config.json` itself, so those two fields leave the class of hand edits issue #108 is about; the fields that stay hand-edited are the ones that bug still has to cover.
- The model download at install is the one connection made without a key press, announced on the terminal; a model missing at a later start is still fetched and announced on a card, never silently. ADR-0005's *announced* now has two places, and a log line alone no longer counts as one of them.
- Missing hotkey lines at start-up reach the user as a card and in the tray. That does not depend on issue #114's log, but #114 stays open: the cards are for the user, the log is for the person diagnosing.
- Versions are git tags from the first published one, and the tray shows the running version; Tersio has no version anywhere today, so the first tag is part of the build.
- The desktops page (`docs/desktops.md`, ADR-0008) is written by the ticket that builds the install, and its first Hyprland entry is a hand-drive of that page's list on the laptop, walked with the new script.
- The README's install section describes one script and one command; *What is Tersio, in one sentence — and what does the README say?* (#125) writes it.
- A package for Omarchy's repositories and Tersio's own window carry the parts left out; both are on the map's *Not yet specified*.

## Amendment — 2026-10-21, issue #257: setup also asks which languages you speak

Setup asks one more question, last, on every road: the languages you speak, as Whisper's two-letter codes (`sv en`). The answer is written to `allowed_languages` in the same write as the engine and model. This reverses the sentence above that setup asks "about the engine and its secret and nothing more", the rejected alternative *Asking about languages, or about everything, in setup*, and spec #129's stories 13 and 58.

Why: the default, every language allowed, does not work for everyone. On 2026-10-03, with the list empty, three short Swedish dictations on the laptop were heard as Finnish, Spanish and Finnish, and the text did not catch the Swedish; with `["sv", "en"]` set, the same speech came back as Swedish (issue #257; the same shape with English as the wrong language is on #34). A stranger meets that first and has to find `docs/settings.md` to learn the setting exists.

What stays: an empty answer keeps what is there, so a user who skips the question gets today's behaviour, and setup cannot clear a saved list back to every language — that is a hand edit (`"allowed_languages": []`), and the question says so. The check that refuses a code Whisper does not know is the router's own (`tersio.route.check_languages`), so setup refuses at the prompt what start-up would refuse. The Whisper models, the microphone, the dials, pasting and the hotkey names are still hand edits.
