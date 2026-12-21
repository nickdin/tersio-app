# Sign

A small pill at the bottom centre of the screen: a moving graphic and one word that say what the dictation is doing (Listening, Transcribing, Cleaning or Translating).

**Status: the sign is in the app (issues #400, #402, #441, #445, #448 and #560): the graphite pill, the moving graphic beside the word, the three loops that play (Transcribing, Cleaning and Translating; Listening follows the microphone instead), the cross-fade between states, the pill's width easing to the new word's (issue #441) and the still frames with GTK's animation setting off.** **Listening follows the microphone (issue #403):** its five bars rise with the live microphone level and settle to dots in quiet, instead of the stand-in loop; with GTK's animation setting off it keeps its still frame. The pill's enter and exit motion (rise and fade, issue #401) is in the app: it fades in rising 6px and fades out (the same 180 ms transition) and the window is taken down at 120 ms, and with GTK's animation setting off it appears and goes at once. **Translating is in the app (issue #560):** a translating dictation shows it, in place of Cleaning, from the mode, before the cleanup answers; with GTK's animation setting off it holds its still frame. The moving originals are in `components/Sign/motion/`, still frames are in the Sign asset group, and the GTK stylesheet is in the Handoff section.

## Anatomy

- **Pill:** `plate-sign`, a 1px `plate-edge` border, `shadow-plate`, and `radius-pill`.
- **Padding:** `pad-sign-y` top and bottom, `pad-sign-x` on the graphic's side, and `space-16` after the word.
- **Graphic:** `sign-graphic-width` × `sign-graphic-height` (44 × 20), drawn in `on-plate`, with stray bits in `on-plate-muted`.
- **Word:** the `sign` type style (14px, 600) in `on-plate`, `space-8` after the graphic. The words are fixed: `Listening`, `Transcribing`, `Cleaning`, `Translating`.

## The four states

All four use the logo's rounded strokes.

- **Listening:** five bars rising and falling like a voice. In the app, drive them from the live microphone level, so the sign moves when you speak and settles when you're quiet. The 1.4 s loop here (`loop-listening`) is the stand-in the design was drawn with; the app no longer plays it (issue #403).
- **Transcribing:** two voice bars shrink while short strokes are written out to the right (`loop-transcribing`, 1.8 s).
- **Cleaning:** a sweep passes over two lines and wipes the stray bits away (`loop-cleaning`, 2 s).
- **Translating:** one language becoming another. Two muted lines on the left, a turn in the middle (`>`, 2px like Cleaning's sweep), two warm-white lines of other lengths on the right. The right-hand lines clear, each left-hand line drains into the turn while a new line is written out of it on the right, and the left-hand lines fade back in (`loop-translating`, 2.4 s). It is the only state with a fixed mark in the middle, so it reads apart from Cleaning at a glance. Shown only for a translating dictation (`tersio-translate`, ADR-0011), in place of Cleaning.

## Revising, in the box only

A fifth graphic in the same strokes, shown by the box's instruction field while a revision's instruction is sent (see the Box card). **The sign never shows it.** A piece of the line is replaced: two pieces never move, the old piece lifts 5 units as it fades, a new one is written in its place from the left, stands and fades out, and the old one comes back (`loop-revising`, 2.2 s). Still frame: the two pieces and the old one in its place. Nicklas approved it from a mock-up on 2026-12-11 (issue #633).

## Motion

- **Appearing:** the pill fades in and rises 6px (`duration-enter`, `ease-out`).
- **Leaving:** it fades out (`duration-exit`, `ease-in`).
- **Changing state:** the graphic and the word cross-fade (`duration-state`). The pill's width animates with the word.
- **Animations off:** with GTK's animation setting (`gtk-enable-animations`) off, every state is its still frame and nothing fades. This is the only animation setting the sign reads: Hyprland's own `animations { enabled = no }` is not read, so on Hyprland the sign keeps moving until GTK's setting is turned off too.

## Rules

- **Timing stays true.** Listening starts with the rising tone, when audio really arrives, not at the key press. Cleaning appears only for a dictation that actually goes to the cleanup, and Translating only for one that is translated.
- **No focus.** The sign never takes keyboard focus or the pointer. It disappears when the box arrives. If you dictate again before copying, the sign and the box can both be on screen.
- **Colour.** Use warm white and the muted grey only. Amber and red never appear on the sign.
- **Accessible name.** The word is also the accessible name, so a screen reader says "Listening".

## Building it in Tersio

How the app does it (issue #402): `GtkSign` in `tersio/desktop/layershell.py` is a horizontal `Gtk.Box` (class `tersio-sign`) holding a `Gtk.DrawingArea` (`tersio-sign-graphic`) and a `Gtk.Label` (`tersio-sign-word`), all on the one GTK thread. Which strokes a state shows at a given moment is computed apart from the drawing, in `tersio/desktop/signgeometry.py`, from the numbers in the motion SVGs; the drawing area only paints them. It redraws on the widget's frame clock, and the clock is followed only while the sign is visible. With GTK's `gtk-enable-animations` off, each state is its still frame and no clock runs. Changing state fades the old picture and word out and the new in over `duration-state`. The pill's width eases over the same span with `ease-out`, from the width shown at that moment (a change mid-ease does not start from the old word's width): the plate's own size request is stepped each frame, so its allocation and the window follow it; with animations off the width changes at once. A size request is only a minimum, so on a shrink the label, ellipsized, is held to as many letters as fit the eased width (`set_max_width_chars`) and the request makes up the last pixels: the plate's own width eases narrower than the word it is leaving while that word fades (#445). The width runs on the cross-fade's clock, so a change mid-fade starts from the width on screen and ends the tick the fade does (#448). Listening follows the microphone (issue #403): the recorder's audio callback writes one `MicrophoneLevel` (`tersio/microphone_level.py`, the block's RMS in decibels mapped from -50 to -14 dBFS onto 0 to 1), the daemon hands that same object to the recorder and, through `overlay.wrap`, to `GtkSign`, and the sign reads it once per frame on the GTK thread (no lock, so the recorder never waits). `signgeometry.LevelBars` turns it into the five bars: the middle bar follows the level (rise 30 ms, fall 150 ms), the two beside it show the level one 70 ms step ago and the outer two show two steps ago, so a word spreads outwards; silence settles every bar to a dot (half-length 1), full level is the still frame's tallest bar (half-length 7). Each Listening starts at rest. With `gtk-enable-animations` off no frame clock runs and Listening is its still frame whatever the level.
