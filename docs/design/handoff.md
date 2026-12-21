# Handoff

What a developer needs to bring this system into Tersio's code. Everything here keeps the existing class names, so the code changes as little as possible. The two stylesheets are also stored as plain files: `stylesheets/tersio-overlay.gtk.css` and `stylesheets/mirror.css`.

## The sign and the box: GTK 4 stylesheet

This replaces `STYLE` in `tersio/desktop/layershell.py`. It uses plain values throughout, because CSS variables arrived only in GTK 4.16. It uses no layout properties, no backdrop blur and no bundled font.

Code changes it needs:

1. **Window class.** Add the class `tersio-surface` to both layer-shell windows in `_bottom_window`.
2. **Shadow room.** Set `MARGIN_PX` to 8. The plates now carry a 16px CSS margin so their shadow has room to draw, and 8 + 16 keeps the visible distance at 24px.
3. **Button classes.** Give the three buttons the class `tersio-box-button`, and give Copy `tersio-box-copy` as well.
4. **The sign.** Make it a horizontal `Gtk.Box` with class `tersio-sign`, holding a `Gtk.DrawingArea` (`tersio-sign-graphic`) and a `Gtk.Label` (`tersio-sign-word`). The drawing area redraws on the frame clock only while the sign is visible: Listening from the recorder's level, the others on their loops (see the Sign card; Translating is designed but not built yet, issue #560). Keep it on the one GTK thread.
5. **Entering and leaving.** Add `tersio-entering` before a surface is shown and remove it on the next frame. To take a surface down, add it again, wait `duration-exit` (120 ms), then hide. A box that holds the keyboard gives it back before that wait, not after.

```css
/* Tersio — the sign and the box, GTK 4. Quiet graphite.
   Plain values on purpose: CSS variables need GTK 4.16, and Tersio runs on older GTK.
   Existing class names kept; new ones: tersio-surface, tersio-sign-graphic, tersio-sign-word,
   tersio-box-button, tersio-box-copy, tersio-entering. */

/* The layer-shell windows themselves draw nothing: the plate is the widget inside. */
window.tersio-surface {
    background-color: transparent;
    box-shadow: none;
}

/* ---- The sign: graphic + word on a pill ---------------------------------- */
.tersio-sign {
    background-color: rgba(28, 27, 25, 0.92);   /* plate-sign */
    color: #f4f2ee;                              /* on-plate */
    border: 1px solid rgba(255, 255, 255, 0.18); /* plate-edge */
    border-radius: 999px;                        /* radius-pill */
    padding: 8px 16px 8px 12px;                  /* pad-sign-y, space-16, pad-sign-x */
    margin: 16px;                                /* room for the shadow: MARGIN_PX becomes 8 */
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.32), 0 1px 3px rgba(0, 0, 0, 0.24);
    transition: opacity 180ms cubic-bezier(0.2, 0, 0, 1), transform 180ms cubic-bezier(0.2, 0, 0, 1);
}
.tersio-sign-graphic {          /* a Gtk.DrawingArea; draws with its own color */
    min-width: 44px;
    min-height: 20px;
    color: #f4f2ee;
}
.tersio-sign-word {
    font-size: 14px;
    font-weight: 600;
    margin-left: 8px;           /* space-8 */
}

/* ---- The box --------------------------------------------------------------- */
.tersio-box {
    background-color: rgba(28, 27, 25, 0.94);   /* plate */
    border: 1px solid rgba(255, 255, 255, 0.18); /* plate-edge */
    border-radius: 14px;                         /* radius-box */
    padding: 14px 16px;                          /* pad-box-y pad-box-x */
    margin: 16px;                                /* room for the shadow: MARGIN_PX becomes 8 */
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.32), 0 1px 3px rgba(0, 0, 0, 0.24);
    transition: opacity 180ms cubic-bezier(0.2, 0, 0, 1), transform 180ms cubic-bezier(0.2, 0, 0, 1);
}

/* Appearing: add tersio-entering before the first frame, remove it on the next.
   Leaving: add it again, wait 120 ms, then hide. GTK skips transitions when the
   desktop has animations turned off, so nothing else is needed for that. */
.tersio-sign.tersio-entering,
.tersio-box.tersio-entering {
    opacity: 0;
    transform: translateY(6px);
}

/* The editable text. The view and the text node inside it are both set, or the
   theme's own background and colour fight the plate. */
.tersio-box-text,
.tersio-box-text text {
    background-color: transparent;
    color: #f4f2ee;
    caret-color: #f4f2ee;
    font-size: 15px;
}
.tersio-box-text text selection {
    background-color: rgba(143, 193, 181, 0.38); /* selection */
    color: #f4f2ee;
}

/* The scroller that caps the text's height: furniture, not a surface. */
.tersio-box-scroll,
.tersio-box-scroll > viewport {
    background-color: transparent;
}
.tersio-box-scroll scrollbar {
    background-color: transparent;
    border: none;
}
.tersio-box-scroll scrollbar slider {
    background-color: rgba(244, 242, 238, 0.66);
    min-width: 4px;
    border-radius: 2px;
}

.tersio-box-note {
    color: rgba(244, 242, 238, 0.66);            /* on-plate-muted */
    font-size: 12px;
    font-feature-settings: "tnum";
}

/* A revision's instruction, quoted under the revised text. */
.tersio-box-instruction {
    color: rgba(244, 242, 238, 0.66);            /* on-plate-muted */
    font-size: 12px;
}

/* The box's one message place: Tersio's own words, plain, never red. */
.tersio-box-message {
    color: #f4f2ee;                              /* on-plate */
    font-size: 13px;
}

/* The mark: the one line the user is asked to read. Amber, not red: delivered. */
.tersio-box-mark {
    color: #ffcc66;                              /* caution */
    font-size: 13px;
    font-weight: 600;
}

/* ---- The buttons: Wrong, Dismiss (quiet), Copy (primary) ------------------- */
button.tersio-box-button {
    background-image: none;
    background-color: rgba(255, 255, 255, 0.08); /* control */
    color: #f4f2ee;
    border: 1px solid rgba(255, 255, 255, 0.16);  /* control-edge */
    border-radius: 8px;                           /* radius-control */
    box-shadow: none;
    text-shadow: none;
    min-height: 28px;                             /* control-height */
    padding: 4px 12px;
    font-size: 13px;
    font-weight: 600;
    outline: 0 solid transparent;
    transition: background-color 100ms cubic-bezier(0.2, 0, 0, 1);
}
button.tersio-box-button:hover {
    background-color: rgba(255, 255, 255, 0.14);  /* control-hover */
}
button.tersio-box-button:active {
    background-color: rgba(255, 255, 255, 0.20);  /* control-active */
}
button.tersio-box-button:focus-visible {
    outline: 2px solid #8fc1b5;                   /* accent */
    outline-offset: 2px;
}
button.tersio-box-button.tersio-box-copy {
    background-color: #f4f2ee;                    /* primary */
    color: #1c1b19;                               /* on-primary */
    border-color: #f4f2ee;
}
button.tersio-box-button.tersio-box-copy:hover {
    background-color: #ffffff;                    /* primary-hover */
    border-color: #ffffff;
}
```

