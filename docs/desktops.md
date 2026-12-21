# Desktops

Where Tersio stands on your desktop, and how that was found out. **Wayland only**: X11 is not a desktop Tersio has a road for, and gets no line below.

Every desktop Tersio names sits in one of three tiers, and the tier is decided by **who drives it**, never by intent ([ADR-0008](adr/0008-desktops-are-named-by-who-drives-them.md)):

| Tier | What it promises | Desktops at 0.x |
|---|---|---|
| **Supported** | Someone who maintains Tersio dictates on it every day, so a breakage is noticed within a day. | [Hyprland](#hyprland) |
| **Should work** | The code exists and was hand-driven once on a real machine, but nobody drives it now. A bug report is welcome; a fix depends on a volunteer with the machine. | [KDE Plasma](#kde-plasma) |
| **Not supported** | No code road exists. One line says what is missing. | [GNOME](#gnome), [the wlroots family](#the-wlroots-family) |

Every entry carries the version and commit last driven, the date, what the drive covered and what is unverified. **The date moves only when someone drives the desktop.** A change to a desktop's code leaves its date alone, so the gap between "driven at" and "code now" stays visible instead of being hidden by a date that followed the code.

A stranger's desktop earns *should work* with a written hand-drive of the list below, in a pull request, on this page. Nothing earns *supported* without a maintainer driving it.

## What a desktop has to do for Tersio

On the everyday road a desktop serves Tersio with two things: it **claims the hotkeys** and it **draws the sign and the box in the corner**. Telling which window has focus and pasting into it are the other two, and both are off by default (`paste_into_focused_window`, [settings](settings.md)). What differs between desktops lives in `tersio/desktop/`; nothing outside it names a desktop ([ADR-0003](adr/0003-the-four-things-linux-never-standardised-live-behind-one-desktop-layer.md)).

If Tersio starts on a machine where none of its desktops answers, it stops and shows a card that stays, naming what it looked for and pointing here.

## The hand-drive list

The same list for every desktop. An entry is written by walking it, in order, on a real machine with a real microphone. Each line says what must happen.

1. **All three dictation keys, tap and hold.** The cleaned key, the raw key and the translate key. Tap each, speak, tap it again: the dictation stays open between the taps. Hold it past a third of a second, speak, let go: it ends on release. Each ends in the box.
2. **The sign appears.** While a dictation is in flight a sign shows at the bottom centre of the screen, takes no keyboard, and does not sit in the task switcher.
3. **The box.** It sits in the bottom-right corner with the text, the language heard and how sure Tersio was. **Copy** puts the text on the clipboard and closes the box, and `Ctrl+V` then pastes into the window you were in. **Edit**: the text can be changed in the box and the edited text is what is copied. **Thumbs-down** and `Ctrl+Alt+B` mark the dictation wrong. **Dismiss** closes the box and copies nothing. After each, the record (see [the record](record.md)) holds exactly one judgment line pointing at the right dictation.
4. **The tray icon and its menu.** A microphone while ready; **Pause** gives a crossed-out microphone and the hotkeys begin nothing; **Resume** brings it back; **Quit** ends Tersio and leaves nothing running.
5. **The refusal when the cleanup key is missing.** With no key stored, a start at login shows a card that stays and a warning triangle in the tray. Raw dictation works. The cleaned key delivers no text and says what to do; it never hands over raw text instead. Store a key without touching Tersio and the next cleaned dictation works with no restart ([the secret store](secret-store.md)).
6. **A dictation across a screen lock.** Hold a dictation key, lock the screen with the key still down, then unlock. A lock can swallow the key's release, and `tersio/lostrelease.py` is what finishes the dictation without it: the dictation ends, the text arrives in the box and the record holds a line for it. Where the desktop announces the lock, it ends at the lock; where it names none (Hyprland's list is empty) it ends when `LOST_RELEASE_TIMEOUT_S` runs out, 630 seconds after the press. The recording stops capturing at its own 600-second cap, thirty seconds before that, but the dictation is not finished until the 630 are up, so the driver waits about ten and a half minutes for the box. Either way it must end by itself and not wait for a second press.

**Extra items, off by default.** Switch `paste_into_focused_window` on ([settings](settings.md)) and check two more things:

7. **Pasting** puts the text into the window the dictation was spoken into.
8. **The focus reading**: move to another window while Tersio works, and the text goes to the clipboard instead of being pasted into the wrong window.

**The sounds, on by default** (issue #31, [settings](settings.md)):

9. **The start and stop sounds.** A rising tone the moment the sign says *listening*, never before, and a falling one when the recording ends. Press with the microphone unplugged: no start sound, and the card names the microphone. Finish from the tray menu: the stop sound still plays. Dictate once with speakers and once with headphones and read the text back: whether the start tone ever became a word is what this item measures, and the answer goes on issue #31.

## Hyprland

**Supported.** Hyprland is the desktop Tersio is developed and driven on, on Omarchy (Hyprland's configuration there is the one named once, not a separate tier).

- **Version and commit last driven:** Tersio `v0.1.0-18-ga33b7cd` (commit `a33b7cd`), on Hyprland 0.56.2 under Omarchy 4.0.0.alpha, on a laptop.
- **Date last driven:** 2026-10-02, by Nicklas, items 1 to 6 of the list.
- **What the drive covered.** Both keys tapped and held: SUPER+D, and F9, a lone key, each tap logged `stop-toggle` and each hold `stop-hold`. The sign at the bottom centre, and the box with copy, edit, thumbs-down, `Ctrl+Alt+B` and dismiss, each leaving one judgment line pointing at its dictation (`copied`, `edited`, `wrong`, `wrong`, `unjudged`). The tray's Pause, Resume and Quit; after Quit only the clipboard's own `wl-copy` scope was left running, which is on purpose. With the key hidden from the secret store and Tersio started by its autostart unit: a card that stays, the warning triangle, raw dictation working, a cleaned dictation logged `no_cleanup_key` with no text delivered, and once the key was back the next cleaned dictation went through with no restart. F9 held while the screen locked: the release never arrived, not even after the unlock, and the dictation ended by itself 630 seconds after the press, in the box with a record line.
- **What is unverified.** Items 7 and 8 were not walked on this date; the drive below is their last.
- **What the code has been driven for, outside the list.** Pasting and the focus reading on Hyprland went through Hyprland's own socket and were hand-driven on Omarchy on 2026-09-18 (issue #99): four dictations pasted into the window they were spoken into, and two where focus moved were left on the clipboard. That covers list items 7 and 8 only.
- **The hotkeys need one line per shortcut pasted into your Hyprland config.** Hyprland's portal claims the shortcuts but attaches no key. `./install.sh` prints two labelled sets and never writes them: a Lua set for `~/.config/hypr/hyprland.lua` or a file it loads (on Omarchy, `~/.config/hypr/bindings.lua`), and a classic `bindd` set for `~/.config/hypr/hyprland.conf`. Paste the one for your format; `.venv/bin/python -m tersio.desktop.hyprland` prints both again (four lines in each set: `tersio-dictate`, `tersio-dictate-raw`, `tersio-mark-wrong` and `tersio-translate`). At start-up Tersio asks Hyprland for its binds (the list `hyprctl -j binds` shows) and raises a card, a tray tooltip line and a greyed menu line for every line still missing.
- **A short card missed during a drive can be found afterwards.** Omarchy keeps a history of cards, and `Super + Shift + Alt + ,` shows it again (confirmed by Nicklas, 2026-10-03). A `say` card is on screen for six seconds, so check the history before calling one unseen. The opposite also happens: Omarchy's shell saves every card still on screen to `~/.local/state/omarchy/notifications/` and brings it back after a login, so a card that stays from an earlier login reappears and reads as a fresh failure (2026-10-01, Nicklas: "logged back in but i got the message again"; laptop memory audit, issue #288).
- **Holding a key with a modifier loses its release if the modifier comes up first.** A lone key such as F9 is immune, and tapping always works. Let go of the key that is not a modifier first (D or Space, with the default keys).
- **On the external Keychron K3 Pro, F9 may not behave as a lone key.** It sits behind Fn, and F9 holds driven on it lost their release: 2026-10-02, "perhaps because of the FN button"; 2026-10-23 in #279, "no F9 event reached Tersio at all" (measured). That letting go of Fn before F9 is the cause is inferred, not measured; a hold released Fn-first while watching Tersio's log would confirm it. Until then a hand-drive uses the laptop's own F9, or SUPER+D (laptop memory audit of 2026-10-23, issue #288).

## KDE Plasma

**Should work.** Last driven in August 2026, on Plasma 6 under Debian, by Nicklas. No KDE machine has driven Tersio since, so everything below is unwalked. The date moves only when someone drives it.

- **Commit last driven:** not recorded. ADR-0008 asks for it; the repository holds no record of which commit that August hand-drive ran, and a guess would be false. A volunteer's drive writes the first real one.
- **What the August drive covered:** the hotkeys through the portal, pasting into the focused window and the focus reading ([docs/wayland-input.md](wayland-input.md) has the measurements), and by 2026-08-27 the sign, the tray and the login start, as those were built then. This list is read from the repository's own notes, not from a record kept at the time. What came after, and was built and tested but never driven on KDE: the box and its judgments (2026-08-27), the cleanup key's move to the secret store, and the desktop layer itself (2026-09-17).
- **Unverified, the first two things a KDE volunteer should check:**
  1. **The check that detects KDE at start-up.** It asks whether KWin owns `org.kde.KWin` on the session bus. It was rewritten on 2026-09-17 with no KDE machine to run it on.
  2. **The box handing the keyboard back on KWin.** The box takes the keyboard while it is up so you can edit, and gives it back when it goes down. That was checked in Hyprland's source and never on KWin. Dictate into a text editor, press `Ctrl+C` with nothing selected in the box, then `Ctrl+V`: the text must appear in the editor. Record the result whatever it is. While there: does typing in the box work, and do the three buttons and the language line fit on one row?
  3. **Whether the cleaned key is free.** The cleaned default is SUPER+D (Meta+D). On Plasma 6 the desktop's own Peek at Desktop is believed to hold it, so a fresh registration may be granted the key and attached to nothing. Inferred, not measured: there is no KDE machine to press it on. Press it and say which one answered.

### The KDE lines beyond the fixed list

These were acceptance boxes on issues closed on 2026-09-28 by the board sweep (#130), built and tested but never driven on a real KDE desktop. Two of them overlap the fixed list and are kept here because they are finer than it; the issue holds the exact steps and what a failure looks like.

- **One of each judgment** (#42). *Finer than list item 3.* Item 3 walks the box's four buttons; this walks every way a dictation can be judged: copied, edited, wrong from the button, wrong from `Ctrl+Alt+B`, unjudged by replacement, unjudged by dismiss, and a partial `Ctrl+C` that leaves the box up and marks the later judgment with `took_part`. Each must leave exactly one verdict line pointing at the right dictation.
- **A start at login with no key stored** (#43, #95). *Finer than list item 5.* Item 5 checks the refusal; this adds the recovery. Remove the stored key and log in through the autostart entry. Expect a card that stays, saying cleaned dictation is off and never saying "restart", and a warning triangle in the panel with the tooltip and the greyed menu line. Raw dictation works; cleaned dictation delivers no text at all. Store a key without touching Tersio, open the menu again, and the ordinary microphone must come back; the next cleaned dictation must work with no restart. Two extras: with no key stored, Pause must show the crossed-out microphone, and the menu must open at once.
- **Storing the key** (#95). KDE-only in its wording. The key lands in the desktop's password store under `Tersio cleanup API key (ANTHROPIC_API_KEY)`, and a value too short to be a key is refused with nothing changed.
- **The card when Tersio cannot get its own identity** (#58). A `systemd-run` that is present and refuses must raise a card naming Tersio while Tersio still dictates. Nobody has seen that card render.
- **The shortcuts file under Tersio's own name** (#58). After an ordinary start, the three `tersio-*` shortcuts must sit under `io.github.nickdin.Tersio` in `~/.config/kglobalshortcutsrc`. Worth checking because a running Tersio is two processes and the identity belongs to the second.
- **Quit leaves nothing running** (#94). *Finer than list item 4's Quit.* Start from the autostart entry and dictate once: `wl-copy` must sit in its own `tersio-clipboard-*` scope, not in Tersio's unit. After Quit from the tray, `systemctl --user is-active app-io.github.nickdin.Tersio@autostart.service` must print `inactive`, and `Ctrl+V` in any window must still paste the dictation.

## GNOME

**Not supported.** The corner is missing: GNOME's compositor, Mutter, does not serve `wlr-layer-shell`, the protocol the sign and the box are drawn with ([gnome-shell#1141](https://gitlab.gnome.org/GNOME/gnome-shell/-/issues/1141), closed in 2019 with no reversal through 2026). GNOME 48's portal does claim global hotkeys and delivers the release, so the hotkeys are not what is missing.

## The wlroots family

**Not supported.** The hotkey is missing, for Sway, river, labwc and niri alike: `xdg-desktop-portal-wlr` has no GlobalShortcuts ([its issue #240](https://github.com/emersion/xdg-desktop-portal-wlr/issues/240), open since 2022), and niri has none of its own either. These compositors draw the sign and the box fine.
