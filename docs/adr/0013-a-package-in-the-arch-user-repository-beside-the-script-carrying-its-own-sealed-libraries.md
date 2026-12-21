# ADR-0013 — A package in the Arch User Repository beside the script, carrying its own sealed libraries

- **Status:** accepted; amended 2026-12-21 (see the *Amendment* at the end).
- **Date:** 2026-12-02
- **Decided under:** #150, *A package for Omarchy's repositories*, grilled with Nicklas (grill-with-docs). Reverses [ADR-0009](0009-tersio-installs-from-its-source-folder-with-one-script-and-never-reaches-past-it.md)'s *No package at 0.x*; everything else in ADR-0009 stands.

## The question

ADR-0009 put Tersio onto a machine through a source folder and one script, and deferred a package "for the day someone other than Nicklas wants it". On 2026-10-31 Nicklas decided he wants one, as the last of the efforts after #31, #147 and #144, so it ships everything those built. All three closed by 2026-12-01. Three things had to be decided that a later reader could reasonably undo: which package, where its Python libraries come from, and what becomes of the script.

## The decision

**Tersio gets a package in the Arch User Repository (AUR), named `tersio`, maintained by Nicklas.** An Arch or Omarchy user installs it with one command (`yay -S tersio`), and the system's ordinary updates bring new versions. Getting Tersio into Omarchy's own install menu is not part of this: only Omarchy decides what Omarchy ships. The package's recipe points at a numbered release tag of the public copy, `nickdin/tersio-app`, and updating the recipe is a step of every release in `docs/releasing.md`: a release is not finished until the AUR carries the new version. *(Amended 2026-12-21: not while the package has never been published. See the* Amendment *at the end.)*

**The package carries its own sealed copy of the libraries Tersio is tested with, never Arch's shared ones.** On 2026-12-02 three of Tersio's libraries were not in Arch itself, only in the AUR (`python-faster-whisper`, `python-ctranslate2`, `python-sounddevice`), so the speech engine would be compiled from source on every user's machine; and Arch's cleanup library (`python-anthropic` 2.15.0) was a major version past the one Tersio is measured on (0.124.0). Built on Arch's copies, Tersio would run on whatever versions Arch shipped that week, and an update could break dictation silently. The sealed copy breaks too, about once a year, when Arch moves to a new Python version — but loudly: the `tersio` command checks the Python version before anything else runs and, when it moved, raises a desktop notification and prints one line telling the user to run `yay -S tersio` again. Nicklas then bumps the recipe within days so ordinary updates rebuild it for everyone.

**The script stays, beside the package, and neither replaces the other.** The source folder is still what lets a careful user read exactly what leaves their machine, and it is the only road on Debian and every other system. The README names both. KDE Plasma on Arch gets the same package at its current *should work* tier (ADR-0008).

**A package places files for the whole machine; the per-user half is one command.** After installing, the user runs `tersio install` once: it does what `./install.sh` does from the login entry onward — registers Tersio with the desktop, downloads the Whisper models while the user watches, runs setup, prints the hotkey lines and starts Tersio. Run again it is the check; `tersio install --remove` undoes it and keeps the record and the settings. Nothing starts for every user of the machine on its own. ADR-0009's four lines hold on this road too: no administrator password beyond the package manager's own, no write into the Hyprland configuration, no update check by Tersio, no deletion of the record.

**Only one road starts Tersio at login.** `tersio install` refuses, as `./install.sh` already does, to replace a login entry another road wrote, and names `--force`; whichever road last ran with `--force` owns the entry, and neither quietly takes over from the other.

**Tersio names the command of the road that started it.** The *cleanup off* card, the tray menu and every other message that names setup say `tersio setup` on the package road and `./run.sh setup` on the script road.

**An update never restarts a running Tersio.** The package prints one line after an upgrade, saying to restart Tersio for the new version; a system update reaching into a logged-in session is not a package's business. The tray already shows the running version. The script road has the same gap after a `git pull`.

**The package is published only after a hand-drive on the laptop passes**: built, installed, `tersio install --force`, dictated, restarted and removed, after which `./install.sh --force` from the clone puts the clone back as what starts at login.

## What was rejected

- **Arch's own shared libraries**, the way the packaging convention and AUR reviewers prefer. Compiling the speech engine from source on every machine, and running on library versions nobody measured, with breakage that arrives silently through an ordinary update.
- **The package replacing the script.** The source folder is the readable road and the only one off Arch.
- **A package that starts Tersio for every user at login** (an entry in the system's autostart folder). Every account on the machine would start a dictation tool nobody set up, and a package still cannot store a key or download models for a user.
- **Restarting Tersio after an update.** A package reaching into a running session.
- **Getting into Omarchy's own install menu.** Not Tersio's decision.
- **Waiting for a stranger to ask.** On 2026-12-02 the public copy was two days old with no stars and no issues; Nicklas had already decided on 2026-10-31 that he wants the package.

## Consequences

- The work splits into tickets: the recipe with its sealed copy; the `tersio` command with its Python-version check and `tersio install`; messages naming the road's command; the release step and the README's two roads; the laptop hand-drive; the first publish.
- `docs/releasing.md` gains the AUR step, and with it a second place a release can lag. AUR users can flag the package out of date, which is the signal that it did.
- Nicklas needs an AUR account, under the username `nickdin`, registered to an address of its own that he uses for nothing else, with that address hidden, and an SSH key the publishing machine holds. The recipe's commits carry GitHub's no-reply address for the account, the public identity the release rulebook names from #466 on, never a personal address.
- #466 lands first: the public copy's first release was made under Nicklas's login address, and the recipe points at that copy's tags.
- The glossary gains **Package**, and **Install** names both roads.

## Amendment, 2026-12-21: a release does not wait for the AUR

The first upload to the AUR (#472) is blocked: it needs an AUR account, and registration was closed when the package was ready, with no date for when an account can be had. Holding every release until then would keep the public copy at v0.1.0 for an unknown time. So **until the package has been published once, a release is finished when the public copy carries the tag and its GitHub release; the AUR step is skipped**, and the README says the package is not in the AUR yet and points at the source folder. The first upload brings the AUR step back for every release after it, and removes the README's notice in the same sitting (`docs/releasing.md` step 6). Decided by Nicklas, 2026-12-21.
