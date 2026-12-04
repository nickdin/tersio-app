# ADR-0008 — Desktops are named by who drives them: Hyprland supported, KDE should work, GNOME and the wlroots family wait

- **Status:** accepted
- **Date:** 2026-09-25
- **Decided under:** the wayfinder map #116, ticket *Which desktops* (#123). Fulfils the promise [ADR-0003](0003-the-four-things-linux-never-standardised-live-behind-one-desktop-layer.md) deferred — *when the second implementation exists, the promise names desktops* — and corrects one of that ADR's inferences (its amendment of the same day).

## The question

Tersio is published for strangers ([ADR-0004](0004-tersio-is-published-under-mit-for-strangers.md)) with no support promise. Two desktops are implemented behind the layer ADR-0003 drew: KDE Plasma, written first on Debian and hand-driven in August 2026, and Hyprland, driven daily on the one laptop Nicklas has. No KDE machine is left; the KDE detection check was rewritten on 2026-09-17 without one, and whether the box hands the keyboard back cleanly on KWin was never verified. GNOME is the most-run Linux desktop and refuses the protocol the sign and the box are drawn with. The wlroots family — Sway, river, labwc, niri — draws them fine and has no portal that claims a global hotkey. The README had to say which desktops Tersio names, in what words, and what each word costs.

What the everyday road actually needs from a desktop narrowed the question: since the box replaced pasting, the focus reading and the paste are off by default, so a desktop serves a stranger with two of the layer's four capabilities — the hotkeys and the corner drawing.

## The decision

**Every desktop Tersio names sits in one of three tiers, and the tier is decided by who drives it, never by intent.**

- **Supported**: someone who maintains Tersio dictates on it every day, so a breakage is noticed within a day. At 0.x that is **Hyprland** alone, with Omarchy named once as the configuration it is driven on. The promise names the desktop; the version and date driven live on the desktops page.
- **Should work**: the code exists and was hand-driven once on a real machine, but nobody drives it now. A bug report is welcome; a fix depends on a volunteer with the machine. At 0.x that is **KDE Plasma**, last driven August 2026 on Plasma 6, with its two unverified parts named on the page — the detection check since 2026-09-17, and the box's keyboard hand-back on KWin — as the first two things a KDE volunteer would check.
- **Not supported**: no code road exists, and one line says what is missing. At 0.x that is **GNOME** (the corner: Mutter refuses `wlr-layer-shell`, gnome-shell#1141, closed 2019 with no reversal through 2026) and **the wlroots family** (the hotkey: `xdg-desktop-portal-wlr` has no GlobalShortcuts, its issue #240 open since 2022; niri has none of its own either). **Wayland only**, said once; X11 is not a desktop and gets no line.

**Where it is written.** A short *Desktops* section in the README, one line per desktop and its tier, replacing the requirements line that still says "Debian 13, KDE Plasma 6". The detail lives on one page, `docs/desktops.md`: per desktop its tier, the version and commit last driven, the date, what the drive covered, and what is unverified. The start-up refusal on an unknown desktop keeps naming what it looked for and points at that page.

**The date only moves when someone drives.** Every entry carries the date and commit last driven, and a change under that desktop's folder leaves both alone. The gap between "driven at" and "code now" is then visible on the page rather than hidden by a date that followed the code.

**One fixed hand-drive list, the same for every desktop**, on the page: both dictation keys, tap and hold; the sign appearing; the box with copy, edit, thumbs-down and dismiss; the tray icon and its menu; the refusal when the cleanup key is missing; a dictation across a screen lock. Pasting and the focus reading are extra items, marked as off by default. Hyprland's entry is written by walking that list on the laptop, and that walk is the template for every later entry.

**A stranger's desktop earns "should work" with a written hand-drive of that list**, in a pull request, on the page. Nothing earns "supported" without a maintainer driving it.

## What was rejected

- **Getting a KDE machine** — a Plasma VM on the home server — to keep KDE supported. Building, not deciding, and a VM has no real microphone; if a KDE user appears, it becomes a task ticket then.
- **Dropping the KDE code.** It is the second implementation ADR-0003's seam is proved by; deleting it forecloses that for the price of one honest tier.
- **GNOME on the clipboard road.** A GNOME road with no new drawing exists in outline today: the portal claims the hotkeys (GNOME 48 delivers the release too), and the box's existing failure road puts every dictation on the clipboard with a card. Rejected because that ships the part of Tersio that fills no gap — press a key, get text — and hides the box, the judgments and the mirror, the three things ADR-0004 says are worth publishing. It stays fog on the map: a GNOME box would be an ordinary window, and the window of Tersio's own that is coming would be one too.
- **A bound-command hotkey road for the wlroots family** — a command the user binds in their compositor config, the way Omarchy binds its own dictation tool. The cheapest third desktop there is, and building; fog on the map, not a ticket.
- **Naming Omarchy rather than Hyprland.** Shrinks the audience to one distribution for no gain; plain Hyprland gets the same code with a footnote.
- **A version in the README.** A line nobody updates.
- **"We aim to support"** wording anywhere. It promises what nobody can keep, and ADR-0004 already made no support promise.

## Consequences

- The README's requirements lose "Debian 13, KDE Plasma 6" and gain a *Desktops* section; the wording is handed to *What is Tersio, in one sentence — and what does the README say?* (#125).
- `docs/desktops.md` does not exist yet; it is part of what the spec builds, and the first Hyprland entry is a hand-drive on the laptop. The install ticket (*How Tersio gets onto a machine and set up* (#124)) inherits that the system packages and the shortcut lines differ per desktop and that Hyprland is the one road written for a stranger.
- ADR-0003's line that GNOME "appears not to implement the global-shortcuts portal" was wrong and is amended there: GNOME 48 does, with releases. GNOME's exclusion now rests on the corner alone.
- A GNOME road and a wlroots hotkey road are both cheaper than they were assumed to be, and both are deliberately left as fog rather than tickets, because each is a build and nobody has asked.
- The layer's rule that nothing above it names a desktop is untouched; the tiers are documentation, not code.
- `GLOSSARY.md` gains **Desktop tier**.
