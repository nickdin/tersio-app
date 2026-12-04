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
- **Colour:** red (`failure`) never appears in the box. A caution is amber because the text was delivered. Real failures go to desktop notifications.
