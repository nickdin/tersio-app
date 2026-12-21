# ADR-0016 — The window shows the engine and the hotkeys and changes neither; a setting applies as it is changed

- **Status:** accepted
- **Date:** 2026-12-14
- **Decided under:** #695, *which settings get a place in the window*, grilled with Nicklas (grill-with-docs).

## The decision

The window's **Settings** part (GLOSSARY.md § Settings) changes the app-wide settings somebody in their first weeks would want to change: the languages, the paste switch, the sounds and the microphone. Two groups are **shown and never changed** there, and a later reader will want to "finish the job" by making them editable. Don't:

- **The hotkeys.** The `hotkey_*` values in `config.json` are only the key each shortcut asks for the first time it is registered; after that the desktop owns the key, and changing the value changes nothing (`tersio/config.py`, `docs/wayland-input.md`). A field that edits them would look like it worked and do nothing. The window shows each hotkey, the key it really holds where that can be read, and where the desktop changes it (System Settings → Shortcuts on KDE, the user's own config on Hyprland).
- **The cleanup engine, its model and its address.** Choosing them decides who receives the dictated text (ADR-0005), and choosing one means storing its key, which only the setup command does (ADR-0002). An editable engine in the window would make it a second place that handles secrets. The window shows the engine and model in use, and a *Change engine…* button **starts the setup command in a terminal**: setup asks its questions there and stores the key, so the window still never holds a secret. The tray's line for cleanup off becomes *Set up cleanup…* and does the same; until now that line was greyed out because a second writer of secrets falls behind (`docs/internals/tray.md`), and starting the one writer is not a second. Where no terminal can be opened, both say so and give the command to copy, never failing silently. Opening a terminal differs per desktop, so it lives in `tersio/desktop/` (ADR-0003).

**A setting in Settings applies the moment it is changed, with no Save button.** ADR-0012 gave the profile editor a Save button so that a half-typed addition never reaches a dictation started meanwhile. Settings holds switches, ticks and choices from a list, none of which can be half done, so the reason does not carry over. A write that fails is said beside the setting. The change applies from the next dictation, as ADR-0012 promised for the settings once the window covers them; a setting that cannot says "takes effect when Tersio restarts" beside it.

## Considered options

- **Hotkeys editable in the window, rebinding through the desktop.** On KDE a rebind goes through `BindShortcuts`, which must bind every shortcut at once and opens KDE's own Shortcuts window each time (CLAUDE.md § Traps); on Hyprland Tersio never writes the user's config (ADR-0009). Either way the desktop's own screen is the honest place.
- **The engine chosen in the window, the key typed there too.** Rejected for the second secret-handling surface; setup stays the one road.
- **The engine shown with the command named, and nothing to press.** The first answer in the grilling; Nicklas reversed it the same day, because a user changing engine should not have to find a terminal and the source folder themselves.
- **A Save button like the profile editor's.** Rejected as above; it would add an unsaved-changes question for edits that cannot be unfinished.
