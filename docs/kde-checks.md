# KDE checks

Every hand check still owed on KDE Plasma, kept in one place. No machine has run KDE Plasma since 2026-08-29 (`CLAUDE.md § Two machines`), so these could not be driven. Each ticket's Omarchy half passed, and by Nicklas's decision of 2026-12-21 no ticket stays open, and no queue entry stays unticked, for its KDE half alone, and what KDE still needs is kept here for when a KDE machine is set up.

Driving one: set the machine up as `docs/acceptance-queue.md`'s setup says (`git pull`, quit and restart Tersio, a terminal following its log, pasting off unless a check says otherwise). The steps below are copied from each ticket's queue entry; the full entry, with its Omarchy results, is in the queue's git history and in the ticket. A check that fails is a new ticket, not a reopened one. A check that passes is deleted from this file in the same commit that records it.

**Driven on Hyprland, never on KDE.** Since 2026-12-14 the release notes (`docs/release-notes.md`) say the revision key is untried on KDE, by Nicklas's decision (#640).

## #640 — The real key, the held release, the marked-text read (closed on Hyprland, 2026-12-14)

1. **The real key.** On the first start, with no `tersio-revise` registered yet. Pass: KDE's Shortcuts window opens once, listing all five of Tersio's keys; choose the revision key there. The other four keep their keys. Restart Tersio. Pass: no Shortcuts window this time.
2. **A held key's release.** Mark some text, **hold** the revision key, speak an instruction, let go. Pass: the instruction is sent when you let go, and the revised text comes back. If wrong: the recording runs on after you let go (the box took the keyboard and swallowed the release); then the box must take the keyboard only after a tap, which is a new ticket.
3. **The marked text read, in each program.** Mark a sentence and tap the revision key, in: Firefox, a Chromium or Electron program, a GTK program (Text Editor or a GTK text field), a Qt program (Kate), Konsole, and an XWayland program if one is at hand. Pass: the box shows exactly the sentence you marked. Note any program where it is not, and what it showed instead.
4. **Middle-click paste off.** System Settings → General Behavior → untick *Middle-click: Pastes selected text*, then log out and in. Mark text in Firefox and tap the revision key. Pass: Tersio says it cannot see marked text while middle-click paste is switched off, and nothing is sent. Turn the setting back on.
5. **The clipboard tool on Plasma 6.4 or later.** Run `plasmashell --version` and `wl-paste --version`. Pass: with Plasma 6.4 or later, `wl-clipboard` is 2.3.0 or later, and check 3 worked. Note both versions.

## #633 — The instruction field shows Listening, Transcribing and Revising

Its queue entry named KDE and Hyprland and was ticked; no KDE machine existed then, so the KDE half is taken as not driven (inferred).

1. Mark some text and tap the revision key. Pass: bars follow your voice beside `Listening. Or type the instruction`, and the sign never appears. If wrong: the bars stand still or loop while you are silent.
2. Speak and tap again. Pass: `Transcribing`, then `Revising` (a piece of the line lifts away and a new one is written), then the result with no picture left.
3. Again, type an instruction and press Enter. Pass: straight to `Revising`, with no entry showing. Press Escape. Pass: the box closes.
4. Stop the engine and send. Pass: the message shows with no picture and your line is back. Press Enter. Pass: `Revising` shows again.
5. Turn GTK's animations off and repeat 2. Pass: each stage is a still picture.

## #636 — The box's own text can be revised

