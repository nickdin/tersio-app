# Release notes

What each release changes for someone already running Tersio. The newest release is at the top. A section headed *Next release* is what the working copy holds and no release has shipped yet; the release that ships it renames the heading to its tag (`docs/releasing.md`).

## v0.2.0

Released 2026-12-21. What changed since v0.1.0.

**The Arch package is not in the AUR yet.** `yay -S tersio` finds nothing until its first upload, which waits on an AUR account. Install and update from the source folder: `git pull` in it, then `./install.sh`.

### The revision key

A fifth key, **Ctrl + Alt + R**, revises a text: mark it in any window, press the key, say or type what to change, and the revised text comes back in the box. The README's *Using it* says how it works, and its *Cleaning* says what leaves your machine: the text you marked is sent as it is, whoever wrote it, to the same cleanup service as a cleaned dictation.

**If you already run Tersio, the new key needs one visible step:**

- **On KDE Plasma**, the first start of the new version opens KDE's Shortcuts window once, listing all five of Tersio's keys. Your four existing keys stay as they are. Choose a key for *Revise the marked text with Tersio* there, or accept the one offered.
- **On Hyprland**, add one more line to your Hyprland config. `./install.sh` prints it with the others, in both of Hyprland's config formats; Tersio says in a card and in its tray menu that the line is missing until you add it.

**Not yet tried on KDE Plasma.** The revision key was driven by hand on Hyprland only. On KDE, if you hold the key while you speak, the recording may run on after you let go; tapping the key to start and tapping it again to finish is the way that has been tried. Please report what you see.

You do not want the key? Set `"revision_key": false` in `~/.config/tersio/config.json` before you restart, and Tersio claims only the four keys it claimed before, and asks the desktop for nothing new.

### A short, silent hold counts as a tap

This changes how a key behaves. If you hold a dictation key or the revision key for less than a second and say nothing, Tersio now reads the press as a tap: the recording keeps running, and your next press ends it, as after any tap. Before, such a dictation ended with nothing delivered, and a revision said *No instruction heard*. This happens most often when you let go of the modifier key a moment before the letter. A hold with speech in it works as before, and so does a silent hold longer than a second.

### The box

After you clicked one of the box's buttons, later boxes could stop taking your typing until Tersio was restarted. Every box now puts the keys in its text field.

On Hyprland, the box no longer loses the keyboard when the sign fades out just after the box appears.

### The sign

While a translated dictation is with the cleanup service, the sign says **Translating**, with a moving picture of its own.

### The History and Tersio's window

- A row you can still change draws its text in a frame and says until when it can be changed.
- A row shows what Whisper heard, on a line beginning *Heard:*, when it differs from the row's text: a cleaned dictation the cleanup changed, a translation, or an edit. The search finds words on that line too.
- In a wide window a row's buttons stand in one line to the right of the text. In a narrow window they stack, and the row no longer gets squeezed or cuts its buttons off.
- Revisions have rows of their own in the History.
- *Play* is refused while a dictation is starting, so it never plays into a microphone that is opening. The row's note that a dictation is recording now goes away by itself when the dictation ends.
- A quick *Stop* and *Play* no longer sound two recordings at once.
- A failed *Play* gives a short reason and no longer pushes the row's buttons aside. *The recording is gone* stays on one line.
- A dictation whose text holds a Unicode line separator is no longer missing from the History and the mirror.
- *Copy*, *Play*, *Stop* and typing in the search now update only the rows that changed, instead of drawing the whole list again.
- The window shows the Tersio logo, left of the Profiles / History switcher.
- Each profile shows the revision's prompt, which you can read but not edit.

### The tray

- When cleaned dictation is off because there is no key, or because your own server's password is missing, the menu's first line is now a clickable **Set up cleanup…**. It opens a terminal running `./run.sh setup`, or `tersio setup` if you installed the package. If Tersio finds no terminal, it shows a message card with the command to copy. Every other cause, such as a locked keyring, a wrong provider or address, or a missing library, keeps its greyed line naming its own fix.
- The setup terminal runs apart from Tersio: *Quit* leaves nothing of Tersio running behind it, and stopping Tersio does not end the setup.
- While a revision's instruction is heard, *Finish the dictation* reads **Finish the instruction**.
- On the package, the greyed version line now names the version instead of *unversioned*.

### Message cards

Tersio's message cards show Tersio's own icon instead of a generic picture from the desktop theme.

### The record and the mirror

The record now notes the window each dictation was spoken into, also with `paste_into_focused_window` off. So the mirror's counts by application are filled on the default road too, not only with pasting on.

The mirror has a section of its own for revisions.

### Speed and stability

- With the `anthropic` cleanup provider, the first cleaned or translated dictation after a start no longer waits for Anthropic's library to load.
- Tersio's terminal commands, such as `tersio setup`, start faster.
- Quitting from the tray could end in a crash. It no longer does.

### Install

- `./install.sh --force` and `tersio install --force` now say what a replaced login entry or registration used to start, so you can tell when one road took over from the other.
- When Tersio's sign and box cannot be drawn, the message now names the Cairo package as well (`python3-gi-cairo` on Debian, `python-cairo` on Arch).

### Known problems

Both of these happen only with `paste_into_focused_window` switched on, which is off by default.

- After a revision answers with a message, such as an answer to a question, the text from the second try is inserted in front of the marked text instead of replacing it (#743).
- A typed revision can be pasted while the revision key is still held down, so the Ctrl+V goes out with the key's modifiers held (#731).
