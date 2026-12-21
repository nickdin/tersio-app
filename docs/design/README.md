<!-- Copied on 2026-12-01 from the Tersio design system made in Claude Design (a claude.ai Design System artifact). This folder is Tersio's own copy and the authority from now on: a change to the look is made here, and the ticket that brings a part into the code updates that part's status below. The artifact, https://claude.ai/artifact/TLASGLpP4VpffZT6vuzWRi (slug d53a8d3b-0406-4740-ae25-cfa1a3ec1335, private to Nicklas), is kept in step with this folder: it is where the look is seen, with live preview cards this folder does not have. Every change to a file here is made to the same file under the artifact's project/ in the same session (assets/logos and assets/sign are its Logos and Sign asset groups; a still picture there is an upload named in project/design-system.json, written last), and a change to how something looks also updates that card's preview.html there. Last brought fully in step on 2026-12-04. -->

**Where things are in this folder.** In the text below, "the Handoff section" is `handoff.md`; "a card" is the README under `components/<Name>/`; "the Logos asset group" is `assets/logos/`, "the Sign asset group" is `assets/sign/`. The token values are `tokens.json`. The two stylesheets are in `stylesheets/`, the tray icons to install in `handoff/icons/hicolor/`. The design tool's visual preview cards and its view-only copies of the tray icons were not copied.

# Tersio

Tersio is dictation for Linux. Press a key, talk, finish: the text appears in a small box in the corner of the screen, with a button that copies it. Your voice never leaves the machine.

This system is Tersio's look in a **quiet graphite** direction. It covers five surfaces:

- **The sign:** a small pill at the bottom centre with a moving graphic and one word (Listening, Transcribing, Cleaning, Translating).
- **The box:** the finished dictation in the bottom-right corner, editable, with Wrong, Dismiss and Copy.
- **The tray icon:** Ready, Paused and Needs attention.
- **The profile window:** an ordinary window that follows the user's theme. Its second part is the history, a list of past dictations to copy again (the HistoryList card), and its third is the Settings part (the Settings card).
- **The mirror:** an HTML page of how often Tersio got it right.