Its queue entry named KDE and Hyprland and was ticked; the KDE half is taken as not driven (inferred, as for #633).

1. Dictate a sentence, type a word into the box and press the revision key. Pass: the box shows the sentence with your word, read-only, with the instruction field. If wrong: the sentence lacks your word, or a card says nothing is marked.
2. Press Escape. Pass: the box is back as it was, your word in it and editable. Press Escape again. Pass: it closes.
3. Dictate, press the key and say `make it shorter`. Pass: the result, underlined, with *Show changes*. Press the key again and say `make it formal`. Pass: a new result from that text.
4. On a result, press the key, then Escape. Pass: the result is back with its underlines and *Show changes*, and typing works.
5. Dictate, paste more than 4,000 characters into the box and press the key. Pass: the too-long message under the text; the box and its buttons stay.
6. With something still marked in another window: dictate, press the key, type one letter and press the key again. Pass: the box listens again over the dictation, not over the marked text, and Escape brings the dictation back.
7. On a box text, press the key, then Escape twice as fast as you can. Pass: the box closes, and the next dictation's box behaves as usual.
8. On a box text, give an instruction, press Escape while `Revising` shows, press Escape again and then the thumbs-down key. Pass: the record's `wrong` line points at the dictation.

## #637 — With pasting on, the revised text lands over the marking

Set `"paste_into_focused_window": true` and restart; set it back afterwards. Check 6 waits on #743 on every desktop.

1. In an editor type `see you on Tuesday at ten then`, mark `Tuesday`, tap the revision key, say `make it Friday`, tap again. Pass: the box shows the marked text and goes away, the marked word is replaced, and no second box comes. If wrong: nothing is pasted, or the text goes to the box; the 0.3 s wait after the box goes (`PASTE_AFTER_BOX_GONE_S`) is the first suspect.
2. The same with the instruction typed and Enter.
3. The same, switching to another window before the answer. Pass: nothing is typed there, and the box comes back with the revised text.
4. After a paste, press the thumbs-down key. Pass: the record's `wrong` line points at the revision's line.
5. Ask a question (`is this too long?`), then press the revision key and give a real instruction. Pass: the message pastes nothing, and the second try's text lands over the marking.
6. With a message standing, dictate. Pass: the message's box goes and the dictation lands in the window behind it, not in the box. The same with a revised text standing in the box after check 3.
7. Give an instruction, and tap a dictation key while it is still being transcribed. Pass: nothing of the dictation lands in the revision's box.
8. Hold a dictation key as the revised text is due. Pass: the revised text stays in the box and is not pasted.

## #639 — The tray's words for the revision

1. Mark some text, tap the revision key, hover over the tray icon. Pass: the hover names *Finish the instruction*, the same entry the menu offers.

## #687 — Notices show Tersio's own icon

1. Pause Tersio from the tray is not enough (a press while paused shows nothing by design, `tersio/daemon.py:1007`): raise a card Tersio itself raises, for instance by unplugging the microphone and pressing a dictation key. Pass: the card shows Tersio's full-colour app icon. If wrong: a music note, a microphone or a warning triangle.

## #710 — Bring a window to the front

1. Put a window on another virtual desktop. In a Python shell in the repo's venv, with Tersio stopped: build the KDE focus part the way `tersio/desktop/kde/` does, read `current()` with that window focused, switch to another virtual desktop, then call `bring_forward(<that reading>)` and `wait_for_focus(<that reading>)`. Pass: both `DONE`, that desktop and window on screen, no warning in the log. If wrong: the desktop does not switch, or `wait_for_focus` fails after a second.
2. Close the window and call `bring_forward` with the old reading. Pass: `FAILED`, "no longer open".
3. `qdbus6 org.kde.KWin /Scripting org.kde.kwin.Scripting.isScriptLoaded tersio-activate`. Pass: `false`.

## #711 — The window is read at every press and carried to the box

1. With pasting off, focus an editor and dictate with each dictation key in turn. After each, read the newest line of `~/.local/state/tersio/empirics.jsonl`. Pass: `target_window` names the editor, `delivered_window` is null. If wrong: `target_window` null, or naming the box.
2. With a box standing, press a dictation key and dictate. Pass: `target_window` names the window behind the box, not the box.

## #699 — Set up cleanup… opens a terminal

1. Turn cleanup off (no key in the secret store, or a road with none), restart Tersio. Pass: the tray's menu shows a clickable *Set up cleanup…*, and its tooltip says why cleanup is off.
2. Click it. Pass: Konsole (or the terminal KDE is set to) opens running `./run.sh setup` in the repo folder, and stays open at "Press Enter to close this window." after setup ends. If wrong: nothing happens, or the terminal flashes and closes.
3. Set Konsole aside (System Settings → Default Applications → Terminal to another one) and click again. Pass: the chosen terminal opens.

## #694 — A short, silent hold of a dictating key is read as a tap

1. Press Super+E (the revision key) and let go of Super a beat before E, saying nothing, about half a second in all. Pass: the box keeps listening, no *No instruction heard*; then speak or type an instruction and it goes through as after a tap. If wrong: the box says *No instruction heard* at once.
2. Press Super+D the same way, saying nothing, then speak and tap Super+D again. Pass: the spoken sentence is delivered. If wrong: the first press ended the dictation as empty.
3. Hold Super+E for two seconds in silence. Pass: *No instruction heard*.
4. Repeat 1 and 2 with `"paste_into_focused_window": true`, then set it back.

## #688 — Ctrl+V into the empty instruction field after a lost release

1. Copy a short instruction (`make it shorter`) to the clipboard. Mark a word, tap the revision key letting go of the modifier first, then press Ctrl+V in the empty field. Pass: the instruction appears and stays; Enter revises the word. If wrong: the field empties again at once.
2. Do the same and press a plain Ctrl+X in the field instead. Pass: nothing is typed.
