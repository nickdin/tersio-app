# TrayIcon

Tersio's own tray icon in three states (Ready, Paused, Needs attention). They are one-colour symbolic icons that differ in shape, not just colour.

**Status: in the app (issue #404).** The tray names `tersio-ready-symbolic`, `tersio-paused-symbolic` and `tersio-attention-symbolic` (`RUNNING_ICON`, `PAUSED_ICON`, `CLEANUP_OFF_ICON` in `tersio/tray.py`) and the tray item's `IconThemePath` is `tersio/icons/`, which holds the exact files of `handoff/icons/hicolor/` at 16, 22 and 24 px. Before, the tray asked the desktop theme for a microphone, a crossed-out microphone and a warning triangle, so every theme drew it differently. How the panel draws them is hand-drive on the laptop.

## The three states

- **Ready:** the Tersio mark, three falling bars and a dash, meaning a voice becoming text. This also serves as the 16 px app mark (`tersio-symbolic` in Logos).
- **Paused:** two equal bars, the familiar pause sign. Pause has one meaning everywhere.
- **Needs attention:** the mark's first two bars with a "!" in place of the rest. It is shown when cleaned dictation and the translate key have no key or address.

## Sizes

Each state is drawn separately at 16, 22 and 24 px on whole pixels with 2px strokes, not scaled from one drawing. The files are in the Tray asset group under `16/`, `22/` and `24/`.

## Colour

Each file carries `class="ColorScheme-Text"` with `fill="currentColor"`. KDE Plasma recolours that class to the panel's text colour. GTK recolours any symbolic icon. Never add a second colour, and never use amber or red here: "needs attention" is told by its shape and by the tooltip.

## Installing

Install the exact files from `handoff/icons/hicolor/`. They are stored as plain files because the asset store's copies drop the small colour-scheme stylesheet that KDE needs. They ship as `hicolor/{16x16,22x22,24x24}/status/tersio-{ready,paused,attention}-symbolic.svg` in `tersio/icons/` (a copy of `handoff/icons/hicolor/`; `tests/test_own_icons.py` fails when the two differ). The tray item's `IconThemePath` is that folder and `IconName` returns the names from `RUNNING_ICON`, `PAUSED_ICON` and `CLEANUP_OFF_ICON` in `tersio/tray.py`. **A change to an icon is made in both places.**

## Words around the icon (fixed)

- **Tooltip titles:** `Tersio`, `Tersio — recording`, `Tersio — needs attention: open the menu`.
- **Menu:** `Pause` / `Resume`, `Finish the dictation` (only while recording; `Finish the instruction` while a revision's instruction is heard, and the recording hover and note name the same entry), `How often Tersio gets it right…`, `Profiles…`, `History…`, one line per profile with the active one marked, a greyed version line, and `Quit`. Greyed status lines appear only while they are true.
- **No cleanup key:** `Cleaned dictation is off, and so is the translate key`; with the revision key on (`revision_key`), `Cleaned dictation is off, and so are the translate key and the revision key`. The tooltips and the start-up card name the same keys.

## The Settings item and Set up cleanup (designed here, not yet in the app)

Designed in issue #697, built in the issues of the Settings part; nothing here is in the code yet.

- **`Settings…`** opens the window at its third part, the Settings card, and stands directly under `History…`. Like `Profiles…` and `History…` it is there only when the tray was handed a window to open.
- **`Set up cleanup…`** replaces the greyed cleanup-off line (the one above). It is a clickable item in the plain menu style, not greyed, and it stands where the greyed line stood. Pressing it opens the running road's setup command (`./run.sh setup`, or `tersio setup` on the package road) in a terminal, the same as the Settings part's *Change engine…* and *Set up cleanup…*. The tray never stores a key itself: setup, in the terminal, does. Which keys are off is still said by the tooltip, the item's hover text and the start-up card, in the words above.
- **No terminal can be opened.** The tray says so and gives the command to copy: one message card, in the way the tray shows every other note, reads *No terminal could be opened. Copy this command and run it yourself:* and under it the command in the monospace. The card is where the command can be selected, since a menu line cannot be copied from. The item stays where it is, so the user can press it again.
