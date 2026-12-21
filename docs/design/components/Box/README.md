# Box

The finished dictation in the bottom-right corner. It holds editable text, one caution line per caution, a note, and the Wrong, Dismiss and Copy buttons.

**Status:** the graphite plate, edge, shadow and the styled buttons are in the app (issue #400): Wrong and Dismiss are quiet, Copy is the one bright button, last. Entering and leaving motion is in (issue #401): the box fades in rising 6px, and on leaving gives the keyboard back first, then fades out (the same 180 ms transition) and the window is taken down at 120 ms; with GTK's animation setting (`gtk-enable-animations`) off it appears and goes at once. The look has not yet been seen on the laptop (hand-drive of #400).

## Anatomy, top to bottom

- **Text:** the `box-text` style in `on-plate`, editable, selection in `selection`. It wraps at `box-width`. Past `box-text-max-height` it scrolls with a thin `on-plate-muted` scrollbar, and the row stays in view. Never cut it off with an ellipsis.
- **Mark lines:** the `box-mark` style in `caution`, one per caution, hidden when there is none. Each starts with ⚠. The sentences are fixed:
  - ⚠ The numbers changed — check them against what you said
  - ⚠ The microphone was too quiet — words may be missing. Raise its level in the system's sound settings
  - ⚠ The microphone disappeared — this dictation is cut short after {seconds} s
- **Row:** the note on the left, then the buttons.
  - The note uses the `box-note` style in `on-plate-muted`. It reads `{Language} · {n}% sure`, or `Swedish → English · {n}% sure` for a translation, or the language alone with no score, or `Language unknown`.
  - The buttons are `Wrong`, `Dismiss` and `Copy`, in that order.
- **Plate:** `plate`, a 1px `plate-edge` border, `radius-box`, `shadow-plate`, and padding `pad-box-y` × `pad-box-x`. Parts are stacked `space-8` apart.

## Buttons

- **Wrong and Dismiss** are quiet controls: `control` fill, `control-edge` border, `control-hover` and `control-active` on hover and press.
- **Copy** is the one primary control: `primary` fill with an `on-primary` label. It sits last, under the hand.
- **Shared:** all three use `radius-control`, at least `control-height` tall, in the `box-button` style.
- **Keyboard focus:** a 2px `accent` outline, offset 2px.
- **Words, not icons.** The user reads the three together and chooses between them.

## Behaviour

- **Keyboard:** the box takes the keyboard while it is up and gives it back before it closes.
- **Ctrl+C:** with nothing selected, it copies everything and closes the box. With a selection, it copies the selection and the box stays.
- **Buttons:** Copy copies and closes. Dismiss closes without copying. Wrong records the judgment and closes.
- **Failed copy:** a failed copy never closes the box.
- **Newer dictations:** a newer dictation replaces the box.
- **Motion:** fades in and rises 6px (`duration-enter`), and fades out (`duration-exit`). It appears at once when GTK's animation setting (`gtk-enable-animations`) is off; Hyprland's own `animations { enabled = no }` is not read.
- **Colour:** red (`failure`) never appears in the box. A caution is amber because the text was delivered. Real failures go to desktop notifications, except a revision's, which are told in the box.

## A revision's box

Spec #624 § The box. Built plain in issue #629; this section is its card, and any change to its styling is written here first.

- **At the press:** the picked-up text in full, **not editable**, with no cursor. The note reads `Marked text · {n} words`. Only `Dismiss` is on the row: no `Wrong`, no `Copy`. Under the text, the instruction field.
- **The instruction field.** A framed field under the picked-up text: fill `rgba(255,255,255,.08)` (`control`), 1px edge `rgba(255,255,255,.16)` (`control-edge`), 8px radius, 4px 8px padding. Inside it a borderless entry whose placeholder is `Listening. Or type the instruction` in `on-plate-muted`; typed text is `on-plate`. From the first typed character, `Enter sends` stands at the field's right end in the `box-note` style. The box's keys go to this field at the press. The field takes nothing while the revision key is held. The style lives in `tersio/desktop/instruction_field_gtk.py` (`STYLE`), not in the overlay stylesheet.
- **The revised text:** editable, as a dictation's is, with every word that differs from the picked-up text underlined (issue #634). The row is the note, `Show changes`, `Dismiss`, `Copy` (no `Wrong`); Copy and Dismiss behave as on a dictation.
- **The note** counts the words: `{n} new or changed · {m} removed`. A replaced word is counted once, as changed; `removed` counts the words that went with nothing in their place.
- **Show changes** is a quiet button. It swaps the text for a view that cannot be typed in, where removed words are struck through in `on-plate-muted` and new words are underlined, and reads `Hide changes` while that view is up. Hiding brings the text back with the user's typing in it, underlined too.
- **The instruction**, as heard or typed, stays on its own line between the text and the row, in the `box-instruction` style and quotation marks.
- **No colour marks a change**, and red never appears. The underline and the struck words are never copied: Copy, a copy key, the view's own mouse-menu *Copy* and a selection hand over the plain text, from either view. A selection in the `Show changes` view does not reach the middle-click clipboard and cannot be dragged out.
- **Escape** is Dismiss on a revision's box only. A dictation's box does not answer Escape, except one brought back from under a revision's box.
- **The next dictation's box** is drawn exactly as before: editable, all three buttons, no field.
- **The box's one message place** (issue #635): Tersio's own words under the picked-up text, where the revised text would have come, in the `box-message` style, plain, never red. The instruction field stays under it with the instruction in it and an empty placeholder, the row has `Dismiss` only, and the keys go to the field. Enter sends the line again, with the message gone while the engine is asked; the revision key puts the listening box back for a new spoken instruction. Today refusals and failures use the place.
- **Over the box's own text.** With a dictation or a revised text in the box, the revision key lays the same listening box over it: the box's whole text as it stands, corrections included, read-only, with the note `Marked text · {n} words`. *Dismiss* and Escape, at any point before the result, bring the box under it back as it was (text, note, mark, underlines, *Show changes*); on that box brought back, Escape is *Dismiss* too, so a second Escape closes it, also when it is a dictation's.
- **A box text over 4,000 characters** is said in the box's one message place, under the text, and the box keeps its whole row and its presses: `The text is too long to revise: {n} characters, and the limit is 4,000 (about a page).`
- **The field's progress** (issue #633). The field shows the sign's moving graphic (44 × 20) at its left. *Listening*: the bars follow the microphone level, and the entry stays, with `Listening. Or type the instruction` as its placeholder. *Transcribing* and *Revising*: the entry and `Enter sends` give way to the word, in `on-plate-muted`, so a typed line goes straight to *Revising* and comes back with a message. A typed line being written, a message and a result show no graphic. With GTK's animation setting off the graphic is its still frame; the frame clock runs only while a moving graphic is shown. The *Revising* graphic is described on the Sign card.
