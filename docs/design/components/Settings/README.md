# Settings

The window's third part, **Settings**: the app-wide choices that belong to no profile. It sits beside Profiles and History in the same ordinary desktop window and follows the user's GTK theme, as the ProfileWindow card says. Tersio styles it only lightly.

**Status:** designed here, not yet in the app (issue #697 draws it, issue #698 builds it). Nicklas approves the look before #698 starts. What the part is for, what it changes and what it only shows: `GLOSSARY.md` § Settings and ADR-0016. The words in this card are fixed words: restyle them, don't reword them.

## Layout

The part with the cleanup working, a microphone present and nothing wrong:

```
┌ Tersio — Profiles ───────────────────────────────┐
│ ⚠ warning line, only when there is one           │
│ ılı– tersio  [Profiles] [History] [Settings]     │
├──────────────────────────────────────────────────┤
│ Languages                                        │
│ A dictation may come out in these languages.     │
│  [✓] Swedish   [✓] English   [ ] French   …      │
│  (every language Whisper knows, by its name)     │
│ Pasting                                          │
│  [ ] Paste into the window I spoke into          │
│  The text appears in a box in the corner of …    │
│ Sounds                                           │
│  [✓] Play a tone when recording starts and stops │
│ Microphone                                       │
│  [ Follow the system's choice              ▾ ]   │
│ Hotkeys                                          │
│  Dictate with Tersio        LOGO+D     System …  │
│  Dictate with Tersio, no …  CTRL+SPACE System …  │
│  Mark the last Tersio …     CTRL+ALT+B System …  │
│  Dictate with Tersio, tra…  CTRL+ALT+D System …  │
│  Revise the marked text …   not known  System …  │
│ Cleanup                                          │
│  Engine anthropic   Model claude-haiku-4-5       │
│  [Change engine…]                                │
│                                                  │
│ The Whisper models and the cleanup timeout live  │
│ in ~/.config/tersio/config.json, which you can   │
│ edit by hand.                                    │
└──────────────────────────────────────────────────┘
```

The window's title is the one it has on every page (`Tersio — Profiles`), as the HistoryList card draws it. Six groups, top to bottom, each a `heading` over its rows. Only this part scrolls, and only when the window is too short for it. **There is no Save button and no bar at the bottom**: a change applies the moment it is made, from the next dictation on (ADR-0016), so there is nothing to forget and no question about unsaved changes when the window closes.

## The rows

### Languages

A heading, then one line in `dim-label`: *A dictation may come out in these languages.* Under it, every language Whisper knows, **by its name** (Swedish, never `sv`), each as a tick box in the theme's own check button, flowing across the width in a `Gtk.FlowBox` so the list wraps rather than scrolls on its own. The ticked ones are the user's `allowed_languages`; they stand first in the list, the rest follow in alphabetical order of their names.

- **Nothing ticked** is a state with a line of its own, in `dim-label`, under the list: *No language ticked: every language is allowed.* An empty list must never read as "nothing allowed".
- **A ticked language that has no cleanup prompt** (any but Swedish and English) carries a note on its own row, in `dim-label`, beside its name: *A cleaned dictation in this language comes out raw.* A dictation in that language is still allowed; the note says what cleaned mode does with it.

### Pasting

One switch, the theme's own switch or check button, labelled *Paste into the window I spoke into*, and **one line under it in `dim-label`**: *The box goes away: the text is pasted instead of shown.* With the switch off the line reads *The text appears in a box in the corner of the screen.* so the user always sees what the switch does now and what throwing it gives up.

### Sounds

One tick box, *Play a tone when recording starts and stops*. Nothing else.

### Microphone

The theme's drop-down listing the input devices that are actually present, **never a name typed**.

- ***Follow the system's choice*** stands first and is chosen unless the user chose another, so Tersio follows the desktop by default.
- **A raw hardware name** (one ending in `(hw:…)`) is never in the list: Tersio refuses to open it, so it is not offered.
- **A chosen microphone that is not plugged in** is still shown as the drop-down's chosen row, marked *(not present)* after its name, and a line in `dim-label` under the drop-down says: *This microphone is not present. The system's choice is used meanwhile.* Plugging it in and opening the window again shows it without the mark.

### Hotkeys

One line per hotkey, shown and **never edited: there is no field, no button and no pencil.** Each line has the hotkey's name, the key it really holds in the theme's monospace, and where the desktop changes it, in `dim-label`.

- **The names are the ones each shortcut is registered under**, because those are the words the user finds next to the key in the desktop's own shortcuts screen and in the lines Tersio prints for Hyprland (`default_shortcuts` in `tersio/shortcuts.py`), in the order Tersio registers them: *Dictate with Tersio*, *Dictate with Tersio, no cleanup*, *Mark the last Tersio dictation as wrong*, *Dictate with Tersio, translated to English*, *Revise the marked text with Tersio*. They are long, and wrap rather than truncate. The last is drawn only while `revision_key` is on, as the tray and the profile window leave the revision out when it is off.
- **A key the desktop cannot tell Tersio** reads *not known*, in `dim-label`, in the key's place. A wrong key is never shown and the line is never hidden.
- **Where the desktop changes it:** *System Settings → Shortcuts* on KDE; *your own Hyprland config* on Hyprland. The words follow the desktop that is running and say nothing about the other.

### Cleanup

Shows which engine and model clean the user's text, since that decides who receives what they dictate. It is **shown, never edited** (ADR-0016): *Engine* and *Model* as label and value pairs side by side on one line, which wraps when the window is narrow, and a button, ***Change engine…***, that opens the setup command in a terminal. The window never asks for a key; setup asks in the terminal and stores it, and the window shows the new engine when the user next looks.

- **With cleanup off** (no key, or no address for the own-server road) the part still opens and works. The engine and model lines are not drawn, since none is in use; why is already said by the shared warnings area across the top, in the words every place that says it uses (*Cleaned dictation is off, and so is the translate key*, and with the revision key on *…, and so are the translate key and the revision key*). The button reads ***Set up cleanup…*** in the place of *Change engine…*, and does the same. The tray's item of that name does the same too (the TrayIcon card).
- **Where no terminal can be opened**, pressing the button opens nothing and says so on the line under it, in the theme's `warning` class: *No terminal could be opened. Copy this command and run it yourself:* and under it the command in the monospace, with a *Copy* button beside it. The command is the running road's own, `./run.sh setup` on the source road and `tersio setup` on the package road. The words and the command are never hidden behind a failure that shows nothing.
- **If the engine changes only at the next start**, a line in `dim-label` under the button says *Takes effect when Tersio restarts.*, as the next section says.

### The settings file

One quiet line at the bottom, in `dim-label`: *The Whisper models and the cleanup timeout live in {path}, which you can edit by hand.* The path is the file's real one, which the window knows, in the monospace. It is the only mention of what is left to the file.

## States that run across the rows

- **A failed write** is said **beside the setting it belongs to**, not at the bottom: a line under that row in the theme's `error` class (the text stays in the failure colour, never amber): *Not saved: {why}.* It opens with the words the profile window's bar uses (*Not saved: {why}.*) and leaves off its second sentence (*Your edits are still here.*), because a change here leaves nothing to keep. The control returns to the value the file still holds, so the window never shows a change that did not land. Other rows are unaffected.
- **Takes effect when Tersio restarts.** A setting that cannot apply from the next dictation carries the line *Takes effect when Tersio restarts.* in `dim-label` beside it, so the user is never told something works when it does not yet. Which settings carry it is decided where the part is built; the label is the same wherever it stands. The revision key's switch, when it joins this part, will carry it.
- **The file cannot be read.** The warning area across the top says so in the words it already has for Profiles, *{path} could not be read as settings ({why})* (`read_config` in `tersio/profile_window.py`), and a missing file *{path} is missing. …*; the ProfileWindow card: *only the lines that say something is wrong with cleanup or with the settings file*. **Every control in the part is then insensitive**, the theme's own greyed state, and nothing is written: a broken file is never overwritten with defaults. The rows still show what Tersio is running with.
- **The warnings area is shared with Profiles and History**: one area across the top of the window, taking no room when there is nothing to say, never a second one inside this part.
- **Cleanup off** changes only the Cleanup group above; every other group works as usual.

## What Tersio styles

- **Hierarchy:** each group's heading uses `heading`; every line of explanation, every key's place, the *not known* and the restart label use `dim-label`. The key a hotkey holds uses the `prompt` monospace style.
- **Spacing:** `space-12` between groups and as the window margin, `space-8` between a heading and its rows and between rows, as the ProfileWindow card sets them. The part sits in the same `profile-window-width` × `profile-window-height` window.
- **Colour:** none of its own. A failed write is the theme's error colour and the no-terminal line the theme's warning colour, `failure` and `caution` never drawn by Tersio here; no amber for a restart label, which is information.
- **Controls:** the theme's check buttons, switch, drop-down, buttons and flow box, unstyled. There is no `suggested-action`: nothing in this part is the one main action, because there is no Save.

## What Tersio does not style

The window chrome, fonts, check buttons, switch, drop-down, buttons and colours all belong to the user's theme, Breeze, Adwaita or an Omarchy theme. Don't override them. Plain GTK 4 widgets only: no libadwaita, whose preference rows and switch rows would bring Adwaita's look onto Breeze. The window's switcher gains its third name, *Settings*; the switcher itself is the HistoryList card's.
