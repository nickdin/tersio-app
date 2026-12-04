# ADR-0003 — The four things Linux never standardised live behind one desktop layer

- **Status:** accepted
- **Date:** 2026-08-27
- **Decided under:** a `/grill-with-docs` session, 2026-08-27, prompted by Nicklas moving from Debian/KDE Plasma 6 to Omarchy (Arch + Hyprland) within days. Nicklas's own challenge is what turned a port into an architecture decision: *"there are a lot of apps for Linux that work for almost every distro — why can't we build one that works for all of them as well?"*

## The question

Tersio was written against one desktop and reaches into it in more places than a normal application does. Moving to another compositor could be a port — find every KDE assumption, replace it, move on — or it could be a boundary.

The distinction that decides it: **distro-independence is easy and desktop-independence is not.** Firefox, VS Code and Spotify run everywhere because they are ordinary windows. They never claim a global hotkey, never pin a panel over the screen, and never ask which window the user was typing in. Tersio needs all three, and all three are the parts Linux never standardised. Its actual peers — screenshot tools, text expanders, clipboard managers — all carry per-desktop code and all have known gaps.

## The decision

**One named layer holds exactly the four desktop-dependent capabilities. Everything above it is desktop-independent and stays that way.**

The four, and why each is in:

1. **Claiming a global hotkey.** A standard exists (`org.freedesktop.portal.GlobalShortcuts`) and KDE and Hyprland both speak it — *differently enough that the same call needs different handling*. KDE reports a key it did not attach (`CLAUDE.md` § Traps; `docs/wayland-input.md`). Hyprland's portal honestly attaches no key at all and returns an empty trigger description, leaving the user to write a `bind` naming the shortcut (verified 2026-08-27, `xdg-desktop-portal-hyprland` `src/portals/GlobalShortcuts.cpp`).
2. **Putting a surface in a corner** — the sign and the box. `wlr-layer-shell-unstable-v1`, which KWin and the whole wlroots family implement and GNOME refuses to.
3. **Asking which window has focus** — the focus guard. **No standard exists and Wayland forbids one by design.** KWin needs a loaded script; Hyprland answers `hyprctl activewindow -j` with a `stableId` field that is a stronger identity than KWin gave (verified 2026-08-27, `src/ipc/s1/Commands.cpp`).
4. **Putting text into the focused window** — delivery. Tersio uses the RemoteDesktop portal to send `Ctrl+V`. **Hyprland's portal does not implement RemoteDesktop and no other portal on Omarchy fills the gap**, so the interface is absent from the bus and the call fails immediately (verified 2026-08-27, `hyprland.portal`, and `xdg-desktop-portal`'s `remote-desktop.c` which only exports the interface when a backend claims it). Three unprivileged replacements exist there.

Everything else already moves untouched, and this is the load-bearing half of the decision: the microphone, both speech models, the cleanup, the tray icon (StatusNotifierItem, which Omarchy's own shell implements), notifications, and — after ADR-0002 — the key storage. Six of nine. **The layer is small because most of Tersio was already portable.**

## What was rejected

- **A straight port to Hyprland.** It answers this move and no other, and it leaves the KDE code deleted rather than kept — which forecloses the two-desktop position below.
- **Supporting GNOME.** Ruled out on a fact, not a preference: GNOME refuses to implement `wlr-layer-shell`, so the box would have to be a second, different box rather than a setting. It appears not to implement the global-shortcuts portal either (*inferred* — the 2026-08-27 research covered KDE and Hyprland only; confirmed by reading GNOME's portal backend's interface declaration). **Amended 2026-09-25 ([ADR-0008](0008-desktops-are-named-by-who-drives-them.md)): the portal half was wrong.** `xdg-desktop-portal-gnome` implements GlobalShortcuts since GNOME 48 (March 2025, its merge request !208), and delivers the release as well as the press, so tap-or-hold would work there (verified in the merge request's diff). The exclusion rests on the corner alone: Mutter's refusal of `wlr-layer-shell` is gnome-shell#1141, closed 2019-04-04 by its maintainer — *we don't intend to support third party panels* — with no reversal through 2026 (verified in the issue).
- **Building the layer for generality first.** The seam is proved by having two real implementations that Nicklas actually runs, not by being designed against an imagined third. A third desktop is cheap afterwards *because* of the two, and expensive to guess at before either.
- **Inserting text directly** rather than synthesising `Ctrl+V` (`zwp_input_method_v2`'s `commit_string`) — the theoretically right answer for a dictation tool, and broken in practice on Omarchy: only one input method may hold the slot and fcitx5 is started at first run, and even without it a commit only reaches applications implementing `text-input-v3`, which terminals and Electron apps largely do not. `Ctrl+V` has neither restriction. This is the same reasoning that chose `Ctrl+V` over typed characters in the first place (`CLAUDE.md` § Traps) reaching the same answer for a second reason.

## Consequences

- **Two implementations, and the KDE one is written first, on Debian, before the move.** The features Nicklas asked for in the same session — the box taking the keyboard, `Ctrl+C` to copy — sit *above* the layer and never touch a compositor, so they can be built now and do not have to be built twice.
- **The move is its own milestone**, slotted before the review window, rather than a footnote inside "Tersio is an app".
- **Portability is for Nicklas first and for other people second, in that order.** Nothing is promised in the README until the second implementation exists; when it does, the promise names desktops and states GNOME's exclusion with the reason above. **Done 2026-09-25 by ADR-0008**: three tiers, decided by who drives a desktop — Hyprland supported, KDE should work, GNOME and the wlroots family not supported, the last because `xdg-desktop-portal-wlr` has no GlobalShortcuts at all (its issue #240, open since 2022).
- **The permission model differs per desktop, and the weaker one is the destination.** KDE asks consent before Tersio may send keystrokes; on Hyprland the IPC socket and the virtual-keyboard protocol are open to any program running as the user, with no consent step and no privileges. The layer must not paper over that difference by pretending a consent step happened.
- **`CLAUDE.md` § Traps needs revisiting per desktop, not deleting.** Its warnings are measurements of KDE — the portal's false success, `BindShortcuts` replacing the whole set, `LOGO` rather than `META`. They stay true where they were measured and mostly have no subject on Hyprland, where the portal attaches no key to lie about.
- **Hyprland's IPC socket is evaluated synchronously and an unclosed connection freezes the compositor until a five-second timeout** (Hyprland wiki, verified 2026-08-27). The existing rule that every permission or desktop call gets its own timeout and a visible failure survives the move, for a new reason.