The sizes, wording and behaviour come from the code (commit `c48acfe`). The graphite plate and the styled buttons of the sign and the box are in the app (issue #400), and the sign's word keeps its 14px semibold type on the plate (issue #406), and the sign's moving graphic is beside its word (issue #402). The sign's fourth state, Translating, is in the app too (issue #560). What else is in the app, and what is only designed here, is under Status below. The Handoff section has the stylesheets and the code changes that bring them in.

## Character

1. **Quiet and out of the way.** The sign and the box appear for a few seconds, do one thing and leave, above every window, including full-screen video. They are calm graphite, never loud.
2. **Trustworthy.** It is a privacy tool. It says plainly what it did and never dresses a failure up as success.
3. **Calm about cautions.** Amber (`caution`) means "delivered, please check". Coral red (`failure`) means it did not work. Sage (`accent`) is only focus and selection. No other colour carries meaning.
4. **Words over pictures on controls.** The buttons are words the user reads together and chooses between. Copy is the one bright button, last, under the hand.
5. **Say one true thing, live.** The sign's graphic moves while the work is real. Listening follows the microphone, so it moves when you speak and settles when you're quiet.
6. **Never hide the user's words.** The box scrolls; it never truncates.

## Content fundamentals

- **Plain English, full sentences, and the remedy in the same line.** Example: "Tersio could not show the box — your text is on the clipboard, press Ctrl+V".
- **Cautions start with ⚠ and use an em dash** between what happened and what to do: "⚠ The numbers changed — check them against what you said".
- **The note** reads `Swedish · 97% sure`, or `Swedish → English · 96% sure` for a translation, or `Language unknown`.
- **Fixed words.** The sign words, the button words and the caution sentences are settled. Restyle them, don't reword them. A revision's result adds `Show changes` and `Hide changes`, and its note counts `new or changed` and `removed`: `2 new or changed · 1 removed`.
- **Name what to run, never a control Tersio hasn't seen.** The tray names `./run.sh setup` and never offers to run it.

## Visual foundations

**Grounds**

- The overlay sits on `plate`, warm graphite at 94%, ringed by a 1px `plate-edge` hairline and lifted by `shadow-plate`.
- The shadow separates the plate from light and busy wallpapers. The hairline separates it from dark ones, where no plate colour can.
- The overlay is the same in light and dark mode.
- The mirror page follows the system's mode: `page-bg`, `page-fg` and `page-line`.

**Type**

- The overlay uses the desktop's own UI font, whatever it is; Tersio sets only size and weight:
  - `sign` 14/600
  - `box-text` 15
  - `box-mark` 13/600
  - `box-button` 13/600
  - `box-note` 12
- The mirror uses `system-ui` (`mirror-*`) with tabular figures in tables.
- The profile window's prompt view is monospace (`prompt`).

**Space and shape**

- Spacing is a 4px scale.
- The box: `radius-box`, padding `pad-box-y` × `pad-box-x`, `box-width` wide, parts `space-8` apart.
- The sign: a `radius-pill` pill.
- Buttons: `radius-control`, at least `control-height` tall.
- Both overlays sit `space-24` from the screen edges.

**Elevation:** one level, `shadow-plate`. The overlay floats; nothing else casts a shadow.

**Motion**

- Short and calm: surfaces fade in and rise 6px (`duration-enter`, `ease-out`), and leave faster (`duration-exit`).
- Only the sign's graphics loop: on the sign, and in the box's instruction field during a revision (`loop-*`).
- With GTK's animation setting (`gtk-enable-animations`) off, everything appears at once; the sign and the instruction field's graphic hold their still frames.

## Logo and iconography

**The logo** is a voice tapering into a written line: three falling bars and a dash, beside the wordmark "tersio" drawn in the same rounded stroke. The name comes from Latin *tersus*: wiped clean.

- **Variants:** `tersio-lockup` (default), `tersio-mark`, `tersio-wordmark`, `tersio-app-icon`, and `tersio-symbolic`, the 16 px one-colour mark.
- **Colour:** single ink only, ink on light grounds and white on dark ones. The logo is never amber.
- **Clear space:** at least half the mark's height around it.

**Shared language:** the sign graphics, the tray icons and the logo are all rounded strokes:

- The sign: bars for listening, bars becoming a line for transcribing, a sweep over lines for cleaning, lines draining through a turn and written out anew for translating.
- The tray: the mark for Ready, a pause sign for Paused, bars and "!" for Needs attention.

The tray icons are symbolic, so the panel recolours them. Their states differ in shape, never only in colour.

On the box, the only symbol is ⚠ in text.

## Accessibility

**On the plate, over white, grey, blue, amber and black wallpapers:**

| Text | Contrast |
| --- | --- |
| `on-plate` | 13:1 or better |
| `on-plate-muted` | 6.5:1 or better |
| `caution` | 9.7:1 or better |
| `failure` | 6.4:1 or better |
| `accent` | 7.2:1 or better |
| Copy's label | 15:1 |

**On the mirror page, light / dark:**

| Text | Contrast |
| --- | --- |
| `page-fg` | 16.6 / 14.6 |
| `page-muted` | 5.3 / 6.1 |
| `page-accent` | 5.8 / 8.6 |
| `page-caution` | 5.8 / 11.6 |
| `page-failure` | 6.5 / 7.6 |

**Other rules**

- Focus is a 2px `accent` outline, offset 2px.
- Nothing relies on colour alone: cautions carry words, and tray states differ in shape.
- The sign's word is also its accessible name.

## Status

**From the code:** sizes, wording, behaviour, the mirror palette, and the amber caution.

**In the app (issues #400, #401, #402, #441, #445, #448 and #560):**

- the graphite plate, edge and shadow on the sign and the box
- the sign's pill easing its width to the new word's on a change of state (`ease-out`, over `duration-state`, narrower as well as wider, ending with the fade)
- the styled buttons: Wrong and Dismiss quiet, Copy bright and last
- the box and the sign fade in rising 6 px and fade out (the same 180 ms transition, with the window taken down at 120 ms); with GTK's animation setting (`gtk-enable-animations`) off they appear and go at once (Hyprland's own `animations { enabled = no }` is not read)
- the sign's moving graphic beside its word, the three loops that play (Transcribing, Cleaning and Translating; Listening follows the microphone instead), the cross-fade between states and the still frames with GTK's animation setting off (Listening's bars follow the live microphone level, issue #403; the stand-in loop is no longer played)
- the instruction field's graphic in a revision's box (issue #633): the sign's Listening bars, Transcribing and the Revising graphic, and the still frame it holds with GTK's animation setting off

**In the app (issue #405):**

- the refined mirror type: the page carries `stylesheets/mirror.css` in place of its own style, and a rate reads "78%" with "39 of 50" smaller and muted beside it

**In the app (issue #404):**

- the tray icons (Ready, Paused, Needs attention), shipped in `tersio/icons/hicolor/` and named by `tersio/tray.py`
- the app icon `assets/logos/tersio-app-icon.svg`, which `./install.sh` copies to where the desktop looks icons up and the desktop entry names

**In the app (issue #477):**

- the profile window's layout, chosen on 2026-12-02 (the ProfileWindow card): the list's buttons under the list, the dials and additions and the prompt on two tabs (the first tab is named *Dials and additions* in the design since #697, and in the app from the issue that builds the Settings part), Save and any question in a bar at the bottom, and the name asked for in a pop-over

**In the app (issue #475):**

- the history (the HistoryList card): the window's second part beside Profiles, with a period chooser, two date fields, a search field and a list of rows, each with its text, time, language, mode, a Copy button and a Play button or the words that the recording is gone

**In the app (issue #608):**

- the lockup, at the top of the window, left of the *Profiles* / *History* switcher (the ProfileWindow card); its shape is copied into `tersio/desktop/logoshape.py`, and a test is red when the copy and `assets/logos/tersio-lockup.svg` differ

**Designed here, not yet in the app:**

- the window's Settings part (the Settings card, issue #697): the languages, the paste switch, the sounds and the microphone, changed there with no Save button; the hotkeys and the cleanup engine shown, never changed; the one line naming the settings file. The tray's *Settings…* item and its clickable *Set up cleanup…* (the TrayIcon card). The profile's first tab named *Dials and additions* (the ProfileWindow card)
- the wordmark alone

**Not machine-checked:** the GTK stylesheet in the Handoff section was written for GTK 4. On 2026-12-01 the wave loaded it into GTK 4.18.6 on the server with 0 parsing errors (the record is `docs/acceptance-shots/issue-400-css-loads-in-gtk.txt`), but no test can load it. How it looks on a real screen, and in the laptop's own GTK, was checked by the laptop hand-drive of issue #400 on 2026-12-02: it looked right on light and dark wallpapers and the log showed no CSS warning (`docs/acceptance-queue.md`, the #400 entry). A later change to the stylesheet needs the same hand-drive again.

**Fonts:** none are bundled, and none should be. The overlay uses the system font.