## The mirror page: CSS

This is `_STYLE` in `tersio/mirror.py`, the stylesheet the page carries now. The page shows a rate as "78%" with "39 of 50" smaller and muted beside it, as in the MirrorTable card, by wrapping the count in `<span class="muted">` (`_rate_cell`).

```css
/* Tersio — the mirror page. Drop-in replacement for _STYLE in tersio/mirror.py;
   it styles the markup the page writes today. */
:root { color-scheme: light dark;
  --bg: #fdfdfb; --fg: #1d1d1b; --muted: #6b6b66; --line: #d9d9d3;
  --accent: #2f6f62; --caution: #8a5a00; --failure: #b42318; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #1b1b1a; --fg: #ecece8; --muted: #9a9a94; --line: #3a3a37;
    --accent: #8fc1b5; --caution: #ffcc66; --failure: #ff8a80; }
}
body { background: var(--bg); color: var(--fg); font: 16px/1.5 system-ui, sans-serif;
       max-width: 52rem; margin: 2.5rem auto 4rem; padding: 0 1rem; }
h1 { font-size: 1.75rem; line-height: 1.25; font-weight: 650; margin: 0 0 .5rem; }
h2 { font-size: 1.25rem; line-height: 1.3; font-weight: 650; margin: 2.5rem 0 .5rem; }
h3 { font-size: 1rem; line-height: 1.4; font-weight: 650; margin: 1.5rem 0 .25rem; }
a { color: var(--accent); }
a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
table { border-collapse: collapse; width: 100%; margin-bottom: 1rem;
        font-size: .875rem; line-height: 1.45; font-variant-numeric: tabular-nums; }
th { font-size: .75rem; font-weight: 600; color: var(--muted); white-space: nowrap; }
th, td { text-align: right; padding: .4rem .5rem; border-bottom: 1px solid var(--line); }
th:first-child, td:first-child { text-align: left; }
.muted { color: var(--muted); font-size: .75rem; }
.listing td, .listing th { text-align: left; vertical-align: top; }
```

## Icons to install

The tray icons, ready to copy into the repo, are in `handoff/icons/hicolor/`. See the TrayIcon card for the code change (`IconThemePath`, `IconName`). The app icon for the desktop entry is `tersio-app-icon` in Logos.

## Rules for a new surface

1. **Use the plate.** Anything Tersio draws over other windows uses `plate`, `plate-edge`, `shadow-plate` and `on-plate`. Don't invent a second ground.
2. **Never take focus by accident.** Only a surface the user must type into may hold the keyboard. It takes the keyboard as it appears and gives it back before it closes. Never put an exclusive keyboard on two surfaces at once.
3. **Three colours carry meaning, and only three:**
   - `caution` (amber) means delivered, please check.
   - `failure` (coral red) means it did not work.
   - `accent` (sage) means focus and selection.
   Never use them for decoration. A caution is never red.
4. **Words on controls.** Buttons are short words. One primary action per surface, in `primary`, placed last.
5. **Words are fixed.** The sign words, button words and caution sentences are settled. Restyle them, don't reword them. New text follows the voice in the README: plain English, the remedy in the same line, ⚠ for a caution.
6. **Unknown font, any wallpaper, any theme.** Test on a light, a dark and a busy wallpaper, and with a narrow-ish sans and a wide one. Contrast is AA or better for all text on its plate.
7. **Motion is short and calm.** Enter with `duration-enter` and `ease-out`, leave faster with `duration-exit`, and do nothing when animations are off. Only the sign's graphics loop: on the sign, and in the box's instruction field during a revision.
8. **One GTK thread.** Every surface is built on the shared `_GtkThread` in `tersio/desktop/layershell.py`.
9. **Desktop windows follow the theme.** A normal window (like the profile window) uses the theme's own classes (`title-3`, `heading`, `dim-label`, `suggested-action`, `destructive-action`) and only adds spacing and hierarchy. The profile window's first tab is named *Dials and additions* and the window's third part *Settings* (the Settings card); the tab is never called *Settings*. Designed here, not yet in the app (issue #697): the code still carries the tab's old name until issue #698.
10. **Add it here first.** A new surface gets a card in this system (preview, README and its states) before it gets code.
